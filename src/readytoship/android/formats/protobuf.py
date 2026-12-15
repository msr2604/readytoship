"""A minimal protobuf wire-format reader: enough to walk aapt2's and bundletool's messages
without generated code or a protobuf dependency."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass

VARINT, I64, LEN, I32 = 0, 1, 2, 5
# Messages are read as zero-copy slices of the input, so nested messages don't copy their
# contents at every level.
Buffer = bytes | memoryview


class ProtoError(ValueError):
    """The bytes are not a valid protobuf message."""


@dataclass(frozen=True)
class Field:
    number: int
    wire: int
    value: int | memoryview  # int for VARINT/I32/I64, a slice of the input for LEN

    @property
    def data(self) -> memoryview:
        if not isinstance(self.value, memoryview):
            raise ProtoError(f"field {self.number} is not length-delimited")
        return self.value

    @property
    def uint(self) -> int:
        if not isinstance(self.value, int):
            raise ProtoError(f"field {self.number} is not a number")
        return self.value

    @property
    def text(self) -> str:
        return bytes(self.data).decode("utf-8", errors="replace")

    @property
    def int32(self) -> int:
        """The value as a protobuf int32 (two's complement in a varint)."""
        value = self.uint & 0xFFFFFFFF
        return value - (1 << 32) if value >= 1 << 31 else value


def fields(data: Buffer) -> Iterator[Field]:
    data = memoryview(data)
    pos = 0
    while pos < len(data):
        key, pos = _varint(data, pos)
        number, wire = key >> 3, key & 7
        if number == 0:
            raise ProtoError("field number 0")
        if wire == VARINT:
            value, pos = _varint(data, pos)
            yield Field(number, wire, value)
        elif wire == LEN:
            size, pos = _varint(data, pos)
            if pos + size > len(data):
                raise ProtoError("length past end")
            yield Field(number, wire, data[pos : pos + size])
            pos += size
        elif wire == I32:
            if pos + 4 > len(data):
                raise ProtoError("truncated fixed32")
            yield Field(number, wire, struct.unpack_from("<I", data, pos)[0])
            pos += 4
        elif wire == I64:
            if pos + 8 > len(data):
                raise ProtoError("truncated fixed64")
            yield Field(number, wire, struct.unpack_from("<Q", data, pos)[0])
            pos += 8
        else:
            raise ProtoError(f"unsupported wire type {wire}")


def first(data: Buffer, number: int) -> Field | None:
    return next((f for f in fields(data) if f.number == number), None)


def varints(data: Buffer) -> Iterator[int]:
    """The numbers of a packed repeated field."""
    data = memoryview(data)
    pos = 0
    while pos < len(data):
        value, pos = _varint(data, pos)
        yield value


def _varint(data: memoryview, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(data):
            raise ProtoError("truncated varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ProtoError("varint too long")
