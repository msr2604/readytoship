"""Builds small APKs and ELF files for the tests."""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
PAGE = 16384


def manifest(name: str) -> bytes:
    """A manifest compiled by aapt2 (see fixtures/make.sh)."""
    return (FIXTURES / f"{name}.axml").read_bytes()


def elf(aligns: list[int], is_64: bool = True) -> bytes:
    """A little-endian ELF with one PT_LOAD segment per alignment given."""
    if is_64:
        header = bytearray(64)
        header[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<QHH", header, 0x20, 64, 0, 0)
        struct.pack_into("<HH", header, 0x36, 56, len(aligns))
        phdrs = b"".join(
            struct.pack("<IIQQQQQQ", 1, 5, 0, i * PAGE, i * PAGE, 16, 16, a)
            for i, a in enumerate(aligns)
        )
    else:
        header = bytearray(52)
        header[:6] = b"\x7fELF\x01\x01"
        struct.pack_into("<I", header, 0x1C, 52)
        struct.pack_into("<HH", header, 0x2A, 32, len(aligns))
        phdrs = b"".join(
            struct.pack("<IIIIIIII", 1, 0, i * PAGE, i * PAGE, 16, 16, 5, a)
            for i, a in enumerate(aligns)
        )
    return bytes(header) + phdrs


@dataclass(frozen=True)
class Lib:
    path: str
    data: bytes
    stored: bool = True
    aligned: bool = True  # only matters when stored


def apk(path: Path, manifest_bytes: bytes, libs: tuple[Lib, ...] = ()) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", manifest_bytes, zipfile.ZIP_DEFLATED)
        for lib in libs:
            info = zipfile.ZipInfo(lib.path)
            info.compress_type = zipfile.ZIP_STORED if lib.stored else zipfile.ZIP_DEFLATED
            if lib.stored:
                info.extra = _padding(zf.fp.tell(), lib.path, lib.aligned)  # type: ignore[union-attr]
            zf.writestr(info, lib.data)
    return path


def _padding(header_at: int, name: str, aligned: bool) -> bytes:
    """An extra field (zipalign's 0xD935 id) that moves the data to a 16 KB boundary,
    or one byte past it when `aligned` is False."""
    start = header_at + 30 + len(name.encode()) + 4  # the extra's own 4-byte header
    pad = (-start) % PAGE
    if not aligned:
        pad = (pad + 1) % PAGE
    return struct.pack("<HH", 0xD935, pad) + b"\0" * pad
