"""Code that accesses a protected resource needs a purpose string in Info.plist: without one
access fails and may crash the app, and App Review rejects the app (App Store Connect flags it
as ITMS-90683).

Apple's key pages name the resource ("APIs that access the device's camera"), not symbols, so
the classes and selectors below are readytoship's mapping. A class reference is treated as
use; a selector name alone is weaker evidence, so it is only a note. For calendars and tracking
it is the other way round: the class is also used without asking for access (EventKitUI's
editor, reading the tracking status), so only the selector that requests access is treated as
use and the class alone is a note. The microphone's access requests also count as use.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    is_array,
)
from readytoship.ios import unread
from readytoship.ios.model import Binary, CodeBundle, IosApp, setting, settings

DOC = CheckDoc(
    reads=("Binaries", "Info.plist"),
    what="Looks for code that uses one of these protected resources: camera, microphone, "
    "photos, location, contacts, calendars, reminders, Bluetooth, Face ID, motion, speech, "
    "tracking, health, the media library, NFC and HomeKit. For each one the code uses, it "
    "checks that Info.plist has the matching purpose string (`NS…UsageDescription`, "
    "`NFCReaderUsageDescription`).",
    why="Without a purpose string, attempts to access the resource fail and might crash the app "
    "(for calendars, iOS "
    "17 and later deny the request instead), and App Review rejects apps whose code accesses "
    "these resources without one; App Store Connect also "
    "flags it on upload (ITMS-90683). Code in SDKs counts, even for features the app never "
    "uses.",
    fix="Add the purpose string with a sentence that explains why the app needs access, or "
    "remove the code, which is often an unused SDK feature.",
    example="""BLOCKER: the store refuses it now

  Code uses the camera (Runner: AVCapturePhotoOutput) but Info.plist has no NSCameraUsageDescription.  [usage-descriptions]""",
    limitations=(
        "Only the resources listed above are checked. Other purpose strings (the local network, "
        "Siri and others) are not, so a pass doesn't mean every purpose string is there.",
        "Use is found from imported classes and symbols. A selector name on its own is weaker "
        "evidence and is reported as a note.",
        "The camera and the microphone are found from the capture classes that only make sense "
        "for one of them (outputs, the preview layer, the document camera, ARKit's session). "
        "`AVCaptureSession` and `AVCaptureDevice` alone serve both, and the torch, so they don't "
        "count.",
        "Photos: `PHPhotoLibrary` alone is how apps save images, which needs only "
        "`NSPhotoLibraryAddUsageDescription`. Reading photos (`PHAsset`) or using albums "
        "(`PHAssetCollection`, `PHAssetCollectionChangeRequest`, `PHCollectionList`) needs "
        "`NSPhotoLibraryUsageDescription`, since add-only access can't fetch or change an album. "
        "When `PHPhotoLibrary` only sets up the system photo picker "
        "(`PHPickerConfiguration(photoLibrary:)`), that is a note: the picker needs no "
        "permission, but App Store Connect goes by the names in the binary, and whether it "
        "refuses this case isn't known.",
        "The microphone is also found from the selectors that request access "
        "(`requestRecordPermission:`, `requestRecordPermissionWithCompletionHandler:`).",
        "Calendars and tracking are judged by the selectors that request access "
        "(`requestFullAccessToEventsWithCompletion:`, `requestWriteOnlyAccessToEventsWithCompletion:`, "
        "`requestAccessToEntityType:completion:`, `requestTrackingAuthorizationWithCompletionHandler:`, "
        "`requestTrackingAuthorizationPreferringExpandedInterface:additionalInformationAction:completionHandler:`). "
        "`EKEventStore` or `ATTrackingManager` alone is only a note: presenting EventKitUI's editor "
        "needs no calendar access on iOS 17 and later, and reading the tracking status needs no "
        "purpose string.",
        "Since iOS 17, calendar access needs `NSCalendarsFullAccessUsageDescription` or "
        "`NSCalendarsWriteOnlyAccessUsageDescription`; with only the older "
        "`NSCalendarsUsageDescription`, iOS denies every request instead of crashing, so that "
        "is reported as breaks.",
        "In an app downloaded from the App Store the selector names are encrypted, so requests "
        "for calendars or tracking, and resources found only by a selector, can't be seen. A "
        "note says so. The `.ipa` you export for upload isn't encrypted.",
        "Code in an extension is judged against the extension's own Info.plist; if only the "
        "app has the key, that is a note. App Clips and Watch apps run as their own apps, so "
        "they are judged like the app.",
    ),
    since="0.2.0",
)


# Apple, "Requesting access to protected resources": without a valid purpose string "attempts
# to access the resource fail, and might cause your app to crash".
FAILS = "attempts to access the resource fail and might crash the app"


@dataclass(frozen=True)
class Resource:
    keys: tuple[str, ...]  # any one of these satisfies it
    label: str
    classes: tuple[str, ...] = ()  # strong evidence
    selectors: tuple[str, ...] = ()  # weak evidence: a selector name alone
    symbols: tuple[str, ...] = ()  # strong evidence
    requests: tuple[str, ...] = ()  # selectors that request access: strong evidence
    weak_classes: tuple[str, ...] = ()  # classes also used without access: weak evidence
    # Evidence `shared_with` explains instead (EKEventStore and requestAccessToEntityType:
    # serve reminders too): with one of those keys present, shared classes don't count and
    # shared requests are only weak.
    shared: tuple[str, ...] = ()
    shared_with: tuple[str, ...] = ()
    legacy: tuple[str, ...] = ()  # older keys iOS no longer honours: requests are denied
    effect: str = FAILS  # what happens without the key


def _c(*names: str) -> tuple[str, ...]:
    return tuple(f"_OBJC_CLASS_$_{n}" for n in names)


PHOTO_LIBRARY = "_OBJC_CLASS_$_PHPhotoLibrary"
# PHPickerConfiguration(photoLibrary:), the initializer that takes PHPhotoLibrary.shared():
# from Swift as a symbol, from Objective-C as a class and a selector.
_SWIFT_PICKER_INIT = "_$s8PhotosUI21PHPickerConfigurationV12photoLibrary"
_OBJC_PICKER = ("_OBJC_CLASS_$_PHPickerConfiguration", "initWithPhotoLibrary:")
# Any of these means the code does more with PHPhotoLibrary than hand it to the picker. The
# unspecific names (CLLocationManager has authorizationStatus too) count on purpose: Apple
# refused an app that only picks photos (ITMS-90683, github.com/vitalyiegorov/suuudokuuu/
# pull/815) because its picker plugin links photo library APIs, so only the clear case is
# reported as less.
_LIBRARY_CLASSES = _c(
    "PHAsset", "PHAssetChangeRequest", "PHAssetCollection", "PHAssetCollectionChangeRequest",
    "PHAssetCreationRequest", "PHAssetResourceManager", "PHCollectionList", "PHImageManager",
)  # fmt: skip
_LIBRARY_SELECTORS = (
    "authorizationStatus",
    "authorizationStatusForAccessLevel:",
    "performChanges:completionHandler:",
    "performChangesAndWait:error:",
    "registerAvailabilityObserver:",
    "registerChangeObserver:",
    "requestAuthorization:",
    "requestAuthorizationForAccessLevel:handler:",
)


RESOURCES = (
    # Classes that only make sense with the camera: a QR scanner needs no more than a metadata
    # output and a preview layer. AVCaptureSession and AVCaptureDevice are left out: they also
    # record audio and switch the torch, which need no camera purpose string.
    Resource(
        ("NSCameraUsageDescription",),
        "the camera",
        _c(
            "AVCapturePhotoOutput",
            "AVCaptureVideoDataOutput",
            "AVCaptureMovieFileOutput",
            "AVCaptureMetadataOutput",
            "AVCaptureDepthDataOutput",
            "AVCaptureStillImageOutput",
            "AVCaptureVideoPreviewLayer",
            "VNDocumentCameraViewController",
            "ARSession",
        ),
    ),
    Resource(
        ("NSMicrophoneUsageDescription",),
        "the microphone",
        _c("AVAudioRecorder", "AVCaptureAudioDataOutput"),
        # AVAudioSession's request, and AVAudioApplication's since iOS 17. A request for access
        # is use, as for calendars: App Store Connect refused Nimiq Pay 2.22.0 (ITMS-90683,
        # github.com/nimiq/nimiq-pay-app/pull/34), whose only evidence was this selector in a
        # camera plugin.
        requests=("requestRecordPermission:", "requestRecordPermissionWithCompletionHandler:"),
    ),
    # Reading photos (PHAsset) needs full access, and so do albums: add-only access ("Your app
    # can only add to the user's photo library", PHAccessLevel.addOnly) can't fetch or change
    # an album. App Store Connect refused Dienstplan 0.19.0 (ITMS-90683, NSPhotoLibrary-
    # UsageDescription; github.com/lusu007/dienstplan/pull/449), which saves into an album
    # through PHAssetCollection and PHAssetCollectionChangeRequest. PHPhotoLibrary alone is also
    # how apps save images, which needs only the add-only key (cross-check 2026-12-01: App
    # Store apps such as Voyager and Aura import PHPhotoLibrary with only
    # NSPhotoLibraryAddUsageDescription). The refusals looked at on 2026-12-23 that name the full
    # key although the app had the add-only one (github.com/Youplala/parisgo/pull/42,
    # github.com/KM-opensource-crypto-wallet/mobile_app/pull/153) ship libraries that also read
    # photos (PHAsset), so the first resource covers them.
    Resource(
        ("NSPhotoLibraryUsageDescription",),
        "the photo library",
        _c("PHAsset", "PHAssetCollection", "PHAssetCollectionChangeRequest", "PHCollectionList"),
    ),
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
    # "Accessing the event store" (EventKit): on iOS 17 and later EventKitUI's editor runs out
    # of process and needs no calendar access, and with no key or only NSCalendarsUsageDescription
    # iOS denies every access request.
    Resource(
        ("NSCalendarsFullAccessUsageDescription", "NSCalendarsWriteOnlyAccessUsageDescription"),
        "calendars",
        requests=(
            "requestFullAccessToEventsWithCompletion:",
            "requestWriteOnlyAccessToEventsWithCompletion:",
            "requestAccessToEntityType:completion:",
        ),
        weak_classes=_c("EKEventStore"),
        shared=("_OBJC_CLASS_$_EKEventStore", "requestAccessToEntityType:completion:"),
        shared_with=("NSRemindersFullAccessUsageDescription", "NSRemindersUsageDescription"),
        legacy=("NSCalendarsUsageDescription",),
        effect="iOS 17 and later deny every access request",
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
    # Only the request needs the key; ad SDKs reference ATTrackingManager to read the status.
    Resource(
        ("NSUserTrackingUsageDescription",),
        "tracking (AppTrackingTransparency)",
        requests=(
            "requestTrackingAuthorizationWithCompletionHandler:",
            # iOS 27.2: the request with an Additional Information button.
            "requestTrackingAuthorizationPreferringExpandedInterface:"
            "additionalInformationAction:completionHandler:",
        ),
        weak_classes=_c("ATTrackingManager"),
    ),
    Resource(
        ("NSHealthShareUsageDescription", "NSHealthUpdateUsageDescription"),  # read or write
        "health data",
        _c("HKHealthStore"),
    ),
    Resource(("NSAppleMusicUsageDescription",), "the media library", _c("MPMediaLibrary")),
    Resource(
        ("NFCReaderUsageDescription",),
        "NFC",
        _c(
            "NFCNDEFReaderSession",
            "NFCTagReaderSession",
            "NFCVASReaderSession",
            "NFCPaymentTagReaderSession",
        ),
    ),
    Resource(("NSHomeKitUsageDescription",), "HomeKit data", _c("HMHomeManager")),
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
        for owner, kind, info, bundles in _plists(app):
            for resource in RESOURCES:
                if _has_purpose(info, resource.keys, devices):
                    continue
                explained = _has_any(info, resource.shared_with)
                evidence, strong = _evidence(bundles, resource, explained)
                if not evidence:
                    continue
                # Only an extension borrows its host's permission; App Clips and Watch apps
                # are apps of their own and crash or are denied like one.
                host_has_it = kind == "extension" and _has_purpose(app.info, resource.keys, devices)
                only_localized = bool(localized.get(owner, frozenset()) & set(resource.keys))
                legacy = bool(resource.legacy) and _has_purpose(info, resource.legacy, devices)
                empty = any(isinstance(info.get(k), str) for k in resource.keys)
                findings.append(
                    self._finding(
                        owner,
                        resource,
                        evidence,
                        strong,
                        rule.source,
                        host_has_it,
                        only_localized,
                        legacy,
                        empty,
                        picker_only=not strong and PHOTO_LIBRARY in resource.classes,
                    )
                )
        findings += unread.notes(self.info.id, app, rule.source)
        findings += _javascript_runtimes(self.info.id, app, rule.source)
        if findings:
            return findings
        return [
            Finding(
                self.info.id,
                Level.OK,
                "app",
                "Each protected resource readytoship checks for has a purpose string where the "
                "code uses it.",
                source=rule.source,
            )
        ]

    def _finding(
        self,
        owner: str,
        resource: Resource,
        evidence: tuple[Evidence, ...],
        strong: bool,
        source: str,
        host_has_it: bool,
        only_localized: bool = False,
        legacy: bool = False,
        empty: bool = False,
        picker_only: bool = False,
    ) -> Finding:
        key = resource.keys[0]
        plist = "Info.plist" if owner == "the app" else f"{owner}/Info.plist"
        level = Level.BLOCKER if strong else Level.NOTE
        if empty and not only_localized:
            level = Level.NOTE
            why = (
                "The key is there but its text is empty. Apple's rule is that a purpose string "
                "\"isn't blank and doesn't consist solely of whitespace characters\". App Store "
                "Connect accepts this (accepted App Store apps ship like it), but iOS shows the "
                "user no reason, and App Review asks for a clear one."
            )
        elif only_localized:
            level = Level.NOTE
            why = (
                "The key is only in a localized InfoPlist.strings, which is meant to translate "
                "keys already in Info.plist. App Store Connect accepts this: accepted App Store "
                "apps ship like it. Add the key to Info.plist too, to be safe."
            )
        elif host_has_it:
            level = Level.NOTE
            why = (
                "The app's Info.plist has this key but the extension's doesn't, so access from "
                "the extension is denied. App Store Connect accepts this: accepted App Store "
                "apps ship like it."
            )
        elif picker_only:
            why = (
                "PHPhotoLibrary is only used to set up the system photo picker, which needs no "
                "permission. App Store Connect goes by the names in the binary, though, and has "
                "refused apps that only link photo library code (ITMS-90683); whether it "
                "refuses this case isn't known."
            )
        elif legacy:
            level = Level.BREAKS if strong else Level.NOTE
            why = (
                f"{plist} has only the older {', '.join(resource.legacy)}. Since iOS 17, "
                f"iOS denies every access request unless {' or '.join(resource.keys)} is set."
            )
        else:
            why = (
                f"Without a purpose string, {resource.effect}, and App Review rejects apps "
                "with such code (App Store Connect flags it as ITMS-90683)."
            )
        if not strong and not picker_only:
            if resource.requests:
                names = ", ".join(n.removeprefix("_OBJC_CLASS_$_") for n in resource.weak_classes)
                why += (
                    f" No request for access was found, only {names} or a selector name, "
                    "which is also used without asking for access."
                )
            else:
                why += " Only a selector name was found, so the code may never call it."
        shown = ", ".join(f"{e.location}: {e.detail}" for e in evidence[:2])
        if picker_only:
            return Finding(
                self.info.id,
                level,
                subject=key if owner == "the app" else f"{owner}:{key}",
                title=f"Code links the photo library for the photo picker ({shown}) and {plist} "
                "has no purpose string for it.",
                detail=why,
                evidence=evidence,
                fix=f"To be safe, add NSPhotoLibraryUsageDescription to {plist}, the key Apple's "
                "refusals name. The picker never shows it.",
                source=source,
            )
        fix = (
            f"Add {key} to {plist} with a sentence saying why the app needs "
            f"{resource.label}, or remove the code (often an unused SDK feature)."
        )
        if PHOTO_LIBRARY in resource.classes:
            fix += (
                " If the code also reads photos, or App Store Connect names it, add "
                "NSPhotoLibraryUsageDescription."
            )
        return Finding(
            self.info.id,
            level,
            subject=key if owner == "the app" else f"{owner}:{key}",
            title=f"Code uses {resource.label} ({shown}) but {plist} has "
            + (f"an empty {key}." if empty and not only_localized else f"no {key}."),
            detail=why,
            evidence=evidence,
            fix=fix,
            source=source,
        )


def _has_purpose(info: Mapping[str, Any], keys: Sequence[str], devices: Sequence[str]) -> bool:
    """A purpose string for every device the app runs on: "key~ipad" alone doesn't cover
    iPhone."""
    return all(any(_purpose(setting(info, key, device)) for key in keys) for device in devices)


def _has_any(info: Mapping[str, Any], keys: Sequence[str]) -> bool:
    """A purpose string for any device."""
    return any(_purpose(v) for key in keys for v in settings(info, key))


def _devices(app: IosApp) -> tuple[str, ...]:
    families = app.info.get("UIDeviceFamily", ())
    names = {1: "iphone", 2: "ipad"}
    found = (
        tuple(names[f] for f in families if isinstance(f, int) and f in names)
        if is_array(families)
        else ()
    )
    return found or ("iphone",)


def _plists(app: IosApp) -> list[tuple[str, str, Mapping[str, Any], list[CodeBundle]]]:
    """(owner label, owner kind, governing Info.plist, the bundles whose code it governs).
    Code is governed by the nearest enclosing extension or nested app with its own
    Info.plist, including the frameworks inside it, and by the app's Info.plist otherwise."""
    hosts = {b.path: b for b in app.bundles if b.info is not None and b.path}
    out: list[tuple[str, str, Mapping[str, Any], list[CodeBundle]]] = [
        ("the app", "app", app.info, [])
    ]
    by_host = {"": out[0][3]}
    for path, b in hosts.items():
        assert b.info is not None
        out.append((path, b.kind, b.info, []))
        by_host[path] = out[-1][3]
    for b in app.bundles:
        by_host.get(b.host, by_host[""]).append(b)
    return out


def _evidence(
    bundles: list[CodeBundle], resource: Resource, explained: bool = False
) -> tuple[tuple[Evidence, ...], bool]:
    """(evidence, whether any of it is strong): strong evidence first, then weak, per binary.
    `explained`: a `shared_with` key is present, so shared evidence counts less."""
    strong: set[Evidence] = set()
    weak: set[Evidence] = set()

    def symbol(name: str) -> Evidence:
        return Evidence("symbol", name.removeprefix("_OBJC_CLASS_$_").lstrip("_"), path)

    for bundle in bundles:
        for binary in bundle.binaries:
            path = binary.path
            for name in (*resource.classes, *resource.symbols):
                if name in binary.symbols:
                    picker = name == PHOTO_LIBRARY and _only_for_picker(binary)
                    (weak if picker else strong).add(symbol(name))
            for name in resource.weak_classes:
                if name in binary.symbols and not (explained and name in resource.shared):
                    weak.add(symbol(name))
            for selector in resource.requests:
                if binary.has_selector(selector):
                    found = Evidence("selector", selector, path)
                    (weak if explained and selector in resource.shared else strong).add(found)
            for selector in resource.selectors:
                if binary.has_selector(selector):
                    weak.add(Evidence("selector", selector, path))
    order = lambda e: (e.location, e.detail)  # noqa: E731
    return (*sorted(strong, key=order), *sorted(weak, key=order)), bool(strong)


def _only_for_picker(binary: Binary) -> bool:
    """Whether a binary that imports PHPhotoLibrary shows no use of it but the photo picker's.
    False when its selectors can't all be read, since the use could be among them."""
    if binary.error or binary.encrypted:
        return False
    picker_class, picker_init = _OBJC_PICKER
    picker = any(s.startswith(_SWIFT_PICKER_INIT) for s in binary.symbols) or (
        picker_class in binary.symbols and binary.has_selector(picker_init)
    )
    return (
        picker
        and binary.symbols.isdisjoint(_LIBRARY_CLASSES)
        and not any(binary.has_selector(s) for s in _LIBRARY_SELECTORS)
    )


def _purpose(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


# Frameworks that let app code in JavaScript call any iOS API at run time. Their binaries carry
# metadata for the whole SDK, not the calls the app makes, so purpose strings can't be judged.
_JS_RUNTIMES = ("NativeScript.framework",)


def _javascript_runtimes(check: str, app: IosApp, source: str) -> list[Finding]:
    return [
        Finding(
            check,
            Level.NOTE,
            subject=f"{b.path}:javascript",
            title=f"{b.name} lets JavaScript call iOS APIs; those calls weren't checked.",
            detail="The app's JavaScript can request protected resources (camera, location, "
            "calendars, tracking and others) that its binaries don't show. Check that every "
            "permission the JavaScript requests has its purpose string in Info.plist.",
            source=source,
            tags=(UNCHECKED,),
        )
        for b in app.bundles
        if b.kind == "framework" and PurePosixPath(b.path).name in _JS_RUNTIMES
    ]
