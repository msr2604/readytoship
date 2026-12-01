"""Code that accesses a protected resource needs a purpose string in Info.plist: without one
the app crashes on access, and App Review rejects the app (App Store Connect flags it as
ITMS-90683).

Apple's key pages name the resource ("APIs that access the device's camera"), not symbols, so
the classes and selectors below are readytoship's mapping. A class reference is treated as
use; a selector name alone is weaker evidence, so it is only a note.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from readytoship.core import (
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    is_array,
)
from readytoship.ios.model import CodeBundle, IosApp, setting

DOC = CheckDoc(
    reads=("Binaries", "Info.plist"),
    what="Looks for code that uses protected resources (camera, microphone, photos, location, "
    "contacts, calendars, Bluetooth, Face ID, motion, speech, tracking, health) and checks "
    "that Info.plist has the matching `NS…UsageDescription` purpose string.",
    why="Without a purpose string, accessing the resource crashes the app, and App Review "
    "rejects apps whose code accesses these resources without one; App Store Connect also "
    "flags it on upload (ITMS-90683). Code in SDKs counts, even for features the app never "
    "uses.",
    fix="Add the purpose string with a sentence that explains why the app needs access, or "
    "remove the code, which is often an unused SDK feature.",
    example="""[BLOCKER] usage-descriptions: Protected resources the code uses have purpose strings
  - (blocker) Code uses the camera (Runner: AVCapturePhotoOutput) but Info.plist has no NSCameraUsageDescription.""",
    limitations=(
        "Use is found from imported classes and symbols. A selector name on its own is weaker "
        "evidence and is reported as a note.",
    ),
    since="0.2.0",
)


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
    # Reading photos (PHAsset) needs full access. PHPhotoLibrary alone is also how apps save
    # images, which needs only the add-only key (cross-check 2026-12-01: App Store apps such as
    # Voyager and Aura import PHPhotoLibrary with only NSPhotoLibraryAddUsageDescription).
    Resource(("NSPhotoLibraryUsageDescription",), "the photo library", _c("PHAsset")),
    Resource(
        ("NSPhotoLibraryAddUsageDescription", "NSPhotoLibraryUsageDescription"),
        "saving to the photo library",
        _c("PHPhotoLibrary"),
        symbols=("_UIImageWriteToSavedPhotosAlbum", "_UISaveVideoAtPathToSavedPhotosAlbum"),
    ),
    Resource(
        ("NSLocationWhenInUseUsageDescription",),
        "location while in use",
        _c("CLLocationManager"),
        # An "always" request needs the when-in-use string as well.
        ("requestWhenInUseAuthorization", "requestAlwaysAuthorization"),
    ),
    Resource(
        ("NSLocationAlwaysAndWhenInUseUsageDescription",),
        "location at all times",
        selectors=("requestAlwaysAuthorization",),
    ),
    Resource(("NSContactsUsageDescription",), "contacts", _c("CNContactStore")),
    Resource(
        # Since iOS 17, NSCalendarsUsageDescription alone gets every request denied.
        ("NSCalendarsFullAccessUsageDescription", "NSCalendarsWriteOnlyAccessUsageDescription"),
        "calendars",
        _c("EKEventStore"),
    ),
    Resource(
        ("NSRemindersFullAccessUsageDescription",),
        "reminders",
        selectors=("requestFullAccessToRemindersWithCompletion:",),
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
    Resource(
        ("NSHealthShareUsageDescription", "NSHealthUpdateUsageDescription"),  # read or write
        "health data",
        _c("HKHealthStore"),
    ),
)


class UsageDescriptions:
    info = CheckInfo(
        id="usage-descriptions",
        platform=Platform.IOS,
        title="Protected resources the code uses have purpose strings",
        rules=("ios.usage",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        """Code is judged against the Info.plist that governs it: an extension's or a nested
        app's own, and the app's for everything else (the app and its frameworks)."""
        rule = ctx.rule("ios.usage")
        findings = []
        devices = _devices(app)
        localized = {b.label: b.localized_keys for b in app.bundles}
        for owner, info, bundles in _plists(app):
            for resource in RESOURCES:
                if _has_purpose(info, resource, devices):
                    continue
                evidence = _evidence(bundles, resource)
                if not evidence:
                    continue
                host_has_it = owner != "the app" and _has_purpose(app.info, resource, devices)
                only_localized = bool(localized.get(owner, frozenset()) & set(resource.keys))
                findings.append(
                    self._finding(
                        owner, resource, evidence, rule.source, host_has_it, only_localized
                    )
                )
        findings += _unreadable(self.info.id, app, rule.source)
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

    def _finding(
        self,
        owner: str,
        resource: Resource,
        evidence: tuple[Evidence, ...],
        source: str,
        host_has_it: bool,
        only_localized: bool = False,
    ) -> Finding:
        strong = any(e.kind == "symbol" for e in evidence)
        if only_localized:
            why = (
                "The key is only in a localized InfoPlist.strings, which is meant to translate "
                "keys already in Info.plist. App Store Connect accepts this: accepted App Store "
                "apps ship like it. Add the key to Info.plist too, to be safe."
            )
        elif host_has_it:
            why = (
                "The app's Info.plist has this key but the extension's doesn't, so access from "
                "the extension is denied. App Store Connect accepts this: accepted App Store "
                "apps ship like it."
            )
        else:
            why = (
                "Without a purpose string, access crashes the app, and App Review rejects apps "
                "with such code (App Store Connect flags it as ITMS-90683)."
            )
        if not strong:
            why += " Only a selector name was found, so the code may never call it."
        shown = ", ".join(f"{e.location}: {e.detail}" for e in evidence[:2])
        key = resource.keys[0]
        plist = "Info.plist" if owner == "the app" else f"{owner}/Info.plist"
        return Finding(
            self.info.id,
            Level.BLOCKER if strong and not host_has_it and not only_localized else Level.NOTE,
            subject=key if owner == "the app" else f"{owner}:{key}",
            title=f"Code uses {resource.label} ({shown}) but {plist} has no {key}.",
            detail=why,
            evidence=evidence,
            fix=f"Add {key} to {plist} with a sentence saying why the app needs "
            f"{resource.label}, or remove the code (often an unused SDK feature).",
            source=source,
        )


def _has_purpose(info: Mapping[str, Any], resource: Resource, devices: Sequence[str]) -> bool:
    """A purpose string for every device the app runs on: "key~ipad" alone doesn't cover
    iPhone."""
    return all(
        any(_purpose(setting(info, key, device)) for key in resource.keys) for device in devices
    )


def _devices(app: IosApp) -> tuple[str, ...]:
    families = app.info.get("UIDeviceFamily", ())
    names = {1: "iphone", 2: "ipad"}
    found = tuple(names[f] for f in families if f in names) if is_array(families) else ()
    return found or ("iphone",)


def _plists(app: IosApp) -> list[tuple[str, Mapping[str, Any], list[CodeBundle]]]:
    """(owner label, governing Info.plist, the bundles whose code it governs). Code is
    governed by the nearest enclosing extension or nested app with its own Info.plist,
    including the frameworks inside it, and by the app's Info.plist otherwise."""
    hosts = {b.path: b for b in app.bundles if b.info is not None}
    out: list[tuple[str, Mapping[str, Any], list[CodeBundle]]] = [("the app", app.info, [])]
    by_host = {"": out[0][2]}
    for path, b in hosts.items():
        assert b.info is not None
        out.append((path, b.info, []))
        by_host[path] = out[-1][2]
    for b in app.bundles:
        by_host.get(b.host, by_host[""]).append(b)
    return out


def _evidence(bundles: list[CodeBundle], resource: Resource) -> tuple[Evidence, ...]:
    """Imported classes and symbols first (strong), then selector names (weak), per binary."""
    strong: set[Evidence] = set()
    weak: set[Evidence] = set()
    for bundle in bundles:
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


def _unreadable(check: str, app: IosApp, source: str) -> list[Finding]:
    return [
        Finding(
            check,
            Level.NOTE,
            subject=f"{b.path}:unreadable",
            title=f"Couldn't read {b.path}; the APIs it uses weren't checked.",
            detail=f"The Mach-O file is malformed or of an unknown kind ({b.error}).",
            source=source,
        )
        for b in app.unreadable
    ]
