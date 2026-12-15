"""iOS verdicts that are easy to get wrong: which level a finding gets, and which Info.plist or
SDK copy it is about. Each case was first reproduced with a synthetic app."""

from __future__ import annotations

import plistlib
from collections.abc import Callable, Sequence
from pathlib import Path

from ios_helpers import app_files, info, macho, manifest, write_app
from readytoship.core import Context, Finding, Level
from readytoship.ios.checks import (
    IpadMultitasking,
    LiquidGlass,
    SdkManifests,
    UploadSettings,
    UsageDescriptions,
)
from readytoship.ios.load import load
from readytoship.ios.model import IosApp

Ctx = Callable[..., Context]
EVENT_STORE = "_OBJC_CLASS_$_EKEventStore"
CAMERA = "_OBJC_CLASS_$_AVCapturePhotoOutput"


def _app(tmp_path: Path, files: dict[str, bytes], **plist: object) -> IosApp:
    return load([write_app(tmp_path / "Example.app", app_files(info(**plist), files))])


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


def _selectors(*names: str) -> bytes:
    return b"\0" + b"\0".join(n.encode() for n in names) + b"\0"


# --- 1. calendars -------------------------------------------------------------------------


def test_reminders_only_app_needs_no_calendar_key(tmp_path: Path, ctx: Ctx) -> None:
    code = macho([EVENT_STORE], extra=_selectors("requestFullAccessToRemindersWithCompletion:"))
    app = _app(tmp_path, {"Example": code}, NSRemindersFullAccessUsageDescription="Your lists")
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.OK]


def test_event_kit_ui_alone_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """EventKit, "Accessing the event store": on iOS 17 and later EventKitUI's editor needs
    no calendar access."""
    code = macho([EVENT_STORE, "_OBJC_CLASS_$_EKEventEditViewController"])
    (f,) = UsageDescriptions().run(_app(tmp_path, {"Example": code}), ctx())
    assert f.level is Level.NOTE and f.subject == "NSCalendarsFullAccessUsageDescription"


def test_calendar_request_without_key_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    for i, selector in enumerate(
        (
            "requestFullAccessToEventsWithCompletion:",
            "requestWriteOnlyAccessToEventsWithCompletion:",
            "requestAccessToEntityType:completion:",
        )
    ):
        code = macho([EVENT_STORE], extra=_selectors(selector))
        (f,) = UsageDescriptions().run(_app(tmp_path / str(i), {"Example": code}), ctx())
        assert f.level is Level.BLOCKER
        assert "crashes" not in (f.detail or "") and "deny" in (f.detail or "")
    write_only = {"NSCalendarsWriteOnlyAccessUsageDescription": "Add events"}
    code = macho([EVENT_STORE], extra=_selectors("requestWriteOnlyAccessToEventsWithCompletion:"))
    ok = _app(tmp_path / "w", {"Example": code}, **write_only)
    assert _levels(UsageDescriptions().run(ok, ctx())) == [Level.OK]


def test_shared_request_with_reminders_key_is_only_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """requestAccessToEntityType:completion: also requests reminders."""
    code = macho([EVENT_STORE], extra=_selectors("requestAccessToEntityType:completion:"))
    app = _app(tmp_path, {"Example": code}, NSRemindersFullAccessUsageDescription="Your lists")
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.NOTE]


def test_legacy_calendar_key_only_is_denied_not_a_crash(tmp_path: Path, ctx: Ctx) -> None:
    code = macho([EVENT_STORE], extra=_selectors("requestAccessToEntityType:completion:"))
    app = _app(tmp_path / "a", {"Example": code}, NSCalendarsUsageDescription="Your events")
    (f,) = UsageDescriptions().run(app, ctx())
    assert f.level is Level.BREAKS
    assert "NSCalendarsUsageDescription" in (f.detail or "") and "denies" in (f.detail or "")
    assert "crash" not in (f.detail or "")
    bare = _app(tmp_path / "b", {"Example": macho([EVENT_STORE])}, NSCalendarsUsageDescription="x")
    assert _levels(UsageDescriptions().run(bare, ctx())) == [Level.NOTE]


# --- 2. tracking --------------------------------------------------------------------------


def test_tracking_class_alone_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    status_only = {"Example": macho(["_OBJC_CLASS_$_ATTrackingManager"])}
    assert _levels(UsageDescriptions().run(_app(tmp_path / "a", status_only), ctx())) == [
        Level.NOTE
    ]
    asks = {
        "Example": macho(
            ["_OBJC_CLASS_$_ATTrackingManager"],
            extra=_selectors("requestTrackingAuthorizationWithCompletionHandler:"),
        )
    }
    (f,) = UsageDescriptions().run(_app(tmp_path / "b", asks), ctx())
    assert f.level is Level.BLOCKER and f.subject == "NSUserTrackingUsageDescription"


# --- 3. nested apps are judged like the app -----------------------------------------------


def test_app_clip_without_key_is_a_blocker_even_if_the_app_has_it(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "Example": macho([]),
        "AppClips/C.app/Info.plist": plistlib.dumps({"CFBundleIdentifier": "c"}),
        "AppClips/C.app/C": macho([CAMERA]),
    }
    app = _app(tmp_path / "a", files, NSCameraUsageDescription="Scan codes")
    (f,) = UsageDescriptions().run(app, ctx())
    assert f.level is Level.BLOCKER and f.subject == "AppClips/C.app:NSCameraUsageDescription"
    assert "extension" not in (f.detail or "")
    # An extension still borrows the app's permission: a note.
    ext = {
        "PlugIns/S.appex/Info.plist": plistlib.dumps({"CFBundleIdentifier": "s"}),
        "PlugIns/S.appex/S": macho([CAMERA]),
    }
    app = _app(tmp_path / "b", ext, NSCameraUsageDescription="Scan codes")
    assert _levels(UsageDescriptions().run(app, ctx())) == [Level.NOTE]


# --- 4 and 5. SDK manifests ---------------------------------------------------------------


def test_every_copy_of_an_sdk_needs_a_manifest(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "Frameworks/Kingfisher.framework/Kingfisher": macho([]),
        "Watch/W.app/Info.plist": plistlib.dumps({"CFBundleIdentifier": "w"}),
        "Watch/W.app/W": macho([]),
        "Watch/W.app/Frameworks/Kingfisher.framework/Kingfisher": macho([]),
        "Watch/W.app/Frameworks/Kingfisher.framework/PrivacyInfo.xcprivacy": manifest(),
    }
    findings = SdkManifests().run(_app(tmp_path, files), ctx())
    assert [(f.subject, f.level) for f in findings] == [("sdk:Kingfisher", Level.NOTE)]
    assert "Frameworks/Kingfisher.framework" in findings[0].title


def test_sdk_without_manifest_is_a_note_naming_the_condition(tmp_path: Path, ctx: Ctx) -> None:
    files = {"Frameworks/Kingfisher.framework/Kingfisher": macho([])}
    (f,) = SdkManifests().run(_app(tmp_path, files), ctx())
    assert f.level is Level.NOTE
    assert "if the app is new or this update adds Kingfisher" in (f.detail or "")


# --- 6. launch screen is for iPhone and iPad ----------------------------------------------


def test_launch_screen_only_for_iphone_and_ipad(tmp_path: Path, ctx: Ctx) -> None:
    for i, sdk in enumerate(("appletvos27.0", "watchos27.0", "xros27.0")):
        app = _app(tmp_path / str(i), {}, DTSDKName=sdk, UILaunchStoryboardName=None)
        assert _levels(UploadSettings().run(app, ctx())) == [Level.OK], sdk
    phone = _app(tmp_path / "p", {}, DTSDKName="iphonesimulator27.0", UILaunchStoryboardName=None)
    assert _levels(UploadSettings().run(phone, ctx())) == [Level.BLOCKER]


# --- 7. UIRequiresFullScreen on iPhone ----------------------------------------------------


def test_full_screen_on_iphone_only_app_breaks(tmp_path: Path, ctx: Ctx) -> None:
    """TN3192: with the iOS 27 SDK the key "no longer opts your app out of resizing on either
    platform"."""
    app = _app(
        tmp_path, {}, UIDeviceFamily=[1], UIRequiresFullScreen=True, DTSDKName="iphoneos27.0"
    )
    (f,) = IpadMultitasking().run(app, ctx())
    assert f.level is Level.BREAKS and "iPhone" in f.title


# --- 8. liquid glass names the plist ------------------------------------------------------


def test_liquid_glass_names_the_nested_plist(tmp_path: Path, ctx: Ctx) -> None:
    clip = plistlib.dumps({"CFBundleIdentifier": "c", "UIDesignRequiresCompatibility": True})
    files = {"AppClips/C.app/Info.plist": clip, "AppClips/C.app/C": macho([])}
    (f,) = LiquidGlass().run(_app(tmp_path, files), ctx())
    assert f.level is Level.BREAKS
    assert [e.location for e in f.evidence] == ["AppClips/C.app/Info.plist"]
    assert "AppClips/C.app/Info.plist" in f.title


def test_empty_purpose_string_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    """Build study of 2026-12-01: Mlem 2.6.1 (App Store, 2026-10-19) sets
    NSPhotoLibraryAddUsageDescription to an empty string through INFOPLIST_KEY_..."""
    saves = {"Example": macho(["_OBJC_CLASS_$_PHPhotoLibrary"])}
    found = UsageDescriptions().run(
        _app(tmp_path, saves, NSPhotoLibraryAddUsageDescription=""), ctx()
    )
    assert [(f.level, "empty" in f.title) for f in found] == [(Level.NOTE, True)]
