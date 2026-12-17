from __future__ import annotations

import zipfile
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from helpers import PAGE, Lib, aab, apk, bundle_config, elf, fixture, manifest
from readytoship.android.checks import (
    EdgeToEdge,
    ForegroundServices,
    LargeScreen,
    PageSize,
    PlayPermissions,
    TargetApi,
)
from readytoship.android.checks.foreground_services import type_permission
from readytoship.android.checks.large_screen import OPT_OUT
from readytoship.android.formats import arsc, axml, bundle, protobuf
from readytoship.android.formats import elf as elf_mod
from readytoship.android.load import _with_features, load
from readytoship.android.manifest import from_tree
from readytoship.android.model import AndroidApp, FormFactor, PageAlignment, Permission, Service
from readytoship.core import Context, Finding, Level, LoadError

Ctx = Callable[..., Context]
BEFORE_16KB = date(2026, 12, 1)
AFTER_16KB = date(2027, 2, 1)


def _apk(tmp_path: Path, name: str, *libs: Lib) -> AndroidApp:
    return load([apk(tmp_path / f"{name}.apk", manifest(name), libs)])


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


# --- Formats: binary XML and protobuf XML give the same manifest --------------------------


def test_manifest_from_binary_xml() -> None:
    m = from_tree(axml.parse(manifest("limits")))
    assert (m.package, m.min_sdk, m.target_sdk, m.split) == ("com.example.limits", 24, 35, None)
    by_name = {a.name.rsplit(".", 1)[1]: a for a in m.activities}
    assert set(by_name) == {"Main", "Fixed", "Ratio", "Sensor", "Free"}
    assert by_name["Main"].is_launcher and by_name["Main"].orientation == "portrait"
    assert by_name["Fixed"].resizeable is False
    assert (by_name["Ratio"].min_aspect, by_name["Ratio"].max_aspect) == pytest.approx((1.5, 2.4))
    assert by_name["Free"].restrictions == ()


def test_protobuf_manifest_reads_the_same_as_binary() -> None:
    assert from_tree(bundle.read_xml(fixture("limits.pb"))) == from_tree(
        axml.parse(manifest("limits"))
    )
    themed = from_tree(bundle.read_xml(fixture("themed-manifest.pb")))
    assert themed == from_tree(axml.parse(fixture("themed.axml")))
    assert themed.version_name == "2.0" and themed.app_theme is not None


def test_form_factor_from_uses_feature() -> None:
    assert from_tree(axml.parse(manifest("wear"))).form_factor is FormFactor.WEAR
    assert from_tree(axml.parse(manifest("limits"))).form_factor is FormFactor.PHONE


def test_theme_opt_outs_follow_parents_in_both_table_formats() -> None:
    # Reset turns it off again; Plain never sets it; Dropped's values-v35 variant, which
    # current devices load, has no opt-out; Newer opts out only in values-v35.
    expected = {"Base", "Child", "Newer"}
    binary = arsc.styles_with_flag(fixture("themed.arsc"), axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    proto = bundle.styles_with_flag(fixture("themed-resources.pb"), axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    assert set(binary.values()) == expected
    assert binary == proto


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (bundle_config(True, 2), PageAlignment.K16),
        (bundle_config(True, 1), PageAlignment.K4),
        # No version recorded: bundletool uses its current defaults (uncompressed, 16 KB).
        (bundle_config(True, None), PageAlignment.K16),
        (bundle_config(False, None), PageAlignment.COMPRESSED),
        (b"", PageAlignment.K16),
    ],
)
def test_bundle_page_alignment(config: bytes, expected: PageAlignment | None) -> None:
    assert bundle.page_alignment(config) is expected


def test_protobuf_rejects_garbage() -> None:
    with pytest.raises(protobuf.ProtoError):
        list(protobuf.fields(b"\x0a\x05ab"))  # length past the end


@pytest.mark.parametrize("is_64", [True, False])
def test_elf_load_alignment(is_64: bool) -> None:
    parsed = elf_mod.parse(elf([PAGE, 4096], is_64=is_64))
    assert [s.align for s in parsed.load_segments] == [PAGE, 4096]
    with pytest.raises(elf_mod.ElfError):
        elf_mod.parse(b"not an elf file at all, padded out to the minimum header length......")


# --- Loading --------------------------------------------------------------------------


def test_library_in_base_and_split_is_one_finding(tmp_path: Path, ctx: Ctx) -> None:
    old = (Lib("lib/arm64-v8a/libold.so", elf([4096])),)
    base = apk(tmp_path / "base.apk", manifest("optout"), old)
    split = apk(tmp_path / "split.apk", manifest("split"), old)
    assert _levels(PageSize().run(load([base, split]), ctx(BEFORE_16KB))) == [Level.DUE]


def test_program_headers_past_the_first_64_kb_are_read(tmp_path: Path, ctx: Ctx) -> None:
    lib = bytearray(elf([4096]))
    far = 70_000
    phdrs = bytes(lib[64:])
    lib[0x20:0x28] = far.to_bytes(8, "little")  # e_phoff
    lib = lib[:64] + bytes(far - 64) + phdrs
    assert _pages(tmp_path, ctx, Lib("lib/arm64-v8a/far.so", bytes(lib))) == [Level.DUE]


def test_native_code_in_a_split_is_checked(tmp_path: Path, ctx: Ctx) -> None:
    base = apk(tmp_path / "base.apk", manifest("optout"))
    split = apk(
        tmp_path / "split.apk", manifest("split"), (Lib("lib/arm64-v8a/libold.so", elf([4096])),)
    )
    app = load([split, base])  # any order
    assert app.manifest.package == "com.example.optout"
    assert _levels(PageSize().run(app, ctx(BEFORE_16KB))) == [Level.DUE]


def test_needs_exactly_one_base(tmp_path: Path) -> None:
    with pytest.raises(LoadError, match="base APK too"):
        load([apk(tmp_path / "s.apk", manifest("split"))])
    with pytest.raises(LoadError, match="more than one base"):
        load(
            [
                apk(tmp_path / "a.apk", manifest("limits")),
                apk(tmp_path / "b.apk", manifest("optout")),
            ]
        )


def test_loads_an_app_bundle(tmp_path: Path) -> None:
    path = aab(
        tmp_path / "app.aab",
        fixture("themed-manifest.pb"),
        libs={"arm64-v8a/libok.so": elf([PAGE])},
        config=bundle_config(True, 2),
        resources_pb=fixture("themed-resources.pb"),
    )
    app = load([path])
    assert app.is_bundle and app.manifest.package == "com.example.themed"
    assert [lib.path for lib in app.native_libs] == ["lib/arm64-v8a/libok.so"]  # as in an APK
    assert app.bundle_alignment is PageAlignment.K16
    assert set((app.edge_to_edge_opt_outs or {}).values()) == {"Base", "Child", "Newer"}


def test_bundle_must_be_alone(tmp_path: Path) -> None:
    path = aab(tmp_path / "app.aab", fixture("limits.pb"))
    with pytest.raises(LoadError, match="on its own"):
        load([path, apk(tmp_path / "a.apk", manifest("limits"))])


# --- target-api -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "level"),
    [
        (date(2026, 8, 1), Level.DUE),
        # Past the deadline: refused unless the developer asked for an extension.
        (date(2026, 9, 15), Level.BLOCKER),
        (date(2026, 11, 1), Level.BLOCKER),  # the last day of the extension
        (date(2026, 11, 2), Level.BLOCKER),
    ],
)
def test_target_api_below_phone_level(tmp_path: Path, ctx: Ctx, today: date, level: Level) -> None:
    assert _levels(TargetApi().run(_apk(tmp_path, "limits"), ctx(today))) == [level]


def test_wear_apps_use_the_wear_level(tmp_path: Path, ctx: Ctx) -> None:
    (finding,) = TargetApi().run(_apk(tmp_path, "wear"), ctx())
    assert finding.level is Level.OK and "wear" in finding.title


def test_target_api_next_level_is_due_then_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    """Due while the announced month (August 2027) lasts, a blocker once it is over."""
    app = _apk(tmp_path, "optout")
    for today, level in ((date(2027, 8, 31), Level.DUE), (date(2027, 9, 1), Level.BLOCKER)):
        (finding,) = TargetApi().run(app, ctx(today))
        assert finding.level is level and "API 37" in finding.title


# --- 16kb-pages -----------------------------------------------------------------------


def _pages(tmp_path: Path, ctx: Ctx, *libs: Lib, today: date = BEFORE_16KB) -> list[Level]:
    return _levels(PageSize().run(_apk(tmp_path, "optout", *libs), ctx(today)))


def test_aligned_libraries_pass(tmp_path: Path, ctx: Ctx) -> None:
    assert _pages(
        tmp_path,
        ctx,
        Lib("lib/arm64-v8a/a.so", elf([PAGE])),
        Lib("lib/x86_64/a.so", elf([PAGE]), stored=False),
    ) == [Level.OK]


def test_each_failing_library_is_its_own_finding(tmp_path: Path, ctx: Ctx) -> None:
    app = _apk(
        tmp_path,
        "optout",
        Lib("lib/arm64-v8a/old.so", elf([4096])),
        Lib("lib/arm64-v8a/zip.so", elf([PAGE]), aligned=False),
    )
    findings = PageSize().run(app, ctx(BEFORE_16KB))
    kinds = {f.subject: {e.kind for e in f.evidence} for f in findings}
    assert kinds == {"lib/arm64-v8a/old.so": {"elf"}, "lib/arm64-v8a/zip.so": {"zip"}}
    assert _pages(tmp_path, ctx, Lib("lib/arm64-v8a/old.so", elf([4096])), today=AFTER_16KB) == [
        Level.BLOCKER
    ]


def test_compressed_and_non_elf_libraries(tmp_path: Path, ctx: Ctx) -> None:
    assert _pages(tmp_path, ctx, Lib("lib/arm64-v8a/z.so", elf([PAGE]), stored=False)) == [Level.OK]
    script = Lib("lib/arm64-v8a/libpython.zip.so", b"PK\x03\x04" + b"\0" * 100)
    assert _pages(tmp_path, ctx, script) == [Level.OK]
    broken = Lib("lib/arm64-v8a/bad.so", b"\x7fELF\x02\x01" + b"\xff" * 94)
    assert _pages(tmp_path, ctx, broken) == [Level.DUE]
    # 32-bit code alone: Play refuses the APK for the missing 64-bit code, whatever its pages.
    assert _pages(tmp_path, ctx, Lib("lib/armeabi-v7a/x.so", elf([4096], is_64=False))) == [
        Level.BLOCKER
    ]


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        (bundle_config(True, 2), False),
        (bundle_config(True, 1), True),
        (bundle_config(True, None), False),  # current bundletool's default is 16 KB
        (bundle_config(False, None), False),
    ],
)
def test_bundle_alignment_setting(tmp_path: Path, ctx: Ctx, config: bytes, problem: bool) -> None:
    app = load(
        [
            aab(
                tmp_path / "a.aab",
                fixture("limits.pb"),
                libs={"arm64-v8a/x.so": elf([PAGE])},
                config=config,
            )
        ]
    )
    subjects = [f.subject for f in PageSize().run(app, ctx(BEFORE_16KB))]
    assert ("BundleConfig.pb" in subjects) is problem


# --- large-screens --------------------------------------------------------------------


def test_one_finding_per_limited_activity(tmp_path: Path, ctx: Ctx) -> None:
    findings = LargeScreen().run(_apk(tmp_path, "limits"), ctx())
    # Targets below 36, so Android still keeps the limits: only Play's requirement is ahead.
    assert len(findings) == 4 and set(_levels(findings)) == {Level.DUE}
    launcher = next(f for f in findings if "launcher" in f.tags)
    assert launcher.subject == "com.example.limits.Main"


def test_opt_out_kept_until_37(tmp_path: Path, ctx: Ctx) -> None:
    findings = {
        f.subject.rsplit(".", 1)[1]: f for f in LargeScreen().run(_apk(tmp_path, "optout"), ctx())
    }
    opted = {k for k, f in findings.items() if any(e.detail == OPT_OUT for e in f.evidence)}
    assert opted == {"Kept"}


def test_launcher_declared_on_an_activity_alias(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = LargeScreen().run(_apk(tmp_path, "alias"), ctx())
    assert f.subject == "com.example.alias.Main" and "launcher" in f.tags


def test_feature_module_activities_are_checked(tmp_path: Path, ctx: Ctx) -> None:
    path = aab(tmp_path / "a.aab", fixture("themed-manifest.pb"))
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("camera/manifest/AndroidManifest.xml", fixture("limits.pb"))
    subjects = {f.subject for f in LargeScreen().run(load([path]), ctx()) if f.level > 0}
    assert "com.example.limits.Fixed" in subjects


def test_games_are_exempt(tmp_path: Path, ctx: Ctx) -> None:
    assert _levels(LargeScreen().run(_apk(tmp_path, "game"), ctx())) == [Level.NOTE]


# --- edge-to-edge ---------------------------------------------------------------------


def test_edge_to_edge_opt_out_in_use(tmp_path: Path, ctx: Ctx) -> None:
    app = load(
        [
            aab(
                tmp_path / "a.aab",
                fixture("themed-manifest.pb"),
                resources_pb=fixture("themed-resources.pb"),
            )
        ]
    )
    findings = {f.subject: f for f in EdgeToEdge().run(app, ctx())}
    assert set(findings) == {"style/Base", "style/Child", "style/Newer"}
    child = findings["style/Child"]
    assert child.level is Level.BREAKS and "used by" in child.title  # the app's theme
    assert findings["style/Base"].level is Level.NOTE  # only reached through Child


def test_edge_to_edge_below_35_and_unreadable(tmp_path: Path, ctx: Ctx) -> None:
    (old,) = EdgeToEdge().run(_apk(tmp_path, "game"), ctx())  # targets 34
    assert old.level is Level.BREAKS and "API 35" in old.title
    (unknown,) = EdgeToEdge().run(_apk(tmp_path, "limits"), ctx())  # no resources.arsc
    assert unknown.level is Level.NOTE


# --- foreground-services ---------------------------------------------------------------


def test_foreground_service_type_names_their_permissions() -> None:
    assert type_permission("dataSync") == "android.permission.FOREGROUND_SERVICE_DATA_SYNC"
    assert type_permission("mediaPlayback").endswith("FOREGROUND_SERVICE_MEDIA_PLAYBACK")
    assert type_permission("camera").endswith("FOREGROUND_SERVICE_CAMERA")


def test_reads_foreground_service_types_as_aapt2_writes_them() -> None:
    m = from_tree(axml.parse(manifest("services")))
    types = {s.name.rsplit(".", 1)[1]: s.foreground_types for s in m.services}
    assert types["Sync"] == ("dataSync", "location") and types["Plain"] is None
    assert len(types["All"] or ()) == 14
    assert m.requests("android.permission.QUERY_ALL_PACKAGES", 36)
    assert not m.requests("android.permission.READ_EXTERNAL_STORAGE", 36)  # maxSdkVersion 32


def test_missing_type_permissions_break(tmp_path: Path, ctx: Ctx) -> None:
    findings = ForegroundServices().run(_apk(tmp_path, "services"), ctx())
    sync = {f.subject.split(":", 1)[1]: f.level for f in findings if ".Sync:" in f.subject}
    assert sync == {
        "FOREGROUND_SERVICE_DATA_SYNC": Level.BREAKS,
        "FOREGROUND_SERVICE_LOCATION": Level.BREAKS,
        "location:prerequisite": Level.BREAKS,
        "timeout": Level.NOTE,  # dataSync, target 35
    }
    # The player and the special-use service have everything they need.
    assert not [f for f in findings if ".Player:" in f.subject or ".Special:" in f.subject]
    # Prerequisites that can be met outside the manifest are only notes.
    every = {f.subject.split(":", 1)[1]: f.level for f in findings if ".All:" in f.subject}
    # .All also has types with everything they need (mediaPlayback, shortService...), so the
    # app can start it with those alone: the gaps in its other types are notes.
    assert every["camera:prerequisite"] is Level.NOTE
    assert "FOREGROUND_SERVICE_SHORT_SERVICE" not in every  # shortService needs no permission
    # One Play declaration note per type, so a baseline can't hide a type added later.
    declared = {f.subject for f in findings if f.subject.startswith("play-declaration:")}
    assert "play-declaration:dataSync" in declared and "play-declaration:camera" in declared


def test_apps_without_foreground_service_types_pass(tmp_path: Path, ctx: Ctx) -> None:
    assert _levels(ForegroundServices().run(_apk(tmp_path, "limits"), ctx())) == [Level.OK]


# --- play-permissions ------------------------------------------------------------------


def test_lists_permissions_google_play_restricts(tmp_path: Path, ctx: Ctx) -> None:
    findings = PlayPermissions().run(_apk(tmp_path, "services"), ctx())
    assert {f.subject for f in findings} == {
        "exact-alarm:android.permission.USE_EXACT_ALARM",
        "all-packages:android.permission.QUERY_ALL_PACKAGES",
        "photos-videos:android.permission.READ_MEDIA_IMAGES",
        "accessibility:com.example.services.Reader",
    }
    assert set(_levels(findings)) == {Level.NOTE}
    assert _levels(PlayPermissions().run(_apk(tmp_path, "limits"), ctx())) == [Level.OK]


@pytest.mark.parametrize(("day", "says"), [(26, "From 2027-01-27,"), (27, "Since 2027-01-27,")])
def test_a_dated_permission_rule_says_whether_it_applies(
    tmp_path: Path, ctx: Ctx, day: int, says: str
) -> None:
    fine = Permission("android.permission.ACCESS_FINE_LOCATION")
    app = _with(_apk(tmp_path, "limits"), permissions=(fine,))
    (f,) = PlayPermissions().run(app, ctx(date(2027, 1, day)))
    assert f.detail.startswith(says)


def test_no_rule_text_keeps_a_placeholder(ctx: Ctx) -> None:
    for entry in ctx().rule("android.play_permissions")["restricted"]:
        assert ("{from}" in entry["need"]) is ("effective" in entry), entry["id"]


def test_every_restricted_permission_rule_cites_a_source(ctx: Ctx) -> None:
    for entry in ctx().rule("android.play_permissions")["restricted"]:
        assert entry["source"].startswith("https://") and entry["need"] and entry["fix"]
        assert ("permissions" in entry) != ("bound_by" in entry), entry["id"]


def test_library_services_are_notes_and_jobs_are_skipped(tmp_path: Path, ctx: Ctx) -> None:
    """F-Droid calibration: plugins (geolocator, expo-location) declare typed services the app
    may never start in the foreground; job services are never started that way."""
    app = _apk(tmp_path, "services")
    sync = next(s for s in app.manifest.services if s.name.endswith(".Sync"))
    library = replace(sync, name="com.baseflow.geolocator.GeolocatorLocationService")
    job = replace(
        sync, name="com.example.services.Job", permission="android.permission.BIND_JOB_SERVICE"
    )
    manifest_ = replace(app.manifest, services=(library, job))
    findings = ForegroundServices().run(replace(app, manifest=manifest_), ctx())
    missing = [
        f
        for f in findings
        if "GeolocatorLocationService:" in f.subject and "FOREGROUND" in f.subject
    ]
    assert missing and {f.level for f in missing} == {Level.NOTE}
    assert not [f for f in findings if ".Job:" in f.subject]


def test_a_usable_type_makes_gaps_in_other_types_notes(tmp_path: Path, ctx: Ctx) -> None:
    """F-Droid calibration: Knit's mesh service declares connectedDevice|location and starts
    with connectedDevice alone on API 34+, so the missing location permission isn't a crash."""
    app = _apk(tmp_path, "services")
    player = next(s for s in app.manifest.services if s.name.endswith(".Player"))
    both = replace(player, foreground_types=("mediaPlayback", "location"))
    findings = ForegroundServices().run(
        replace(app, manifest=replace(app.manifest, services=(both,))), ctx()
    )
    location = [f for f in findings if ".Player:" in f.subject and "LOCATION" in f.subject]
    assert location and {f.level for f in location} == {Level.NOTE}


# --- review 3 regressions -------------------------------------------------------------


def _with(app: AndroidApp, **changes: Any) -> AndroidApp:
    return replace(app, manifest=replace(app.manifest, **changes))


def test_own_code_is_judged_by_namespace_not_application_id(tmp_path: Path, ctx: Ctx) -> None:
    """A .debug applicationId (or Firefox's org.mozilla.firefox for org.mozilla.fenix code)
    doesn't make the app's own service a library's."""
    app = _apk(tmp_path, "services")
    debug = _with(
        app,
        package="com.example.services.debug",
        app_class="com.example.services.App",
    )
    findings = ForegroundServices().run(debug, ctx())
    sync = [f for f in findings if ".Sync:FOREGROUND_SERVICE_LOCATION" in f.subject]
    assert [f.level for f in sync] == [Level.BREAKS]
    assert debug.manifest.is_own_code("com.example.tracking.Tracker")
    assert not debug.manifest.is_own_code("com.baseflow.geolocator.GeolocatorLocationService")


def test_split_apk_permissions_are_not_granted(tmp_path: Path) -> None:
    """The package manager reads <uses-permission> only from a base APK; bundletool merges a
    feature module's into the base manifest. Activities and services count either way."""
    base = from_tree(axml.parse(manifest("optout")))
    feature = from_tree(axml.parse(manifest("services")))
    assert feature.permissions  # the case would be empty otherwise
    as_split = _with_features(base, [feature], permissions=False)
    as_module = _with_features(base, [feature])
    assert as_split.permissions == base.permissions
    assert set(feature.permissions) <= set(as_module.permissions)
    assert len(as_split.services) == len(feature.services)


def test_unknown_target_is_judged_as_current(tmp_path: Path, ctx: Ctx) -> None:
    app = _with(_apk(tmp_path, "services"), target_sdk=None, target_sdk_is_reference=True)
    assert set(_levels(ForegroundServices().run(app, ctx()))) >= {Level.BREAKS}
    assert PlayPermissions().run(app, ctx())[0].level is Level.NOTE
    assert "Targets API 0" not in " ".join(f.title for f in EdgeToEdge().run(app, ctx()))


def test_body_sensors_no_longer_counts_at_api_36(tmp_path: Path, ctx: Ctx) -> None:
    app = _apk(tmp_path, "services")
    health = Service("com.example.services.Fit", ("health",))
    perms = (
        Permission("android.permission.FOREGROUND_SERVICE"),
        Permission("android.permission.FOREGROUND_SERVICE_HEALTH"),
        Permission("android.permission.BODY_SENSORS"),
    )

    def gaps(target: int) -> set[str]:
        changed = _with(app, target_sdk=target, services=(health,), permissions=perms)
        return {
            f.subject for f in ForegroundServices().run(changed, ctx()) if f.level is Level.BREAKS
        }

    assert gaps(35) == set()
    assert gaps(36) == {"com.example.services.Fit:health:prerequisite"}


def test_permissions_capped_by_max_sdk_are_not_requested(tmp_path: Path) -> None:
    m = _apk(tmp_path, "services").manifest
    capped = replace(m, permissions=(Permission("android.permission.CAMERA", max_sdk=34),))
    assert not capped.requests("android.permission.CAMERA", 36)
    assert capped.requests("android.permission.CAMERA", 34)


def test_vpn_services_need_a_declaration(tmp_path: Path, ctx: Ctx) -> None:
    app = _apk(tmp_path, "services")
    vpn = Service(
        "com.example.services.Tunnel", None, permission="android.permission.BIND_VPN_SERVICE"
    )
    subjects = {f.subject for f in PlayPermissions().run(_with(app, services=(vpn,)), ctx())}
    assert "vpn:com.example.services.Tunnel" in subjects


def test_xr_apps_use_the_xr_target_level(tmp_path: Path, ctx: Ctx) -> None:
    app = _with(_apk(tmp_path, "game"), form_factor=FormFactor.XR)  # targets 34
    assert _levels(TargetApi().run(app, ctx())) == [Level.OK]


def test_service_type_by_reference_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    app = _apk(tmp_path, "limits")
    ref = Service("com.example.limits.Sync", None, types_by_reference=True)
    (f,) = ForegroundServices().run(_with(app, services=(ref,)), ctx())
    assert f.level is Level.NOTE and f.subject.endswith(":type-reference")
