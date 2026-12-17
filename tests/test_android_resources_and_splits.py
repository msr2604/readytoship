"""Android resource tables, themes, split APKs, bundles and ELF edge cases. Each test names the
behaviour it pins down; inputs are built here in Python rather than compiled with the SDK."""

from __future__ import annotations

import struct
import time
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from helpers import PAGE, Lib, aab, apk, bundle_config, elf, fixture, manifest, pb
from readytoship.android.checks import EdgeToEdge, LargeScreen, PageSize, TargetApi
from readytoship.android.formats import arsc, axml, bundle
from readytoship.android.load import LIBS_BUDGET, load
from readytoship.android.manifest import from_tree
from readytoship.android.model import AndroidApp, FormFactor, Manifest, PageAlignment
from readytoship.core import Context, Finding, Level, LoadError, RuleBook

Ctx = Callable[..., Context]
OPT_OUT_ATTR = axml.ATTR_EDGE_TO_EDGE_OPT_OUT


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


def _with(app: AndroidApp, **changes: Any) -> AndroidApp:
    return replace(app, manifest=replace(app.manifest, **changes))


# --- Builders --------------------------------------------------------------------------------


def _v(raw: str | None = None, kind: int = axml.TYPE_STRING, data: int = 0) -> axml.Value:
    return axml.Value(kind=kind, data=data, raw=raw)


def _el(
    tag: str, attrs: dict[str, axml.Value] | None = None, *children: axml.Element
) -> axml.Element:
    return axml.Element(tag, dict(attrs or {}), list(children))


def _launcher(category: str = "android.intent.category.LAUNCHER") -> axml.Element:
    return _el(
        "intent-filter",
        {},
        _el("action", {"name": _v("android.intent.action.MAIN")}),
        _el("category", {"name": _v(category)}),
    )


def _manifest_tree(
    package: str = "com.acme.app",
    target: axml.Value | None = None,
    root_attrs: dict[str, axml.Value] | None = None,
    features: Sequence[str] = (),
    activities: Sequence[axml.Element] = (),
) -> axml.Element:
    target = target or _v(kind=axml.TYPE_INT_DEC, data=36)
    return _el(
        "manifest",
        {"package": _v(package), **(root_attrs or {})},
        _el(
            "uses-sdk",
            {"minSdkVersion": _v(kind=axml.TYPE_INT_DEC, data=24), "targetSdkVersion": target},
        ),
        *(_el("uses-feature", {"name": _v(f)}) for f in features),
        _el("application", {}, *activities),
    )


def _activity(name: str, orientation: int | None = 1, launcher: str | None = None) -> axml.Element:
    attrs = {"name": _v(name)}
    if orientation is not None:
        attrs["screenOrientation"] = _v(kind=axml.TYPE_INT_DEC, data=orientation)
    return _el("activity", attrs, *((_launcher(launcher),) if launcher else ()))


def _app(m: Manifest, **kwargs: Any) -> AndroidApp:
    return AndroidApp((Path("app.apk"),), m, (), **kwargs)


def _pool(strings: Sequence[str]) -> bytes:
    """A UTF-16 string pool chunk."""
    body = b""
    offsets = []
    for s in strings:
        offsets.append(len(body))
        body += struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\0\0"
    body += b"\0" * (-len(body) % 4)
    start = 28 + 4 * len(strings)
    header = struct.pack("<HHIIIIII", 1, 28, start + len(body), len(strings), 0, 0, start, 0)
    return header + struct.pack(f"<{len(strings)}I", *offsets) + body


def _type_chunk(type_id: int, entries: Sequence[bytes]) -> bytes:
    config = struct.pack("<I", 64) + b"\0" * 60
    header_size = 20 + len(config)
    offsets, body = [], b""
    for e in entries:
        offsets.append(len(body))
        body += e
    start = header_size + 4 * len(entries)
    head = struct.pack("<HHIBBHII", 0x0201, header_size, start + len(body), type_id, 0, 0,
                       len(entries), start)  # fmt: skip
    return head + config + struct.pack(f"<{len(entries)}I", *offsets) + body


def _style_entry(key: int, parent: int, items: Sequence[tuple[int, int, int]]) -> bytes:
    """A map entry: (attribute id, dataType, data) per item."""
    head = struct.pack("<HHIII", 16, 1, key, parent, len(items))
    return head + b"".join(struct.pack("<IHBBI", a, 8, 0, k, d) for a, k, d in items)


def _bool_entry(key: int, kind: int, value: int) -> bytes:
    return struct.pack("<HHI", 8, 0, key) + struct.pack("<HBBI", 8, 0, kind, value)


def _arsc(
    package_id: int,
    styles: Sequence[tuple[str, int, Sequence[tuple[int, int, int]]]],
    bools: Sequence[tuple[str, int, int]] = (),
) -> bytes:
    """resources.arsc with type 1 = style and type 2 = bool; styles are (name, parent, items),
    bools are (name, dataType, data)."""
    keys = [s[0] for s in styles] + [b[0] for b in bools]
    type_pool, key_pool = _pool(["style", "bool"]), _pool(keys)
    chunks = _type_chunk(1, [_style_entry(i, p, items) for i, (_, p, items) in enumerate(styles)])
    if bools:
        offset = len(styles)
        chunks += _type_chunk(
            2, [_bool_entry(offset + i, k, d) for i, (_, k, d) in enumerate(bools)]
        )
    header_size = 288
    name = "app".encode("utf-16-le").ljust(256, b"\0")
    size = header_size + len(type_pool) + len(key_pool) + len(chunks)
    package = struct.pack("<HHII", 0x0200, header_size, size, package_id) + name
    package += struct.pack("<IIIII", header_size, 0, header_size + len(type_pool), 0, 0)
    package += type_pool + key_pool + chunks
    strings = _pool([])
    return struct.pack("<HHII", 0x0002, 12, 12 + len(strings) + len(package), 1) + strings + package


def _ref(res_id: int) -> bytes:
    return pb(2, res_id)


def _resources_pb(
    package_id: int,
    styles: Sequence[tuple[str, int, Sequence[tuple[int, bytes]]]],
    bools: Sequence[tuple[str, bytes]] = (),
) -> bytes:
    """aapt2's ResourceTable: type 1 = style, type 2 = bool. Style items are (attr, Item)."""

    def entry(index: int, name: str, value: bytes) -> bytes:
        return pb(1, pb(1, index)) + pb(2, name.encode()) + pb(6, pb(2, value))

    style_entries = b"".join(
        pb(
            3,
            entry(
                i,
                name,
                pb(5, pb(2, (pb(1, _ref(parent)) if parent else b"")
                         + b"".join(pb(3, pb(3, _ref(a)) + pb(4, item)) for a, item in items))),
            ),
        )
        for i, (name, parent, items) in enumerate(styles)
    )  # fmt: skip
    bool_entries = b"".join(
        pb(3, entry(i, name, pb(4, item))) for i, (name, item) in enumerate(bools)
    )
    types = pb(3, pb(1, pb(1, 1)) + pb(2, b"style") + style_entries)
    if bools:
        types += pb(3, pb(1, pb(1, 2)) + pb(2, b"bool") + bool_entries)
    return pb(2, pb(1, pb(1, package_id)) + types)


def _item_bool(value: bool) -> bytes:
    return pb(7, pb(8, int(value)))


def _item_ref(res_id: int) -> bytes:
    return pb(1, _ref(res_id))


# --- S1: string pool expansion ------------------------------------------------------------------


def test_string_pool_offsets_sharing_one_huge_string_are_refused() -> None:
    """Offsets into one long run of 0xFF bytes each read as a string reaching the end of the
    data, so a 40 KB pool would decode to tens of millions of characters."""
    count, length = 2000, 40_000
    start = 28 + 4 * count
    text = b"\xff" * length
    offsets = struct.pack(f"<{count}I", *(2 * i for i in range(count)))
    pool = struct.pack("<HHIIIIII", 1, 28, start + len(text), count, 0, 0, start, 0)
    pool += offsets + text
    doc = struct.pack("<HHI", 0x0003, 8, 8 + len(pool)) + pool
    began = time.monotonic()
    with pytest.raises(axml.AxmlError, match="far more text"):
        axml.parse(doc)
    assert time.monotonic() - began < 2


def test_a_string_pool_cannot_claim_more_strings_than_its_own_chunk_holds() -> None:
    """Counted against the whole file, 500 tiny pools of 1 MB of zeros claimed 250,000 strings
    each: an 8 KB app took 890 MB of memory."""
    pool = struct.pack("<HHIIIIII", 1, 28, 28, 250_000, 0, 0x100, 28, 0)
    data = pool * 500 + bytes(1_000_000)
    with pytest.raises(axml.AxmlError, match="more than it holds"):
        axml.read_string_pool(data, 0)
    document = struct.pack("<HHI", 3, 8, 8 + len(data)) + data
    with pytest.raises(axml.AxmlError, match="more than it holds"):
        axml.parse(document)


def test_repeated_string_pool_offsets_are_decoded_once() -> None:
    pool = _pool(["a", "b"])
    # Same pool, but with three offsets that all point at "a".
    _, hs, _, _, _, flags, _, _ = struct.unpack_from("<HHIIIIII", pool)
    body = pool[28 + 8 :]
    start = 28 + 12
    same = struct.pack("<HHIIIIII", 1, 28, start + len(body), 3, 0, flags, start, 0)
    same += struct.pack("<3I", 0, 0, 0) + body
    assert axml.read_string_pool(same, 0) == ["a", "a", "a"]


# --- S2: many native libraries ------------------------------------------------------------------


def test_many_large_library_headers_hit_a_total_budget(tmp_path: Path) -> None:
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<QHH", head, 0x20, 1 << 20, 0, 0)  # program headers 1 MiB in
    struct.pack_into("<HH", head, 0x36, 56, 0)
    lib = bytes(head) + bytes((1 << 20) - 64)
    count = LIBS_BUDGET // len(lib) + 2
    path = tmp_path / "bomb.apk"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", manifest("optout"), zipfile.ZIP_DEFLATED)
        for i in range(count):
            zf.writestr(f"lib/arm64-v8a/lib{i}.so", lib, zipfile.ZIP_DEFLATED)
    with pytest.raises(LoadError, match="native library headers"):
        load([path])


def test_only_elf_headers_are_kept(tmp_path: Path) -> None:
    big = elf([PAGE]) + bytes(200_000)
    app = load([apk(tmp_path / "a.apk", manifest("optout"), (Lib("lib/arm64-v8a/a.so", big),))])
    (lib,) = app.native_libs
    assert len(lib.data) == len(elf([PAGE]))  # header and one program header, nothing more


# --- G1: GNU_RELRO end alignment ----------------------------------------------------------------


def _elf_segments(segments: Sequence[tuple[int, int, int, int, int, int, int]]) -> bytes:
    """(type, flags, offset, vaddr, filesz, memsz, align) per program header."""
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<QHH", head, 0x20, 64, 0, 0)
    struct.pack_into("<HH", head, 0x36, 56, len(segments))
    return bytes(head) + b"".join(
        struct.pack("<IIQQQQQQ", k, f, o, v, v, fs, ms, a) for k, f, o, v, fs, ms, a in segments
    )


RELRO = 0x6474E552
# The four examples on developer.android.com/guide/practices/page-sizes ("Check the RELRO
# security flag"), as llvm-readelf prints them.
RELRO_EXAMPLES = {
    "example1-unaligned": (
        [
            (1, 5, 0, 0, 0xCFAF0, 0xCFAF0, 0x4000),
            (1, 6, 0xCFAF0, 0xDFAF0, 0x2510, 0x4510, 0x4000),
            (RELRO, 4, 0xCFAF0, 0xDFAF0, 0x1510, 0x1510, 1),
        ],
        True,
    ),
    "example2-aligned": (
        [
            (1, 5, 0, 0, 0xCFAF0, 0xCFAF0, 0x4000),
            (1, 6, 0xCFAF0, 0xDFAF0, 0x1510, 0x3510, 0x4000),
            (RELRO, 4, 0xCFAF0, 0xDFAF0, 0x510, 0x510, 1),
        ],
        False,
    ),
    "example3-no-relro": (
        [(1, 5, 0, 0, 0x680, 0x680, 0x4000), (1, 6, 0x680, 0x4680, 0x1D8, 0x1D8, 0x4000)],
        False,
    ),
    "example4-relro-fills-its-load": (
        [
            (1, 5, 0, 0, 0x680, 0x680, 0x4000),
            (1, 6, 0x680, 0x4680, 0x1D8, 0x980, 0x4000),
            (RELRO, 4, 0x680, 0x4680, 0x1D8, 0x980, 1),
        ],
        False,
    ),
}


@pytest.mark.parametrize("name", sorted(RELRO_EXAMPLES))
def test_relro_end_alignment_follows_googles_examples(tmp_path: Path, ctx: Ctx, name: str) -> None:
    segments, problem = RELRO_EXAMPLES[name]
    lib = Lib("lib/arm64-v8a/libx.so", _elf_segments(segments), stored=False)
    app = load([apk(tmp_path / "a.apk", manifest("optout"), (lib,))])
    findings = PageSize().run(app, ctx(date(2026, 12, 1)))
    assert _levels(findings) == ([Level.DUE] if problem else [Level.OK])
    if problem:
        assert any("GNU_RELRO" in e.detail for e in findings[0].evidence)


# --- G2: bundletool's version defaults --------------------------------------------------------


def _config(version: str | None, uncompress: bytes | None) -> bytes:
    tool = pb(1, pb(2, version.encode())) if version is not None else b""
    return tool + (pb(2, pb(2, uncompress)) if uncompress is not None else b"")


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        # Uncompressed, alignment UNSPECIFIED: the version's default decides.
        (_config("1.16.0", pb(1, 1)), PageAlignment.UNSPECIFIED),
        (_config("1.17.0", pb(1, 1)), PageAlignment.K16),
        (_config("1.17.0-alpha01", pb(1, 1)), PageAlignment.UNSPECIFIED),  # before 1.17.0
        (_config("1.18.3", pb(1, 1)), PageAlignment.K16),
        # No uncompress_native_libraries: uncompressed since 0.6.0, compressed before.
        (_config("1.18.0", None), PageAlignment.K16),
        (_config("1.15.0", None), PageAlignment.UNSPECIFIED),
        (_config("0.5.0", None), PageAlignment.COMPRESSED),
        # An explicit setting wins over the defaults.
        (_config("1.18.0", pb(1, 1) + pb(2, 1)), PageAlignment.K4),
        (_config("1.18.0", pb(1, 0)), PageAlignment.COMPRESSED),
        (_config("1.10.0", pb(1, 1) + pb(2, 2)), PageAlignment.K16),
        # No version recorded: bundletool uses its own (current) defaults.
        (_config(None, pb(1, 1)), PageAlignment.K16),
        (_config("not a version", pb(1, 1)), None),
    ],
)
def test_bundle_alignment_uses_bundletool_version_defaults(
    config: bytes, expected: PageAlignment | None
) -> None:
    assert bundle.page_alignment(config) is expected


def test_old_bundletool_default_is_flagged_and_new_is_not(tmp_path: Path, ctx: Ctx) -> None:
    def subjects(config: bytes) -> list[str]:
        path = aab(
            tmp_path / "a.aab",
            fixture("limits.pb"),
            libs={"arm64-v8a/x.so": elf([PAGE])},
            config=config,
        )
        return [f.subject for f in PageSize().run(load([path]), ctx(date(2026, 12, 1)))]

    assert "BundleConfig.pb" in subjects(_config("1.16.0", None))
    assert "BundleConfig.pb" not in subjects(_config("1.17.0", None))
    assert "BundleConfig.pb" not in subjects(bundle_config(True, None))  # current defaults


# --- G3: edge-to-edge opt-out through a bool reference -----------------------------------------


STYLE = 0x7F010000
BOOL = 0x7F020000


def test_opt_out_through_a_bool_reference_is_resolved() -> None:
    table = _arsc(
        0x7F,
        [
            ("AppTheme", 0, [(OPT_OUT_ATTR, axml.TYPE_REFERENCE, BOOL)]),
            ("Off", 0, [(OPT_OUT_ATTR, axml.TYPE_REFERENCE, BOOL + 1)]),
            ("Framework", 0, [(OPT_OUT_ATTR, axml.TYPE_REFERENCE, 0x01050000)]),
        ],
        [("optout", axml.TYPE_BOOLEAN, 1), ("keep", axml.TYPE_BOOLEAN, 0)],
    )
    sure, maybe = arsc.read_styles(table, OPT_OUT_ATTR).resolve()
    assert sure == {STYLE: "AppTheme"}
    assert maybe == {STYLE + 2: "Framework"}  # android:bool/... isn't in the app's table


def test_opt_out_through_a_bool_reference_in_a_bundle() -> None:
    table = _resources_pb(
        0x7F,
        [("AppTheme", 0, [(OPT_OUT_ATTR, _item_ref(BOOL))])],
        [("optout", _item_bool(True))],
    )
    sure, maybe = bundle.read_styles(table, OPT_OUT_ATTR).resolve()
    assert (sure, maybe) == ({STYLE: "AppTheme"}, {})


def test_unresolvable_opt_out_reference_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "a.apk", manifest("optout"))])
    app = replace(app, edge_to_edge_opt_outs={}, edge_to_edge_maybe={STYLE: "AppTheme"})
    (f,) = EdgeToEdge().run(app, ctx())
    assert f.level is Level.NOTE and "may opt out" in f.title


# --- G11: feature splits' themes -----------------------------------------------------------------


def _apk_with(path: Path, manifest_bytes: bytes, arsc_bytes: bytes) -> Path:
    apk(path, manifest_bytes)
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("resources.arsc", arsc_bytes)
    return path


def test_split_apk_themes_are_read(tmp_path: Path, ctx: Ctx) -> None:
    base = _apk_with(tmp_path / "base.apk", manifest("optout"), _arsc(0x7F, [("Plain", 0, [])]))
    feature_table = _arsc(
        0x7E,
        [("FeatureTheme", 0x7F010000, [(OPT_OUT_ATTR, axml.TYPE_BOOLEAN, 1)])],
    )
    split = _apk_with(tmp_path / "split.apk", manifest("split"), feature_table)
    app = load([base, split])
    assert set((app.edge_to_edge_opt_outs or {}).values()) == {"FeatureTheme"}
    assert "style/FeatureTheme" in {f.subject for f in EdgeToEdge().run(app, ctx())}


def test_split_theme_inherits_the_opt_out_from_the_base(tmp_path: Path) -> None:
    base_table = _arsc(0x7F, [("Base", 0, [(OPT_OUT_ATTR, axml.TYPE_BOOLEAN, 1)])])
    base = _apk_with(tmp_path / "base.apk", manifest("optout"), base_table)
    split = _apk_with(
        tmp_path / "split.apk", manifest("split"), _arsc(0x7E, [("Child", STYLE, [])])
    )
    app = load([base, split])
    assert set((app.edge_to_edge_opt_outs or {}).values()) == {"Base", "Child"}


def test_feature_module_themes_are_read_in_a_bundle(tmp_path: Path) -> None:
    path = aab(
        tmp_path / "a.aab",
        fixture("limits.pb"),
        resources_pb=_resources_pb(0x7F, [("Plain", 0, [])]),
    )
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr(
            "feat/resources.pb",
            _resources_pb(0x7E, [("Feat", 0, [(OPT_OUT_ATTR, _item_bool(True))])]),
        )
    assert set((load([path]).edge_to_edge_opt_outs or {}).values()) == {"Feat"}


# --- G4: Wear and TV ----------------------------------------------------------------------------


def test_leanback_launcher_counts_as_a_launcher() -> None:
    tree = _manifest_tree(
        activities=[_activity(".Main", 0, "android.intent.category.LEANBACK_LAUNCHER")],
        features=["android.software.leanback"],
    )
    m = from_tree(tree)
    assert m.form_factor is FormFactor.TV and m.activities[0].is_launcher


@pytest.mark.parametrize("feature", ["android.hardware.type.watch", "android.software.leanback"])
def test_large_screen_rules_skip_wear_and_tv(ctx: Ctx, feature: str) -> None:
    m = from_tree(
        _manifest_tree(activities=[_activity(".Main", 1, "android.intent.category.LAUNCHER")],
                       features=[feature])
    )  # fmt: skip
    assert _levels(LargeScreen().run(_app(m), ctx())) == [Level.OK]


def test_tv_edge_to_edge_is_only_a_note(ctx: Ctx) -> None:
    m = from_tree(
        _manifest_tree(target=_v(kind=axml.TYPE_INT_DEC, data=34),
                       features=["android.software.leanback"])
    )  # fmt: skip
    assert _levels(EdgeToEdge().run(_app(m), ctx())) == [Level.NOTE]


# --- G5: preview SDK codename -------------------------------------------------------------------


def test_codename_target_is_a_preview_blocker_not_min_sdk(ctx: Ctx) -> None:
    m = from_tree(_manifest_tree(target=_v("CinnamonBun"), activities=[_activity(".A", 1)]))
    assert m.target_sdk is None and m.target_sdk_codename == "CinnamonBun"
    (f,) = TargetApi().run(_app(m), ctx())
    assert f.level is Level.BLOCKER and "preview" in f.title and "API 24" not in f.title
    # Other checks judge a preview target as newer than any released level.
    assert m.target_or_assumed(36) > 37
    ls = LargeScreen().run(_app(m), ctx())
    assert "no opt-out" in ls[0].detail


# --- G6: library activities -----------------------------------------------------------------------


def test_library_activities_are_notes_with_a_tools_replace_fix(ctx: Ctx) -> None:
    m = from_tree(
        _manifest_tree(
            activities=[
                _activity("com.acme.app.Main", 1, "android.intent.category.LAUNCHER"),
                _activity("com.journeyapps.barcodescanner.CaptureActivity", 7),
            ]
        )
    )
    findings = {f.subject: f for f in LargeScreen().run(_app(m), ctx())}
    own = findings["com.acme.app.Main"]
    lib = findings["com.journeyapps.barcodescanner.CaptureActivity"]
    assert own.level is Level.BREAKS
    assert lib.level is Level.NOTE and "tools:replace" in lib.fix and "library" in lib.tags


# --- G7: games published as bundles -------------------------------------------------------------


def test_bundle_findings_mention_the_play_console_game_category(ctx: Ctx) -> None:
    m = from_tree(_manifest_tree(activities=[_activity("com.acme.app.Main", 1)]))
    (as_apk,) = LargeScreen().run(_app(m), ctx())
    (as_bundle,) = LargeScreen().run(_app(m, is_bundle=True), ctx())
    assert "Play Console" not in as_apk.detail
    assert "Play Console" in as_bundle.detail and as_bundle.level is Level.BREAKS


# --- G8: own code under shared namespaces -------------------------------------------------------


def test_own_code_root_skips_shared_namespaces() -> None:
    m = from_tree(_manifest_tree(package="io.github.alice.notes"))
    assert m.is_own_code("io.github.alice.notes.sync.Sync")
    assert not m.is_own_code("io.github.bob.lib.Service")
    google = from_tree(_manifest_tree(package="com.google.android.apps.maps"))
    assert google.is_own_code("com.google.android.apps.maps.Nav")
    assert not google.is_own_code("com.google.android.gms.measurement.AppMeasurementService")
    assert from_tree(_manifest_tree(package="com.acme.app")).is_own_code("com.acme.core.X")


# --- G9: native code in an ABI split that wasn't given ---------------------------------------


def test_split_markers_are_read_from_the_manifest() -> None:
    m = from_tree(
        _manifest_tree(
            root_attrs={
                "isSplitRequired": _v(kind=axml.TYPE_BOOLEAN, data=1),
                "requiredSplitTypes": _v("base__abi,base__density"),
            }
        )
    )
    assert m.is_split_required and m.required_split_types == ("base__abi", "base__density")


def test_base_apk_without_its_abi_split_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "base.apk", manifest("optout"))])
    (alone,) = PageSize().run(app, ctx())
    assert alone.level is Level.OK  # nothing says the app is split
    needs_abi = _with(app, required_split_types=("base__abi",), is_split_required=True)
    (f,) = PageSize().run(needs_abi, ctx())
    assert f.level is Level.NOTE and "split_config.arm64_v8a.apk" in f.detail
    density_only = _with(app, required_split_types=("base__density",), is_split_required=True)
    assert _levels(PageSize().run(density_only, ctx())) == [Level.OK]
    with_density_split = replace(app, split_names=("config.xxhdpi", "config.en"))
    assert _levels(PageSize().run(with_density_split, ctx())) == [Level.OK]  # no native hint
    with_32bit_split = replace(app, split_names=("config.armeabi_v7a",))
    (f32,) = PageSize().run(with_32bit_split, ctx())
    assert f32.level is Level.NOTE and "split_config.arm64_v8a.apk" in f32.detail


def test_split_names_are_recorded(tmp_path: Path, ctx: Ctx) -> None:
    base = apk(tmp_path / "base.apk", manifest("optout"))
    split = apk(tmp_path / "split.apk", manifest("split"))
    app = load([base, split])
    assert app.split_names == ("config.arm64_v8a",)
    needs_abi = _with(app, required_split_types=("base__abi",))
    assert _levels(PageSize().run(needs_abi, ctx())) == [Level.OK]  # the ABI split was given


# --- G10 + C3: target API deadlines -------------------------------------------------------------


def test_other_form_factors_have_the_extension(ctx: Ctx) -> None:
    m = from_tree(
        _manifest_tree(target=_v(kind=axml.TYPE_INT_DEC, data=34),
                       features=["android.hardware.type.watch"])
    )  # fmt: skip
    assert _levels(TargetApi().run(_app(m), ctx(date(2026, 9, 15)))) == [Level.DUE]
    assert _levels(TargetApi().run(_app(m), ctx(date(2026, 11, 1)))) == [Level.DUE]
    assert _levels(TargetApi().run(_app(m), ctx(date(2026, 11, 2)))) == [Level.BLOCKER]


def test_next_target_level_is_due_before_its_deadline(ctx: Ctx) -> None:
    m = from_tree(_manifest_tree())  # targets 36; API 37 is required from August 2027
    (f,) = TargetApi().run(_app(m), ctx(date(2026, 12, 1)))
    assert f.level is Level.DUE and "API 37" in f.title and "August 2027" in f.title


def test_next_deadline_month_comes_from_the_rule_data() -> None:
    text = (Path(__file__).parents[1] / "src/readytoship/knowledge/rules.toml").read_text()
    text = text.replace("next_deadline = 2027-08-31", "next_deadline = 2027-04-30")
    context = Context(today=date(2026, 12, 1), rules=RuleBook.load(text))
    (f,) = TargetApi().run(_app(from_tree(_manifest_tree())), context)
    assert "April 2027" in f.title and "August" not in f.title + f.detail
    after = Context(today=date(2027, 5, 1), rules=RuleBook.load(text))
    assert TargetApi().run(_app(from_tree(_manifest_tree())), after)[0].level is Level.BLOCKER


def _targets(level: int) -> AndroidApp:
    return _app(from_tree(_manifest_tree(target=_v(kind=axml.TYPE_INT_DEC, data=level))))


@pytest.mark.parametrize(
    ("target", "today", "level", "words"),
    [
        # --as-of judges by the level in force that day, not by today's (API 36).
        (34, date(2023, 6, 1), Level.OK, "meets"),
        (31, date(2023, 6, 1), Level.DUE, "needs API 33"),  # API 33 from 2023-08-31
        (33, date(2024, 6, 1), Level.DUE, "needs API 34"),
        (33, date(2024, 9, 15), Level.DUE, "needs API 34"),  # extension to 2024-11-01
        (33, date(2024, 11, 2), Level.BLOCKER, "needs API 34"),
        (33, date(2026, 1, 7), Level.BLOCKER, "needs API 35"),
        (30, date(2022, 12, 1), Level.BLOCKER, "needs API 31"),
    ],
)
def test_as_of_uses_the_target_level_of_that_day(
    ctx: Ctx, target: int, today: date, level: Level, words: str
) -> None:
    (f,) = TargetApi().run(_targets(target), ctx(today))
    assert f.level is level and words in f.title, f.title


def test_as_of_before_a_deadline_names_its_date(ctx: Ctx) -> None:
    (f,) = TargetApi().run(_targets(33), ctx(date(2024, 6, 1)))
    assert f.detail == "Required from 2024-08-31. Meets the API 33 rule in force on 2024-06-01."


def test_relro_padded_past_its_load_segment_is_fine() -> None:
    """libdatastore_shared_counter.so (androidx DataStore): LLD pads GNU_RELRO to 0x6000, past
    the end of its RW LOAD (0x5428); the next LOAD starts at 0x9428, on a later 16 KB page."""
    from readytoship.android.checks.page_size import _relro_problems
    from readytoship.android.formats.elf import PT_GNU_RELRO, PT_LOAD, Elf, Segment

    segs = (
        Segment(PT_LOAD, 0, 0x0, 0x11C0, 0x11C0, 0x4000),
        Segment(PT_LOAD, 0x11C0, 0x51C0, 0x268, 0x268, 0x4000),
        Segment(PT_LOAD, 0x1428, 0x9428, 0, 1, 0x4000),
        Segment(PT_GNU_RELRO, 0x11C0, 0x51C0, 0x268, 0xE40, 1),
    )
    assert _relro_problems(Elf(True, segs), 0x4000) == []
    bss_on_same_page = segs[:2] + (Segment(PT_LOAD, 0x1428, 0x6428, 0, 1, 0x4000), segs[3])
    assert len(_relro_problems(Elf(True, bss_on_same_page), 0x4000)) == 1


def test_odd_target_strings_are_not_codenames() -> None:
    for raw, codename in (("35.0", None), ("", None), (" CinnamonBun", "CinnamonBun")):
        m = from_tree(_manifest_tree(target=_v(raw), activities=[_activity(".A", 1)]))
        assert m.target_sdk_codename == codename, raw
