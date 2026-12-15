"""Reads Android's binary XML (the compiled AndroidManifest.xml inside an APK).

Only what a manifest needs: the string pool, the resource map and the element tree.
Format reference: frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from dataclasses import dataclass, field

from readytoship.core.guard import guarded

_STRING_POOL = 0x0001
_XML = 0x0003
_START_ELEMENT = 0x0102
_END_ELEMENT = 0x0103
_RESOURCE_MAP = 0x0180

_UTF8_FLAG = 1 << 8
_ATTR_SIZE = 20  # bytes in one ResXMLTree_attribute
MAX_DEPTH = 256  # real documents nest a few dozen levels; this bounds recursion in callers
# A real pool decodes to at most one character per byte (UTF-8) or one per two (UTF-16).
POOL_CHARS_PER_BYTE = 2

# Typed value kinds (Res_value::dataType).
TYPE_REFERENCE = 0x01
TYPE_STRING = 0x03
TYPE_FLOAT = 0x04
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_BOOLEAN = 0x12

# Android attribute ids, used when a shrinker removed the attribute names.
# Values from the platform's public.xml (checked with `aapt2 dump xmltree`).
ANDROID_ATTR_IDS = {
    0x01010000: "theme",
    0x01010003: "name",
    0x01010024: "value",
    0x0101001E: "screenOrientation",
    0x0101020C: "minSdkVersion",
    0x0101021C: "versionName",
    0x01010270: "targetSdkVersion",
    0x0101028E: "required",
    0x010104F6: "resizeableActivity",
    0x01010545: "appCategory",
    0x01010560: "maxAspectRatio",
    0x0101059B: "minAspectRatio",
    0x01010006: "permission",
    0x01010202: "targetActivity",
    0x01010271: "maxSdkVersion",
    0x01010599: "foregroundServiceType",
    0x01010591: "isSplitRequired",
    0x0101064E: "requiredSplitTypes",
    0x0101000F: "debuggable",
    0x01010010: "exported",
    0x010104EC: "usesCleartextTraffic",
    0x01010527: "networkSecurityConfig",
    0x01010272: "testOnly",
}

# android:windowOptOutEdgeToEdgeEnforcement, a theme attribute (read from resources.arsc).
ATTR_EDGE_TO_EDGE_OPT_OUT = 0x0101069A

# android:appCategory enum value for games.
APP_CATEGORY_GAME = 0


class AxmlError(ValueError):
    """The bytes are not a binary XML document this reader understands."""


@dataclass(frozen=True)
class Value:
    """One attribute value: its raw string (if any) and its typed form."""

    kind: int
    data: int
    raw: str | None

    def as_int(self) -> int | None:
        if self.kind in (TYPE_INT_DEC, TYPE_INT_HEX):
            return self.data - (1 << 32) if self.data >= 1 << 31 else self.data
        if self.raw is not None:
            try:
                return int(self.raw, 0)
            except ValueError:
                return None
        return None

    def as_bool(self) -> bool | None:
        if self.kind == TYPE_BOOLEAN:
            return self.data != 0
        if self.raw is not None and self.raw.lower() in ("true", "false"):
            return self.raw.lower() == "true"
        return None

    def as_float(self) -> float | None:
        if self.kind == TYPE_FLOAT:
            return float(struct.unpack("<f", struct.pack("<I", self.data))[0])
        if self.raw is not None:
            try:
                return float(self.raw)
            except ValueError:
                return None
        return None

    def as_str(self) -> str | None:
        return self.raw

    @property
    def is_reference(self) -> bool:
        return self.kind == TYPE_REFERENCE


@dataclass
class Element:
    tag: str
    attrs: dict[str, Value] = field(default_factory=dict)
    children: list[Element] = field(default_factory=list)

    def find_all(self, tag: str) -> list[Element]:
        return [c for c in self.children if c.tag == tag]

    def find(self, tag: str) -> Element | None:
        return next((c for c in self.children if c.tag == tag), None)


_FOUND_BY_ID = frozenset(ANDROID_ATTR_IDS.values())


def set_attrs(element: Element, found: Sequence[tuple[int, str, Value]]) -> None:
    """Fills an element's attributes from (resource id or 0, name, value), the way Android
    finds them: a framework attribute by its resource id, whatever its name or namespace says,
    and the first one when it is repeated. An attribute that has only a name (package, split,
    or one whose id this reader doesn't know) keeps that name, unless it is the name of one that
    Android finds by id: a plain debuggable="true" or tools:debuggable does nothing."""
    for res_id, _, value in found:
        if res_id in ANDROID_ATTR_IDS:
            element.attrs.setdefault(ANDROID_ATTR_IDS[res_id], value)
    for res_id, name, value in found:
        if res_id not in ANDROID_ATTR_IDS and name not in _FOUND_BY_ID:
            element.attrs.setdefault(name or (f"0x{res_id:08x}" if res_id else ""), value)


@guarded(AxmlError)
def parse(data: bytes) -> Element:
    """Parses a binary XML document and returns its root element."""
    if len(data) < 8:
        raise AxmlError("too short")
    kind, header_size, size = struct.unpack_from("<HHI", data, 0)
    if kind != _XML or size > len(data):
        raise AxmlError("not a binary XML document")

    strings: list[str] = []
    res_ids: list[int] = []
    root: Element | None = None
    stack: list[Element] = []

    pos = header_size
    while pos + 8 <= size:
        kind, header_size, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > size:
            raise AxmlError(f"bad chunk at {pos}")
        if kind == _STRING_POOL:
            strings = read_string_pool(data, pos)
        elif kind == _RESOURCE_MAP:
            count = (chunk_size - header_size) // 4
            res_ids = list(struct.unpack_from(f"<{count}I", data, pos + header_size))
        elif kind == _START_ELEMENT:
            element = _read_start(data, pos, header_size, chunk_size, strings, res_ids)
            if len(stack) >= MAX_DEPTH:
                raise AxmlError(f"elements nested more than {MAX_DEPTH} deep")
            if stack:
                stack[-1].children.append(element)
            elif root is None:
                root = element
            stack.append(element)
        elif kind == _END_ELEMENT and stack:
            stack.pop()
        pos += chunk_size

    if root is None:
        raise AxmlError("no root element")
    return root


def _string(strings: list[str], index: int) -> str | None:
    if index == 0xFFFFFFFF or index >= len(strings):
        return None
    return strings[index]


def _read_start(
    data: bytes,
    pos: int,
    header_size: int,
    chunk_size: int,
    strings: list[str],
    res_ids: list[int],
) -> Element:
    ext = pos + header_size
    _ns, name_idx, attr_start, attr_size, attr_count = struct.unpack_from("<IIHHH", data, ext)
    element = Element(tag=_string(strings, name_idx) or "")
    at = ext + attr_start
    stride = attr_size or _ATTR_SIZE
    # Attributes live inside their element's chunk. Without this bound, thousands of tiny
    # element chunks could each claim 65535 attributes read from the rest of the file.
    if stride < _ATTR_SIZE or at + attr_count * stride > pos + chunk_size:
        raise AxmlError(f"element at {pos} has attributes outside its chunk")
    found = []
    for _ in range(attr_count):
        _ans, aname, raw_idx, _vsize, _res0, vkind, vdata = struct.unpack_from("<IIIHBBI", data, at)
        # The resource map gives the id of the attribute a name index stands for.
        res_id = res_ids[aname] if aname < len(res_ids) else 0
        raw = _string(strings, raw_idx)
        if raw is None and vkind == TYPE_STRING:
            raw = _string(strings, vdata)
        found.append(
            (res_id, _string(strings, aname) or "", Value(kind=vkind, data=vdata, raw=raw))
        )
        at += stride
    set_attrs(element, found)
    return element


@guarded(AxmlError)
def read_string_pool(data: bytes, pos: int) -> list[str]:
    """The strings of the pool chunk at `pos`. Offsets may repeat or overlap, so each offset is
    decoded once, and the characters decoded in all are capped: a crafted pool whose offsets
    all point into one huge string would otherwise expand a few KB into gigabytes."""
    _kind, header_size, size, count, _styles, flags, strings_start, _ = struct.unpack_from(
        "<HHIIIIII", data, pos
    )
    # The table of offsets lies in the pool's own chunk. Measured against the whole file instead,
    # many tiny pools could each claim millions of strings.
    if header_size + 4 * count > size or pos + size > len(data):
        raise AxmlError(f"string pool claims {count} strings, more than it holds")
    offsets = struct.unpack_from(f"<{count}I", data, pos + header_size)
    base = pos + strings_start
    utf8 = bool(flags & _UTF8_FLAG)
    budget = POOL_CHARS_PER_BYTE * min(size, len(data) - pos)
    decoded: dict[int, str] = {}
    strings = []
    for off in offsets:
        text = decoded.get(off)
        if text is None:
            text = _read_pool_string(data, base + off, utf8)
            budget -= len(text)
            if budget < 0:
                raise AxmlError("string pool decodes to far more text than it holds")
            decoded[off] = text
        strings.append(text)
    return strings


def _read_pool_string(data: bytes, at: int, utf8: bool) -> str:
    if utf8:
        _, at = _utf8_len(data, at)  # length in UTF-16 units; not needed
        n, at = _utf8_len(data, at)
        return data[at : at + n].decode("utf-8", errors="replace")
    n = struct.unpack_from("<H", data, at)[0]
    at += 2
    if n & 0x8000:
        n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, at)[0]
        at += 2
    return data[at : at + n * 2].decode("utf-16-le", errors="replace")


def _utf8_len(data: bytes, at: int) -> tuple[int, int]:
    n = data[at]
    if n & 0x80:
        return ((n & 0x7F) << 8) | data[at + 1], at + 2
    return n, at + 1
