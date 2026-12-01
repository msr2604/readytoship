"""Reads the protobuf files inside an Android App Bundle: the manifest (aapt2's XmlNode), the
resource table (aapt2's ResourceTable) and BundleConfig.pb (bundletool's BundleConfig).

Field numbers come from aapt2's Resources.proto and bundletool's config.proto; each message
used below names its fields so the mapping can be checked against those files.
"""

from __future__ import annotations

from readytoship.android.formats import axml
from readytoship.android.formats._guard import guarded
from readytoship.android.formats.protobuf import Buffer, Field, ProtoError, fields, first
from readytoship.android.model import PageAlignment

MAX_DEPTH = 256  # real manifests nest a few levels; this bounds recursion on crafted input

__all__ = ["ProtoError", "page_alignment", "read_xml", "styles_with_flag"]

# --- XmlNode {element=1, text=2}; XmlElement {name=3, attribute=4, child=5};
# --- XmlAttribute {name=2, value=3, resource_id=5, compiled_item=6}


@guarded(ProtoError)
def read_xml(data: bytes) -> axml.Element:
    element = first(data, 1)
    if element is None:
        raise ProtoError("the XmlNode has no element")
    return _element(element.data)


def _element(data: Buffer, depth: int = 0) -> axml.Element:
    if depth > MAX_DEPTH:
        raise ProtoError(f"elements nested more than {MAX_DEPTH} deep")
    node = axml.Element(tag="")
    for f in fields(data):
        if f.number == 3:
            node.tag = f.text
        elif f.number == 4:
            name, value = _attribute(f.data)
            node.attrs[name] = value
        elif f.number == 5:
            child = first(f.data, 1)
            if child is not None:
                node.children.append(_element(child.data, depth + 1))
    return node


def _attribute(data: Buffer) -> tuple[str, axml.Value]:
    name, raw, res_id = "", None, 0
    item: Buffer | None = None
    for f in fields(data):
        if f.number == 2:
            name = f.text
        elif f.number == 3:
            raw = f.text
        elif f.number == 5:
            res_id = f.uint
        elif f.number == 6:
            item = f.data
    if not name and res_id:
        name = axml.ANDROID_ATTR_IDS.get(res_id, f"0x{res_id:08x}")
    kind, value = _item(item) if item is not None else (axml.TYPE_STRING, 0)
    return name, axml.Value(kind=kind, data=value, raw=raw if raw else None)


# --- Item {ref=1, str=2, raw_str=3, prim=7}; Reference {id=2};
# --- Primitive {float=3, int_decimal=6, int_hexadecimal=7, boolean=8}


def _item(data: Buffer) -> tuple[int, int]:
    for f in fields(data):
        if f.number == 1:
            ref_id = first(f.data, 2)
            return axml.TYPE_REFERENCE, ref_id.uint if ref_id else 0
        if f.number in (2, 3):
            return axml.TYPE_STRING, 0
        if f.number == 7:
            return _primitive(f.data)
    return axml.TYPE_STRING, 0


def _primitive(data: Buffer) -> tuple[int, int]:
    for f in fields(data):
        if f.number == 3:
            return axml.TYPE_FLOAT, f.uint
        if f.number == 6:
            return axml.TYPE_INT_DEC, f.int32 & 0xFFFFFFFF
        if f.number == 7:
            return axml.TYPE_INT_HEX, f.uint
        if f.number == 8:
            return axml.TYPE_BOOLEAN, 1 if f.uint else 0
    return axml.TYPE_INT_DEC, 0


# --- BundleConfig {optimizations=2}; Optimizations {uncompress_native_libraries=2};
# --- UncompressNativeLibraries {enabled=1, alignment=2}

_ALIGNMENTS = {
    0: PageAlignment.UNSPECIFIED,
    1: PageAlignment.K4,
    2: PageAlignment.K16,
    3: PageAlignment.K64,
}


@guarded(ProtoError)
def page_alignment(data: bytes) -> PageAlignment | None:
    """How APKs built from the bundle will store native libraries; None when not set."""
    optimizations = first(data, 2)
    uncompress = first(optimizations.data, 2) if optimizations else None
    if uncompress is None:
        return None
    enabled = first(uncompress.data, 1)
    if enabled is None or not enabled.uint:
        return PageAlignment.COMPRESSED
    alignment = first(uncompress.data, 2)
    return _ALIGNMENTS.get(alignment.uint if alignment else 0, PageAlignment.UNSPECIFIED)


# --- ResourceTable {package=2}; Package {package_id=1 {id=1}, type=3};
# --- Type {type_id=1 {id=1}, name=2, entry=3}; Entry {entry_id=1 {id=1}, name=2,
# --- config_value=6}; ConfigValue {value=2}; Value {compound_value=5};
# --- CompoundValue {style=2}; Style {parent=1 (Reference), entry=3};
# --- Style.Entry {key=3 (Reference), item=4}


@guarded(ProtoError)
def styles_with_flag(data: bytes, attr: int) -> dict[int, str]:
    """Resource id -> name of every style whose effective value of `attr` is true in at
    least one configuration, counting values inherited from parent styles."""
    styles: dict[int, tuple[str, int, bool | None, bool]] = {}
    for package in (f.data for f in fields(data) if f.number == 2):
        package_id = _id(first(package, 1))
        for type_ in (f.data for f in fields(package) if f.number == 3):
            name = first(type_, 2)
            if name is None or name.text != "style":
                continue
            type_id = _id(first(type_, 1))
            for entry in (f.data for f in fields(type_) if f.number == 3):
                res_id = (package_id << 24) | (type_id << 16) | _id(first(entry, 1))
                entry_name = first(entry, 2)
                parent, flag, anywhere = 0, None, False
                for config in (f.data for f in fields(entry) if f.number == 6):
                    p, value = _style(config, attr)
                    parent = parent or p
                    if value is not None:
                        flag, anywhere = value, anywhere or value
                styles[res_id] = (entry_name.text if entry_name else "?", parent, flag, anywhere)
    return _resolve(styles)


def _style(config_value: Buffer, attr: int) -> tuple[int, bool | None]:
    value = first(config_value, 2)
    compound = first(value.data, 5) if value else None
    style = first(compound.data, 2) if compound else None
    if style is None:
        return 0, None
    parent_ref = first(style.data, 1)
    parent_id = first(parent_ref.data, 2) if parent_ref else None
    flag = None
    for entry in (f.data for f in fields(style.data) if f.number == 3):
        key = first(entry, 3)
        key_id = first(key.data, 2) if key else None
        if key_id is not None and key_id.uint == attr:
            item = first(entry, 4)
            if item is not None:
                kind, data = _item(item.data)
                if kind == axml.TYPE_BOOLEAN:
                    flag = bool(data)
    return (parent_id.uint if parent_id else 0), flag


def _resolve(styles: dict[int, tuple[str, int, bool | None, bool]]) -> dict[int, str]:
    result: dict[int, str] = {}
    for style_id, (name, _, _, _) in styles.items():
        seen: set[int] = set()
        current = style_id
        while current in styles and current not in seen:
            seen.add(current)
            _, parent, flag, anywhere = styles[current]
            if anywhere:
                result[style_id] = name
                break
            if flag is False or not parent:
                break
            current = parent
    return result


def _id(f: Field | None) -> int:
    """The `id` (field 1) inside PackageId, TypeId or EntryId."""
    if f is None:
        return 0
    inner = first(f.data, 1)
    return inner.uint if inner else 0
