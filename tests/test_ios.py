from __future__ import annotations

import plistlib
import zipfile
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ios_helpers import app_files, fat, info, macho, manifest, write_app, write_ipa
from readytoship.core import Context, Finding, Level, LoadError
from readytoship.ios.checks import (
    IpadMultitasking,
    LiquidGlass,
    PrivacyManifest,
    PrivacyReasons,
    SdkManifests,
    UploadSettings,
    UsageDescriptions,
    XcodeSdk,
)
from readytoship.ios.formats import macho as macho_mod
from readytoship.ios.load import load
from readytoship.ios.model import IosApp

Ctx = Callable[..., Context]
FILE_TIME = "NSPrivacyAccessedAPICategoryFileTimestamp"
DEFAULTS = "NSPrivacyAccessedAPICategoryUserDefaults"
NS_DEFAULTS = "_OBJC_CLASS_$_NSUserDefaults"


def _app(tmp_path: Path, files: dict[str, bytes], **plist: object) -> IosApp:
    return load([write_app(tmp_path / "Example.app", app_files(info(**plist), files))])


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


# --- Mach-O and loading -----------------------------------------------------------------


def test_reads_imported_symbols_from_thin_and_universal_binaries() -> None:
    thin = macho(["_stat", NS_DEFAULTS], defines=("_main",))
    assert macho_mod.imported_symbols(thin) == {"_stat", NS_DEFAULTS}
    universal = fat(macho(["_stat"]), macho(["_mach_absolute_time"]))
    assert macho_mod.imported_symbols(universal) == {"_stat", "_mach_absolute_time"}
    assert not macho_mod.is_macho(b"#!/bin/sh\n")
    with pytest.raises(macho_mod.MachOError):
        macho_mod.imported_symbols(b"\0" * 64)


def test_ipa_and_app_folder_load_the_same(tmp_path: Path) -> None:
    files = app_files(
        info(),
        {
            "Example": macho(["_stat"]),
            "Frameworks/Flutter.framework/Flutter": macho(["_mach_absolute_time"]),
            "Frameworks/Flutter.framework/PrivacyInfo.xcprivacy": manifest(),
            "PlugIns/Share.appex/Share": macho([]),
            "Lottie_Privacy.bundle/PrivacyInfo.xcprivacy": manifest(),
        },
    )
    for app in (
        load([write_app(tmp_path / "Example.app", files)]),
        load([write_ipa(tmp_path / "Example.ipa", files)]),
    ):
        assert app.identity.app_id == "com.example.app"
        assert {b.path: b.kind for b in app.bundles} == {
            "": "app",
            "Frameworks/Flutter.framework": "framework",
            "PlugIns/Share.appex": "extension",
        }
        assert app.bundles[0].manifests  # the static SDK's resource bundle counts for the app
        assert app.facts().frameworks == {"Flutter"}


def test_ipa_without_payload_folder(tmp_path: Path) -> None:
    path = tmp_path / "flat.ipa"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in app_files(info(), {"Example": macho([])}).items():
            zf.writestr(f"Example.app/{name}", data)
    assert load([path]).identity.app_id == "com.example.app"


def test_unreadable_privacy_manifest_does_not_stop_loading(tmp_path: Path) -> None:
    app = _app(tmp_path, {"PrivacyInfo.xcprivacy": b"not a plist"})
    (m,) = app.bundles[0].manifests
    assert m.content is None and m.error


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(LoadError, match="one iOS app"):
        load([tmp_path / "a.ipa", tmp_path / "b.ipa"])
    with pytest.raises(LoadError, match="exactly one"):
        load([write_ipa(tmp_path / "x.ipa", {}, app_name="")])


# --- xcode-sdk, liquid-glass, ipad-multitasking ----------------------------------------


# A build that also meets the rule Apple announced for April 2027 (review 5: the default
# build, on the iOS 26 SDK, is due).
NEXT = {"DTXcode": "2700", "DTSDKName": "iphoneos27.0"}


def test_build_toolchain(tmp_path: Path, ctx: Ctx) -> None:
    check = XcodeSdk()
    assert _levels(check.run(_app(tmp_path / "a", {}, **NEXT), ctx())) == [Level.OK]
    old = check.run(_app(tmp_path / "b", {}, DTXcode="1640", DTSDKName="iphoneos18.4"), ctx())
    assert {f.subject: f.level for f in old} == {"xcode": Level.BLOCKER, "sdk": Level.BLOCKER}
    low = check.run(_app(tmp_path / "c", {}, MinimumOSVersion="12.0", **NEXT), ctx())
    assert _levels(low) == [Level.BLOCKER]
    sim = check.run(
        _app(tmp_path / "d", {}, DTXcode="2700", DTSDKName="iphonesimulator27.0"), ctx()
    )
    assert _levels(sim) == [Level.NOTE]


def test_each_upload_rule_has_its_own_start_date(tmp_path: Path, ctx: Ctx) -> None:
    check = XcodeSdk()
    between = ctx(date(2026, 6, 1))  # after the Xcode 26 rule, before the iOS 13 minimum
    # Apple gave no notice of the iOS 13 minimum before 2026-09-09, and announced the April
    # 2027 rule that day, so on 2026-06-01 neither is known yet.
    low = check.run(_app(tmp_path / "a", {}, MinimumOSVersion="12.0", **NEXT), between)
    assert _levels(low) == [Level.OK]
    old = check.run(_app(tmp_path / "b", {}, DTXcode="1640", MinimumOSVersion="12.0"), between)
    assert {f.subject: f.level for f in old} == {"xcode": Level.BLOCKER}
    # Each problem keeps its own level, so a refusal today isn't mixed with a future one.
    mixed = check.run(_app(tmp_path / "f", {}, DTXcode="1640", MinimumOSVersion="14.0"), ctx())
    assert {f.subject: f.level for f in mixed} == {
        "xcode": Level.BLOCKER,
        "next-sdk": Level.DUE,  # the iOS 26 SDK meets today's rule, not April 2027's
        "next-minimum-os": Level.DUE,
    }
    later = check.run(_app(tmp_path / "e", {}, DTXcode="2600"), ctx(date(2026, 9, 10)))
    assert {f.subject: f.level for f in later} == {"next-sdk": Level.DUE}
    watch = check.run(
        _app(tmp_path / "c", {}, DTXcode="2700", DTSDKName="watchos27.0", MinimumOSVersion="9.0"),
        ctx(),
    )
    assert _levels(watch) == [Level.OK]
    old_watch = check.run(_app(tmp_path / "d", {}, DTSDKName="watchos11.0"), ctx())
    assert [f.title for f in old_watch if f.subject == "sdk"] == [
        "Built with the watchOS 11 SDK; uploads need the watchOS 26 SDK or later."
    ]


def test_design_and_ipad_keys_change_with_the_sdk(tmp_path: Path, ctx: Ctx) -> None:
    assert _levels(LiquidGlass().run(_app(tmp_path / "n", {}), ctx())) == [Level.OK]
    kept = LiquidGlass().run(_app(tmp_path / "a", {}, UIDesignRequiresCompatibility=True), ctx())
    assert _levels(kept) == [Level.BREAKS]
    per_device = {"UIDesignRequiresCompatibility~ipad": True}
    assert _levels(LiquidGlass().run(_app(tmp_path / "b", {}, **per_device), ctx())) == [
        Level.BREAKS
    ]
    ipad = IpadMultitasking().run(_app(tmp_path / "c", {}, UIRequiresFullScreen=True), ctx())
    assert _levels(ipad) == [Level.BREAKS] and "iOS 27 SDK" in ipad[0].title
    phone = IpadMultitasking().run(
        _app(tmp_path / "d", {}, UIRequiresFullScreen=True, UIDeviceFamily=[1]), ctx()
    )
    assert _levels(phone) == [Level.BREAKS]  # TN3192: iOS 27 resizes iPhone apps too


# --- upload-settings ------------------------------------------------------------------


def test_upload_settings(tmp_path: Path, ctx: Ctx) -> None:
    check = UploadSettings()
    assert _levels(check.run(_app(tmp_path / "a", {}), ctx())) == [Level.OK]
    bare = _app(
        tmp_path / "b",
        {},
        UILaunchStoryboardName=None,
        ITSAppUsesNonExemptEncryption=None,
        NSAppTransportSecurity={"NSAllowsArbitraryLoads": True},
    )
    found = {f.subject: f.level for f in check.run(bare, ctx())}
    assert found == {
        "launch-screen": Level.DUE,  # review 5: uploads need the iOS 27 SDK from April 2027
        "export-compliance": Level.NOTE,
        "ats-arbitrary-loads": Level.NOTE,
    }
    late = _app(tmp_path / "c", {}, UILaunchStoryboardName=None, DTSDKName="iphoneos27.0")
    assert _levels(check.run(late, ctx())) == [Level.BLOCKER]
    scoped = _app(
        tmp_path / "d",
        {},
        NSAppTransportSecurity={
            "NSAllowsArbitraryLoads": True,
            "NSAllowsArbitraryLoadsInWebContent": True,
        },
    )
    assert _levels(check.run(scoped, ctx())) == [Level.OK]


# --- usage-descriptions ---------------------------------------------------------------


def test_purpose_strings(tmp_path: Path, ctx: Ctx) -> None:
    check = UsageDescriptions()
    camera = {"Example": macho(["_OBJC_CLASS_$_AVCapturePhotoOutput"])}
    missing = check.run(_app(tmp_path / "a", camera), ctx())
    assert _levels(missing) == [Level.BLOCKER] and missing[0].subject == "NSCameraUsageDescription"
    ok = check.run(_app(tmp_path / "b", camera, NSCameraUsageDescription="Scan codes"), ctx())
    assert _levels(ok) == [Level.OK]
    blank = check.run(_app(tmp_path / "c", camera, NSCameraUsageDescription="  "), ctx())
    assert _levels(blank) == [Level.NOTE]  # accepted on the App Store (Mlem 2.6.1)


def test_purpose_string_selector_only_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    always = {"Example": macho([], extra=b"\0requestAlwaysAuthorization\0")}
    findings = UsageDescriptions().run(_app(tmp_path, always), ctx())
    assert set(_levels(findings)) == {Level.NOTE}
    assert {f.subject for f in findings} == {
        "NSLocationAlwaysAndWhenInUseUsageDescription",
        "NSLocationWhenInUseUsageDescription",
    }


def test_selector_strings_outside_objc_methname_are_not_selectors(tmp_path: Path, ctx: Ctx) -> None:
    # NativeScript ships metadata for the whole iOS SDK in a data section, so selector-like
    # strings appear in every NativeScript app whether or not it calls them (precision study,
    # oss-weather). Only __TEXT,__objc_methname holds the selectors the code references.
    metadata = (
        b"\0requestTrackingAuthorizationWithCompletionHandler:"
        b"\0evaluatePolicy:localizedReason:reply:\0"
    )
    app = _app(tmp_path / "a", {"Example": macho([], data=metadata)})
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.OK]
    used = _app(tmp_path / "b", {"Example": macho([], extra=metadata)})
    assert {f.subject for f in UsageDescriptions().run(used, ctx())} == {
        "NSUserTrackingUsageDescription",
        "NSFaceIDUsageDescription",
    }


def test_nativescript_apps_get_a_note_that_javascript_is_not_checked(
    tmp_path: Path, ctx: Ctx
) -> None:
    # NativeScript apps call iOS APIs from JavaScript, which the binary doesn't show.
    files = {"Example": macho([]), "Frameworks/NativeScript.framework/NativeScript": macho([])}
    (f,) = UsageDescriptions().run(_app(tmp_path, files), ctx())
    assert f.level is Level.NOTE and f.subject == "Frameworks/NativeScript.framework:javascript"


def test_extensions_need_purpose_strings_in_their_own_info_plist(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "PlugIns/Share.appex/Share": macho(["_OBJC_CLASS_$_AVCapturePhotoOutput"]),
        "PlugIns/Share.appex/Info.plist": plistlib.dumps({"CFBundleIdentifier": "x.share"}),
    }
    (f,) = UsageDescriptions().run(_app(tmp_path / "a", files), ctx())
    assert f.level is Level.BLOCKER
    assert f.subject == "PlugIns/Share.appex:NSCameraUsageDescription"
    # The app has the key and only the extension lacks it: accepted on the App Store
    # (Mattermost 2.46's notification extension), so only a note.
    host_has_it = _app(tmp_path / "b", files, NSCameraUsageDescription="Scan codes")
    assert _levels(UsageDescriptions().run(host_has_it, ctx())) == [Level.NOTE]


def test_device_specific_purpose_strings_must_cover_every_device(tmp_path: Path, ctx: Ctx) -> None:
    camera = {"Example": macho(["_OBJC_CLASS_$_AVCapturePhotoOutput"])}
    ipad_only = {"NSCameraUsageDescription~ipad": "Scan codes"}  # the app runs on iPhone too
    assert _levels(UsageDescriptions().run(_app(tmp_path / "a", camera, **ipad_only), ctx())) == [
        Level.BLOCKER
    ]
    both = {**ipad_only, "NSCameraUsageDescription~iphone": "Scan codes"}
    assert _levels(UsageDescriptions().run(_app(tmp_path / "b", camera, **both), ctx())) == [
        Level.OK
    ]
    ipad_app = _app(tmp_path / "c", camera, UIDeviceFamily=[2], **ipad_only)
    assert _levels(UsageDescriptions().run(ipad_app, ctx())) == [Level.OK]


def test_frameworks_inside_an_extension_use_its_info_plist(tmp_path: Path, ctx: Ctx) -> None:
    camera = macho(["_OBJC_CLASS_$_AVCapturePhotoOutput"])
    files = {
        "PlugIns/Scan.appex/Scan": macho([]),
        "PlugIns/Scan.appex/Info.plist": plistlib.dumps({"NSCameraUsageDescription": "Scan"}),
        "PlugIns/Scan.appex/Frameworks/Cam.framework/Cam": camera,
    }
    # The extension has the key; the app doesn't need it for the extension's framework.
    assert _levels(UsageDescriptions().run(_app(tmp_path / "a", files), ctx())) == [Level.OK]
    no_key = {**files, "PlugIns/Scan.appex/Info.plist": plistlib.dumps({"X": 1})}
    found = UsageDescriptions().run(_app(tmp_path / "b", no_key), ctx())
    assert [f.subject for f in found] == ["PlugIns/Scan.appex:NSCameraUsageDescription"]


def test_add_only_photo_access_accepts_either_key(tmp_path: Path, ctx: Ctx) -> None:
    saves = {"Example": macho(["_UIImageWriteToSavedPhotosAlbum"])}
    app = _app(tmp_path, saves, NSPhotoLibraryUsageDescription="Save your scans")
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.OK]


# --- privacy-manifest -----------------------------------------------------------------


def test_undeclared_use_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """Cross-check of 2026-12-01: nine App Store apps were updated in 2026 with no privacy
    manifest at all, so App Store Connect doesn't refuse undeclared use (ITMS-91053 is a
    notice)."""
    app = _app(tmp_path, {"Example": macho(["_NSFileCreationDate", NS_DEFAULTS])})
    findings = PrivacyManifest().run(app, ctx())
    assert _levels(findings) == [Level.NOTE, Level.NOTE]
    assert {f.subject for f in findings} == {"the app:FileTimestamp", "the app:UserDefaults"}


def test_declared_use_passes(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path,
        {
            "Example": macho(["_NSFileCreationDate", NS_DEFAULTS]),
            "PrivacyInfo.xcprivacy": manifest(FILE_TIME, DEFAULTS),
        },
    )
    assert _levels(PrivacyManifest().run(app, ctx())) == [Level.OK]


def test_framework_gaps_and_selector_only_uses_are_notes(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path,
        {
            "Example": macho([], extra=b"\0systemUptime\0"),
            "PrivacyInfo.xcprivacy": manifest(DEFAULTS),
            "Frameworks/Net.framework/Net": macho([NS_DEFAULTS]),
        },
    )
    findings = {f.subject: f for f in PrivacyManifest().run(app, ctx())}
    framework = findings["Frameworks/Net.framework:UserDefaults"]
    selector = findings["the app:SystemBootTime"]
    for f in (framework, selector):
        assert f.level is Level.NOTE
    assert "only another bundle" in framework.title
    assert {e.kind for e in selector.evidence} == {"selector"}


def test_getattrlist_is_covered_by_either_category(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path, {"Example": macho(["_getattrlist"]), "PrivacyInfo.xcprivacy": manifest(FILE_TIME)}
    )
    assert _levels(PrivacyManifest().run(app, ctx())) == [Level.OK]


# --- privacy-reasons ------------------------------------------------------------------


def test_privacy_manifest_validation(tmp_path: Path, ctx: Ctx) -> None:
    check = PrivacyReasons()
    good = _app(tmp_path / "a", {"PrivacyInfo.xcprivacy": manifest(FILE_TIME, DEFAULTS)})
    assert _levels(check.run(good, ctx())) == [Level.OK]
    wrong_reason = _app(
        tmp_path / "b", {"PrivacyInfo.xcprivacy": manifest(DEFAULTS, reasons=["C617.1"])}
    )
    (f,) = check.run(wrong_reason, ctx())
    assert f.level is Level.BLOCKER and "C617.1" in f.title
    bad_type = plistlib.dumps(
        {
            "NSPrivacyTracking": "no",
            "NSPrivacyAccessedAPITypes": [
                {
                    "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryMadeUp",
                    "NSPrivacyAccessedAPITypeReasons": ["X"],
                }
            ],
        }
    )
    titles = [
        f.title for f in check.run(_app(tmp_path / "c", {"PrivacyInfo.xcprivacy": bad_type}), ctx())
    ]
    assert any("NSPrivacyTracking must be a Boolean" in t for t in titles)
    assert any("unknown API category" in t for t in titles)
    # An empty dictionary has no category; the title says so instead of naming a type.
    empty = plistlib.dumps({"NSPrivacyAccessedAPITypes": [{}]})
    (f,) = check.run(_app(tmp_path / "e", {"PrivacyInfo.xcprivacy": empty}), ctx())
    assert f.title == (
        "PrivacyInfo.xcprivacy: API entry 1 has no API category (NSPrivacyAccessedAPIType)"
    )
    assert "NoneType" not in f.title + f.detail
    broken = _app(tmp_path / "d", {"PrivacyInfo.xcprivacy": b"nope"})
    assert "not a readable property list" in check.run(broken, ctx())[0].title


# --- sdk-manifests --------------------------------------------------------------------


def test_listed_sdks_need_manifests(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path,
        {
            "Frameworks/Flutter.framework/Flutter": macho([]),
            "Frameworks/Alamofire.framework/Alamofire": macho([]),
            "Frameworks/Alamofire.framework/PrivacyInfo.xcprivacy": manifest(),
            "Frameworks/MyOwn.framework/MyOwn": macho([]),
            "Kingfisher_Kingfisher.bundle/image.png": b"png",
            "url_launcher_ios_url_launcher_ios.bundle/PrivacyInfo.xcprivacy": manifest(),
            "shared_preferences_foundation_x.bundle/Info.plist": b"x",
        },
    )
    findings = SdkManifests().run(app, ctx())
    assert {f.subject: f.owner for f in findings} == {
        "sdk:Flutter": "sdk:Flutter",
        "sdk:Kingfisher": "sdk:Kingfisher",
    }
    assert set(_levels(findings)) == {Level.NOTE}


# --- review regressions -----------------------------------------------------------------


def test_device_specific_keys(tmp_path: Path, ctx: Ctx) -> None:
    per_device = _app(
        tmp_path / "a",
        {},
        UILaunchStoryboardName=None,
        **{"UILaunchStoryboardName~iphone": "Launch", "UILaunchStoryboardName~ipad": "Launch"},
    )
    assert _levels(UploadSettings().run(per_device, ctx())) == [Level.OK]
    ipad_only = _app(tmp_path / "b", {}, **{"UIRequiresFullScreen~ipad": True})
    assert _levels(IpadMultitasking().run(ipad_only, ctx())) == [Level.BREAKS]


def test_nested_apps_are_their_own_bundles(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(tmp_path, {"AppClips/Clip.app/Clip": macho([NS_DEFAULTS])})
    kinds = {b.path: b.kind for b in app.bundles}
    assert kinds["AppClips/Clip.app"] == "nested-app"
    subjects = {f.subject for f in PrivacyManifest().run(app, ctx())}
    assert "AppClips/Clip.app:UserDefaults" in subjects


def test_selector_must_match_exactly(tmp_path: Path, ctx: Ctx) -> None:
    lookalike = {"Example": macho([], extra=b"\0_systemUptime\0")}
    assert _levels(PrivacyManifest().run(_app(tmp_path, lookalike), ctx())) == [Level.OK]


def test_tracking_rules(tmp_path: Path, ctx: Ctx) -> None:
    bad = plistlib.dumps({"NSPrivacyTracking": True, "NSPrivacyTrackingDomains": []})
    titles = [
        f.title
        for f in PrivacyReasons().run(_app(tmp_path / "a", {"PrivacyInfo.xcprivacy": bad}), ctx())
    ]
    assert any("no tracking domains" in t for t in titles)
    # App Store Connect refuses both TN3181 combinations (ITMS-91064; AEKHub build 40).
    combos: list[dict[str, Any]] = [
        {"NSPrivacyTracking": True},
        {"NSPrivacyTracking": False, "NSPrivacyTrackingDomains": ["ads.example.com"]},
    ]
    for i, combo in enumerate(combos):
        files = {"PrivacyInfo.xcprivacy": plistlib.dumps(combo)}
        (f,) = PrivacyReasons().run(_app(tmp_path / f"t{i}", files), ctx())
        assert f.level is Level.BLOCKER and "ITMS-91064" in f.detail, f.title
    paths = plistlib.dumps(
        {"NSPrivacyTracking": True, "NSPrivacyTrackingDomains": ["ads.example.com/track"]}
    )
    titles = [
        f.title
        for f in PrivacyReasons().run(_app(tmp_path / "b", {"PrivacyInfo.xcprivacy": paths}), ctx())
    ]
    assert any("path, query or trailing slash" in t for t in titles)


def test_empty_api_types_is_only_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """TN3181 calls it invalid, but App Store apps ship it (Starscream, SwiftyJSON in
    Mattermost 2.46), so it is a note, not a blocker."""
    empty = plistlib.dumps({"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": []})
    (f,) = PrivacyReasons().run(_app(tmp_path, {"PrivacyInfo.xcprivacy": empty}), ctx())
    assert f.level is Level.NOTE


def test_a_repeated_broken_entry_is_one_finding(tmp_path: Path, ctx: Ctx) -> None:
    entry = {"NSPrivacyAccessedAPIType": DEFAULTS, "NSPrivacyAccessedAPITypeReasons": ["C617.1"]}
    twice = plistlib.dumps(
        {"NSPrivacyTracking": False, "NSPrivacyAccessedAPITypes": [entry, entry]}
    )
    findings = PrivacyReasons().run(_app(tmp_path, {"PrivacyInfo.xcprivacy": twice}), ctx())
    assert _levels(findings) == [Level.BLOCKER]


def test_symlinks_leaving_the_app_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "secret"
    outside.write_bytes(macho(["_NSFileCreationDate"]))
    root = write_app(tmp_path / "Example.app", app_files(info(), {}))
    framework = root / "Frameworks" / "X.framework"
    framework.mkdir(parents=True)
    (framework / "X").symlink_to(outside)
    app = load([root])
    assert [b.path for bundle in app.bundles for b in bundle.binaries] == ["Example"]


def test_sdk_bundle_nested_in_a_framework_is_found(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path,
        {
            "Frameworks/Pods.framework/Pods": macho([]),
            "Frameworks/Pods.framework/Kingfisher_Kingfisher.bundle/image.png": b"png",
        },
    )
    assert "sdk:Kingfisher" in {f.subject for f in SdkManifests().run(app, ctx()) if f.level > 0}


def test_fat_binary_header_is_bounded() -> None:
    one = macho(["_stat"])
    many = bytearray(fat(one))
    many[4:8] = (17).to_bytes(4, "big")
    with pytest.raises(macho_mod.MachOError):
        macho_mod.imported_symbols(bytes(many))


def test_full_screen_kept_only_for_older_versions_passes(tmp_path: Path, ctx: Ctx) -> None:
    """TN3192: UIRequiresFullScreenIgnoredStartingWithVersion says the app resizes from then."""
    keep = {"UIRequiresFullScreen": True, "UIRequiresFullScreenIgnoredStartingWithVersion": "26"}
    assert _levels(IpadMultitasking().run(_app(tmp_path, {}, **keep), ctx())) == [Level.OK]


def test_saving_photos_needs_only_the_add_only_key(tmp_path: Path, ctx: Ctx) -> None:
    """Cross-check of 2026-12-01: App Store apps import PHPhotoLibrary to save images with only
    NSPhotoLibraryAddUsageDescription; reading photos (PHAsset) needs the full key."""
    saves = {"Example": macho(["_OBJC_CLASS_$_PHPhotoLibrary"])}
    add_only = {"NSPhotoLibraryAddUsageDescription": "Save your edits"}
    assert _levels(UsageDescriptions().run(_app(tmp_path / "a", saves, **add_only), ctx())) == [
        Level.OK
    ]
    reads = {"Example": macho(["_OBJC_CLASS_$_PHPhotoLibrary", "_OBJC_CLASS_$_PHAsset"])}
    found = UsageDescriptions().run(_app(tmp_path / "b", reads, **add_only), ctx())
    assert [f.subject for f in found] == ["NSPhotoLibraryUsageDescription"]
    # Saving into an album needs full access too (Dienstplan 0.19.0 was refused for this).
    album = ["_OBJC_CLASS_$_PHPhotoLibrary", "_OBJC_CLASS_$_PHAssetCollectionChangeRequest"]
    found = UsageDescriptions().run(
        _app(tmp_path / "c", {"Example": macho(album)}, **add_only), ctx()
    )
    assert [(f.subject, f.level) for f in found] == [
        ("NSPhotoLibraryUsageDescription", Level.BLOCKER)
    ]


SWIFT_PICKER = "_$s8PhotosUI21PHPickerConfigurationV12photoLibraryACSo07PHPhotoF0C_tcfC"
LIBRARY = "_OBJC_CLASS_$_PHPhotoLibrary"


@pytest.mark.parametrize(
    ("imports", "selectors"),
    [
        ([LIBRARY, SWIFT_PICKER], b"\0sharedPhotoLibrary\0"),
        (
            [LIBRARY, "_OBJC_CLASS_$_PHPickerConfiguration"],
            b"\0sharedPhotoLibrary\0initWithPhotoLibrary:\0",
        ),
    ],
)
def test_photo_library_only_for_the_picker_is_a_note(
    tmp_path: Path, ctx: Ctx, imports: list[str], selectors: bytes
) -> None:
    """The picker needs no permission, and no refusal of this case is known."""
    app = _app(tmp_path, {"Example": macho(imports, extra=selectors)})
    [f] = UsageDescriptions().run(app, ctx())
    assert f.level is Level.NOTE and "photo picker" in f.title
    assert "NSPhotoLibraryUsageDescription" in f.fix


@pytest.mark.parametrize(
    ("imports", "selectors", "cryptid"),
    [
        ([LIBRARY], b"", None),  # no picker
        ([LIBRARY, "_OBJC_CLASS_$_PHPickerConfiguration"], b"", None),  # not given to it
        # Apple refuses apps for linking photo library APIs, used or not.
        ([LIBRARY, SWIFT_PICKER], b"\0authorizationStatusForAccessLevel:\0", None),
        ([LIBRARY, SWIFT_PICKER], b"\0requestAuthorization:\0", None),
        ([LIBRARY, SWIFT_PICKER], b"\0performChanges:completionHandler:\0", None),
        ([LIBRARY, SWIFT_PICKER, "_OBJC_CLASS_$_PHAssetChangeRequest"], b"", None),
        ([LIBRARY, SWIFT_PICKER, "_UIImageWriteToSavedPhotosAlbum"], b"", None),
        ([LIBRARY, SWIFT_PICKER], b"\0abc\0", 1),  # encrypted: other use can't be ruled out
    ],
)
def test_other_photo_library_use_stays_a_blocker(
    tmp_path: Path, ctx: Ctx, imports: list[str], selectors: bytes, cryptid: int | None
) -> None:
    app = _app(tmp_path, {"Example": macho(imports, extra=selectors, cryptid=cryptid)})
    found = UsageDescriptions().run(app, ctx())
    assert [f.subject for f in found if f.level is Level.BLOCKER] == [
        "NSPhotoLibraryAddUsageDescription"
    ]


def test_a_picker_in_one_binary_doesnt_excuse_another(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "Example": macho([LIBRARY, SWIFT_PICKER]),
        "Frameworks/S.framework/S": macho([LIBRARY], extra=b"\0requestAuthorization:\0"),
    }
    levels = _levels(UsageDescriptions().run(_app(tmp_path, files), ctx()))
    assert Level.BLOCKER in levels


def test_purpose_key_only_in_localized_strings_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """Build study of 2026-12-01: Mastodon ships NSPhotoLibraryAddUsageDescription only in
    Base.lproj/InfoPlist.strings and is accepted on the App Store."""
    saves = macho(["_OBJC_CLASS_$_PHPhotoLibrary"])
    key = "NSPhotoLibraryAddUsageDescription"
    compiled = plistlib.dumps({key: "Save photos"}, fmt=plistlib.FMT_BINARY)
    text = f'/* comment */\n"{key}" = "Save \\"photos\\"";\n'.encode("utf-16")
    for i, strings in enumerate((compiled, text)):
        files = app_files(info(), {"Example": saves, "Base.lproj/InfoPlist.strings": strings})
        found = UsageDescriptions().run(load([write_app(tmp_path / f"{i}.app", files)]), ctx())
        assert [(f.subject, f.level) for f in found] == [(key, Level.NOTE)]
    empty = f'"{key}" = "";\n'.encode()
    files = app_files(info(), {"Example": saves, "en.lproj/InfoPlist.strings": empty})
    found = UsageDescriptions().run(load([write_app(tmp_path / "empty.app", files)]), ctx())
    assert [f.level for f in found] == [Level.BLOCKER]
