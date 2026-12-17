"""Android manifest attributes and Google Play's dated rules, one group per behaviour. A
manifest is described once here and written both ways: as binary XML for an APK and as
aapt2's protobuf for an App Bundle, so each test can run on both."""

from __future__ import annotations

import struct
import time
import tracemalloc
import warnings
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from helpers import PAGE, Lib, aab, apk, bundle_config, elf, manifest, pb
from readytoship.android.checks import (
    ExportedComponents,
    ForegroundServices,
    LargeScreen,
    PageSize,
    PlayBilling,
    PlayPermissions,
    ReleaseBuild,
    TargetApi,
    WearFeature,
)
from readytoship.android.formats import arsc, axml, bundle
from readytoship.android.load import load
from readytoship.android.model import (
    RESIZE_OPT_OUT,
    AndroidApp,
    FormFactor,
    Permission,
    Service,
)
from readytoship.cli import main
from readytoship.core import UNCHECKED, Context, Finding, Level, LoadError

Ctx = Callable[..., Context]
KINDS = ("apk", "aab")
IDS = {name: res_id for res_id, name in axml.ANDROID_ATTR_IDS.items()}
NONE = 0xFFFFFFFF
BOOL = 0x7F010000  # the first bool of the resource tables built here
TRUE = (axml.TYPE_BOOLEAN, 1)
FALSE = (axml.TYPE_BOOLEAN, 0)
# Per configuration, the (dataType, data) of each bool resource.
Bools = Sequence[Sequence[tuple[int, int]]]


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


def _found(findings: Sequence[Finding]) -> dict[str, Level]:
    return {f.subject: f.level for f in findings}


def _with(app: AndroidApp, **changes: Any) -> AndroidApp:
    return replace(app, manifest=replace(app.manifest, **changes))


# --- Builders --------------------------------------------------------------------------------


@dataclass(frozen=True)
class A:
    """An attribute: its name, its resource id (0 when it has only a name) and its value."""

    name: str
    res_id: int = 0
    kind: int = axml.TYPE_STRING
    data: int = 0
    text: str | None = None


@dataclass(frozen=True)
class N:
    """An element."""

    tag: str
    attrs: tuple[A, ...] = ()
    children: tuple[N, ...] = ()


def _text(name: str, text: str) -> A:
    return A(name, IDS.get(name, 0), text=text)


def _int(name: str, value: int, kind: int = axml.TYPE_INT_DEC) -> A:
    return A(name, IDS[name], kind, value)


def _flag(name: str, value: bool) -> A:
    return A(name, IDS[name], axml.TYPE_BOOLEAN, int(value))


def _ref(name: str, res_id: int = BOOL) -> A:
    return A(name, IDS[name], axml.TYPE_REFERENCE, res_id)


def _tree(
    *children: N,
    target: int = 36,
    root: tuple[A, ...] = (),
    sdk: tuple[A, ...] = (),
    app: tuple[A, ...] = (),
    inside: tuple[N, ...] = (),
) -> N:
    """A manifest: `children` beside <application>, `inside` within it."""
    uses_sdk = N("uses-sdk", sdk or (_int("minSdkVersion", 24), _int("targetSdkVersion", target)))
    return N(
        "manifest",
        (_text("package", "com.acme.app"), *root),
        (uses_sdk, *children, N("application", app, inside)),
    )


def _permission(name: str) -> N:
    return N("uses-permission", (_text("name", f"android.permission.{name}"),))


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


def _axml(root: N) -> bytes:
    """Binary XML. Attribute names come first in the string pool, one string per (name, id),
    and the resource map gives each its id: two attributes can then share a name and differ
    in id, or share an id and differ in name."""
    keys: list[tuple[str, int]] = []
    todo = [root]
    while todo:
        node = todo.pop()
        keys += [(a.name, a.res_id) for a in node.attrs if (a.name, a.res_id) not in keys]
        todo += node.children
    strings = [name for name, _ in keys]

    def string(text: str) -> int:
        strings.append(text)
        return len(strings) - 1

    def element(node: N) -> bytes:
        attrs = b""
        for a in node.attrs:
            raw = string(a.text) if a.text is not None else NONE
            data = raw if a.kind == axml.TYPE_STRING else a.data
            name = keys.index((a.name, a.res_id))
            attrs += struct.pack("<IIIHBBI", NONE, name, raw, 8, 0, a.kind, data)
        tag = string(node.tag)
        ext = struct.pack("<IIHHHHHH", NONE, tag, 20, 20, len(node.attrs), 0, 0, 0) + attrs
        start = struct.pack("<HHIII", 0x0102, 16, 16 + len(ext), 1, NONE) + ext
        end = struct.pack("<HHIIIII", 0x0103, 16, 24, 1, NONE, NONE, tag)
        return start + b"".join(element(c) for c in node.children) + end

    body = element(root)
    ids = [res_id for _, res_id in keys]
    res_map = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(ids)) + struct.pack(f"<{len(ids)}I", *ids)
    body = _pool(strings) + res_map + body
    return struct.pack("<HHI", 0x0003, 8, 8 + len(body)) + body


def _item(kind: int, data: int) -> bytes:
    """aapt2's Item {ref=1 {id=2}, prim=7 {int_decimal=6, int_hexadecimal=7, boolean=8}}."""
    if kind == axml.TYPE_REFERENCE:
        return pb(1, pb(2, data))
    number = {axml.TYPE_INT_DEC: 6, axml.TYPE_INT_HEX: 7, axml.TYPE_BOOLEAN: 8}[kind]
    return pb(7, pb(number, data))


def _proto(root: N) -> bytes:
    """aapt2's XmlNode {element=1}; XmlElement {name=3, attribute=4, child=5};
    XmlAttribute {name=2, value=3, resource_id=5, compiled_item=6}."""

    def element(node: N) -> bytes:
        out = pb(3, node.tag.encode())
        for a in node.attrs:
            attr = pb(2, a.name.encode()) + (pb(5, a.res_id) if a.res_id else b"")
            if a.kind == axml.TYPE_STRING:
                attr += pb(3, (a.text or "").encode())
            else:
                attr += pb(6, _item(a.kind, a.data))
            out += pb(4, attr)
        return out + b"".join(pb(5, pb(1, element(c))) for c in node.children)

    return pb(1, element(root))


def _type_chunk(offsets: Sequence[int], body: bytes, sdk: int = 0) -> bytes:
    """A ResTable_type chunk of type 1, for the configuration with this sdkVersion."""
    config = struct.pack("<I", 64) + b"\0" * 20 + struct.pack("<H", sdk) + b"\0" * 38
    header_size = 20 + len(config)
    start = header_size + 4 * len(offsets)
    head = struct.pack(
        "<HHIBBHII", 0x0201, header_size, start + len(body), 1, 0, 0, len(offsets), start
    )
    return head + config + struct.pack(f"<{len(offsets)}I", *offsets) + body


def _table(type_name: str, keys: Sequence[str], chunks: bytes) -> bytes:
    """resources.arsc with package 0x7F, whose type 1 has this name."""
    type_pool, key_pool = _pool([type_name]), _pool(keys)
    header_size = 288
    name = "app".encode("utf-16-le").ljust(256, b"\0")
    size = header_size + len(type_pool) + len(key_pool) + len(chunks)
    package = struct.pack("<HHII", 0x0200, header_size, size, 0x7F) + name
    package += struct.pack("<IIIII", header_size, 0, header_size + len(type_pool), 0, 0)
    package += type_pool + key_pool + chunks
    strings = _pool([])
    return struct.pack("<HHII", 0x0002, 12, 12 + len(strings) + len(package), 1) + strings + package


def _arsc(configs: Bools) -> bytes:
    """A binary table of bools (BOOL, BOOL + 1, ...), one type chunk per configuration."""
    chunks = b""
    for sdk, config in enumerate(configs):
        entries = [
            struct.pack("<HHI", 8, 0, i) + struct.pack("<HBBI", 8, 0, kind, data)
            for i, (kind, data) in enumerate(config)
        ]
        chunks += _type_chunk([16 * i for i in range(len(entries))], b"".join(entries), sdk)
    return _table("bool", [f"b{i}" for i in range(len(configs[0]))], chunks)


def _resources_pb(configs: Bools) -> bytes:
    """The same table as aapt2's ResourceTable {package=2 {package_id=1, type=3 {type_id=1,
    name=2, entry=3 {entry_id=1, name=2, config_value=6 {config=1 {sdk_version=24},
    value=2 {item=4}}}}}}."""
    entries = b""
    for index in range(len(configs[0])):
        values = b"".join(
            pb(6, pb(1, pb(24, sdk)) + pb(2, pb(4, _item(*config[index]))))
            for sdk, config in enumerate(configs)
        )
        entries += pb(3, pb(1, pb(1, index)) + pb(2, f"b{index}".encode()) + values)
    return pb(2, pb(1, pb(1, 0x7F)) + pb(3, pb(1, pb(1, 1)) + pb(2, b"bool") + entries))


def _load(
    tmp_path: Path,
    tree: N,
    kind: str = "apk",
    bools: Bools = (),
    abis: Sequence[str] = (),
) -> AndroidApp:
    """Loads the manifest as an APK or a bundle, with a table of bools and one native library
    per ABI when given."""
    libs = {abi: elf([PAGE], is_64="64" in abi) for abi in abis}
    if kind == "aab":
        return load(
            [
                aab(
                    tmp_path / "a.aab",
                    _proto(tree),
                    libs={f"{abi}/x.so": data for abi, data in libs.items()},
                    config=bundle_config(),
                    resources_pb=_resources_pb(bools) if bools else None,
                )
            ]
        )
    return load(
        [
            apk(
                tmp_path / "a.apk",
                _axml(tree),
                tuple(Lib(f"lib/{abi}/x.so", data) for abi, data in libs.items()),
                files={"resources.arsc": _arsc(bools)} if bools else None,
            )
        ]
    )


# --- 1: attributes set through a resource reference -------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_bool_reference_is_read_from_the_resource_table(
    tmp_path: Path, ctx: Ctx, kind: str
) -> None:
    """android:debuggable="@bool/x" read as "not set": a debuggable build passed."""
    tree = _tree(app=(_ref("debuggable"), _ref("testOnly", BOOL + 1)))
    # The second bool points at the first; the same value in two configurations is one value.
    table = [[TRUE, (axml.TYPE_REFERENCE, BOOL)], [TRUE, TRUE]]
    app = _load(tmp_path, tree, kind, bools=table)
    assert app.manifest.debuggable is True and app.manifest.test_only is True
    assert app.manifest.by_reference == ()
    assert _found(ReleaseBuild().run(app, ctx())) == {
        "app": Level.BLOCKER,
        "test-only": Level.BLOCKER,
    }


@pytest.mark.parametrize("kind", KINDS)
def test_a_bool_that_differs_between_configurations_is_unknown(
    tmp_path: Path, ctx: Ctx, kind: str
) -> None:
    app = _load(tmp_path, _tree(app=(_ref("debuggable"),)), kind, bools=[[TRUE], [FALSE]])
    assert app.manifest.debuggable is None and app.manifest.by_reference == ("debuggable",)
    assert _found(ReleaseBuild().run(app, ctx())) == {"debuggable:reference": Level.NOTE}


def test_without_a_table_each_referenced_attribute_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    attrs = (_ref("debuggable"), _ref("testOnly"), _ref("usesCleartextTraffic"))
    found = _found(ReleaseBuild().run(_load(tmp_path, _tree(app=attrs)), ctx()))
    assert found == {
        "debuggable:reference": Level.NOTE,
        "testOnly:reference": Level.NOTE,
        "usesCleartextTraffic:reference": Level.NOTE,
    }
    # With a network security config, Android 7+ ignores usesCleartextTraffic.
    configured = _tree(app=(*attrs, _ref("networkSecurityConfig", 0x7F020000)))
    found = _found(ReleaseBuild().run(_load(tmp_path, configured), ctx()))
    assert "usesCleartextTraffic:reference" not in found and "debuggable:reference" in found


def test_an_unread_required_never_picks_a_lenient_form_factor(tmp_path: Path, ctx: Ctx) -> None:
    """android:required="@bool/x" on the watch feature read as required, so a phone app was
    held to the lower Wear level."""
    watch = N("uses-feature", (_text("name", "android.hardware.type.watch"), _ref("required")))
    tree = _tree(watch, target=35)  # enough for a watch, too low for a phone
    unread = _load(tmp_path, tree)
    assert unread.manifest.form_factor is FormFactor.PHONE
    assert _found(TargetApi().run(unread, ctx())) == {
        "phone": Level.BLOCKER,
        "form-factor": Level.NOTE,
    }
    required = _load(tmp_path, tree, bools=[[TRUE]])
    assert required.manifest.form_factor is FormFactor.WEAR
    assert Level.BLOCKER not in _levels(TargetApi().run(required, ctx()))
    optional = _load(tmp_path, tree, bools=[[FALSE]])
    assert optional.manifest.form_factor is FormFactor.PHONE
    assert _found(TargetApi().run(optional, ctx())) == {"phone": Level.BLOCKER}


def test_another_form_factor_feature_still_decides(tmp_path: Path) -> None:
    watch = N("uses-feature", (_text("name", "android.hardware.type.watch"), _ref("required")))
    tv = N("uses-feature", (_text("name", "android.software.leanback"),))
    m = _load(tmp_path, _tree(watch, tv)).manifest
    assert m.form_factor is FormFactor.TV and "required" not in m.by_reference


def test_a_screen_limit_set_by_reference_is_read_or_noted(tmp_path: Path, ctx: Ctx) -> None:
    main = N("activity", (_text("name", "com.acme.app.Main"), _ref("resizeableActivity")))
    tree = _tree(app=(_ref("resizeableActivity", BOOL + 1),), inside=(main,))
    unread = LargeScreen().run(_load(tmp_path, tree), ctx())
    assert _found(unread) == {
        "com.acme.app.Main:reference": Level.NOTE,
        "app:reference": Level.NOTE,
    }
    read = LargeScreen().run(_load(tmp_path, tree, bools=[[FALSE, TRUE]]), ctx())
    assert _found(read) == {"com.acme.app.Main": Level.BREAKS}


# --- 2: maxSdkVersion on <uses-permission> ----------------------------------------------------


def test_a_cap_at_or_above_the_required_level_still_requests(tmp_path: Path, ctx: Ctx) -> None:
    """READ_SMS with maxSdkVersion="10000" was left out, though every device grants it."""
    sms = "android.permission.READ_SMS"
    app = _load(tmp_path, _tree())

    def noted(cap: int | None, form: FormFactor = FormFactor.PHONE) -> bool:
        changed = _with(app, permissions=(Permission(sms, max_sdk=cap),), form_factor=form)
        return f"sms-call-log:{sms}" in _found(PlayPermissions().run(changed, ctx()))

    assert noted(None) and noted(10000) and noted(36)
    assert not noted(35)  # granted only below the level phones must target
    assert noted(35, FormFactor.WEAR)  # Wear apps must target 35


def test_a_capped_foreground_service_permission(tmp_path: Path, ctx: Ctx) -> None:
    app = _load(tmp_path, _tree())
    service = Service("com.acme.app.Sync", ("dataSync",))

    def breaks(cap: int | None) -> bool:
        permissions = (
            Permission("android.permission.FOREGROUND_SERVICE"),
            Permission("android.permission.FOREGROUND_SERVICE_DATA_SYNC", max_sdk=cap),
        )
        changed = _with(app, permissions=permissions, services=(service,))
        return Level.BREAKS in _levels(ForegroundServices().run(changed, ctx()))

    assert not breaks(None) and not breaks(10000)
    assert breaks(33)


# --- 3: Google Play permission rules that were missing ----------------------------------------


@pytest.mark.parametrize(
    ("permission", "rule", "from_target", "dated"),
    [
        ("ACCESS_FINE_LOCATION", "precise-location", 0, "From 2027-01-27"),
        ("READ_CONTACTS", "contacts", 37, "From 2027-01-27"),
        ("MANAGE_CONTACTS", "manage-contacts", 0, "From 2027-08-25"),
        ("ACCESS_LOCAL_NETWORK", "local-network", 37, "From 2027-08-25"),
        ("BODY_SENSORS", "health", 0, "body sensor"),
        ("BODY_SENSORS_BACKGROUND", "health", 0, "body sensor"),
    ],
)
def test_play_permission_rules_added(
    tmp_path: Path, ctx: Ctx, permission: str, rule: str, from_target: int, dated: str
) -> None:
    subject = f"{rule}:android.permission.{permission}"
    (finding,) = PlayPermissions().run(
        _load(tmp_path, _tree(_permission(permission), target=37)), ctx()
    )
    assert (finding.subject, finding.level) == (subject, Level.NOTE)
    assert dated in finding.detail  # a rule that starts later says when
    assert finding.source.startswith("https://support.google.com/googleplay/android-developer/")
    below = _load(tmp_path, _tree(_permission(permission), target=36))
    assert (subject in _found(PlayPermissions().run(below, ctx()))) is (from_target <= 36)


def test_a_permission_play_refuses_outright_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    """Play Console refused sierra-auto 0.1.110 for it, with no declaration to fill in."""
    name = "UPDATE_PACKAGES_WITHOUT_USER_ACTION"
    (finding,) = PlayPermissions().run(_load(tmp_path, _tree(_permission(name), target=35)), ctx())
    assert finding.subject == f"silent-updates:android.permission.{name}"
    assert finding.level is Level.BLOCKER and "cannot use the permission" in finding.detail


# --- 4: Google Play's large-screen dates ------------------------------------------------------


def test_play_large_screen_dates_are_dates(ctx: Ctx) -> None:
    rule = ctx().rule("android.large_screen")
    assert rule["play_adaptive_since"] == date(2027, 4, 30)
    assert rule["play_games_since"] == date(2027, 8, 31)


@pytest.mark.parametrize(
    ("today", "starts"),
    [
        (date(2026, 12, 3), "From April 2027 (Google gave the month, not the day), Google Play"),
        (date(2027, 4, 30), "From April 2027 (Google gave the month, not the day), Google Play"),
        (date(2027, 5, 1), "Since April 2027, Google Play"),
        (date(2029, 1, 1), "Since April 2027, Google Play"),
    ],
)
def test_a_kept_limit_is_due_before_plays_date_and_after(
    tmp_path: Path, ctx: Ctx, today: date, starts: str
) -> None:
    """The month was free text, so the requirement never showed as dated, and it still read
    "from April 2027" after April 2027."""
    app = load([apk(tmp_path / "a.apk", manifest("limits"))])  # targets below 36
    findings = LargeScreen().run(app, ctx(today))
    assert set(_levels(findings)) == {Level.DUE}
    assert all(starts in f.detail for f in findings)
    explained = "stays due rather than a blocker"
    assert all((explained in f.detail) is starts.startswith("Since") for f in findings)
    assert {f.source for f in findings} == {ctx().rule("android.large_screen")["play_source"]}


@pytest.mark.parametrize(
    ("target", "opted", "level"),
    [
        (35, False, Level.DUE),
        (36, True, Level.DUE),
        (36, False, Level.BREAKS),  # Android ignores the limit: the screen fills the display
        (37, True, Level.BREAKS),
    ],
)
def test_only_a_limit_android_still_keeps_is_due(
    tmp_path: Path, ctx: Ctx, target: int, opted: bool, level: Level
) -> None:
    opt_out = N("property", (_text("name", RESIZE_OPT_OUT), _flag("value", True)))
    attrs = (_text("name", "com.acme.app.Main"), _int("screenOrientation", 1))
    tree = _tree(target=target, inside=(N("activity", attrs, (opt_out,) if opted else ()),))
    (finding,) = LargeScreen().run(_load(tmp_path, tree), ctx(date(2028, 1, 1)))
    assert finding.level is level  # never a blocker, also after Play's date
    assert ("the manifest can't confirm it" in finding.detail) is (level is Level.DUE)


def test_games_keep_their_exception_and_their_own_date(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "a.apk", manifest("game"))])
    (finding,) = LargeScreen().run(app, ctx())
    assert finding.level is Level.NOTE and "From August 2027" in finding.detail
    assert finding.source == ctx().rule("android.large_screen")["play_games_source"]
    (later,) = LargeScreen().run(app, ctx(date(2027, 9, 1)))
    assert later.level is Level.NOTE and "Since August 2027" in later.detail


# --- 5: splits and 64-bit code ----------------------------------------------------------------


def test_a_base_that_needs_splits_given_alone_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """Older bundletool sets isSplitRequired without naming the split types; a base with no
    native code of its own passed as "no native libraries"."""
    app = _load(tmp_path, _tree(root=(_flag("isSplitRequired", True),)))
    (finding,) = PageSize().run(app, ctx())
    assert finding.level is Level.NOTE and "split" in finding.title
    (whole,) = PageSize().run(_load(tmp_path, _tree()), ctx())
    assert whole.level is Level.OK


@pytest.mark.parametrize("kind", KINDS)
def test_32_bit_code_without_its_64_bit_pair_is_a_blocker(
    tmp_path: Path, ctx: Ctx, kind: str
) -> None:
    app = _load(tmp_path, _tree(), kind, abis=("armeabi-v7a", "x86", "x86_64"))
    (finding,) = (f for f in PageSize().run(app, ctx()) if f.subject == "64-bit")
    assert finding.level is Level.BLOCKER
    assert finding.title.endswith(": armeabi-v7a (needs arm64-v8a).")
    only_x86 = _load(tmp_path, _tree(), kind, abis=("x86",))
    (finding,) = PageSize().run(only_x86, ctx())
    assert finding.level is Level.BLOCKER and "x86 (needs x86_64)" in finding.title
    paired = _load(tmp_path, _tree(), kind, abis=("armeabi-v7a", "arm64-v8a", "x86", "x86_64"))
    assert "64-bit" not in _found(PageSize().run(paired, ctx()))


@pytest.mark.parametrize(
    "changes",
    [
        {"form_factor": FormFactor.AUTOMOTIVE},
        {"is_split_required": True},
        {"required_split_types": ("base__abi",)},
    ],
)
def test_the_64_bit_rule_is_a_note_where_it_may_not_hold(
    tmp_path: Path, ctx: Ctx, changes: dict[str, Any]
) -> None:
    """A form factor without a published date, or a base whose
    64-bit code may be in a split that wasn't given."""
    app = _with(_load(tmp_path, _tree(), abis=("armeabi-v7a",)), **changes)
    assert _levels(PageSize().run(app, ctx())) == [Level.NOTE]


TV_AND_WEAR = [(FormFactor.TV, date(2026, 8, 1)), (FormFactor.WEAR, date(2026, 9, 15))]


@pytest.mark.parametrize(("form", "since"), TV_AND_WEAR)
def test_tv_and_wear_need_64_bit_and_16_kb_from_their_own_dates(
    tmp_path: Path, ctx: Ctx, form: FormFactor, since: date
) -> None:
    """Google Play refuses them already; both were a note or "due in 2027", and exit 0."""
    only_32 = _with(_load(tmp_path, _tree(), "aab", abis=("armeabi-v7a",)), form_factor=form)
    unaligned = load([aab(tmp_path / "u.aab", _proto(_tree()), {"arm64-v8a/x.so": elf([4096])})])
    unaligned = _with(unaligned, form_factor=form)
    for app, subject in ((only_32, "64-bit"), (unaligned, "lib/arm64-v8a/x.so")):
        for today, level in ((since - timedelta(days=1), Level.DUE), (since, Level.BLOCKER)):
            found = {f.subject.removeprefix("base/"): f for f in PageSize().run(app, ctx(today))}
            assert found[subject].level is level
            assert str(since) in found[subject].detail or level is Level.BLOCKER
            # A first submission doesn't move a form factor's own date.
            new = {f.subject: f.level for f in PageSize().run(app, ctx(today, new_app=True))}
            assert set(new.values()) == {level}
            assert found[subject].source.endswith("/17492799")


def test_a_new_app_needs_16_kb_support_today(tmp_path: Path, ctx: Ctx) -> None:
    """Only updates got until February 2027."""
    path = aab(tmp_path / "a.aab", _proto(_tree()), {"arm64-v8a/x.so": elf([4096])})
    for new_app, level in ((False, Level.DUE), (True, Level.BLOCKER)):
        for f in PageSize().run(load([path]), ctx(new_app=new_app)):
            assert f.level is level
    below = aab(tmp_path / "b.aab", _proto(_tree(target=34)), {"arm64-v8a/x.so": elf([4096])})
    found = PageSize().run(load([below]), ctx(new_app=True))
    assert Level.BLOCKER not in _levels(found)
    assert "For apps that target API 35 or higher, Google Play" in found[0].detail


def test_the_oldest_arm_abi_needs_its_64_bit_version_too(tmp_path: Path, ctx: Ctx) -> None:
    app = _load(tmp_path, _tree(), "aab", abis=("armeabi",))
    assert _found(PageSize().run(app, ctx())) == {"64-bit": Level.BLOCKER}


def test_an_attribute_outside_the_android_namespace_does_nothing(tmp_path: Path, ctx: Ctx) -> None:
    """Android finds these by resource id, so a plain debuggable="true" isn't one."""
    plain = A("debuggable", 0, axml.TYPE_BOOLEAN, 1)
    assert _load(tmp_path, _tree(app=(plain,))).manifest.debuggable is None
    assert _load(tmp_path, _tree(app=(_flag("debuggable", True),))).manifest.debuggable is True


@pytest.mark.parametrize("kind", KINDS)
def test_a_screen_declared_twice_is_reported_once(tmp_path: Path, ctx: Ctx, kind: str) -> None:
    """Found in a published app: the whole check failed, with exit code 3. Android keeps the
    last declaration."""
    free = N("activity", (_text("name", "com.acme.app.Main"),))
    locked = N("activity", (_text("name", "com.acme.app.Main"), _int("screenOrientation", 1)))
    app = _load(tmp_path, _tree(inside=(free, locked)), kind)
    assert _found(LargeScreen().run(app, ctx())).keys() == {"com.acme.app.Main"}
    assert len(app.manifest.activities) == 1


def test_many_permissions_are_looked_up_quickly(tmp_path: Path) -> None:
    """Each lookup walked the whole list: 16,000 permissions took 25 seconds."""
    many = tuple(Permission(f"p{i}", max_sdk=20 if i % 2 else None) for i in range(20_000))
    m = _with(_load(tmp_path, _tree()), permissions=(*many, Permission("p1", 40))).manifest
    start = time.monotonic()
    assert sum(m.requests(p.name, 36) for p in many) == 10_001  # p1 is also there up to 40
    assert time.monotonic() - start < 2


def test_the_64_bit_pair_may_be_in_a_split_that_was_not_given(tmp_path: Path, ctx: Ctx) -> None:
    app = _load(tmp_path, _tree(), abis=("armeabi-v7a",))
    with_split = replace(app, files=(*app.files, tmp_path / "split.apk"))
    (note,) = [f for f in PageSize().run(with_split, ctx()) if f.subject == "64-bit"]
    assert note.level is Level.NOTE and UNCHECKED in note.tags


@pytest.mark.parametrize(("max_sdk", "level"), [(27, Level.NOTE), (28, Level.BLOCKER)])
def test_an_apk_not_delivered_to_android_9_is_exempt(
    tmp_path: Path, ctx: Ctx, max_sdk: int, level: Level
) -> None:
    sdk = (_int("targetSdkVersion", 36), _int("maxSdkVersion", max_sdk))
    app = _load(tmp_path, _tree(sdk=sdk), abis=("armeabi-v7a",))
    assert app.manifest.max_sdk == max_sdk
    assert _found(PageSize().run(app, ctx()))["64-bit"] is level


# --- 6: smaller findings ----------------------------------------------------------------------


def test_tv_has_no_extension(tmp_path: Path, ctx: Ctx) -> None:
    """Google's page gives TV apps no extension for new releases; the rule data had one, so a
    TV app below the level showed as due until November 1."""
    rule = ctx().rule("android.target_api")
    assert "extension_until" not in rule["tv"] and "extension_until" in rule["phone"]
    tv = N("uses-feature", (_text("name", "android.software.leanback"),))
    app = _load(tmp_path, _tree(tv, target=33))
    (finding,) = TargetApi().run(app, ctx(date(2026, 9, 15)))
    assert finding.level is Level.BLOCKER
    assert "extension" not in f"{finding.title} {finding.detail} {finding.fix}"


@pytest.mark.parametrize(
    ("today", "says"),
    [
        (date(2026, 11, 1), "unless you asked Google for an extension"),
        (date(2026, 11, 2), "extensions ended"),
    ],
)
def test_the_extension_window_is_a_blocker_that_names_it(
    tmp_path: Path, ctx: Ctx, today: date, says: str
) -> None:
    """Apps refused in September 2026 had no extension: a build can't show one, so the
    finding is a blocker from the deadline and says that an extension would delay it."""
    app = _load(tmp_path, _tree(target=35))
    (f,) = TargetApi().run(app, ctx(today))
    assert f.level is Level.BLOCKER and says in f.detail


@pytest.mark.parametrize("kind", KINDS)
def test_an_unknown_foreground_service_type_is_a_note(tmp_path: Path, ctx: Ctx, kind: str) -> None:
    """A type bit with no name was dropped, so the service passed as if it had no such type."""

    def service(name: str, types: int) -> N:
        attrs = (_text("name", name), _int("foregroundServiceType", types, axml.TYPE_INT_HEX))
        return N("service", attrs)

    tree = _tree(
        _permission("FOREGROUND_SERVICE"),
        _permission("FOREGROUND_SERVICE_DATA_SYNC"),
        inside=(service("com.acme.app.Sync", 0x1001), service("com.acme.app.New", 0x1000)),
    )
    app = _load(tmp_path, tree, kind)
    sync, new = app.manifest.services
    assert (sync.foreground_types, sync.unknown_types) == (("dataSync",), 0x1000)
    assert (new.foreground_types, new.unknown_types) == ((), 0x1000)
    findings = {f.subject: f for f in ForegroundServices().run(app, ctx())}
    for name in ("com.acme.app.Sync", "com.acme.app.New"):
        note = findings[f"{name}:type-unknown"]
        assert note.level is Level.NOTE and "0x1000" in note.title
    assert "play-declaration:dataSync" in findings  # the known type is still checked


@pytest.mark.parametrize("kind", KINDS)
def test_a_test_only_build_is_a_blocker(tmp_path: Path, ctx: Ctx, kind: str) -> None:
    app = _load(tmp_path, _tree(app=(_flag("testOnly", True),)), kind)
    (finding,) = ReleaseBuild().run(app, ctx())
    assert (finding.subject, finding.level) == ("test-only", Level.BLOCKER)
    assert finding.source.endswith("application-element")
    released = _load(tmp_path, _tree(app=(_flag("testOnly", False),)), kind)
    assert _levels(ReleaseBuild().run(released, ctx())) == [Level.OK]


def test_the_large_screen_doc_names_the_smallest_width() -> None:
    """Android ignores the limits by the display's smallest width, not its width."""
    doc = LargeScreen.info.doc
    assert doc is not None and "smallest width of 600dp or more" in doc.why


# --- 7: attributes are found by resource id ---------------------------------------------------

REAL = _int("targetSdkVersion", 23)
# The name alone, as an attribute of another namespace has it: Android doesn't read it.
DECOY = A("targetSdkVersion", 0, axml.TYPE_INT_DEC, 36)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "attrs",
    [(DECOY, REAL), (REAL, DECOY), (REAL, _int("targetSdkVersion", 36))],
    ids=["decoy-first", "decoy-last", "repeated"],
)
def test_the_attribute_android_reads_is_the_first_with_the_id(
    tmp_path: Path, ctx: Ctx, kind: str, attrs: tuple[A, ...]
) -> None:
    """The last attribute of a name won, so foo:targetSdkVersion="36" after the real one hid
    a target of 23."""
    app = _load(tmp_path, _tree(sdk=attrs), kind)
    assert app.manifest.target_sdk == 23
    assert Level.BLOCKER in _levels(TargetApi().run(app, ctx()))


@pytest.mark.parametrize("kind", KINDS)
def test_the_id_decides_what_an_attribute_is(tmp_path: Path, kind: str) -> None:
    # Named minSdkVersion, with targetSdkVersion's id: Android reads it as the target.
    mislabelled = A("minSdkVersion", IDS["targetSdkVersion"], axml.TYPE_INT_DEC, 23)
    m = _load(tmp_path, _tree(sdk=(mislabelled, _int("minSdkVersion", 21))), kind).manifest
    assert (m.min_sdk, m.target_sdk) == (21, 23)
    assert m.package == "com.acme.app"  # an attribute without an id keeps its name


def test_a_name_never_replaces_an_attribute_found_by_id() -> None:
    def value(n: int) -> axml.Value:
        return axml.Value(axml.TYPE_INT_DEC, n, None)

    element = axml.Element("uses-sdk")
    target = IDS["targetSdkVersion"]
    found = [(0, "targetSdkVersion", value(1)), (target, "", value(2)), (target, "x", value(3))]
    axml.set_attrs(element, [*found, (0, "split", value(4)), (0, "split", value(5))])
    assert {name: v.data for name, v in element.attrs.items()} == {
        "targetSdkVersion": 2,
        "split": 4,
    }


# --- 8: resource table entries are bounded ----------------------------------------------------


def _shared_styles(chunks: int, entries: int) -> bytes:
    """A table whose style entries all point at one shared style: `entries` per type chunk,
    in `chunks` configurations."""
    style = struct.pack("<HHIII", 16, 1, 0, 0, 1)
    style += struct.pack("<IHBBI", axml.ATTR_EDGE_TO_EDGE_OPT_OUT, 8, 0, axml.TYPE_BOOLEAN, 1)
    body = b"".join(_type_chunk([0] * entries, style, sdk) for sdk in range(chunks))
    return _table("style", ["s"], body)


def _peak(data: bytes) -> int:
    """Peak memory of reading a table, in bytes; a refused table counts too."""
    tracemalloc.start()
    try:
        arsc.read_styles(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    except arsc.ArscError:
        pass
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return peak


def test_a_table_past_the_entry_budget_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offsets can repeat, so a small table could claim millions of entries that share one
    style, each kept as its own object: 3 MB of input cost hundreds of MB."""
    assert arsc.MAX_ENTRIES <= 100_000  # about 65 MB at most; real tables keep under 2,000
    monkeypatch.setattr(arsc, "MAX_ENTRIES", 2000)
    at_limit = _shared_styles(1, 2000)
    assert len(arsc.read_styles(at_limit, axml.ATTR_EDGE_TO_EDGE_OPT_OUT).styles) == 2000
    crafted = _shared_styles(40, 2000)
    with pytest.raises(arsc.ArscError, match="more than 2000 style and bool entries"):
        arsc.read_styles(crafted, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    # Refused before the entries past the budget are read: 40 times the entries cost no more.
    assert _peak(crafted) < 2 * _peak(at_limit)


def test_a_type_cannot_claim_more_entries_than_an_id_holds() -> None:
    with pytest.raises(arsc.ArscError, match="claims 65537 entries"):
        arsc.read_styles(_shared_styles(1, 0x10001), axml.ATTR_EDGE_TO_EDGE_OPT_OUT)


def test_a_bundle_table_has_the_same_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(arsc, "MAX_ENTRIES", 50)
    attr = axml.ATTR_EDGE_TO_EDGE_OPT_OUT
    assert len(bundle.read_styles(_resources_pb([[TRUE] * 50]), attr).bools) == 50
    with pytest.raises(bundle.ProtoError, match="more than 50 style and bool entries"):
        bundle.read_styles(_resources_pb([[TRUE] * 26, [TRUE] * 26]), attr)


def test_an_unreadable_table_leaves_references_unknown(
    tmp_path: Path, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arsc, "MAX_ENTRIES", 1)
    app = _load(tmp_path, _tree(app=(_ref("debuggable"),)), bools=[[TRUE, TRUE]])
    assert _found(ReleaseBuild().run(app, ctx())) == {"debuggable:reference": Level.NOTE}


# --- 9: an archive entry that is there twice --------------------------------------------------


def _zip(path: Path, entries: Sequence[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, "w") as zf, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns about a repeated name, then writes it
        for name, data in entries:
            zf.writestr(name, data)
    return path


@pytest.mark.parametrize(
    "name", ["AndroidManifest.xml", "resources.arsc", "lib/arm64-v8a/x.so", "res/xml/paths.xml"]
)
def test_an_apk_with_a_repeated_entry_is_refused(tmp_path: Path, name: str) -> None:
    """Python's zipfile reads the last entry of a name; Android may read another, so a clean
    manifest could stand in front of the one that is installed."""
    entries = [("AndroidManifest.xml", _axml(_tree())), (name, _axml(_tree(target=23)))]
    if name != "AndroidManifest.xml":
        entries.append((name, _axml(_tree())))
    with pytest.raises(LoadError, match=f"{name} is in the archive more than once"):
        load([_zip(tmp_path / "a.apk", entries)])


def test_a_bundle_with_a_repeated_entry_is_refused(tmp_path: Path) -> None:
    name = "base/manifest/AndroidManifest.xml"
    entries = [(name, _proto(_tree(target=23))), (name, _proto(_tree()))]
    with pytest.raises(LoadError, match=f"{name} is in the archive more than once"):
        load([_zip(tmp_path / "a.aab", entries)])


def test_a_repeated_entry_the_loader_never_reads_is_fine(tmp_path: Path) -> None:
    entries = [
        ("AndroidManifest.xml", _axml(_tree())),
        ("assets/a.txt", b"1"),
        ("assets/a.txt", b"2"),
    ]
    assert load([_zip(tmp_path / "a.apk", entries)]).manifest.target_sdk == 36


# --- Intent filters and android:exported ------------------------------------------------------


def _component(tag: str, name: str, *attrs: A, filtered: bool = True) -> N:
    action = N("action", (_text("name", "com.acme.GO"),))
    inner = (N("intent-filter", (), (action,)),) if filtered else ()
    return N(tag, (_text("name", name), *attrs), inner)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("tag", ["activity", "activity-alias", "service", "receiver"])
def test_an_intent_filter_without_exported_is_a_blocker(
    tmp_path: Path, ctx: Ctx, kind: str, tag: str
) -> None:
    inside = (
        _component(tag, ".Open"),
        _component(tag, ".Set", _flag("exported", False)),
        _component(tag, ".Reference", _ref("exported")),  # set, though its value isn't known
        _component(tag, ".Quiet", filtered=False),
    )
    (f,) = ExportedComponents().run(_load(tmp_path, _tree(inside=inside), kind), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, "com.acme.app.Open")
    assert f.title.startswith(f"<{tag}> com.acme.app.Open ")
    assert "your manifest" not in f.fix


def test_a_library_component_without_exported_says_so(tmp_path: Path, ctx: Ctx) -> None:
    tree = _tree(inside=(_component("receiver", "com.push.sdk.Boot"),))
    (f,) = ExportedComponents().run(_load(tmp_path, tree), ctx())
    assert f.level is Level.BLOCKER and "comes from a library" in f.fix


@pytest.mark.parametrize("kind", KINDS)
def test_components_that_share_a_name_are_one_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    """Two findings with one subject made the report incomplete (exit 3)."""
    inside = (
        _component("activity", ".X"),
        _component("receiver", ".X"),
        _component("receiver", ".X"),
        N("receiver", (_ref("name"),), (N("intent-filter", (), (N("action"),)),)),
        N("receiver", (_ref("name"),), (N("intent-filter", (), (N("action"),)),)),
    )
    _load(tmp_path, _tree(inside=inside), kind)
    path = str(tmp_path / f"a.{kind}")
    assert main(["check", path, "--only", "exported-components"]) == 1
    out = capsys.readouterr().out
    assert "<activity> and <receiver> com.acme.app.X has" in out and "ERROR" not in out


def test_android_ignores_a_filter_without_an_action_except_on_a_service(
    tmp_path: Path, ctx: Ctx
) -> None:
    empty = (N("intent-filter"),)
    inside = tuple(
        N(tag, (_text("name", f".{tag}"),), empty) for tag in ("activity", "receiver", "service")
    )
    (f,) = ExportedComponents().run(_load(tmp_path, _tree(inside=inside)), ctx())
    assert f.subject == "com.acme.app.service"


def test_exported_is_optional_below_api_31(tmp_path: Path, ctx: Ctx) -> None:
    tree = _tree(target=30, inside=(_component("receiver", ".Boot"),))
    (f,) = ExportedComponents().run(_load(tmp_path, tree), ctx())
    assert f.level is Level.OK and "below 31" in f.title


# --- Play Billing Library ---------------------------------------------------------------------

BILLING = N("uses-permission", (_text("name", "com.android.vending.BILLING"),))


# What the library's own manifest adds since 5.1.0 besides the version entry.
BIND_QUERY = N(
    "queries",
    (),
    (
        N(
            "intent",
            (),
            (
                N(
                    "action",
                    (_text("name", "com.android.vending.billing.InAppBillingService.BIND"),),
                ),
            ),
        ),
    ),
)


def _billing(*value: A, permission: bool = True, merged: bool = True) -> N:
    """A manifest with the library's manifest merged, or with only a hand-written entry."""
    name = _text("name", "com.google.android.play.billingclient.version")
    inside = (N("meta-data", (name, *value)),) if value else ()
    beside = ((BILLING,) if permission else ()) + ((BIND_QUERY,) if merged else ())
    return _tree(*beside, inside=inside)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("version", "today", "level"),
    [
        ("7.1.1", date(2026, 8, 30), Level.DUE),
        ("7.1.1", date(2026, 9, 6), Level.BLOCKER),  # refused without an extension
        ("7.1.1", date(2026, 11, 1), Level.BLOCKER),  # the last day of the extension
        ("7.1.1", date(2026, 11, 2), Level.BLOCKER),
        ("6.0.1", date(2026, 12, 15), Level.BLOCKER),
        ("8.0.0", date(2026, 12, 15), Level.DUE),
        ("8.3.0", date(2027, 8, 30), Level.DUE),
        ("8.3.0", date(2027, 11, 1), Level.BLOCKER),
        ("8.3.0", date(2027, 11, 2), Level.BLOCKER),
        (" v7.1.1", date(2026, 12, 15), Level.BLOCKER),
        ("9.0.0", date(2026, 12, 15), Level.OK),
        ("10.2.0", date(2027, 12, 1), Level.OK),
    ],
)
def test_each_billing_version_has_its_deadline(
    tmp_path: Path, ctx: Ctx, kind: str, version: str, today: date, level: Level
) -> None:
    app = _load(tmp_path, _billing(_text("value", version)), kind)
    (f,) = PlayBilling().run(app, ctx(today))
    assert f.level is level and version in f.title


@pytest.mark.parametrize(
    ("version", "today", "level", "says"),
    [
        ("6.0.1", date(2024, 7, 17), Level.OK, "Uses Play Billing Library 6.0.1."),
        ("5.2.1", date(2024, 7, 17), Level.DUE, "needs version 6 or later from 2024-08-31"),
        ("5.2.1", date(2024, 11, 2), Level.BLOCKER, "needs version 6 or later."),
        ("6.0.1", date(2025, 6, 1), Level.DUE, "needs version 7 or later from 2025-08-31"),
        ("6.0.1", date(2025, 12, 1), Level.BLOCKER, "needs version 7 or later."),
        ("7.1.1", date(2025, 12, 1), Level.DUE, "needs version 8 or later from 2026-08-31"),
    ],
)
def test_as_of_uses_the_billing_version_of_that_day(
    tmp_path: Path, ctx: Ctx, version: str, today: date, level: Level, says: str
) -> None:
    (f,) = PlayBilling().run(_load(tmp_path, _billing(_text("value", version))), ctx(today))
    assert f.level is level and says in f.title, f.title


@pytest.mark.parametrize(
    ("version", "flagged"), [("6.0.1", True), ("5.1.0", True), ("5.0.0", False)]
)
def test_a_hand_written_billing_version_is_read_as_aidl(
    tmp_path: Path, ctx: Ctx, version: str, flagged: bool
) -> None:
    """Google Play refused a bundle that recorded 6.0.1 but hadn't merged the library's
    manifest, as "Play Billing Library version AIDL" (2024-07-17)."""
    app = _load(tmp_path, _billing(_text("value", version), merged=False))
    (f,) = PlayBilling().run(app, ctx(date(2024, 7, 17)))
    assert ("AIDL" in f.title) is flagged
    if flagged:
        assert f.level is Level.BLOCKER and "InAppBillingService.BIND" in f.detail


def test_billing_is_judged_only_in_apps_that_ask_for_it(tmp_path: Path, ctx: Ctx) -> None:
    app = _load(tmp_path, _billing(_text("value", "5.0.0"), permission=False))
    (f,) = PlayBilling().run(app, ctx())
    assert f.level is Level.OK


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ((), "doesn't record"),
        ((_ref("value"),), "doesn't record"),
        ((_text("value", "latest"),), "records the Play Billing Library version as 'latest'"),
    ],
)
def test_a_billing_version_that_cannot_be_read_is_a_note(
    tmp_path: Path, ctx: Ctx, value: tuple[A, ...], says: str
) -> None:
    (f,) = PlayBilling().run(_load(tmp_path, _billing(*value)), ctx())
    assert f.level is Level.NOTE and says in f.title and UNCHECKED in f.tags


def test_the_oldest_billing_version_of_all_modules_decides(tmp_path: Path, ctx: Ctx) -> None:
    app = _with(_load(tmp_path, _billing()), billing_versions=("", "9.0.0", "7.1.1", "10.0"))
    (f,) = PlayBilling().run(app, ctx(date(2026, 12, 15)))
    assert f.level is Level.BLOCKER and "Library 7.1.1;" in f.title


def test_a_billing_permission_for_old_devices_only_does_not_count(tmp_path: Path, ctx: Ctx) -> None:
    app = _load(tmp_path, _billing(_text("value", "6.0.0")))
    app = _with(app, permissions=(Permission("com.android.vending.BILLING", 22),))
    (f,) = PlayBilling().run(app, ctx())
    assert f.level is Level.OK


def test_a_billing_version_stored_as_a_number(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = PlayBilling().run(_load(tmp_path, _billing(_int("value", 7))), ctx(date(2026, 12, 1)))
    assert f.level is Level.BLOCKER and "Library 7;" in f.title


# --- The watch feature -----------------------------------------------------------------------

WATCH = N("uses-feature", (_text("name", "android.hardware.type.watch"),))
LAUNCHER = N(
    "activity",
    (_text("name", "com.acme.app.Main"),),
    (
        N(
            "intent-filter",
            (),
            (
                N("action", (_text("name", "android.intent.action.MAIN"),)),
                N("category", (_text("name", "android.intent.category.LAUNCHER"),)),
            ),
        ),
    ),
)


def _meta(name: str, value: str) -> N:
    return N("meta-data", (_text("name", name), _text("value", value)))


def _library(name: str) -> N:
    return N("uses-library", (_text("name", name), _flag("required", False)))


@pytest.mark.parametrize("kind", KINDS)
def test_a_phone_app_with_the_watch_feature_is_a_blocker(
    tmp_path: Path, ctx: Ctx, kind: str
) -> None:
    """The daccord case: a phone bundle with the watch feature, refused on the phone track."""
    app = _load(tmp_path, _tree(WATCH, inside=(LAUNCHER,)), kind)
    assert app.manifest.form_factor is FormFactor.WEAR and app.manifest.wear_markers == ()
    (finding,) = WearFeature().run(app, ctx())
    assert finding.level is Level.BLOCKER
    assert (
        finding.source == "https://support.google.com/googleplay/android-developer/answer/13295490"
    )
    assert [e.detail for e in finding.evidence] == [
        "uses-feature android.hardware.type.watch",
        "launcher activity com.acme.app.Main",
    ]


@pytest.mark.parametrize(
    "marker",
    [
        _meta("com.google.android.wearable.standalone", "true"),
        _meta("com.google.android.wearable.standalone", "false"),
        _library("com.google.android.wearable"),
        _library("wear-sdk"),
    ],
)
@pytest.mark.parametrize("kind", KINDS)
def test_a_wear_app_is_ok(tmp_path: Path, ctx: Ctx, kind: str, marker: N) -> None:
    app = _load(tmp_path, _tree(WATCH, inside=(LAUNCHER, marker)), kind)
    assert len(app.manifest.wear_markers) == 1
    assert _levels(WearFeature().run(app, ctx())) == [Level.OK]


def test_an_optional_or_missing_watch_feature_is_ok(tmp_path: Path, ctx: Ctx) -> None:
    optional = N(
        "uses-feature", (_text("name", "android.hardware.type.watch"), _flag("required", False))
    )
    for tree in (_tree(optional, inside=(LAUNCHER,)), _tree(inside=(LAUNCHER,))):
        assert _levels(WearFeature().run(_load(tmp_path, tree), ctx())) == [Level.OK]
    # Required through a reference readytoship can't resolve: judged a phone app, not flagged.
    unread = N("uses-feature", (_text("name", "android.hardware.type.watch"), _ref("required")))
    assert _levels(WearFeature().run(_load(tmp_path, _tree(unread)), ctx())) == [Level.OK]
