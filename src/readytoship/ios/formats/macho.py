"""Reads a Mach-O binary (thin or universal): its imported symbols and the Objective-C selector
names its code references."""

from __future__ import annotations

import functools
import re
import struct
from collections.abc import Callable

_MH_MAGIC_64 = 0xFEEDFACF
_MH_MAGIC_32 = 0xFEEDFACE
_FAT_MAGIC = 0xCAFEBABE
_FAT_MAGIC_64 = 0xCAFEBABF
_MAX_SLICES = 16  # real fat binaries hold two or three architectures
_MAX_NAME = 4096  # longer symbol names are skipped (real ones are well under 1 KiB)
_LC_SYMTAB = 0x2
_LC_SEGMENT = 0x1
_LC_SEGMENT_64 = 0x19
_MAX_SECTIONS = 512  # per segment; real binaries have a few dozen
# A selector-like name between two NULs, as in __objc_methname.
_SELECTOR = re.compile(rb"(?<=\0)[A-Za-z_][A-Za-z0-9_:]{0,255}(?=\0)")
_N_TYPE = 0x0E
_N_EXT = 0x01
_N_UNDF = 0x0


class MachOError(ValueError):
    """The bytes are not a Mach-O file this reader understands."""


def is_macho(data: bytes) -> bool:
    """Whether the first 8 bytes of a file start a Mach-O. A universal header must also give a
    sane architecture count: 0xCAFEBABE is the Java .class magic too, where the next 4 bytes are
    the class version (45 or more)."""
    if len(data) < 4:
        return False
    if struct.unpack_from("<I", data)[0] in (_MH_MAGIC_64, _MH_MAGIC_32):
        return True
    if len(data) < 8 or struct.unpack_from(">I", data)[0] not in (_FAT_MAGIC, _FAT_MAGIC_64):
        return False
    count: int = struct.unpack_from(">I", data, 4)[0]
    return 1 <= count <= _MAX_SLICES


def _guard[T](fn: Callable[[bytes], set[T]]) -> Callable[[bytes], set[T]]:
    """Malformed binaries fail with MachOError only (see android.formats._guard)."""

    @functools.wraps(fn)
    def inner(data: bytes) -> set[T]:
        try:
            return fn(data)
        except MachOError:
            raise
        except (struct.error, IndexError, ValueError, OverflowError, UnicodeError) as e:
            raise MachOError(f"malformed binary ({type(e).__name__}: {e})") from e

    return inner


@_guard
def imported_symbols(data: bytes) -> set[str]:
    """Undefined external symbols, from every architecture slice."""
    magic_be = struct.unpack_from(">I", data)[0] if len(data) >= 4 else 0
    if magic_be in (_FAT_MAGIC, _FAT_MAGIC_64):
        return _fat(data, is_64=magic_be == _FAT_MAGIC_64, read=_thin)
    return _thin(data, 0)


@_guard
def selector_names(data: bytes) -> set[bytes]:
    """Selector names in __TEXT,__objc_methname, from every architecture slice. Only this
    section counts: selector-like strings elsewhere (NativeScript's SDK-wide metadata, for
    example) are not selectors the code references."""
    magic_be = struct.unpack_from(">I", data)[0] if len(data) >= 4 else 0
    if magic_be in (_FAT_MAGIC, _FAT_MAGIC_64):
        return _fat(data, is_64=magic_be == _FAT_MAGIC_64, read=_methnames)
    return _methnames(data, 0)


def _fat[T](data: bytes, is_64: bool, read: Callable[[bytes, int], set[T]]) -> set[T]:
    count = struct.unpack_from(">I", data, 4)[0]
    if count > _MAX_SLICES:
        raise MachOError(f"{count} architectures in a fat binary")
    entry, layout = (32, ">iiQQI") if is_64 else (20, ">iiIII")
    symbols: set[T] = set()
    seen: set[int] = set()
    for i in range(count):
        _cpu, _sub, offset, size, _align = struct.unpack_from(layout, data, 8 + i * entry)
        if offset + size > len(data):
            raise MachOError("slice out of range")
        if offset not in seen:  # a crafted header can point every slice at the same bytes
            seen.add(offset)
            symbols |= read(data, offset)
    return symbols


def _header(data: bytes, base: int) -> tuple[bool, int]:
    """Whether the slice at `base` is 64-bit, and its number of load commands."""
    if base + 28 > len(data):
        raise MachOError("too short")
    magic = struct.unpack_from("<I", data, base)[0]
    if magic not in (_MH_MAGIC_64, _MH_MAGIC_32):
        raise MachOError("not a Mach-O file")
    return magic == _MH_MAGIC_64, struct.unpack_from("<I", data, base + 16)[0]


def _methnames(data: bytes, base: int) -> set[bytes]:
    is_64, ncmds = _header(data, base)
    seg_cmd, seg_size, sect_size, sect = (
        (_LC_SEGMENT_64, 72, 80, "<16s16sQQI") if is_64 else (_LC_SEGMENT, 56, 68, "<16s16sIII")
    )
    names: set[bytes] = set()
    at = base + (32 if is_64 else 28)
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        if size < 8:
            raise MachOError("bad load command")
        if cmd == seg_cmd:
            nsects = struct.unpack_from("<I", data, at + seg_size - 8)[0]
            if nsects > _MAX_SECTIONS:
                raise MachOError(f"{nsects} sections in a segment")
            for i in range(nsects):
                sectname, segname, _addr, sec_len, offset = struct.unpack_from(
                    sect, data, at + seg_size + i * sect_size
                )
                where = (sectname.rstrip(b"\0"), segname.rstrip(b"\0"))
                if where == (b"__objc_methname", b"__TEXT"):
                    start = base + offset
                    if start + sec_len > len(data):
                        raise MachOError("__objc_methname out of range")
                    names |= set(_SELECTOR.findall(b"\0" + data[start : start + sec_len]))
        at += size
    return names


def _thin(data: bytes, base: int) -> set[str]:
    is_64, ncmds = _header(data, base)
    header_size, nlist_size, value = (32, 16, "Q") if is_64 else (28, 12, "I")
    at = base + header_size
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        if size < 8:
            raise MachOError("bad load command")
        if cmd == _LC_SYMTAB:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", data, at + 8)
            return _undefined(data, base, symoff, nsyms, stroff, strsize, nlist_size, value)
        at += size
    return set()


def _undefined(
    data: bytes,
    base: int,
    symoff: int,
    nsyms: int,
    stroff: int,
    strsize: int,
    nlist_size: int,
    value: str,
) -> set[str]:
    strings = data[base + stroff : base + stroff + strsize]
    if base + symoff + nsyms * nlist_size > len(data):
        raise MachOError("symbol table out of range")
    names = set()
    budget = 4 * len(data) + (1 << 20)  # the most name bytes kept, so memory follows file size
    for i in range(nsyms):
        strx, ntype, _sect, _desc, _value = struct.unpack_from(
            "<IBBH" + value, data, base + symoff + i * nlist_size
        )
        if ntype & _N_EXT and (ntype & _N_TYPE) == _N_UNDF and strx < len(strings):
            end = strings.find(b"\0", strx, strx + _MAX_NAME + 1)
            if end < 0:
                if len(strings) - strx > _MAX_NAME:
                    continue  # no name ends within the limit
                end = len(strings)
            budget -= end - strx
            if budget < 0:
                raise MachOError("symbol names larger than the binary allows")
            names.add(strings[strx:end].decode("utf-8", "replace"))
    return names
