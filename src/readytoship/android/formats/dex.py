"""Reads two things from a DEX file: the markers its compilers leave, and the names of the
classes it defines.

D8 and R8 write a marker string into every DEX file they produce, such as
`~~R8{"backend":"dex","compilation-mode":"release",...}`. A marker from R8 with the `dex`
backend means R8 built the file (shrinking, optimizing and, unless turned off, obfuscating
it); D8 alone only translates the code. Library code that R8 processed before it reached the
app carries a marker with the `cf` backend instead.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass

from readytoship.android.model import DexMarker as Marker
from readytoship.core.guard import guarded

MAGIC = b"dex\n"
HEADER_SIZE = 0x70
MAX_TYPES = 65536  # a DEX file indexes types with 16 bits
MAX_NAME = 4096  # bytes of one class descriptor; real ones are under 200
_MARKER = re.compile(rb"~~(D8|R8|L8)(\{[^\x00]{0,2000}?\})(?=\x00|$)")


class DexError(ValueError):
    """The bytes are not a DEX file this reader understands."""


@dataclass(frozen=True)
class DexFile:
    markers: tuple[Marker, ...]
    classes: tuple[str, ...]  # dotted names of the classes defined in the file


@guarded(DexError)
def parse(data: bytes) -> DexFile:
    if len(data) < HEADER_SIZE or data[:4] != MAGIC:
        raise DexError("not a DEX file")
    string_ids_size, string_ids_off, type_ids_size, type_ids_off = struct.unpack_from(
        "<IIII", data, 0x38
    )
    class_defs_size, class_defs_off = struct.unpack_from("<II", data, 0x60)
    if type_ids_size > MAX_TYPES or class_defs_size > MAX_TYPES:
        raise DexError("more types than a DEX file can index")
    for offset, count, width in (
        (string_ids_off, string_ids_size, 4),
        (type_ids_off, type_ids_size, 4),
        (class_defs_off, class_defs_size, 32),
    ):
        if count and offset + count * width > len(data):
            raise DexError("a table runs past the end of the file")

    def string(index: int) -> str:
        if index >= string_ids_size:
            raise DexError("string index out of range")
        at = struct.unpack_from("<I", data, string_ids_off + 4 * index)[0]
        while data[at] & 0x80:  # skip the ULEB128 length (in UTF-16 units)
            at += 1
        at += 1
        end = data.index(b"\x00", at, at + MAX_NAME)
        return data[at:end].decode("utf-8", "replace")

    classes: list[str] = []
    for i in range(class_defs_size):
        type_index = struct.unpack_from("<I", data, class_defs_off + 32 * i)[0]
        if type_index >= type_ids_size:
            raise DexError("type index out of range")
        descriptor = string(struct.unpack_from("<I", data, type_ids_off + 4 * type_index)[0])
        if descriptor.startswith("L") and descriptor.endswith(";"):
            classes.append(descriptor[1:-1].replace("/", "."))
    return DexFile(markers(data), tuple(classes))


def markers(data: bytes) -> tuple[Marker, ...]:
    """The compiler markers in a DEX file, each once, in the order found."""
    found: dict[Marker, None] = {}
    for match in _MARKER.finditer(data):
        try:
            fields = json.loads(match[2].decode("utf-8", "replace"))
        except ValueError:
            fields = {}
        if not isinstance(fields, dict):
            fields = {}
        backend, mode = fields.get("backend", ""), fields.get("compilation-mode", "")
        found[
            Marker(
                match[1].decode(),
                backend if isinstance(backend, str) else "",
                mode if isinstance(mode, str) else "",
            )
        ] = None
    return tuple(found)


def is_short_name(class_name: str) -> bool:
    """Whether a class's own name looks like one an obfuscator gave it ("a", "bc"), not one a
    person wrote. Nested classes are judged by their innermost name."""
    simple = class_name.rsplit(".", 1)[-1].rsplit("$", 1)[-1]
    return 0 < len(simple) <= 2 and not simple.isdigit()
