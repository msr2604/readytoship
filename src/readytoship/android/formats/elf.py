"""Reads the program headers of an ELF shared library (.so)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from readytoship.android.formats._guard import guarded

PT_LOAD = 1
PT_GNU_RELRO = 0x6474E552


class ElfError(ValueError):
    """The bytes are not an ELF file this reader understands."""


@dataclass(frozen=True)
class Segment:
    kind: int
    offset: int
    vaddr: int
    filesz: int
    memsz: int
    align: int


@dataclass(frozen=True)
class Elf:
    is_64: bool
    segments: tuple[Segment, ...]

    @property
    def load_segments(self) -> tuple[Segment, ...]:
        return tuple(s for s in self.segments if s.kind == PT_LOAD)

    @property
    def relro_segments(self) -> tuple[Segment, ...]:
        return tuple(s for s in self.segments if s.kind == PT_GNU_RELRO)


def headers_end(data: bytes) -> int | None:
    """Where an ELF file's program headers end, from its first 64 bytes; None if the bytes
    don't start an ELF header. Lets a reader fetch just enough of a large file."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] not in (1, 2) or data[5] not in (1, 2):
        return None
    end = "<" if data[5] == 1 else ">"
    if data[4] == 2:
        phoff = struct.unpack_from(end + "Q", data, 0x20)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x36)
    else:
        phoff = struct.unpack_from(end + "I", data, 0x1C)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x2A)
    return int(phoff + phentsize * phnum)


@guarded(ElfError)
def parse(data: bytes) -> Elf:
    if len(data) < 52 or data[:4] != b"\x7fELF":
        raise ElfError("not an ELF file")
    elf_class, byte_order = data[4], data[5]
    if elf_class not in (1, 2) or byte_order not in (1, 2):
        raise ElfError("unknown ELF class or byte order")
    is_64 = elf_class == 2
    end = "<" if byte_order == 1 else ">"

    if is_64:
        if len(data) < 64:
            raise ElfError("truncated header")
        phoff = struct.unpack_from(end + "Q", data, 0x20)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x36)
        layout, size = end + "IIQQQQQQ", 56
    else:
        phoff = struct.unpack_from(end + "I", data, 0x1C)[0]
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x2A)
        layout, size = end + "IIIIIIII", 32

    if phentsize < size or phoff + phnum * phentsize > len(data):
        raise ElfError("program headers out of range")

    segments = []
    for i in range(phnum):
        fields = struct.unpack_from(layout, data, phoff + i * phentsize)
        if is_64:
            kind, _flags, offset, vaddr, _paddr, filesz, memsz, align = fields
        else:
            kind, offset, vaddr, _paddr, filesz, memsz, _flags, align = fields
        segments.append(Segment(kind, offset, vaddr, filesz, memsz, align))
    return Elf(is_64=is_64, segments=tuple(segments))
