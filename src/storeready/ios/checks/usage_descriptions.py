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
            evidence = _evidence(app, resource)
            if not evidence:
                continue
            strong = any(e.kind == "symbol" for e in evidence)
            shown = ", ".join(f"{e.location}: {e.detail}" for e in evidence[:2])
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
        if findings:
            return findings
        return [
            Finding(
                self.info.id,
                Level.OK,
                "app",
                "Every protected resource the code uses has a purpose string.",
                source=rule.source,
            )
        ]


def _evidence(app: IosApp, resource: Resource) -> tuple[Evidence, ...]:
    """Imported classes and symbols first (strong), then selector names (weak), per binary."""
    strong: set[Evidence] = set()
    weak: set[Evidence] = set()
    for bundle in app.bundles:
        for binary in bundle.binaries:
            for symbol in (*resource.classes, *resource.symbols):
                if symbol in binary.symbols:
                    name = symbol.removeprefix("_OBJC_CLASS_$_").lstrip("_")
                    strong.add(Evidence("symbol", name, binary.path))
            for selector in resource.selectors:
                if binary.has_selector(selector):
                    weak.add(Evidence("selector", selector, binary.path))
    order = lambda e: (e.location, e.detail)  # noqa: E731
    return (*sorted(strong, key=order), *sorted(weak, key=order))


def _purpose(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
