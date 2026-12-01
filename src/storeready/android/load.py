"""Builds an AndroidApp from an APK (plus its split APKs) or from an Android App Bundle."""

from __future__ import annotations

import struct
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

from storeready.android import manifest as manifest_mod
from storeready.android.formats import arsc, axml, bundle
from storeready.android.model import AndroidApp, Manifest, NativeLib
from storeready.core import LoadError

_LOCAL_HEADER = 30
_ARSC = "resources.arsc"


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
    opt_outs: dict[int, str] | None = None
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
        libs = [
            NativeLib(info.filename, info.filename.split("/")[2], True, None, zf.read(info))
            for info in zf.infolist()
            if _is_lib(info, prefix="base/")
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


def _edge_to_edge(zf: zipfile.ZipFile, name: str, proto: bool = False) -> dict[int, str] | None:
    """Styles that opt out of edge-to-edge, or None when the table can't be read."""
    try:
        data = zf.read(name)
    except KeyError:
        return None
    try:
        if proto:
            return bundle.styles_with_flag(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
        return arsc.styles_with_flag(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    except (arsc.ArscError, bundle.ProtoError):
        return None


def _is_lib(info: zipfile.ZipInfo, prefix: str = "") -> bool:
    if not info.filename.startswith(prefix):
        return False
    parts = info.filename[len(prefix) :].split("/")
    return len(parts) == 3 and parts[0] == "lib" and parts[2].endswith(".so")


def _native_lib(zf: zipfile.ZipFile, raw: BinaryIO, info: zipfile.ZipInfo) -> NativeLib:
    return NativeLib(
        path=info.filename,
        abi=info.filename.split("/")[1],
        compressed=info.compress_type != zipfile.ZIP_STORED,
        data_offset=_data_offset(raw, info),
        data=zf.read(info),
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
