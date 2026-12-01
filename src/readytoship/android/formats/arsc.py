"""Reads an APK's compiled resource table (resources.arsc) far enough to answer one kind of
question: which styles set a given boolean theme attribute to true, following parents and
references to bool resources.

Format reference: frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from readytoship.android.formats._guard import guarded
from readytoship.android.formats.axml import TYPE_BOOLEAN, TYPE_REFERENCE, read_string_pool

_TABLE = 0x0002
_STRING_POOL = 0x0001
_PACKAGE = 0x0200
_TYPE = 0x0201

_FLAG_SPARSE = 0x01
_FLAG_OFFSET16 = 0x02
_ENTRY_COMPLEX = 0x0001
_ENTRY_COMPACT = 0x0008
_NO_ENTRY = 0xFFFFFFFF
_NO_ENTRY16 = 0xFFFF


class ArscError(ValueError):
    """The bytes are not a resource table this reader understands."""


# A value that is neither true nor false: set through a reference readytoship couldn't follow.
UNKNOWN = None
_REFERENCE_DEPTH = 8  # @bool/a -> @bool/b -> ...; real tables alias once at most
_TYPE_ATTRIBUTE = 0x02  # ?attr/...: depends on the theme, not readable from the table


@dataclass
class Style:
    name: str
    parent: int = 0
    values: list[tuple[int, int]] = field(default_factory=list)  # (dataType, data) per config


@dataclass
class StyleTable:
    """The styles of one or more resource tables, plus their bool resources, which a style's
    attribute can point at (@bool/opt_out). Tables of an app's base and feature splits merge."""

    styles: dict[int, Style] = field(default_factory=dict)
    bools: dict[int, list[tuple[int, int]]] = field(default_factory=dict)

    def merge(self, other: StyleTable) -> StyleTable:
        for res_id, style in other.styles.items():
            mine = self.styles.setdefault(res_id, Style(style.name))
            mine.parent = mine.parent or style.parent
            mine.values.extend(style.values)
        for res_id, values in other.bools.items():
            self.bools.setdefault(res_id, []).extend(values)
        return self

    def _truth(self, kind: int, data: int, depth: int = 0) -> bool | None:
        """True or False for a boolean, following references to bool resources; UNKNOWN when
        the chain leaves the table or isn't a boolean."""
        if kind == TYPE_BOOLEAN:
            return data != 0
        if kind != TYPE_REFERENCE or depth > _REFERENCE_DEPTH or data not in self.bools:
            return UNKNOWN
        found = {self._truth(k, d, depth + 1) for k, d in self.bools[data]}
        return True if True in found else UNKNOWN if UNKNOWN in found else False

    def resolve(self) -> tuple[dict[int, str], dict[int, str]]:
        """(sure, maybe): resource id -> name of every style whose effective value is true in
        at least one configuration, counting values inherited from parent styles; and of those
        whose value comes through a reference that couldn't be resolved."""
        sure: dict[int, str] = {}
        maybe: dict[int, str] = {}
        for style_id, style in self.styles.items():
            seen: set[int] = set()
            current = style_id
            while current in self.styles and current not in seen:
                seen.add(current)
                node = self.styles[current]
                found = {self._truth(kind, data) for kind, data in node.values}
                if True in found:
                    sure[style_id] = style.name
                    break
                if UNKNOWN in found:
                    maybe[style_id] = style.name
                    break
                if False in found or not node.parent:
                    break
                current = node.parent
        return sure, maybe


def is_flag_value(kind: int) -> bool:
    """Value kinds a boolean theme attribute can take: the boolean itself, or a reference."""
    return kind in (TYPE_BOOLEAN, TYPE_REFERENCE, _TYPE_ATTRIBUTE)


@guarded(ArscError)
def styles_with_flag(data: bytes, attr: int) -> dict[int, str]:
    """Resource id -> name of every style whose effective value of `attr` is true in at
    least one configuration, counting values inherited from parent styles."""
    return read_styles(data, attr).resolve()[0]


@guarded(ArscError)
def read_styles(data: bytes, attr: int) -> StyleTable:
    """The styles that set `attr` (with their parents) and the bool resources of a table."""
    return _read(data, attr)


def _read(data: bytes, attr: int) -> StyleTable:
    if len(data) < 12:
        raise ArscError("too short")
    kind, header_size, size = struct.unpack_from("<HHI", data, 0)
    if kind != _TABLE or size > len(data):
        raise ArscError("not a resource table")
    table = StyleTable()
    pos = header_size
    while pos + 8 <= size:
        kind, _hs, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > size:
            raise ArscError(f"bad chunk at {pos}")
        if kind == _PACKAGE:
            _read_package(data, pos, chunk_size, attr, table)
        pos += chunk_size
    return table


def _read_package(data: bytes, start: int, size: int, attr: int, table: StyleTable) -> None:
    _kind, header_size, _size, package_id = struct.unpack_from("<HHII", data, start)
    type_strings_at, _last_type, key_strings_at = struct.unpack_from("<III", data, start + 268)
    type_names = read_string_pool(data, start + type_strings_at)
    key_names = read_string_pool(data, start + key_strings_at)
    pos = start + header_size
    end = start + size
    while pos + 8 <= end:
        kind, chunk_header, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > end:
            raise ArscError(f"bad chunk at {pos}")
        if kind == _TYPE:
            type_id = data[pos + 8]
            name = type_names[type_id - 1] if 0 < type_id <= len(type_names) else None
            if name == "style":
                _read_styles(data, pos, chunk_header, package_id, type_id, key_names, attr, table)
            elif name == "bool":
                _read_bools(data, pos, chunk_header, package_id, type_id, table)
        pos += chunk_size


def _read_styles(
    data: bytes,
    pos: int,
    header_size: int,
    package_id: int,
    type_id: int,
    keys: list[str],
    attr: int,
    table: StyleTable,
) -> None:
    flags = data[pos + 9]
    entry_count, entries_start = struct.unpack_from("<II", data, pos + 12)
    offsets_at = pos + header_size
    for index, offset in _entry_offsets(data, offsets_at, entry_count, flags):
        at = pos + entries_start + offset
        _size, entry_flags, key = struct.unpack_from("<HHI", data, at)
        if entry_flags & _ENTRY_COMPACT or not entry_flags & _ENTRY_COMPLEX:
            continue  # a style is always a map entry
        parent, count = struct.unpack_from("<II", data, at + 8)
        res_id = (package_id << 24) | (type_id << 16) | index
        style = table.styles.setdefault(res_id, Style(keys[key] if key < len(keys) else "?"))
        style.parent = style.parent or parent
        map_at = at + _size
        for i in range(count):
            name, _vsize, _res0, kind, value = struct.unpack_from("<IHBBI", data, map_at + 12 * i)
            if name == attr and is_flag_value(kind):
                style.values.append((kind, value))


def _read_bools(
    data: bytes, pos: int, header_size: int, package_id: int, type_id: int, table: StyleTable
) -> None:
    flags = data[pos + 9]
    entry_count, entries_start = struct.unpack_from("<II", data, pos + 12)
    for index, offset in _entry_offsets(data, pos + header_size, entry_count, flags):
        at = pos + entries_start + offset
        size, entry_flags = struct.unpack_from("<HH", data, at)
        if entry_flags & _ENTRY_COMPACT:  # {key, flags (dataType in the high byte), data}
            kind, value = entry_flags >> 8, struct.unpack_from("<I", data, at + 4)[0]
        elif entry_flags & _ENTRY_COMPLEX:
            continue
        else:  # the entry header, then a Res_value {size, res0, dataType, data}
            _vsize, _res0, kind, value = struct.unpack_from("<HBBI", data, at + size)
        res_id = (package_id << 24) | (type_id << 16) | index
        table.bools.setdefault(res_id, []).append((kind, value))


def _entry_offsets(data: bytes, at: int, count: int, flags: int) -> list[tuple[int, int]]:
    if flags & _FLAG_SPARSE:
        pairs = struct.unpack_from(f"<{2 * count}H", data, at)
        return [(pairs[i], pairs[i + 1] * 4) for i in range(0, 2 * count, 2)]
    if flags & _FLAG_OFFSET16:
        offsets16 = struct.unpack_from(f"<{count}H", data, at)
        return [(i, o * 4) for i, o in enumerate(offsets16) if o != _NO_ENTRY16]
    offsets = struct.unpack_from(f"<{count}I", data, at)
    return [(i, o) for i, o in enumerate(offsets) if o != _NO_ENTRY]
