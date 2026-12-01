"""Reads an APK's compiled resource table (resources.arsc) far enough to answer one kind of
question: which styles set a given boolean theme attribute to true, following parents.

Format reference: frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from readytoship.android.formats._guard import guarded
from readytoship.android.formats.axml import TYPE_BOOLEAN, read_string_pool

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


@dataclass
class _Style:
    name: str
    parent: int = 0
    flag: bool | None = None  # the attribute's value in this style, if set
    configs_true: bool = False  # set to true in at least one configuration


@dataclass
class _Table:
    styles: dict[int, _Style] = field(default_factory=dict)


@guarded(ArscError)
def styles_with_flag(data: bytes, attr: int) -> dict[int, str]:
    """Resource id -> name of every style whose effective value of `attr` is true in at
    least one configuration, counting values inherited from parent styles."""
    table = _read(data, attr)
    result: dict[int, str] = {}
    for style_id, style in table.styles.items():
        seen: set[int] = set()
        current: int | None = style_id
        while current is not None and current in table.styles and current not in seen:
            seen.add(current)
            node = table.styles[current]
            if node.configs_true:
                result[style_id] = style.name
                break
            if node.flag is False:
                break
            current = node.parent or None
    return result


def _read(data: bytes, attr: int) -> _Table:
    if len(data) < 12:
        raise ArscError("too short")
    kind, header_size, size = struct.unpack_from("<HHI", data, 0)
    if kind != _TABLE or size > len(data):
        raise ArscError("not a resource table")
    table = _Table()
    pos = header_size
    while pos + 8 <= size:
        kind, _hs, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > size:
            raise ArscError(f"bad chunk at {pos}")
        if kind == _PACKAGE:
            _read_package(data, pos, chunk_size, attr, table)
        pos += chunk_size
    return table


def _read_package(data: bytes, start: int, size: int, attr: int, table: _Table) -> None:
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
            if 0 < type_id <= len(type_names) and type_names[type_id - 1] == "style":
                _read_styles(data, pos, chunk_header, package_id, type_id, key_names, attr, table)
        pos += chunk_size


def _read_styles(
    data: bytes,
    pos: int,
    header_size: int,
    package_id: int,
    type_id: int,
    keys: list[str],
    attr: int,
    table: _Table,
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
        style = table.styles.setdefault(res_id, _Style(keys[key] if key < len(keys) else "?"))
        style.parent = style.parent or parent
        map_at = at + _size
        for i in range(count):
            name, _vsize, _res0, kind, value = struct.unpack_from("<IHBBI", data, map_at + 12 * i)
            if name == attr and kind == TYPE_BOOLEAN:
                style.flag = value != 0
                style.configs_true = style.configs_true or value != 0


def _entry_offsets(data: bytes, at: int, count: int, flags: int) -> list[tuple[int, int]]:
    if flags & _FLAG_SPARSE:
        pairs = struct.unpack_from(f"<{2 * count}H", data, at)
        return [(pairs[i], pairs[i + 1] * 4) for i in range(0, 2 * count, 2)]
    if flags & _FLAG_OFFSET16:
        offsets16 = struct.unpack_from(f"<{count}H", data, at)
        return [(i, o * 4) for i, o in enumerate(offsets16) if o != _NO_ENTRY16]
    offsets = struct.unpack_from(f"<{count}I", data, at)
    return [(i, o) for i, o in enumerate(offsets) if o != _NO_ENTRY]
