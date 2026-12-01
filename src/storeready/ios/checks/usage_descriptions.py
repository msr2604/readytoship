"""Code that accesses a protected resource needs a purpose string in Info.plist: without one
the app can crash on access, and App Review rejects it.

Apple's key pages name the resource ("APIs that access the device's camera"), not symbols, so
the classes and selectors below are storeready's mapping. A class reference is treated as
use; a selector name alone is weaker and only a note until calibration trusts it.
"""

from __future__ import annotations

from dataclasses import dataclass

from storeready.core import CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp


@dataclass(frozen=True)
class Resource:
    keys: tuple[str, ...]  # any one of these satisfies it
    label: str
    classes: tuple[str, ...] = ()
    selectors: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()


def _c(*names: str) -> tuple[str, ...]:
    return tuple(f"_OBJC_CLASS_$_{n}" for n in names)


RESOURCES = (
    Resource(
        ("NSCameraUsageDescription",),
        "the camera",
        _c("AVCapturePhotoOutput", "AVCaptureVideoDataOutput", "AVCaptureMovieFileOutput"),
    ),
    Resource(
        ("NSMicrophoneUsageDescription",),
        "the microphone",
        _c("AVAudioRecorder"),
        ("requestRecordPermission:",),
    ),
    Resource(
        ("NSPhotoLibraryUsageDescription",), "the photo library", _c("PHPhotoLibrary", "PHAsset")
    ),
    Resource(
        ("NSPhotoLibraryAddUsageDescription", "NSPhotoLibraryUsageDescription"),
        "saving to the photo library",
        symbols=("_UIImageWriteToSavedPhotosAlbum", "_UISaveVideoAtPathToSavedPhotosAlbum"),
    ),
    Resource(
        ("NSLocationWhenInUseUsageDescription",),
        "location while in use",
        _c("CLLocationManager"),
        ("requestWhenInUseAuthorization",),
    ),
    Resource(
        ("NSLocationAlwaysAndWhenInUseUsageDescription",),
        "location at all times",
        selectors=("requestAlwaysAuthorization",),
    ),
    Resource(("NSContactsUsageDescription",), "contacts", _c("CNContactStore")),
    Resource(
        (
            "NSCalendarsFullAccessUsageDescription",
            "NSCalendarsWriteOnlyAccessUsageDescription",
            "NSCalendarsUsageDescription",
        ),
        "calendars",
        _c("EKEventStore"),
    ),
    Resource(
        ("NSBluetoothAlwaysUsageDescription",),
        "Bluetooth",
        _c("CBCentralManager", "CBPeripheralManager"),
    ),
    Resource(
        ("NSFaceIDUsageDescription",),
        "Face ID",
        selectors=("evaluatePolicy:localizedReason:reply:",),
    ),
    Resource(
        ("NSMotionUsageDescription",),
        "motion data",
        _c(
            "CMPedometer",
            "CMMotionActivityManager",
            "CMSensorRecorder",
            "CMMovementDisorderManager",
        ),
    ),
    Resource(
        ("NSSpeechRecognitionUsageDescription",), "speech recognition", _c("SFSpeechRecognizer")
    ),
    Resource(
        ("NSUserTrackingUsageDescription",),
        "tracking (AppTrackingTransparency)",
        _c("ATTrackingManager"),
    ),
    Resource(("NSHealthShareUsageDescription",), "health data", _c("HKHealthStore")),
)


class UsageDescriptions:
    info = CheckInfo(
        id="usage-descriptions",
        platform=Platform.IOS,
        title="Protected resources the code uses have purpose strings",
        rules=("ios.usage",),
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.usage")
        findings = []
        for resource in RESOURCES:
            if any(_purpose(app.info.get(key)) for key in resource.keys):
                continue
            strong = sorted(
                {
                    f"{b.path}: {s.removeprefix('_OBJC_CLASS_$_').lstrip('_')}"
                    for bundle in app.bundles
                    for b in bundle.binaries
                    for s in (*resource.classes, *resource.symbols)
                    if s in b.symbols
                }
            )
            weak = sorted(
                {
                    f"{b.path}: {s}"
                    for bundle in app.bundles
                    for b in bundle.binaries
                    for s in resource.selectors
                    if b.has_selector(s)
                }
            )
            if not strong and not weak:
                continue
            evidence = tuple(
                [Evidence("symbol", e.split(": ", 1)[1], e.split(": ", 1)[0]) for e in strong]
                + [Evidence("selector", e.split(": ", 1)[1], e.split(": ", 1)[0]) for e in weak]
            )
            shown = ", ".join((strong or weak)[:2])
            key = resource.keys[0]
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER if strong else Level.NOTE,
                    subject=key,
                    title=f"Code uses {resource.label} ({shown}) but Info.plist has no {key}.",
                    detail="Without a purpose string, access can crash the app and App Review "
                    "rejects it."
                    + (
                        ""
                        if strong
                        else " Only a selector name was found, so the code may never call it."
                    ),
                    evidence=evidence,
                    fix=f"Add {key} to Info.plist with a sentence saying why the app needs "
                    f"{resource.label}, or remove the code (often an unused SDK feature).",
                    source=rule.source,
                    strong_level=None if strong else Level.BLOCKER,
                )
            )
        if not findings:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Every protected resource the code uses has a purpose string.",
                    source=rule.source,
                )
            ]
        return findings


def _purpose(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
