"""Apple's dated rules, the evidence each iOS check accepts, and Mach-O and Info.plist parsing
within bounds. Each case was first reproduced with a synthetic app."""

from __future__ import annotations

import json
import plistlib
import random
import struct
import sys
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

import pytest

from ios_helpers import app_files, fat, info, macho, manifest, write_app, write_ipa
from readytoship.cli import main
from readytoship.core import UNCHECKED, Context, Finding, Level, LoadError, RuleBook
from readytoship.ios.checks import (
    IpadMultitasking,
    LiquidGlass,
    PrivacyManifest,
    PrivacyReasons,
    SdkManifests,
    UIWebViewUse,
    UploadSettings,
    UsageDescriptions,
    XcodeSdk,
)
from readytoship.ios.checks import uiwebview as uiwebview_mod
from readytoship.ios.checks import usage_descriptions as usage_mod
from readytoship.ios.formats import macho as macho_mod
from readytoship.ios.load import _plist, load
from readytoship.ios.model import CodeBundle, IosApp, ResourceBundle

Ctx = Callable[..., Context]
DEFAULTS = "NSPrivacyAccessedAPICategoryUserDefaults"
WEB_VIEW = "_OBJC_CLASS_$_UIWebView"
# A build that also meets the rule Apple announced for April 2027.
NEXT = {"DTXcode": "2700", "DTSDKName": "iphoneos27.0"}


def _app(tmp_path: Path, files: dict[str, bytes], **plist: object) -> IosApp:
    return load([write_app(tmp_path / "Example.app", app_files(info(**plist), files))])


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


def _classes(*names: str) -> list[str]:
    return [f"_OBJC_CLASS_$_{n}" for n in names]


def _selectors(*names: str) -> bytes:
    return b"\0" + b"\0".join(n.encode() for n in names) + b"\0"


# --- 1. Apple's April 2027 requirement ----------------------------------------------------


def test_rule_data_holds_the_announced_requirement() -> None:
    rule = RuleBook.load().rule("ios.sdk")
    assert (rule["next_min_sdk"], rule["next_min_os"]) == (27, "15.0")
    assert rule["next_deadline"] == date(2027, 4, 1)
    assert rule["next_source"] == "https://developer.apple.com/app-store/submitting/"
    assert rule.source == "https://developer.apple.com/support/upcoming-requirements/"


def test_build_that_meets_todays_sdk_rule_but_not_the_next_is_due(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(tmp_path, {})  # Xcode 26, iOS 26 SDK, minimum iOS 15
    (f,) = XcodeSdk().run(app, ctx())
    assert (f.level, f.subject) == (Level.DUE, "next-sdk")
    assert f.title == (
        "Built with the iOS 26 SDK; uploads need the iOS 27 SDK or later from April 2027."
    )
    assert f.detail == "Meets today's iOS 26 SDK rule. Apple gave the month, not the day."
    assert f.source == "https://developer.apple.com/app-store/submitting/"
    # Apple gave the month, so the rule counts as in force once April is over.
    assert _levels(XcodeSdk().run(app, ctx(date(2027, 4, 30)))) == [Level.DUE]
    (late,) = XcodeSdk().run(app, ctx(date(2027, 5, 1)))
    assert late.level is Level.BLOCKER and "since April 2027" in late.detail


def test_minimum_ios_below_the_next_rule_is_due(tmp_path: Path, ctx: Ctx) -> None:
    low = XcodeSdk().run(_app(tmp_path / "a", {}, MinimumOSVersion="14.0", **NEXT), ctx())
    assert [(f.level, f.subject) for f in low] == [(Level.DUE, "next-minimum-os")]
    assert low[0].title == "Minimum iOS 14.0; uploads must set iOS 15.0 or later from April 2027."
    for i, fine in enumerate(("15", "15.0", "15.0.1", "18.2")):
        app = _app(tmp_path / str(i), {}, MinimumOSVersion=fine, **NEXT)
        assert _levels(XcodeSdk().run(app, ctx())) == [Level.OK], fine
    # Below today's minimum is today's blocker only, not also the next rule.
    old = XcodeSdk().run(_app(tmp_path / "o", {}, MinimumOSVersion="12.0", **NEXT), ctx())
    assert [(f.level, f.subject) for f in old] == [(Level.BLOCKER, "minimum-os")]


def test_as_of_uses_the_sdk_rule_of_that_day(tmp_path: Path, ctx: Ctx) -> None:
    """--as-of judges by Apple's rule of that day: Xcode 15 and the iOS 17 SDK from
    2024-04-29; the iOS 18 rule was announced on 2024-09-09, the iOS 26 one in 2026."""
    xcode15 = {"DTXcode": "1540", "DTSDKName": "iphoneos17.5", "MinimumOSVersion": "12.0"}
    app = _app(tmp_path / "a", {}, **xcode15)
    assert _levels(XcodeSdk().run(app, ctx(date(2024, 8, 27)))) == [Level.OK]
    xcode, due = XcodeSdk().run(app, ctx(date(2024, 9, 10)))
    assert (xcode.level, xcode.subject) == (Level.DUE, "xcode")
    assert xcode.title == "Built with Xcode 15; uploads need Xcode 16 or later."
    assert (due.level, due.subject) == (Level.DUE, "sdk")
    assert due.title == "Built with the iOS 17 SDK; uploads need the iOS 18 SDK or later."
    assert due.detail == "App Store Connect refuses such uploads from 2025-04-24."
    assert due.source == "https://developer.apple.com/news/?id=utw4yhtp"
    old = _app(tmp_path / "b", {}, DTXcode="1430", DTSDKName="iphoneos16.4")
    found = {f.subject: f.level for f in XcodeSdk().run(old, ctx(date(2024, 8, 27)))}
    assert found == {"xcode": Level.BLOCKER, "sdk": Level.BLOCKER}
    # Before 2026 watchOS had its own numbers: watchOS 10 met the 2024 rule.
    watch = _app(tmp_path / "c", {}, DTXcode="1540", DTSDKName="watchos10.5")
    assert _levels(XcodeSdk().run(watch, ctx(date(2024, 8, 27)))) == [Level.OK]


def test_next_sdk_rule_names_the_builds_own_platform(tmp_path: Path, ctx: Ctx) -> None:
    """Apple: tvOS, visionOS and watchOS apps need their own 27 SDK; iOS 15 is for iPhone and
    iPad apps."""
    tv = _app(tmp_path, {}, DTSDKName="appletvos26.0", MinimumOSVersion="14.0")
    (f,) = XcodeSdk().run(tv, ctx())
    assert (f.level, f.subject) == (Level.DUE, "next-sdk")
    assert "the tvOS 26 SDK; uploads need the tvOS 27 SDK" in f.title


def test_missing_launch_screen_is_due_with_the_date(tmp_path: Path, ctx: Ctx) -> None:
    """TN3208: uploads built with the iOS 27 SDK need a launch screen (ITMS-90870), and that
    SDK is required from April 2027."""
    app = _app(tmp_path / "a", {}, UILaunchStoryboardName=None)
    (f,) = UploadSettings().run(app, ctx())
    assert (f.level, f.subject) == (Level.DUE, "launch-screen")
    assert "from April 2027. Apple gave the month, not the day." in f.detail
    assert _levels(UploadSettings().run(app, ctx(date(2027, 5, 1)))) == [Level.BLOCKER]
    built = _app(tmp_path / "b", {}, UILaunchStoryboardName=None, **NEXT)
    assert _levels(UploadSettings().run(built, ctx())) == [Level.BLOCKER]


# --- 2. camera and microphone evidence ----------------------------------------------------


def test_qr_scanner_without_a_camera_string_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    code = macho(
        _classes(
            "AVCaptureSession",
            "AVCaptureDeviceInput",
            "AVCaptureMetadataOutput",
            "AVCaptureVideoPreviewLayer",
        ),
        extra=_selectors("requestAccessForMediaType:completionHandler:"),
    )
    (f,) = UsageDescriptions().run(_app(tmp_path / "a", {"Example": code}), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, "NSCameraUsageDescription")
    ok = _app(tmp_path / "b", {"Example": code}, NSCameraUsageDescription="Scan codes")
    assert _levels(UsageDescriptions().run(ok, ctx())) == [Level.OK]


@pytest.mark.parametrize(
    "name",
    [
        "AVCaptureMetadataOutput",
        "AVCaptureDepthDataOutput",
        "AVCaptureStillImageOutput",
        "AVCaptureVideoPreviewLayer",
        "VNDocumentCameraViewController",
        "ARSession",
    ],
)
def test_camera_only_classes_count_as_camera_use(tmp_path: Path, ctx: Ctx, name: str) -> None:
    (f,) = UsageDescriptions().run(_app(tmp_path, {"Example": macho(_classes(name))}), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, "NSCameraUsageDescription")


def test_capture_session_alone_is_not_camera_use(tmp_path: Path, ctx: Ctx) -> None:
    """AVCaptureSession and AVCaptureDevice also record audio and switch the torch."""
    code = macho(_classes("AVCaptureSession", "AVCaptureDevice", "AVCaptureDeviceInput"))
    assert _levels(UsageDescriptions().run(_app(tmp_path, {"Example": code}), ctx())) == [Level.OK]


def test_microphone_evidence(tmp_path: Path, ctx: Ctx) -> None:
    output = macho(_classes("AVCaptureSession", "AVCaptureAudioDataOutput"))
    (f,) = UsageDescriptions().run(_app(tmp_path / "a", {"Example": output}), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, "NSMicrophoneUsageDescription")
    # A request for access is use: App Store Connect refused Nimiq Pay 2.22.0, whose only
    # evidence was AVAudioSession's request in a camera plugin.
    for i, name in enumerate(
        ("requestRecordPermission:", "requestRecordPermissionWithCompletionHandler:")
    ):
        request = macho([], extra=_selectors(name))
        (f,) = UsageDescriptions().run(_app(tmp_path / f"b{i}", {"Example": request}), ctx())
        assert (f.level, f.subject) == (Level.BLOCKER, "NSMicrophoneUsageDescription")


# --- 3. the second tracking request -------------------------------------------------------


def test_expanded_tracking_request_needs_the_key(tmp_path: Path, ctx: Ctx) -> None:
    selector = (
        "requestTrackingAuthorizationPreferringExpandedInterface:"
        "additionalInformationAction:completionHandler:"
    )
    code = macho(_classes("ATTrackingManager"), extra=_selectors(selector))
    (f,) = UsageDescriptions().run(_app(tmp_path / "a", {"Example": code}), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, "NSUserTrackingUsageDescription")
    ok = _app(tmp_path / "b", {"Example": code}, NSUserTrackingUsageDescription="Ads")
    assert _levels(UsageDescriptions().run(ok, ctx())) == [Level.OK]


# --- 4. more keys, and a pass that says what was checked ----------------------------------


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("MPMediaLibrary", "NSAppleMusicUsageDescription"),
        ("NFCNDEFReaderSession", "NFCReaderUsageDescription"),
        ("NFCTagReaderSession", "NFCReaderUsageDescription"),
        ("NFCVASReaderSession", "NFCReaderUsageDescription"),
        ("NFCPaymentTagReaderSession", "NFCReaderUsageDescription"),
        ("HMHomeManager", "NSHomeKitUsageDescription"),
    ],
)
def test_media_library_nfc_and_homekit_keys(tmp_path: Path, ctx: Ctx, name: str, key: str) -> None:
    code = {"Example": macho(_classes(name))}
    (f,) = UsageDescriptions().run(_app(tmp_path / "a", code), ctx())
    assert (f.level, f.subject) == (Level.BLOCKER, key)
    ok = _app(tmp_path / "b", code, **{key: "Why the app needs it"})
    assert _levels(UsageDescriptions().run(ok, ctx())) == [Level.OK]


def test_pass_says_what_was_checked(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = UsageDescriptions().run(_app(tmp_path, {"Example": macho([])}), ctx())
    assert f.title == (
        "Each protected resource readytoship checks for has a purpose string where the code "
        "uses it."
    )
    assert "Every" not in f.title and "Only the resources listed" in usage_mod.DOC.limitations[0]


# --- 5. iPhone and iPad rules stay off other platforms ------------------------------------


@pytest.mark.parametrize("sdk", ["appletvos26.0", "xros26.0", "watchos26.0", "xrsimulator26.0"])
def test_full_screen_key_is_only_judged_on_iphone_and_ipad(
    tmp_path: Path, ctx: Ctx, sdk: str
) -> None:
    app = _app(tmp_path, {}, DTSDKName=sdk, UIRequiresFullScreen=True)
    (f,) = IpadMultitasking().run(app, ctx())
    assert f.level is Level.OK and "Not an iPhone or iPad build" in f.title


def test_design_key_is_judged_on_the_platforms_apple_lists(tmp_path: Path, ctx: Ctx) -> None:
    """Apple's page lists iOS, iPadOS, Mac Catalyst, macOS and tvOS for the key."""
    for i, sdk in enumerate(("xros26.0", "watchos26.0")):
        app = _app(tmp_path / str(i), {}, DTSDKName=sdk, UIDesignRequiresCompatibility=True)
        assert _levels(LiquidGlass().run(app, ctx())) == [Level.OK], sdk
    tv = _app(tmp_path / "tv", {}, DTSDKName="appletvos26.0", UIDesignRequiresCompatibility=True)
    (f,) = LiquidGlass().run(tv, ctx())
    assert f.level is Level.BREAKS and "the tvOS 27 SDK" in f.title and "iOS" not in f.title


def test_design_key_in_a_watch_app_is_not_reported(tmp_path: Path, ctx: Ctx) -> None:
    watch = plistlib.dumps({"DTSDKName": "watchos26.0", "UIDesignRequiresCompatibility": True})
    clip = plistlib.dumps({"DTSDKName": "iphoneos26.0", "UIDesignRequiresCompatibility": True})
    files = {"Watch/W.app/Info.plist": watch, "Watch/W.app/W": macho([])}
    assert _levels(LiquidGlass().run(_app(tmp_path / "w", files), ctx())) == [Level.OK]
    files = {"AppClips/C.app/Info.plist": clip, "AppClips/C.app/C": macho([])}
    (f,) = LiquidGlass().run(_app(tmp_path / "c", files), ctx())
    assert f.level is Level.BREAKS and "AppClips/C.app/Info.plist" in f.title


# --- 6. UIWebView is refused for new apps only --------------------------------------------


def test_uiwebview_is_due_and_says_who_is_refused(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = UIWebViewUse().run(_app(tmp_path, {"Example": macho([WEB_VIEW])}), ctx())
    assert f.level is Level.DUE
    assert f.title == (
        "the app links UIWebView: refused for new apps, still accepted in updates until Apple "
        "sets a date."
    )
    assert any("storyboard or nib" in line for line in uiwebview_mod.DOC.limitations)


# --- 7. privacy manifests with unknown keys or odd entries --------------------------------


def _manifest_findings(tmp_path: Path, ctx: Ctx, content: Mapping[str, object]) -> list[Finding]:
    app = _app(tmp_path, {"PrivacyInfo.xcprivacy": plistlib.dumps(content)})
    return list(PrivacyReasons().run(app, ctx()))


def test_unknown_manifest_key_is_a_note_naming_it(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = _manifest_findings(tmp_path, ctx, {"NSPrivacyTracking": False, "NSPrivacyTraking": 1})
    assert f.level is Level.NOTE and f.subject == "PrivacyInfo.xcprivacy:key:NSPrivacyTraking"
    assert "unknown key 'NSPrivacyTraking'" in f.title and "TN3181" in f.detail


def test_collected_data_entries_that_are_not_dictionaries_are_a_note(
    tmp_path: Path, ctx: Ctx
) -> None:
    content = {"NSPrivacyCollectedDataTypes": [{}, "email", 3]}
    (f,) = _manifest_findings(tmp_path / "a", ctx, content)
    assert f.level is Level.NOTE
    assert "NSPrivacyCollectedDataTypes entry 2 is not a dictionary (and 1 more)" in f.title
    fine = {"NSPrivacyTracking": False, "NSPrivacyCollectedDataTypes": [{}]}
    (ok,) = _manifest_findings(tmp_path / "b", ctx, fine)
    assert ok.level is Level.OK and ok.title == "1 privacy manifest valid."


# --- 8. listed SDKs under their new names -------------------------------------------------


def test_sdk_aliases_point_at_names_on_apples_list() -> None:
    rule = RuleBook.load().rule("ios.privacy")
    listed, aliases = set(rule["sdks"]), rule["sdk_aliases"]
    assert dict(aliases) == {
        "Hermes": "hermes",
        "DGCharts": "Charts",
        "absl": "Abseil",
        "path_provider_foundation": "path_provider_ios",
        "sqflite_darwin": "sqflite",
        "Libssl": "OpenSSL",
        "Libcrypto": "OpenSSL",
        "_ssl": "OpenSSL",
        "_hashlib": "OpenSSL",
        "wakelock_plus": "wakelock",
    }
    assert set(aliases.values()) <= listed and not set(aliases) & listed


@pytest.mark.parametrize(
    ("name", "listed"),
    [
        ("Hermes", "hermes"),  # Imgur's SDK, under the name its Xcode project builds
        ("DGCharts", "Charts"),
        ("absl", "Abseil"),
        ("path_provider_foundation", "path_provider_ios"),
        ("sqflite_darwin", "sqflite"),
        ("_ssl", "OpenSSL"),  # CPython's modules on iOS, built with OpenSSL linked in
        ("_hashlib", "OpenSSL"),
        ("wakelock_plus", "wakelock"),
    ],
)
def test_renamed_sdk_without_a_manifest_is_reported(
    tmp_path: Path, ctx: Ctx, name: str, listed: str
) -> None:
    binary = f"Frameworks/{name}.framework/{name}"
    (f,) = SdkManifests().run(_app(tmp_path / "a", {binary: macho([])}), ctx())
    assert (f.level, f.subject) == (Level.NOTE, f"sdk:{name}")
    assert f"{name} is on Apple's list as {listed} but ships without" in f.title
    assert "repackage" in f.detail
    files = {binary: macho([]), f"Frameworks/{name}.framework/PrivacyInfo.xcprivacy": manifest()}
    (ok,) = SdkManifests().run(_app(tmp_path / "b", files), ctx())
    assert ok.level is Level.OK and name in ok.title


def test_sdk_namesakes_are_names_on_apples_list() -> None:
    rule = RuleBook.load().rule("ios.privacy")
    assert list(rule["sdk_namesakes"]) == ["hermes"]
    assert set(rule["sdk_namesakes"]) <= set(rule["sdks"])


@pytest.mark.parametrize("name", ["hermes", "hermesvm"])
def test_react_natives_hermes_engine_is_not_the_hermes_on_apples_list(
    tmp_path: Path, ctx: Ctx, name: str
) -> None:
    """The "hermes" on Apple's list is Imgur's SDK, an Apple engineer says
    (developer.apple.com/forums/thread/759394). React Native's JavaScript engine ships as
    hermes.framework, and as hermesvm.framework from 0.82, and is not that SDK."""
    engine = {
        "Frameworks/React.framework/React": macho([]),
        f"Frameworks/{name}.framework/{name}": macho([]),
        f"{name}.bundle/Info.plist": b"x",
    }
    (none,) = SdkManifests().run(_app(tmp_path / "a", engine), ctx())
    assert (none.level, none.title) == (Level.OK, "No SDK from Apple's list found.")
    # Beside a listed SDK, the engine is neither reported nor counted.
    with_sdk = engine | {"Frameworks/Alamofire.framework/Alamofire": macho([])}
    (f,) = SdkManifests().run(_app(tmp_path / "b", with_sdk), ctx())
    assert (f.level, f.subject) == (Level.NOTE, "sdk:Alamofire")
    manifest_too = with_sdk | {"Frameworks/Alamofire.framework/PrivacyInfo.xcprivacy": manifest()}
    (ok,) = SdkManifests().run(_app(tmp_path / "c", manifest_too), ctx())
    assert ok.title == "1 SDK from Apple's list, each with a privacy manifest: Alamofire."
    # Nor is it a blocker for a new app.
    (new,) = SdkManifests().run(_app(tmp_path / "d", engine), ctx(new_app=True))
    assert new.level is Level.OK


def test_a_framework_manifest_in_a_bundle_named_for_something_else_does_not_count(
    tmp_path: Path, ctx: Ctx
) -> None:
    """App Store Connect refused wakelock_plus 1.2.1 (ITMS-91061; BRM View), whose only
    manifest was in thermal.bundle; 1.2.9 renamed the bundle wakelock_plus_privacy."""
    binary = "Frameworks/wakelock_plus.framework/wakelock_plus"
    stray = {binary: macho([]), "Frameworks/wakelock_plus.framework/thermal.bundle/"
             "PrivacyInfo.xcprivacy": manifest()}  # fmt: skip
    (f,) = SdkManifests().run(_app(tmp_path / "a", stray), ctx())
    assert (f.level, f.subject) == (Level.NOTE, "sdk:wakelock_plus")
    assert "thermal.bundle/PrivacyInfo.xcprivacy, in a bundle not named after" in f.detail
    for i, folder in enumerate(("wakelock_plus_privacy", "Privacy", "CapacitorWakelock_Plus")):
        files = {
            binary: macho([]),
            f"Frameworks/wakelock_plus.framework/{folder}.bundle/PrivacyInfo.xcprivacy": manifest(),
        }
        (ok,) = SdkManifests().run(_app(tmp_path / str(i), files), ctx())
        assert ok.level is Level.OK, folder


def test_sdk_bundles_in_many_extensions_are_matched_in_linear_time(ctx: Ctx) -> None:
    """8,000 extensions each holding a listed SDK's bundle: comparing every bundle with every
    extension took 1.9 s and four times as long for twice as many."""
    n = 8000
    bundles = tuple(
        CodeBundle(f"PlugIns/E{i}.appex", f"E{i}", "extension", (), ()) for i in range(n)
    )
    resources = tuple(
        ResourceBundle(f"PlugIns/E{i}.appex/Kingfisher_Kingfisher.bundle", False) for i in range(n)
    )
    app = IosApp(
        (Path("x.app"),), info(), (CodeBundle("", "x", "app", (), ()), *bundles), resources
    )
    start = time.monotonic()
    findings = SdkManifests().run(app, ctx())
    assert time.monotonic() - start < 1
    assert len(findings) == n
    assert findings[0].subject == "PlugIns/E0.appex:sdk:Kingfisher"


# --- 9a. the selector scan follows the file's size ----------------------------------------


def _sections_binary(size: int, same: bool) -> bytes:
    """A Mach-O made of segments with 512 __TEXT,__objc_methname sections each. With `same`,
    every section covers the whole file; otherwise each starts one byte later."""
    per_cmd = 72 + 512 * 80
    ncmds = (size - 32) // per_cmd
    out = bytearray(
        struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, ncmds, ncmds * per_cmd, 0, 0)
    )
    at = 0
    for _ in range(ncmds):
        out += struct.pack("<II16sQQQQiiII", 0x19, per_cmd, b"__TEXT", 0, size, 0, size, 7, 7,
                           512, 0)  # fmt: skip
        for _ in range(512):
            start = 0 if same else at
            out += struct.pack("<16s16sQQIIIIIIII", b"__objc_methname", b"__TEXT", 0, size - start,
                               start, 0, 0, 0, 0, 0, 0, 0)  # fmt: skip
            at += 1
    return bytes(out).ljust(size - 8, b"\xff") + b"\0found:\0"


def test_repeated_selector_sections_are_scanned_once() -> None:
    """Every section naming the whole file once made a 256 KiB binary take minutes."""
    data = _sections_binary(256 << 10, same=True)
    start = time.monotonic()
    assert b"found:" in macho_mod.selector_names(data)
    assert time.monotonic() - start < 1


def test_selector_sections_larger_than_the_file_are_refused_fast() -> None:
    data = _sections_binary(256 << 10, same=False)
    start = time.monotonic()
    with pytest.raises(macho_mod.MachOError, match="larger than the binary"):
        macho_mod.selector_names(data)
    assert time.monotonic() - start < 1


def test_sections_must_fit_inside_their_segment_command() -> None:
    """A short segment command claiming many sections read them from the commands after it."""
    lie = bytearray(macho([], extra=_selectors("a:")))
    struct.pack_into("<I", lie, 32 + 64, 400)  # nsects of the first segment
    with pytest.raises(macho_mod.MachOError, match="past their segment"):
        macho_mod.selector_names(bytes(lie))


# --- 9b. one symbol-name budget per file, in decoded size ---------------------------------


def _wide_names(size: int, slices: int = 16) -> bytes:
    """A fat binary whose slices each import overlapping names of bytes that aren't UTF-8,
    ending in one character outside the BMP, so each decoded name takes 4 bytes a character.
    Each slice alone stays within the old per-slice budget of file bytes."""
    run = 4096
    per = (4 * size + (1 << 20)) // run - 1
    header = bytearray(struct.pack(">II", 0xCAFEBABE, slices))
    body = bytearray()
    for k in range(slices):
        tail = b"%02d\xf0\x9f\x98\x80" % k
        strings = b"\xff" * (run - len(tail)) + tail + b"\0"
        symoff = 32 + 24
        s = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 1, 24, 0, 0)
        s += struct.pack("<IIIIII", 2, 24, symoff, per, symoff + per * 16, len(strings))
        s += b"".join(struct.pack("<IBBHQ", i, 0x01, 0, 0, 0) for i in range(per))
        header += struct.pack(">iiIII", 0x0100000C, k, 4096 + len(body), len(s + strings), 0)
        body += s + strings
    return (bytes(header).ljust(4096, b"\0") + bytes(body)).ljust(size, b"\0")


def test_symbol_names_share_one_budget_across_slices() -> None:
    """A budget per slice, counted in file bytes, let a 1 MiB binary hold 272 MiB of names."""
    data = _wide_names(256 << 10)
    with pytest.raises(macho_mod.MachOError, match="symbol names larger than the binary allows"):
        macho_mod.read(data)
    # Names that fit are kept, and the slices after the budget ran out are named.
    names = [f"_symbol{i}" for i in range(2000)]
    big = fat(macho(names), _wide_names(256 << 10)[4096:])
    symbols, _, skipped = macho_mod.read(big)
    assert symbols == set(names)
    assert skipped == ["architecture 2 of 2: symbol names larger than the binary allows"]


# --- 9c. Info.plist text is text, of a sane length ----------------------------------------


def _repeated_string_plist(key: bytes, n: int, length: int) -> bytes:
    """A binary plist {key: [S, S, ... n times]} where S is one string of `length` bytes,
    stored once: a few hundred bytes compressed, n * length characters as text."""

    def text(b: bytes) -> bytes:
        head = bytes([0x50 | len(b)]) if len(b) < 15 else b"\x5f\x12" + struct.pack(">I", len(b))
        return head + b

    objs = [
        bytes([0xD1, 1, 2]),
        text(key),
        b"\xaf\x12" + struct.pack(">I", n) + bytes([3]) * n,
        text(b"A" * length),
    ]
    out, offsets = b"bplist00", []
    for o in objs:
        offsets.append(len(out))
        out += o
    table = len(out)
    out += b"".join(struct.pack(">I", o) for o in offsets)
    return out + struct.pack(">6xBBQQQ", 4, 1, len(objs), 0, table)


def test_bundle_id_that_is_not_a_string_reads_as_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2,000 references to one 64 KiB string became a 125 MiB bundle id."""
    monkeypatch.setattr(sys.modules[load.__module__], "_require_executable", lambda *_: None)
    path = tmp_path / "x.ipa"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        plist = _repeated_string_plist(b"CFBundleIdentifier", 2000, 64 << 10)
        zf.writestr("Payload/E.app/Info.plist", plist)
    start = time.monotonic()
    assert load([path]).identity.app_id == "?"
    assert time.monotonic() - start < 1


def test_identity_and_version_values_are_strings_cut_short(tmp_path: Path, ctx: Ctx) -> None:
    long = _app(tmp_path / "a", {}, CFBundleIdentifier="a" * 5000, CFBundleName="n" * 5000)
    assert len(long.identity.app_id) == 256 and len(long.bundles[0].name) == 256
    odd = _app(
        tmp_path / "b",
        {},
        CFBundleShortVersionString=["1", "2"],
        DTXcode=2600,
        DTSDKName={"a": 1},
        MinimumOSVersion=15.0,
        UIRequiresFullScreen=True,
        UIRequiresFullScreenIgnoredStartingWithVersion=[26],
    )
    assert odd.identity.version == "" and odd.xcode is None and odd.sdk == ("", None)
    assert [f.subject for f in XcodeSdk().run(odd, ctx())] == ["unrecorded"]
    assert _levels(IpadMultitasking().run(odd, ctx())) == [Level.BREAKS]


def test_reason_code_shown_in_a_finding_is_cut(tmp_path: Path, ctx: Ctx) -> None:
    content = {
        "NSPrivacyAccessedAPITypes": [
            {
                "NSPrivacyAccessedAPIType": DEFAULTS,
                "NSPrivacyAccessedAPITypeReasons": ["X" * 100_000, ["CA92.1"] * 1000],
            }
        ]
    }
    app = _app(tmp_path, {"PrivacyInfo.xcprivacy": plistlib.dumps(content)})
    findings = PrivacyReasons().run(app, ctx())
    assert _levels(findings) == [Level.BLOCKER, Level.BLOCKER]
    assert all(len(f.title) < 200 and len(f.subject) < 200 for f in findings)
    assert "reason 'tuple' isn't approved" in findings[1].title


# --- 9d. code that can't be read is never passed over in silence --------------------------


def _fat_with(count: int, thin: bytes) -> bytes:
    """A universal binary with `count` architecture entries; only the last is arm64."""
    header = struct.pack(">II", 0xCAFEBABE, count)
    for i in range(count):
        cpu = 0x0100000C if i == count - 1 else 7 + i
        header += struct.pack(">iiIII", cpu, 0, 4096, len(thin), 12)
    return header.ljust(4096, b"\0") + thin


def test_fat_header_with_many_slices_is_still_code() -> None:
    thin = macho([WEB_VIEW])
    assert macho_mod.is_macho(_fat_with(17, thin)[:8])
    assert macho_mod.is_macho(_fat_with(44, thin)[:8])
    assert not macho_mod.is_macho(bytes.fromhex("cafebabe0000002d"))  # Java 1.1 class file
    with pytest.raises(macho_mod.MachOError, match="17 architectures"):
        macho_mod.read(_fat_with(17, thin))
    with pytest.raises(macho_mod.MachOError, match="0 architectures"):
        macho_mod.read(_fat_with(0, thin))


def test_main_executable_with_too_many_slices_is_a_load_error(tmp_path: Path) -> None:
    """Seen as "not code" and skipped: two blockers became "nothing to fix", exit 0."""
    files = app_files(info(), {"Example": _fat_with(17, macho([WEB_VIEW]))})
    with pytest.raises(LoadError, match=r"executable Example \(17 architectures"):
        load([write_ipa(tmp_path / "x.ipa", files)])


@pytest.mark.parametrize("junk", [b"\xcf\xfa\xed\xfe" + b"\0" * 8, b"#!/bin/sh\nexit 0\n"])
def test_main_executable_that_cannot_be_read_is_a_load_error(tmp_path: Path, junk: bytes) -> None:
    with pytest.raises(LoadError, match="cannot read the app's executable Example"):
        load([write_app(tmp_path / "Example.app", app_files(info(), {"Example": junk}))])


@pytest.mark.parametrize("name", ["Caf\u00e9", "Cafe\u0301", "\u5fae\u4fe1\u8bfb\u4e66"])
@pytest.mark.parametrize("flagged", [True, False])
def test_an_app_can_have_a_name_in_any_language(tmp_path: Path, name: str, flagged: bool) -> None:
    """macOS's ditto and zip write UTF-8 names without the flag that says so."""
    files = app_files(info(CFBundleExecutable="Caf\u00e9" if "Caf" in name else name), {})
    files = {n: d for n, d in files.items() if n == "Info.plist"} | {name: macho(["_stat"])}
    path = write_ipa(tmp_path / "a.ipa", files, f"{name}.app")
    if not flagged:
        data = bytearray(path.read_bytes())
        for mark, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # local and central headers
            i = -1
            while (i := data.find(mark, i + 1)) >= 0:
                data[i + at + 1] &= ~0x08
        path.write_bytes(data)
        with zipfile.ZipFile(path) as zf:
            assert name not in "".join(zf.namelist())
    (binary,) = load([path]).bundles[0].binaries
    assert "_stat" in binary.symbols
    assert load([write_app(tmp_path / "B.app", files)]).bundles[0].binaries


def test_the_companion_files_of_ditto_are_not_a_second_app(tmp_path: Path) -> None:
    path = write_ipa(tmp_path / "a.ipa", app_files(info(), {"._Example": b"attributes"}))
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("Payload/._Example.app", b"attributes")
    assert load([path]).identity.app_id == "com.example.app"


@pytest.mark.parametrize(
    "root",
    ["Payload/Tarn.app", "Tarn.app", "Tarn 2026-11-21.xcarchive/Products/Applications/Tarn.app"],
)
def test_a_zip_of_an_app_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], root: str
) -> None:
    """Some release scripts zip the .app itself (Tarn 0.1.5) or the Xcode archive."""
    path = tmp_path / "Tarn-ios-unsigned.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in app_files(info(), {}).items():
            zf.writestr(f"{root}/{name}", data)
        zf.writestr("Tarn 2026-11-21.xcarchive/dSYMs/Tarn.app.dSYM/Contents/Info.plist", b"")
    assert load([path]).identity.app_id == "com.example.app"
    assert main(["check", "--only", "xcode-sdk", str(path)]) in (0, 1)
    assert "com.example.app" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("executable", "says"), [("Gone", "isn't in it"), (None, "doesn't name"), (7, "doesn't name")]
)
def test_an_app_without_its_executable_is_refused(
    tmp_path: Path, executable: object, says: str
) -> None:
    """It passed every check, "Every required-reason API the code uses is declared" included."""
    files = app_files(info(), {}) | {
        "Info.plist": plistlib.dumps(info(CFBundleExecutable=executable))
    }
    with pytest.raises(LoadError, match=says):
        load([write_app(tmp_path / "Example.app", files)])


def test_unreadable_framework_keeps_its_note(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "Example": macho([]),
        "Frameworks/A.framework/A": _fat_with(17, macho([WEB_VIEW])),
        "Frameworks/B.framework/B": b"\xcf\xfa\xed\xfe" + b"\0" * 8,  # a cut-off header
    }
    app = _app(tmp_path, files)
    assert [b.path for b in app.unreadable] == [
        "Frameworks/A.framework/A",
        "Frameworks/B.framework/B",
    ]
    notes = UsageDescriptions().run(app, ctx())
    assert _levels(notes) == [Level.NOTE, Level.NOTE]
    assert notes[0].title == (
        "Couldn't read Frameworks/A.framework/A; the APIs it uses weren't checked."
    )


def test_bad_slice_does_not_hide_a_good_one(tmp_path: Path, ctx: Ctx) -> None:
    """One junk slice made the whole binary unreadable: blockers became a single note."""
    good = macho(
        [WEB_VIEW, "_OBJC_CLASS_$_AVCapturePhotoOutput"],
        extra=_selectors("requestTrackingAuthorizationWithCompletionHandler:"),
    )
    for i, binary in enumerate((fat(b"\0" * 64, good), fat(good, b"junk" * 16))):
        app = _app(tmp_path / str(i), {"Example": binary})
        (b,) = app.bundles[0].binaries
        assert b.partial and WEB_VIEW in b.symbols
        assert b.error == f"architecture {i + 1} of 2: not a Mach-O file"
        assert _levels(UIWebViewUse().run(app, ctx())) == [Level.DUE]
        found = {f.subject: f.level for f in UsageDescriptions().run(app, ctx())}
        assert found == {
            "NSCameraUsageDescription": Level.BLOCKER,
            "NSUserTrackingUsageDescription": Level.BLOCKER,
            "Example:unreadable": Level.NOTE,
        }
        notes = [f for f in PrivacyManifest().run(app, ctx()) if f.subject == "Example:unreadable"]
        assert [f.title for f in notes] == [
            "Couldn't read part of Example; the APIs it uses weren't checked."
        ]


def test_slice_outside_the_file_is_skipped_alone() -> None:
    good = macho(["_stat"])
    data = bytearray(fat(good, good))
    struct.pack_into(">I", data, 8 + 20 + 8, 1 << 30)  # the second slice's offset
    symbols, _, skipped = macho_mod.read(bytes(data))
    assert symbols == {"_stat"} and skipped == ["architecture 2 of 2: slice out of range"]


# --- 9e. duplicate keys in a binary property list -----------------------------------------


def _duplicate_key_bplist(key: bytes, first: bytes, second: bytes) -> bytes:
    def text(b: bytes) -> bytes:
        return bytes([0x50 | len(b)]) + b

    objs = [bytes([0xD2, 1, 1, 2, 3]), text(key), text(first), text(second)]
    out, offsets = b"bplist00", []
    for o in objs:
        offsets.append(len(out))
        out += o
    return out + bytes(offsets) + struct.pack(">6xBBQQQ", 1, 1, len(objs), 0, len(out))


def test_duplicate_keys_are_read_as_apple_reads_them() -> None:
    """CoreFoundation keeps the first value in a binary property list (`plutil` reads 1500)
    and the last in an XML one; plistlib kept the last in both."""
    binary = _duplicate_key_bplist(b"DTXcode", b"1500", b"2600")
    assert _plist(binary)["DTXcode"] == "1500"
    xml = (
        b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
        b"<key>DTXcode</key><string>1500</string><key>DTXcode</key><string>2600</string>"
        b"</dict></plist>"
    )
    assert _plist(xml)["DTXcode"] == "2600"


# --- 9f. small ones -----------------------------------------------------------------------


@pytest.mark.parametrize("value", ["٢٦٠٠", "²", "9" * 5000, "26oo", ""])
def test_xcode_version_must_be_ascii_digits(tmp_path: Path, ctx: Ctx, value: str) -> None:
    app = _app(tmp_path, {}, DTXcode=value)
    assert app.xcode is None
    assert [f.subject for f in XcodeSdk().run(app, ctx())] == ["unrecorded"]


def test_sdk_and_minimum_os_must_be_ascii_digits(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(tmp_path / "a", {}, DTSDKName="iphoneos٢٦.0")
    assert app.sdk == ("iphoneos٢٦.0", None)
    # "١٢.0" is not a version, so it can't pass (or fail) the minimum-iOS rule as 12.0.
    odd = _app(tmp_path / "b", {}, MinimumOSVersion="١٢.0", **NEXT)
    (f,) = XcodeSdk().run(odd, ctx())
    assert f.level is Level.OK and "no minimum iOS version recorded" in f.title


def test_device_family_entries_that_are_not_numbers_are_ignored(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(tmp_path, {"Example": macho([])}, UIDeviceFamily=[{}, "2", [1]])
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.OK]
    assert not app.supports_ipad


def test_entry_name_that_is_not_utf8_is_a_load_error(tmp_path: Path) -> None:
    path = tmp_path / "x.ipa"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Payload/E.app/Info.plist", plistlib.dumps(info()))
        zf.writestr("Payload/E.app/café", b"x")  # a non-ASCII name sets the UTF-8 flag
    path.write_bytes(path.read_bytes().replace("café".encode(), b"caf\xff\xfe"))
    with pytest.raises(LoadError, match="unreadable archive"):
        load([path])


def test_build_summary_names_the_platform_and_a_missing_minimum(tmp_path: Path, ctx: Ctx) -> None:
    bare = _app(tmp_path / "a", {}, MinimumOSVersion=None, **NEXT)
    (f,) = XcodeSdk().run(bare, ctx())
    assert f.title == (
        "Built with Xcode 27 and the iOS 27 SDK; no minimum iOS version recorded "
        "(MinimumOSVersion)."
    )
    tv = _app(
        tmp_path / "b", {}, DTXcode="2700", DTSDKName="appletvos27.0", MinimumOSVersion="17.0"
    )
    (f,) = XcodeSdk().run(tv, ctx())
    assert f.title == "Built with Xcode 27 and the tvOS 27 SDK; minimum tvOS 17.0."


# --- 10. wording --------------------------------------------------------------------------


def test_missing_purpose_string_uses_apples_wording(tmp_path: Path, ctx: Ctx) -> None:
    code = {"Example": macho(_classes("CNContactStore"))}
    (f,) = UsageDescriptions().run(_app(tmp_path, code), ctx())
    assert "attempts to access the resource fail and might crash the app" in f.detail
    assert "crashes the app" not in f.detail


@pytest.mark.parametrize("blank", ["", "  \n\t"])
def test_blank_purpose_string_note_quotes_apples_rule(tmp_path: Path, ctx: Ctx, blank: str) -> None:
    code = {"Example": macho(_classes("CNContactStore"))}
    (f,) = UsageDescriptions().run(_app(tmp_path, code, NSContactsUsageDescription=blank), ctx())
    assert f.level is Level.NOTE
    assert "isn't blank and doesn't consist solely of whitespace characters" in f.detail


def test_mutated_apps_only_ever_fail_with_a_load_error(tmp_path: Path, ctx: Ctx) -> None:
    """Refusing an unreadable main executable is a new way to fail: it must stay a LoadError,
    and what does load must not trip a check."""
    files = app_files(
        info(),
        {
            "Example": fat(macho([WEB_VIEW, "_stat"], extra=_selectors("a:")), macho(["_x"])),
            "Frameworks/A.framework/A": macho(["_OBJC_CLASS_$_NSUserDefaults"]),
            "PrivacyInfo.xcprivacy": manifest(DEFAULTS),
        },
    )
    checks = (XcodeSdk(), UsageDescriptions(), PrivacyManifest(), PrivacyReasons(), UIWebViewUse())
    loaded = 0
    for seed in range(300):
        rng = random.Random(seed)
        name = rng.choice(sorted(files))
        data = bytearray(files[name])
        if seed % 2:
            data = data[: rng.randrange(len(data))]
        else:
            for _ in range(rng.randint(1, 8)):
                data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
        try:
            app = load([write_ipa(tmp_path / "x.ipa", {**files, name: bytes(data)})])
        except LoadError:
            continue
        loaded += 1
        for check in checks:
            check.run(app, ctx())
    assert 0 < loaded < 300


# --- App Store encryption -----------------------------------------------------------------


@pytest.mark.parametrize("check", [PrivacyManifest, UsageDescriptions])
def test_encrypted_code_is_never_a_silent_pass(tmp_path: Path, ctx: Ctx, check: type) -> None:
    """The App Store's encryption hides selectors, so a check that found nothing must say it
    couldn't look everywhere."""
    app = _app(tmp_path, {"Example": macho([], extra=b"\x8f\x02\xd1" * 20, cryptid=1)})
    (note,) = check().run(app, ctx())
    assert (note.level, note.subject) == (Level.NOTE, "encrypted")
    assert [e.location for e in note.evidence] == ["Example"]


def test_encrypted_code_still_shows_its_imported_symbols(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(tmp_path, {"Example": macho(_classes("NSUserDefaults"), cryptid=1)})
    subjects = {f.subject for f in PrivacyManifest().run(app, ctx())}
    assert subjects == {"the app:UserDefaults", "encrypted"}


def test_many_encrypted_binaries_are_one_note(tmp_path: Path, ctx: Ctx) -> None:
    files = {f"Frameworks/{n}.framework/{n}": macho([], cryptid=1) for n in "ABC"}
    app = _app(tmp_path, {"Example": macho([], cryptid=1), **files})
    (note,) = PrivacyManifest().run(app, ctx())
    assert len(note.evidence) == 4


@pytest.mark.parametrize("cryptid", [None, 0])
def test_a_build_for_upload_is_not_encrypted(tmp_path: Path, ctx: Ctx, cryptid: int | None) -> None:
    """Xcode writes the encryption command too, with cryptid 0."""
    app = _app(tmp_path, {"Example": macho([], cryptid=cryptid)})
    assert _levels(PrivacyManifest().run(app, ctx())) == [Level.OK]


def test_encryption_of_one_slice_counts_and_bad_slices_do_not() -> None:
    assert macho_mod.is_encrypted(fat(macho([]), macho([], cryptid=1)))
    assert not macho_mod.is_encrypted(fat(macho([], cryptid=0), b"not a slice"))


# --- a first submission -------------------------------------------------------------------


XML = b'<?xml version="1.0" encoding="UTF-8"?>\n'
DOCTYPE = b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "x">\n'
PLIST = b'<plist version="1.0"><dict><key>NSPrivacyTracking</key><false/></dict></plist>'


@pytest.mark.parametrize(
    ("data", "level"),
    [
        (b"\n\n" + XML + DOCTYPE + PLIST, Level.OK),
        (b"<!-- ours -->\n" + XML + PLIST, Level.OK),
        (DOCTYPE + PLIST, Level.OK),
        (PLIST.split(b">", 1)[1].removesuffix(b"</plist>"), Level.OK),  # a bare <dict>
        (XML + b"<!-- caf\xe9 -->" + PLIST, Level.OK),
        # plutil accepts "--" in a comment; App Store Connect refused ServerBox for it.
        (XML + b"<!-- ---- Privacy ---- -->" + PLIST, Level.BLOCKER),
        (XML + b"<!-- no data -- see the docs -->" + PLIST, Level.BLOCKER),
        (XML + b"<!-- ends in a dash --->" + PLIST, Level.BLOCKER),
        (XML + b"<!-- one - dash -->" + PLIST, Level.OK),
        (XML + PLIST.replace(b"<false/>", b"<string>caf\xe9</string>"), Level.BLOCKER),
        (b'{"NSPrivacyTracking": false}', Level.BLOCKER),  # JSON
        (b"{ NSPrivacyTracking = 0; }", Level.NOTE),  # old-style text: not read, so not judged
        ((XML + PLIST)[:-20], Level.BLOCKER),
        (b"", Level.BLOCKER),
    ],
)
def test_a_privacy_manifest_is_judged_as_leniently_as_app_store_connect(
    tmp_path: Path, ctx: Ctx, data: bytes, level: Level
) -> None:
    """Apple tells developers to check a manifest with plutil, and plistlib is stricter, so
    readytoship follows plutil except where App Store Connect was seen to be stricter still."""
    (f,) = PrivacyReasons().run(_app(tmp_path, {"PrivacyInfo.xcprivacy": data}), ctx())
    assert f.level is level and (UNCHECKED in f.tags) is (level is Level.NOTE)


def test_the_iphone_part_of_a_watch_only_app_needs_no_launch_screen(
    tmp_path: Path, ctx: Ctx
) -> None:
    def found(name: str, **keys: object) -> list[str]:
        app = _app(
            tmp_path / name, {}, DTSDKName="iphoneos27.0", UILaunchStoryboardName=None, **keys
        )
        return [f.subject for f in UploadSettings().run(app, ctx())]

    assert "launch-screen" in found("app")
    assert "launch-screen" not in found("watch", ITSWatchOnlyContainer=True)


def test_a_folder_named_like_an_sdk_never_blocks_a_new_app(tmp_path: Path, ctx: Ctx) -> None:
    """Charts.bundle can hold the app's own files."""
    for files, level in (
        ({"Charts.bundle/a.png": b"x"}, Level.NOTE),
        ({"Charts_Icons.bundle/a.png": b"x"}, Level.NOTE),
        ({"Frameworks/Charts.framework/Charts": macho([])}, Level.BLOCKER),
        # Swift packages name their bundle <package>_<target>.
        ({"Kingfisher_Kingfisher.bundle/a.png": b"x"}, Level.BLOCKER),
    ):
        app = _app(tmp_path / next(iter(files)).split("/")[0], files)
        (f,) = SdkManifests().run(app, ctx(new_app=True))
        assert f.level is level


def test_new_app_rules_block_only_when_the_user_says_the_app_is_new(
    tmp_path: Path, ctx: Ctx
) -> None:
    files = {
        "Example": macho([WEB_VIEW, *_classes("NSUserDefaults")]),
        "Frameworks/Libssl.framework/Libssl": macho([]),
    }
    app = _app(tmp_path, files)
    for new_app, web_view, sdk in (
        (False, Level.DUE, Level.NOTE),
        (True, Level.BLOCKER, Level.BLOCKER),
    ):
        context = ctx(new_app=new_app)
        (shown,) = UIWebViewUse().run(app, context)
        assert shown.level is web_view and ("can't tell a new app" in shown.detail) is not new_app
        (f,) = SdkManifests().run(app, context)
        assert f.level is sdk and "Libssl is on Apple's list as OpenSSL" in f.title
        # Apps first released after the rule were accepted without the declaration.
        assert Level.BLOCKER not in _levels(PrivacyManifest().run(app, context))


def test_the_report_says_it_judged_a_new_app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _app(tmp_path, {"Example": macho([WEB_VIEW])})
    path = str(tmp_path / "Example.app")
    assert main(["check", path, "--new-app", "--only", "uiwebview"]) == 1
    assert "judged as a new app" in capsys.readouterr().out
    assert main(["check", path, "--only", "uiwebview", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["new_app"] is False
