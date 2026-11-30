"""Opens an APK and gives the checks its manifest and native libraries."""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from storeready.android import manifest as manifest_mod

_LOCAL_HEADER_SIZE = 30


class ApkError(ValueError):
    """The file is not an APK this tool can read."""


@dataclass(frozen=True)
class NativeLib:
    path: str  # e.g. lib/arm64-v8a/libfoo.so
    abi: str
    compressed: bool
    data_offset: int  # where the file's bytes start inside the APK
    data: bytes


@dataclass(frozen=True)
class Apk:
    """A base APK plus any split APKs (config splits hold native code and resources)."""

    paths: tuple[Path, ...]
    manifest: manifest_mod.Manifest
    native_libs: tuple[NativeLib, ...]


def open_apk(*paths: Path) -> Apk:
    """Opens a base APK and, optionally, its split APKs, in any order."""
    if not paths:
        raise ApkError("no APK given")
    base: manifest_mod.Manifest | None = None
    libs: list[NativeLib] = []
    for path in paths:
        manifest, found = _read_one(path)
        libs.extend(found)
        if manifest.split is None:
            if base is not None:
                raise ApkError("more than one base APK given; pass one base plus its splits")
            base = manifest
    if base is None:
        raise ApkError("only split APKs given; pass the base APK too")
    return Apk(paths=paths, manifest=base, native_libs=tuple(libs))


def _read_one(path: Path) -> tuple[manifest_mod.Manifest, list[NativeLib]]:
    if path.suffix.lower() == ".aab":
        raise ApkError(
            "App bundles (.aab) are not read yet. Make an APK first, for example:\n"
            "  bundletool build-apks --bundle=app.aab --output=app.apks --mode=universal\n"
            "then unzip app.apks and check universal.apk."
        )
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ApkError(f"cannot open {path}: {e}") from e
    with zf, path.open("rb") as raw:
        try:
            manifest_bytes = zf.read("AndroidManifest.xml")
        except KeyError as e:
            raise ApkError(f"{path} has no AndroidManifest.xml") from e
        manifest = manifest_mod.read(manifest_bytes)
        libs = [_native_lib(zf, raw, info) for info in zf.infolist() if _is_lib(info)]
    return manifest, libs


def _is_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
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
    """The file's data starts after its local header, whose extra field can differ
    from the central directory's copy, so read the local header itself."""
    raw.seek(info.header_offset)
    header = raw.read(_LOCAL_HEADER_SIZE)
    if len(header) != _LOCAL_HEADER_SIZE or header[:4] != b"PK\x03\x04":
        raise ApkError(f"bad local header for {info.filename}")
    name_len, extra_len = struct.unpack_from("<HH", header, 26)
    return int(info.header_offset + _LOCAL_HEADER_SIZE + name_len + extra_len)
