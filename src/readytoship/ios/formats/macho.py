"""Reads a Mach-O binary (thin or universal): its imported symbols and the Objective-C selector
names its code references."""

from __future__ import annotations

import contextlib
import re
import struct
from dataclasses import dataclass, field

from readytoship.core.guard import guarded

_MH_MAGIC_64 = 0xFEEDFACF
_MH_MAGIC_32 = 0xFEEDFACE
_FAT_MAGIC = 0xCAFEBABE
_FAT_MAGIC_64 = 0xCAFEBABF
_JAVA_CLASS = 45  # the lowest Java class-file version: see is_macho
_MAX_SLICES = 16  # real fat binaries hold two or three architectures
_MAX_NAME = 4096  # longer symbol names are skipped (real ones are well under 1 KiB)
_LC_SYMTAB = 0x2
_LC_SEGMENT = 0x1
_LC_SEGMENT_64 = 0x19
_LC_ENCRYPTION_INFO = (0x21, 0x2C)  # 32- and 64-bit
# A selector-like name between two NULs, as in __objc_methname.
_SELECTOR = re.compile(rb"(?<=\0)[A-Za-z_][A-Za-z0-9_:]{0,255}(?=\0)")
_N_TYPE = 0x0E
_N_EXT = 0x01
_N_UNDF = 0x0


class MachOError(ValueError):
    """The bytes are not a Mach-O file this reader understands."""


@dataclass
class _Budget:
    """What reading one file may still cost, shared by all its slices, so that time and memory
    follow the file's size however many slices, sections and symbols the file claims."""

    names: int  # bytes of memory left for symbol names
    scan: int  # bytes left to scan for selectors
    scanned: set[tuple[int, int]] = field(default_factory=set)  # (start, length), scanned once


def is_macho(data: bytes) -> bool:
    """Whether the first 8 bytes of a file start a Mach-O, thin or universal. Such a file is
    code even when the rest of it can't be read. 0xCAFEBABE is the Java .class magic too, where
    the next 4 bytes are the class version (45 or more), so a universal header counts only when
    it names fewer architectures than that."""
    if len(data) < 4:
        return False
    if struct.unpack_from("<I", data)[0] in (_MH_MAGIC_64, _MH_MAGIC_32):
        return True
    if len(data) < 8:
        return False
    magic: int
    count: int
    magic, count = struct.unpack_from(">II", data)
    return magic == _FAT_MAGIC_64 or (magic == _FAT_MAGIC and count < _JAVA_CLASS)


def read(data: bytes) -> tuple[set[str], set[bytes], list[str]]:
    """(imported symbols, selector names, why any architecture slice was left out). Each slice
    is read on its own, so one that can't be read doesn't hide the others; when none can be
    read, that is a MachOError."""
    slices = _slices(data)
    budget = _Budget(names=4 * len(data) + (1 << 20), scan=len(data))
    symbols: set[str] = set()
    selectors: set[bytes] = set()
    skipped: list[str] = []
    for i, (offset, size) in enumerate(slices):
        try:
            found = _slice(data, offset, size, budget)
        except MachOError as e:
            where = f"architecture {i + 1} of {len(slices)}: " if len(slices) > 1 else ""
            skipped.append(f"{where}{e}")
            continue
        symbols |= found[0]
        selectors |= found[1]
    if len(skipped) == len(slices):
        raise MachOError(skipped[0])
    return symbols, selectors, skipped


def is_encrypted(data: bytes) -> bool:
    """Whether the App Store encrypted the code of any architecture slice (a nonzero cryptid).
    Xcode writes the load command with cryptid 0, so its presence alone says nothing. A slice
    that can't be read doesn't count: `read` reports it."""
    for offset, _size in _slices(data):
        with contextlib.suppress(MachOError):
            if _cryptid(data, offset):
                return True
    return False


def imported_symbols(data: bytes) -> set[str]:
    """Undefined external symbols, from every architecture slice that can be read."""
    return read(data)[0]


def selector_names(data: bytes) -> set[bytes]:
    """Selector names in __TEXT,__objc_methname, from every architecture slice that can be
    read. Only this section counts: selector-like strings elsewhere (NativeScript's SDK-wide
    metadata, for example) are not selectors the code references."""
    return read(data)[1]


@guarded(MachOError)
def _slices(data: bytes) -> list[tuple[int, int]]:
    """(offset, size) of each architecture slice; a thin binary is one slice, the whole file."""
    magic = struct.unpack_from(">I", data)[0] if len(data) >= 4 else 0
    if magic not in (_FAT_MAGIC, _FAT_MAGIC_64):
        return [(0, len(data))]
    count = struct.unpack_from(">I", data, 4)[0]
    if not 1 <= count <= _MAX_SLICES:
        raise MachOError(f"{count} architectures in a fat binary")
    entry, layout = (32, ">iiQQI") if magic == _FAT_MAGIC_64 else (20, ">iiIII")
    slices: dict[int, int] = {}
    for i in range(count):
        _cpu, _sub, offset, size, _align = struct.unpack_from(layout, data, 8 + i * entry)
        slices.setdefault(offset, size)  # a crafted header can point every slice at the same bytes
    return list(slices.items())


@guarded(MachOError)
def _slice(data: bytes, base: int, size: int, budget: _Budget) -> tuple[set[str], set[bytes]]:
    if base + size > len(data):
        raise MachOError("slice out of range")
    return _thin(data, base, budget), _methnames(data, base, budget)


def _header(data: bytes, base: int) -> tuple[bool, int]:
    """Whether the slice at `base` is 64-bit, and its number of load commands."""
    if base + 28 > len(data):
        raise MachOError("too short")
    magic = struct.unpack_from("<I", data, base)[0]
    if magic not in (_MH_MAGIC_64, _MH_MAGIC_32):
        raise MachOError("not a Mach-O file")
    return magic == _MH_MAGIC_64, struct.unpack_from("<I", data, base + 16)[0]


@guarded(MachOError)
def _cryptid(data: bytes, base: int) -> int:
    is_64, ncmds = _header(data, base)
    at = base + (32 if is_64 else 28)
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        if size < 8:
            raise MachOError("bad load command")
        if cmd in _LC_ENCRYPTION_INFO:
            return int(struct.unpack_from("<I", data, at + 16)[0])
        at += size
    return 0


def _methnames(data: bytes, base: int, budget: _Budget) -> set[bytes]:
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
            if seg_size + nsects * sect_size > size:
                # Otherwise a short command could claim hundreds of sections, read from the
                # bytes of the commands after it.
                raise MachOError("sections run past their segment command")
            for i in range(nsects):
                sectname, segname, _addr, sec_len, offset = struct.unpack_from(
                    sect, data, at + seg_size + i * sect_size
                )
                where = (sectname.rstrip(b"\0"), segname.rstrip(b"\0"))
                if where == (b"__objc_methname", b"__TEXT"):
                    start = base + offset
                    if start + sec_len > len(data):
                        raise MachOError("__objc_methname out of range")
                    if (start, sec_len) in budget.scanned:
                        continue
                    budget.scanned.add((start, sec_len))
                    # Real sections don't overlap, so together they are never larger than the
                    # file; crafted ones could make every section the whole file.
                    budget.scan -= sec_len
                    if budget.scan < 0:
                        raise MachOError("__objc_methname sections larger than the binary")
                    names |= set(_SELECTOR.findall(b"\0" + data[start : start + sec_len]))
        at += size
    return names


def _thin(data: bytes, base: int, budget: _Budget) -> set[str]:
    is_64, ncmds = _header(data, base)
    header_size, nlist_size, value = (32, 16, "Q") if is_64 else (28, 12, "I")
    at = base + header_size
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        if size < 8:
            raise MachOError("bad load command")
        if cmd == _LC_SYMTAB:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", data, at + 8)
            return _undefined(data, base, symoff, nsyms, stroff, strsize, nlist_size, value, budget)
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
    budget: _Budget,
) -> set[str]:
    strings = data[base + stroff : base + stroff + strsize]
    if base + symoff + nsyms * nlist_size > len(data):
        raise MachOError("symbol table out of range")
    names = set()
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
            name = strings[strx:end].decode("utf-8", "replace")
            # What a kept name costs in memory: about 64 bytes for the string itself and up to
            # 4 bytes a character, because bytes that aren't UTF-8 decode to wider characters.
            # A real symbol takes more than a quarter of that in the file.
            budget.names -= 64 + 4 * len(name)
            if budget.names < 0:
                raise MachOError("symbol names larger than the binary allows")
            names.add(name)
    return names
