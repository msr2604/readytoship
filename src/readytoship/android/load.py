"""Builds an AndroidApp from an APK (plus its split APKs) or from an Android App Bundle.

Everything read from a zip is bounded: a manifest or resource table above its limit is
refused or skipped, and libraries are read only as far as their ELF headers.
"""

from __future__ import annotations

import struct
import zipfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO

from readytoship.android import manifest as manifest_mod
from readytoship.android.formats import arsc, axml, bundle, elf
from readytoship.android.model import AndroidApp, Manifest, NativeLib
from readytoship.core import LoadError, freeze

_LOCAL_HEADER = 30
_ARSC = "resources.arsc"
# Checks read only ELF headers: libraries are read up to LIB_PREFIX, or as far as their
# program headers reach when those sit further in, never past LIB_MAX.
LIB_PREFIX = 64 * 1024
LIB_MAX = 1024 * 1024  # real libraries put program headers at byte 64
MANIFEST_MAX = 16 * 1024 * 1024
RESOURCES_MAX = 64 * 1024 * 1024


def load(paths: Sequence[Path]) -> AndroidApp:
    bundles = [p for p in paths if p.suffix.lower() == ".aab"]
    if bundles and len(paths) != 1:
        raise LoadError("check an .aab on its own, without other files")
    try:
        return load_bundle(bundles[0]) if bundles else load_apks(paths)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as e:
        # NotImplementedError: unsupported compression; RuntimeError: an encrypted entry.
        raise LoadError(f"unreadable archive: {e}") from e
    except OSError as e:
        raise LoadError(f"cannot read {e.filename or paths[0]}: {e.strerror or e}") from e


def load_apks(paths: Sequence[Path]) -> AndroidApp:
    """A base APK and any of its split APKs, in any order."""
    if not paths:
        raise LoadError("no APK given")
    base: Manifest | None = None
    libs: list[NativeLib] = []
    features: list[Manifest] = []
    opt_outs: Mapping[int, str] | None = None
    for path in paths:
        with _open_zip(path) as zf, path.open("rb") as raw:
            data = _read(zf, "AndroidManifest.xml", MANIFEST_MAX)
            manifest = _manifest(path, partial(axml.parse, data))
            libs.extend(_native_lib(zf, raw, info) for info in zf.infolist() if _is_lib(info))
            if manifest.split is None:
                if base is not None:
                    raise LoadError("more than one base APK given; pass one base and its splits")
                base = manifest
                opt_outs = _edge_to_edge(zf, _ARSC)
            else:  # a feature split declares its own activities, services and permissions
                features.append(manifest)
    if base is None:
        raise LoadError("only split APKs given; pass the base APK too")
    # A split APK's <uses-permission> is ignored by the package manager (it reads them only
    # from the base APK), so only its activities and services count.
    base = _with_features(base, features, permissions=False)
    return AndroidApp(tuple(paths), base, tuple(libs), edge_to_edge_opt_outs=opt_outs)


def load_bundle(path: Path) -> AndroidApp:
    """An Android App Bundle: protobuf manifest, <module>/lib/<abi>/*.so, BundleConfig.pb."""
    with _open_zip(path) as zf:
        data = _read(zf, "base/manifest/AndroidManifest.xml", MANIFEST_MAX)
        manifest = _manifest(path, partial(bundle.read_xml, data))
        # Feature modules declare their own activities in <module>/manifest/AndroidManifest.xml.
        features = [
            _manifest(path, partial(bundle.read_xml, _read(zf, name, MANIFEST_MAX)))
            for name in zf.namelist()
            if name.endswith("/manifest/AndroidManifest.xml")
            and name.count("/") == 2
            and not name.startswith("base/")
        ]
        manifest = _with_features(manifest, features)
        # Native code can sit in any module: base/lib/... and <feature>/lib/<abi>/x.so.
        # Base libraries get the same path as in an APK, so a library keeps its finding id.
        libs = [
            NativeLib(
                info.filename.removeprefix("base/"),
                info.filename.split("/")[2],
                True,
                None,
                _lib_head(zf, info),
            )
            for info in zf.infolist()
            if _is_bundle_lib(info)
        ]
        try:
            alignment = bundle.page_alignment(_read(zf, "BundleConfig.pb", MANIFEST_MAX))
        except (LoadError, bundle.ProtoError):
            alignment = None
        opt_outs = _edge_to_edge(zf, "base/resources.pb", proto=True)
    return AndroidApp(
        (path,),
        manifest,
        tuple(libs),
        is_bundle=True,
        bundle_alignment=alignment,
        edge_to_edge_opt_outs=opt_outs,
    )


def _with_features(
    base: Manifest, features: Sequence[Manifest], permissions: bool = True
) -> Manifest:
    """The base manifest plus the activities and services that feature modules declare, each
    once, and their permissions (which the build merges into the base manifest) when
    `permissions` is set."""
    if not features:
        return base

    def merged(items: Sequence[Any], key: Callable[[Any], object]) -> tuple[Any, ...]:
        first: dict[object, Any] = {}  # the base's declaration wins
        for item in items:
            first.setdefault(key(item), item)
        return tuple(first.values())

    def by_name(x: Any) -> object:
        return x.name

    return replace(
        base,
        activities=merged(
            [*base.activities, *(a for m in features for a in m.activities)], by_name
        ),
        services=merged([*base.services, *(s for m in features for s in m.services)], by_name),
        permissions=merged(
            [*base.permissions, *(p for m in features for p in m.permissions)], lambda p: p
        )
        if permissions
        else base.permissions,
    )


def _manifest(path: Path, parse: Callable[[], axml.Element]) -> Manifest:
    """Parses and interprets a manifest. Anything wrong with it is a problem with the input,
    reported as LoadError, never a crash."""
    try:
        return manifest_mod.from_tree(parse())
    except (axml.AxmlError, bundle.ProtoError) as e:
        raise LoadError(f"{path}: unreadable manifest ({e})") from e


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise LoadError(f"cannot open {path}: {e}") from e


def _read(zf: zipfile.ZipFile, name: str, limit: int) -> bytes:
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise LoadError(f"the archive has no {name}") from None
    if info.file_size > limit:
        raise LoadError(f"{name} is larger than {limit >> 20} MiB; refusing to read it")
    with zf.open(info) as f:
        return f.read(limit)


def _edge_to_edge(zf: zipfile.ZipFile, name: str, proto: bool = False) -> Mapping[int, str] | None:
    """Styles that opt out of edge-to-edge, or None when the table is missing, too large or
    unreadable; the check then says it couldn't look."""
    try:
        data = _read(zf, name, RESOURCES_MAX)
        read = bundle.styles_with_flag if proto else arsc.styles_with_flag
        return freeze(read(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT))  # type: ignore[no-any-return]
    except (
        LoadError,
        arsc.ArscError,
        bundle.ProtoError,
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
    ):
        return None


def _is_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 3 and parts[0] == "lib" and parts[2].endswith(".so")


def _is_bundle_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 4 and parts[1] == "lib" and parts[3].endswith(".so")


def _lib_head(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """The start of a library, long enough to hold its ELF program headers."""
    with zf.open(info) as f:
        data = f.read(LIB_PREFIX)
        end = elf.headers_end(data)
        if end is not None and end > len(data):
            data += f.read(min(end, LIB_MAX) - len(data))
    return data


def _native_lib(zf: zipfile.ZipFile, raw: BinaryIO, info: zipfile.ZipInfo) -> NativeLib:
    return NativeLib(
        path=info.filename,
        abi=info.filename.split("/")[1],
        compressed=info.compress_type != zipfile.ZIP_STORED,
        data_offset=_data_offset(raw, info),
        data=_lib_head(zf, info),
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
