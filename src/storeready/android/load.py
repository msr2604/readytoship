"""Builds an AndroidApp from an APK (plus its split APKs) or from an Android App Bundle."""

from __future__ import annotations

import struct
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import BinaryIO

from storeready.android import manifest as manifest_mod
from storeready.android.formats import arsc, axml, bundle
from storeready.android.model import AndroidApp, Manifest, NativeLib
from storeready.core import LoadError, freeze

_LOCAL_HEADER = 30
_ARSC = "resources.arsc"
# The checks read only ELF headers, so libraries are read up to this size; whole libraries
# can be hundreds of megabytes (or a zip bomb).
LIB_PREFIX = 64 * 1024


def load(paths: Sequence[Path]) -> AndroidApp:
    bundles = [p for p in paths if p.suffix.lower() == ".aab"]
    if bundles:
        if len(paths) != 1:
            raise LoadError("check an .aab on its own, without other files")
        return load_bundle(bundles[0])
    return load_apks(paths)


def load_apks(paths: Sequence[Path]) -> AndroidApp:
    """A base APK and any of its split APKs, in any order."""
    if not paths:
        raise LoadError("no APK given")
    base: Manifest | None = None
    libs: list[NativeLib] = []
    opt_outs: Mapping[int, str] | None = None
    for path in paths:
        with _open_zip(path) as zf, path.open("rb") as raw:
            manifest = manifest_mod.from_tree(_tree(zf, path))
            libs.extend(_native_lib(zf, raw, info) for info in zf.infolist() if _is_lib(info))
            if manifest.split is None:
                if base is not None:
                    raise LoadError("more than one base APK given; pass one base and its splits")
                base = manifest
                opt_outs = _edge_to_edge(zf, _ARSC)
    if base is None:
        raise LoadError("only split APKs given; pass the base APK too")
    return AndroidApp(tuple(paths), base, tuple(libs), edge_to_edge_opt_outs=opt_outs)


def load_bundle(path: Path) -> AndroidApp:
    """An Android App Bundle: protobuf manifest, base/lib/<abi>/*.so, BundleConfig.pb."""
    with _open_zip(path) as zf:
        try:
            tree = bundle.read_xml(zf.read("base/manifest/AndroidManifest.xml"))
        except KeyError:
            raise LoadError(f"{path} has no base/manifest/AndroidManifest.xml") from None
        except bundle.ProtoError as e:
            raise LoadError(f"{path}: unreadable bundle manifest ({e})") from e
        # Native code can sit in any module: base/lib/... and <feature>/lib/<abi>/x.so.
        # Base libraries get the same path as in an APK, so a library keeps its finding id.
        libs = [
            NativeLib(
                _bundle_lib_path(info.filename),
                info.filename.split("/")[2],
                True,
                None,
                _head(zf, info),
            )
            for info in zf.infolist()
            if _is_bundle_lib(info)
        ]
        try:
            alignment = bundle.page_alignment(zf.read("BundleConfig.pb"))
        except (KeyError, bundle.ProtoError):
            alignment = None
        opt_outs = _edge_to_edge(zf, "base/resources.pb", proto=True)
    return AndroidApp(
        (path,),
        manifest_mod.from_tree(tree),
        tuple(libs),
        is_bundle=True,
        bundle_alignment=alignment,
        edge_to_edge_opt_outs=opt_outs,
    )


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise LoadError(f"cannot open {path}: {e}") from e


def _tree(zf: zipfile.ZipFile, path: Path) -> axml.Element:
    try:
        return axml.parse(zf.read("AndroidManifest.xml"))
    except KeyError:
        raise LoadError(f"{path} has no AndroidManifest.xml") from None
    except axml.AxmlError as e:
        raise LoadError(f"{path}: unreadable manifest ({e})") from e


def _edge_to_edge(zf: zipfile.ZipFile, name: str, proto: bool = False) -> Mapping[int, str] | None:
    """Styles that opt out of edge-to-edge, or None when the table can't be read."""
    try:
        data = zf.read(name)
    except KeyError:
        return None
    try:
        read = bundle.styles_with_flag if proto else arsc.styles_with_flag
        return freeze(read(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT))  # type: ignore[no-any-return]
    except (arsc.ArscError, bundle.ProtoError):
        return None


def _is_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 3 and parts[0] == "lib" and parts[2].endswith(".so")


def _is_bundle_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 4 and parts[1] == "lib" and parts[3].endswith(".so")


def _bundle_lib_path(name: str) -> str:
    return name.removeprefix("base/")


def _head(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    with zf.open(info) as f:
        return f.read(LIB_PREFIX)


def _native_lib(zf: zipfile.ZipFile, raw: BinaryIO, info: zipfile.ZipInfo) -> NativeLib:
    return NativeLib(
        path=info.filename,
        abi=info.filename.split("/")[1],
        compressed=info.compress_type != zipfile.ZIP_STORED,
        data_offset=_data_offset(raw, info),
        data=_head(zf, info),
    )


def _data_offset(raw: BinaryIO, info: zipfile.ZipInfo) -> int:
    """Data starts after the local header, whose extra field can differ from the central
    directory's copy (zipalign pads it), so read the local header itself."""
    raw.seek(info.header_offset)
    header = raw.read(_LOCAL_HEADER)
    if len(header) != _LOCAL_HEADER or header[:4] != b"PK\x03\x04":
        raise LoadError(f"bad local zip header for {info.filename}")
    name_len, extra_len = struct.unpack_from("<HH", header, 26)
    return int(info.header_offset + _LOCAL_HEADER + name_len + extra_len)
