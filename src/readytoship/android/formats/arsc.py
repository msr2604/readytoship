"""Reads an APK's compiled resource table (resources.arsc) far enough to answer one kind of
question: which styles set a given boolean theme attribute to true, following parents and
references to bool resources.

Format reference: frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from readytoship.android.formats.axml import TYPE_BOOLEAN, TYPE_REFERENCE, read_string_pool
from readytoship.core.guard import guarded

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
_CONFIG_AT = 20  # ResTable_type: the ResTable_config follows a 20-byte header
_CONFIG_SDK = 24  # ResTable_config.sdkVersion
_MAP_ENTRY = 12  # bytes in one ResTable_map
# Style and bool entries one table may keep, counted in every configuration. The largest real
# tables seen (Element, DuckDuckGo) keep about 1,600. Offsets can repeat, so without a limit a
# 3 MB table whose entries all point at one shared style costs hundreds of MB; with it, a
# table costs at most about 65 MB.
MAX_ENTRIES = 100_000
_MAX_TYPE_ENTRIES = 0x10000  # a resource id has 16 bits for the entry


@dataclass
class Variant:
    """A style as defined for one API level (values/, values-v35/...): its parent and the
    values it gives the attribute. Other qualifiers (night, locale...) share a variant."""

    parent: int = 0
    values: list[tuple[int, int]] = field(default_factory=list)  # (dataType, data)


@dataclass
class Style:
    name: str
    variants: dict[int, Variant] = field(default_factory=dict)  # API level (0: none) -> variant

    def newest(self) -> Variant:
        """The variant the newest devices use: the one with the highest API-level qualifier."""
        return self.variants[max(self.variants)]


@dataclass
class StyleTable:
    """The styles of one or more resource tables, plus their bool resources, which a style's
    attribute can point at (@bool/opt_out). Tables of an app's base and feature splits merge."""

    styles: dict[int, Style] = field(default_factory=dict)
    bools: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    kept: int = 0  # entries read into it, against MAX_ENTRIES

    def keep(self, entries: int) -> None:
        """Counts entries a reader is about to keep, refusing a table past MAX_ENTRIES."""
        self.kept += entries
        if self.kept > MAX_ENTRIES:
            raise ArscError(f"more than {MAX_ENTRIES} style and bool entries")

    def merge(self, other: StyleTable) -> StyleTable:
        for res_id, style in other.styles.items():
            mine = self.styles.setdefault(res_id, Style(style.name))
            for sdk, variant in style.variants.items():
                own = mine.variants.setdefault(sdk, Variant())
                own.parent = own.parent or variant.parent
                own.values.extend(variant.values)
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

    def constant(self, res_id: int, depth: int = 0) -> bool | None:
        """The value of a bool resource that is the same in every configuration, following
        references; UNKNOWN when configurations differ or the chain can't be followed. For a
        manifest attribute (android:debuggable="@bool/x"), whose value must not depend on
        the device."""
        found: set[bool | None] = set()
        for kind, data in self.bools.get(res_id, ()):
            if kind == TYPE_BOOLEAN:
                found.add(data != 0)
            elif kind == TYPE_REFERENCE and depth < _REFERENCE_DEPTH:
                found.add(self.constant(data, depth + 1))
            else:
                found.add(UNKNOWN)
        return found.pop() if len(found) == 1 else UNKNOWN

    def resolve(self) -> tuple[dict[int, str], dict[int, str]]:
        """(sure, maybe): resource id -> name of every style whose effective value is true on
        the newest devices, counting values inherited from parent styles; and of those whose
        value comes through a reference that couldn't be resolved.

        Each style is judged by its variant with the highest API-level qualifier, the one
        current devices load: an opt-out in values/ that values-v35/ drops has no effect on
        API 35 and later. Variants for other qualifiers at that level count together."""
        sure: dict[int, str] = {}
        maybe: dict[int, str] = {}
        for style_id, style in self.styles.items():
            seen: set[int] = set()
            current = style_id
            while current in self.styles and current not in seen:
                seen.add(current)
                node = self.styles[current].newest()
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
    """Resource id -> name of every style whose effective value of `attr` is true on the
    newest devices, counting values inherited from parent styles (see StyleTable.resolve)."""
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
                _read_styles(
                    data, pos, chunk_header, chunk_size, package_id, type_id, key_names, attr, table
                )
            elif name == "bool":
                _read_bools(data, pos, chunk_header, package_id, type_id, table)
        pos += chunk_size


def _read_styles(
    data: bytes,
    pos: int,
    header_size: int,
    chunk_size: int,
    package_id: int,
    type_id: int,
    keys: list[str],
    attr: int,
    table: StyleTable,
) -> None:
    flags = data[pos + 9]
    entry_count, entries_start = struct.unpack_from("<II", data, pos + 12)
    config_size = struct.unpack_from("<I", data, pos + _CONFIG_AT)[0]
    sdk = (
        struct.unpack_from("<H", data, pos + _CONFIG_AT + _CONFIG_SDK)[0]
        if config_size >= _CONFIG_SDK + 2
        else 0
    )
    end = pos + chunk_size
    # Entries may share one map (offsets can repeat), so each map is read once: otherwise a
    # small table whose entries all point at one long map costs entries x map length.
    maps: dict[int, tuple[int, list[tuple[int, int]]]] = {}
    offsets = _entry_offsets(data, pos + header_size, entry_count, flags)
    table.keep(len(offsets))
    for index, offset in offsets:
        at = pos + entries_start + offset
        _size, entry_flags, key = struct.unpack_from("<HHI", data, at)
        if entry_flags & _ENTRY_COMPACT or not entry_flags & _ENTRY_COMPLEX:
            continue  # a style is always a map entry
        if at not in maps:
            parent, count = struct.unpack_from("<II", data, at + 8)
            map_at = at + _size
            if map_at + _MAP_ENTRY * count > end:
                raise ArscError(f"style map at {at} runs past its chunk")
            # A style sets an attribute once (aapt2 writes each key once), so only one value
            # is kept: a crafted map repeating it can't multiply the work per entry.
            values: list[tuple[int, int]] = []
            for i in range(count):
                name, _vsize, _res0, kind, value = struct.unpack_from(
                    "<IHBBI", data, map_at + _MAP_ENTRY * i
                )
                if name == attr and is_flag_value(kind):
                    values = [(kind, value)]
            maps[at] = (parent, values)
        parent, values = maps[at]
        res_id = (package_id << 24) | (type_id << 16) | index
        style = table.styles.setdefault(res_id, Style(keys[key] if key < len(keys) else "?"))
        variant = style.variants.setdefault(sdk, Variant())
        variant.parent = variant.parent or parent
        variant.values.extend(values)


def _read_bools(
    data: bytes, pos: int, header_size: int, package_id: int, type_id: int, table: StyleTable
) -> None:
    flags = data[pos + 9]
    entry_count, entries_start = struct.unpack_from("<II", data, pos + 12)
    offsets = _entry_offsets(data, pos + header_size, entry_count, flags)
    table.keep(len(offsets))
    for index, offset in offsets:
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
    if count > _MAX_TYPE_ENTRIES:
        raise ArscError(f"a type claims {count} entries; a resource id has room for 65536")
    if flags & _FLAG_SPARSE:
        pairs = struct.unpack_from(f"<{2 * count}H", data, at)
        return [(pairs[i], pairs[i + 1] * 4) for i in range(0, 2 * count, 2)]
    if flags & _FLAG_OFFSET16:
        offsets16 = struct.unpack_from(f"<{count}H", data, at)
        return [(i, o * 4) for i, o in enumerate(offsets16) if o != _NO_ENTRY16]
    offsets = struct.unpack_from(f"<{count}I", data, at)
    return [(i, o) for i, o in enumerate(offsets) if o != _NO_ENTRY]
