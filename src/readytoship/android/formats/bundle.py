"""Reads the protobuf files inside an Android App Bundle: the manifest (aapt2's XmlNode), the
resource table (aapt2's ResourceTable) and BundleConfig.pb (bundletool's BundleConfig).

Field numbers come from aapt2's Resources.proto and bundletool's config.proto; each message
used below names its fields so the mapping can be checked against those files.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from readytoship.android.formats import arsc, axml
from readytoship.android.formats.protobuf import (
    LEN,
    Buffer,
    Field,
    ProtoError,
    fields,
    first,
    varints,
)
from readytoship.android.model import Dependencies, MavenLibrary, PageAlignment
from readytoship.core.guard import guarded

MAX_LIBRARIES = 20_000
MAX_LINKS = 200_000
MAX_DEPTH = 256  # real manifests nest a few levels; this bounds recursion on crafted input

__all__ = [
    "ProtoError",
    "bundletool_version",
    "dependencies",
    "page_alignment",
    "read_styles",
    "read_xml",
    "styles_with_flag",
]

# --- XmlNode {element=1, text=2}; XmlElement {name=3, attribute=4, child=5};
# --- XmlAttribute {namespace_uri=1, name=2, value=3, source=4, resource_id=5, compiled_item=6}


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
    found = []
    for f in fields(data):
        if f.number == 3:
            node.tag = f.text
        elif f.number == 4:
            found.append(_attribute(f.data))
        elif f.number == 5:
            child = first(f.data, 1)
            if child is not None:
                node.children.append(_element(child.data, depth + 1))
    axml.set_attrs(node, found)
    return node


def _attribute(data: Buffer) -> tuple[int, str, axml.Value]:
    """(resource id or 0, name, value); the namespace is not read, as in binary XML."""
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
    kind, value = _item(item) if item is not None else (axml.TYPE_STRING, 0)
    return res_id, name, axml.Value(kind=kind, data=value, raw=raw if raw else None)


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


# --- AppDependencies {library=1, library_dependencies=2, module_dependencies=3};
# --- Library {maven_library=1}; MavenLibrary {group_id=1, artifact_id=2, version=5};
# --- LibraryDependencies {library_index=1, library_dep_index=2};
# --- ModuleDependencies {module_name=1, dependency_index=2}


@guarded(ProtoError)
def dependencies(data: bytes) -> Dependencies:
    """BUNDLE-METADATA/com.android.tools.build.libraries/dependencies.pb (bundletool's
    app_dependencies.proto). Positions that point outside the list are dropped. Real apps list a
    few hundred libraries; a list past the limits is refused."""
    libraries: list[MavenLibrary] = []
    uses: dict[int, tuple[int, ...]] = {}
    direct: set[int] = set()
    links = 0
    for f in fields(data):
        if f.number == 1:  # one that isn't from Maven keeps its place in the list, without a name
            maven = first(f.data, 1)
            text = (
                {g.number: g.text for g in fields(maven.data) if g.number in (1, 2, 5)}
                if (maven is not None)
                else {}
            )
            if len(libraries) == MAX_LIBRARIES:
                raise ProtoError(f"more than {MAX_LIBRARIES} dependencies")
            libraries.append(MavenLibrary(text.get(1, ""), text.get(2, ""), text.get(5, "")))
        elif f.number == 2:
            index = first(f.data, 1)  # left out when it is 0
            at = index.uint if index is not None else 0
            uses[at] = tuple(_indexes(f.data, 2, MAX_LINKS - links))
            links += len(uses[at]) + 1
        elif f.number == 3:
            found = tuple(_indexes(f.data, 2, MAX_LINKS - links))
            direct.update(found)
            links += len(found) + 1
    count = len(libraries)
    return Dependencies(
        tuple(libraries),
        {i: tuple(d for d in deps if d < count) for i, deps in uses.items() if i < count},
        frozenset(d for d in direct if d < count),
    )


def _indexes(data: Buffer, number: int, limit: int) -> Iterator[int]:
    """A repeated int32, packed or not; more than `limit` of them is an error."""
    for f in fields(data):
        if f.number == number:
            for value in varints(f.data) if f.wire == LEN else (f.uint,):
                limit -= 1
                if limit < 0:
                    raise ProtoError(f"more than {MAX_LINKS} links between dependencies")
                yield value


# --- BundleConfig {bundletool=1, optimizations=2}; Bundletool {version=2};
# --- Optimizations {uncompress_native_libraries=2};
# --- UncompressNativeLibraries {enabled=1, alignment=2}

_ALIGNMENTS = {
    0: PageAlignment.UNSPECIFIED,
    1: PageAlignment.K4,
    2: PageAlignment.K16,
    3: PageAlignment.K64,
}

# bundletool's defaults when BundleConfig doesn't say, by the version that built the bundle
# (ApkOptimizations.DEFAULT_OPTIMIZATIONS_BY_BUNDLETOOL_VERSION): native libraries are left
# uncompressed from 0.6.0, and aligned to 16 KB from 1.17.0.
_DEFAULTS: tuple[tuple[str, bool, PageAlignment], ...] = (
    ("0.0.0-dev", False, PageAlignment.UNSPECIFIED),
    ("0.6.0", True, PageAlignment.UNSPECIFIED),
    ("1.17.0", True, PageAlignment.K16),
)


def _version_key(version: str) -> tuple[int, int, int, int, str] | None:
    """bundletool's Version ordering: major.minor.revision, then "dev" first, other qualifiers
    in text order, and a release (no qualifier) last. None if bundletool wouldn't parse it."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(.+))?", version)
    if match is None:
        return None
    major, minor, revision, qualifier = match.groups()
    if qualifier is None:
        return int(major), int(minor), int(revision), 1, ""
    return int(major), int(minor), int(revision), 0, "" if qualifier == "dev" else qualifier


@guarded(ProtoError)
def bundletool_version(data: bytes) -> str:
    """The bundletool version recorded in BundleConfig.pb; "" when not recorded."""
    tool = first(data, 1)
    version = first(tool.data, 2) if tool else None
    return version.text if version else ""


@guarded(ProtoError)
def page_alignment(data: bytes) -> PageAlignment | None:
    """How APKs built from the bundle will store native libraries, as bundletool decides it
    (OptimizationsMerger): the bundle's own setting, else the default of the bundletool version
    that built it (the newest version when none is recorded). None when the version is one
    bundletool itself would refuse."""
    version = bundletool_version(data)
    key = _version_key(version) if version else _version_key(_DEFAULTS[-1][0])
    if key is None:
        return None
    defaults = [d for d in _DEFAULTS if (k := _version_key(d[0])) is not None and k <= key]
    _, default_uncompressed, default_alignment = defaults[-1] if defaults else _DEFAULTS[0]

    optimizations = first(data, 2)
    uncompress = first(optimizations.data, 2) if optimizations else None
    enabled = first(uncompress.data, 1) if uncompress else None
    alignment = first(uncompress.data, 2) if uncompress else None
    uncompressed = bool(enabled and enabled.uint) if uncompress else default_uncompressed
    if not uncompressed:
        return PageAlignment.COMPRESSED
    asked = _ALIGNMENTS.get(alignment.uint if alignment else 0, PageAlignment.UNSPECIFIED)
    return default_alignment if asked is PageAlignment.UNSPECIFIED else asked


# --- ResourceTable {package=2}; Package {package_id=1 {id=1}, type=3};
# --- Type {type_id=1 {id=1}, name=2, entry=3}; Entry {entry_id=1 {id=1}, name=2,
# --- config_value=6}; ConfigValue {value=2}; Value {item=4, compound_value=5};
# --- CompoundValue {style=2}; Style {parent=1 (Reference), entry=3};
# --- Style.Entry {key=3 (Reference), item=4}


@guarded(ProtoError)
def styles_with_flag(data: bytes, attr: int) -> dict[int, str]:
    """Resource id -> name of every style whose effective value of `attr` is true on the
    newest devices, counting values inherited from parent styles (see StyleTable.resolve)."""
    return read_styles(data, attr).resolve()[0]


@guarded(ProtoError)
def read_styles(data: bytes, attr: int) -> arsc.StyleTable:
    """The styles (with the values they give `attr`) and the bool resources of a table."""
    table = arsc.StyleTable()
    for package in (f.data for f in fields(data) if f.number == 2):
        package_id = _id(first(package, 1))
        for type_ in (f.data for f in fields(package) if f.number == 3):
            name = first(type_, 2)
            kind = name.text if name is not None else ""
            if kind not in ("style", "bool"):
                continue
            type_id = _id(first(type_, 1))
            for entry in (f.data for f in fields(type_) if f.number == 3):
                res_id = (package_id << 24) | (type_id << 16) | _id(first(entry, 1))
                configs = [f.data for f in fields(entry) if f.number == 6]
                table.keep(len(configs) or 1)  # the same budget as a binary table
                if kind == "bool":
                    table.bools[res_id] = [v for c in configs if (v := _bool_item(c))]
                    continue
                entry_name = first(entry, 2)
                style = arsc.Style(entry_name.text if entry_name else "?")
                for config in configs:
                    parent, values = _style(config, attr)
                    variant = style.variants.setdefault(_sdk(config), arsc.Variant())
                    variant.parent = variant.parent or parent
                    variant.values.extend(values)
                if style.variants:
                    table.styles[res_id] = style
    return table


def _sdk(config_value: Buffer) -> int:
    """ConfigValue.config (field 1) -> Configuration.sdk_version (field 24); 0 when unset."""
    config = first(config_value, 1)
    sdk = first(config.data, 24) if config else None
    return sdk.uint if sdk else 0


def _bool_item(config_value: Buffer) -> tuple[int, int] | None:
    value = first(config_value, 2)
    item = first(value.data, 4) if value else None
    return _item(item.data) if item is not None else None


def _style(config_value: Buffer, attr: int) -> tuple[int, list[tuple[int, int]]]:
    value = first(config_value, 2)
    compound = first(value.data, 5) if value else None
    style = first(compound.data, 2) if compound else None
    if style is None:
        return 0, []
    parent_ref = first(style.data, 1)
    parent_id = first(parent_ref.data, 2) if parent_ref else None
    values = []
    for entry in (f.data for f in fields(style.data) if f.number == 3):
        key = first(entry, 3)
        key_id = first(key.data, 2) if key else None
        if key_id is not None and key_id.uint == attr:
            item = first(entry, 4)
            if item is not None:
                kind, data = _item(item.data)
                if arsc.is_flag_value(kind):
                    values.append((kind, data))
    return (parent_id.uint if parent_id else 0), values


def _id(f: Field | None) -> int:
    """The `id` (field 1) inside PackageId, TypeId or EntryId."""
    if f is None:
        return 0
    inner = first(f.data, 1)
    return inner.uint if inner else 0
