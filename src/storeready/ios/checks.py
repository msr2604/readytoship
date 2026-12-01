"""The iOS rule checks. Each takes the app, the rule data and (when dated) a date."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from storeready.finding import Finding, Level
from storeready.ios.app import App, Binary, CodeBundle


def run_all(app: App, rules: dict[str, Any], today: date) -> list[Finding]:
    ios = rules["ios"]
    return [
        sdk(app, ios["sdk"], today),
        liquid_glass(app, ios["liquid_glass"]),
        full_screen(app, ios["full_screen"]),
        required_reason_apis(app, ios["privacy"]),
        sdk_manifests(app, ios["privacy"]),
    ]


# --- Xcode / SDK / minimum iOS --------------------------------------------------------


def built_sdk(info: dict[str, Any]) -> tuple[str, int | None]:
    """('iphoneos', 26) from DTSDKName 'iphoneos26.0'."""
    name = str(info.get("DTSDKName", ""))
    m = re.fullmatch(r"([a-z]+)(\d+)(?:\.\d+)*", name)
    return (m.group(1), int(m.group(2))) if m else (name, None)


def built_xcode(info: dict[str, Any]) -> int | None:
    """26 from DTXcode '2600' (27 from '2720')."""
    value = str(info.get("DTXcode", ""))
    return int(value) // 100 if value.isdigit() else None


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)) or (0,)


def sdk(app: App, rule: dict[str, Any], today: date) -> Finding:
    check = "xcode-sdk"
    source: str = rule["source"]
    platform, sdk_major = built_sdk(app.info)
    xcode = built_xcode(app.info)
    min_os = str(app.info.get("MinimumOSVersion", ""))
    problems = []
    if sdk_major is None or xcode is None:
        problems.append("the build doesn't record its Xcode or SDK (DTXcode / DTSDKName)")
    else:
        if xcode < rule["min_xcode"]:
            problems.append(f"built with Xcode {xcode}; uploads need Xcode {rule['min_xcode']}+")
        if sdk_major < rule["min_sdk"]:
            problems.append(
                f"built with the iOS {sdk_major} SDK; uploads need iOS {rule['min_sdk']}+"
            )
    if min_os and _version(min_os) < _version(rule["min_os"]):
        problems.append(f"MinimumOSVersion {min_os}; uploads must target iOS {rule['min_os']}+")

    note = (
        " This is a simulator build, which can't be uploaded; check an archive or .ipa."
        if platform.endswith("simulator")
        else ""
    )
    if problems:
        return Finding(
            check,
            Level.BLOCKER if today >= rule["sdk_since"] else Level.DUE,
            "App Store Connect will refuse this build.",
            detail=f"Xcode/SDK rule since {rule['sdk_since']}; iOS {rule['min_os']} minimum "
            f"since {rule['min_os_since']}.{note}",
            where=tuple(problems),
            fix=f"Build with Xcode {rule['min_xcode']}+ and set the deployment target to "
            f"iOS {rule['min_os']}+.",
            source=source,
        )
    return Finding(
        check,
        Level.NOTE if note else Level.OK,
        f"Built with Xcode {xcode} and the {platform} {sdk_major} SDK; minimum iOS {min_os}.",
        detail=note.strip(),
        source=source,
    )


# --- Liquid Glass compatibility key ------------------------------------------------------


def liquid_glass(app: App, rule: dict[str, Any]) -> Finding:
    check = "liquid-glass"
    source: str = rule["source"]
    ignored_from: int = rule["ignored_from_sdk"]
    if app.info.get("UIDesignRequiresCompatibility") is not True:
        return Finding(
            check, Level.OK, "Uses the current system design (no compatibility key).", source=source
        )
    _platform, sdk_major = built_sdk(app.info)
    fix = (
        "Update custom bars, tab bars, sheets and colours for the new design, test them, "
        "then remove UIDesignRequiresCompatibility from Info.plist."
    )
    if sdk_major is not None and sdk_major >= ignored_from:
        return Finding(
            check,
            Level.BREAKS,
            "UIDesignRequiresCompatibility is set but ignored: this build uses the new design.",
            detail=f"Apps built for iOS {ignored_from}+ always get the new design.",
            fix=fix,
            source=source,
        )
    return Finding(
        check,
        Level.BREAKS,
        f"UIDesignRequiresCompatibility keeps the old look only until you build for "
        f"iOS {ignored_from}.",
        detail=f"Apple ignores the key in apps built for iOS {ignored_from} or later.",
        fix=fix,
        source=source,
    )


# --- iPad full screen --------------------------------------------------------------------


def full_screen(app: App, rule: dict[str, Any]) -> Finding:
    check = "ipad-multitasking"
    source: str = rule["source"]
    families = app.info.get("UIDeviceFamily", [])
    on_ipad = isinstance(families, list) and 2 in families
    if not on_ipad or app.info.get("UIRequiresFullScreen") is not True:
        return Finding(check, Level.OK, "Doesn't opt out of iPad multitasking.", source=source)
    ignored_after = app.info.get("UIRequiresFullScreenIgnoredStartingWithVersion")
    return Finding(
        check,
        Level.NOTE,
        f"UIRequiresFullScreen is deprecated since iOS {rule['deprecated_in']}.",
        detail="Apple asks apps to handle iPad multitasking and resizing (see TN3192)."
        + (f" This app already ignores it from iOS {ignored_after}." if ignored_after else ""),
        fix="Support any window size on iPad, then remove UIRequiresFullScreen.",
        source=source,
    )


# --- Required-reason APIs ----------------------------------------------------------------


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    symbols: frozenset[str]  # imported symbols
    selectors: tuple[bytes, ...] = ()  # Objective-C selector names in the binary


# From Apple's NSPrivacyAccessedAPIType page; the C symbols and Foundation constants each
# category names. getattrlist and friends are listed under both file timestamp and disk
# space, so they count for whichever the manifest declares.
CATEGORIES = (
    Category(
        "NSPrivacyAccessedAPICategoryFileTimestamp",
        "file timestamps",
        frozenset(
            {
                "_stat",
                "_fstat",
                "_fstatat",
                "_lstat",
                "_getattrlist",
                "_getattrlistbulk",
                "_fgetattrlist",
                "_getattrlistat",
                "_NSFileCreationDate",
                "_NSFileModificationDate",
                "_NSURLContentModificationDateKey",
                "_NSURLCreationDateKey",
            }
        ),
        (b"fileModificationDate\0",),
    ),
    Category(
        "NSPrivacyAccessedAPICategorySystemBootTime",
        "system boot time",
        frozenset({"_mach_absolute_time"}),
        (b"systemUptime\0",),
    ),
    Category(
        "NSPrivacyAccessedAPICategoryDiskSpace",
        "disk space",
        frozenset(
            {
                "_statfs",
                "_statvfs",
                "_fstatfs",
                "_fstatvfs",
                "_getattrlist",
                "_fgetattrlist",
                "_getattrlistat",
                "_NSFileSystemFreeSize",
                "_NSFileSystemSize",
                "_NSURLVolumeAvailableCapacityKey",
                "_NSURLVolumeAvailableCapacityForImportantUsageKey",
                "_NSURLVolumeAvailableCapacityForOpportunisticUsageKey",
                "_NSURLVolumeTotalCapacityKey",
            }
        ),
    ),
    Category(
        "NSPrivacyAccessedAPICategoryActiveKeyboards",
        "active keyboards",
        frozenset(),
        (b"activeInputModes\0",),
    ),
    Category(
        "NSPrivacyAccessedAPICategoryUserDefaults",
        "user defaults",
        frozenset({"_OBJC_CLASS_$_NSUserDefaults"}),
    ),
)

_SHARED = frozenset({"_getattrlist", "_fgetattrlist", "_getattrlistat"})


def _evidence(binary: Binary, category: Category) -> list[str]:
    found = sorted(category.symbols & binary.symbols)
    found += [s.rstrip(b"\0").decode() for s in category.selectors if s in binary.data]
    return found


def _declared(bundle: CodeBundle) -> set[str]:
    types: set[str] = set()
    for manifest in bundle.manifests:
        for entry in manifest.get("NSPrivacyAccessedAPITypes", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("NSPrivacyAccessedAPIType"), str):
                types.add(entry["NSPrivacyAccessedAPIType"])
    return types


def _covered(uses: set[str], category: Category, declared: set[str]) -> bool:
    if category.id in declared:
        return True
    # getattrlist and friends belong to both file timestamps and disk space.
    return uses <= _SHARED and bool(
        declared
        & {"NSPrivacyAccessedAPICategoryFileTimestamp", "NSPrivacyAccessedAPICategoryDiskSpace"}
    )


def required_reason_apis(app: App, rule: dict[str, Any]) -> Finding:
    """BLOCKER when code clearly uses a category (an imported symbol) that no privacy
    manifest in the app declares. Apple's documented rule asks every bundle to declare its
    own use, but App Store apps ship where only the app's manifest covers a framework's use,
    so those gaps, and uses seen only as an Objective-C selector name, are notes."""
    check = "privacy-manifest"
    source: str = rule["source"]
    anywhere = set().union(*(_declared(b) for b in app.bundles))
    blockers, notes = [], []
    for bundle in app.bundles:
        own = _declared(bundle)
        where = bundle.path or "the app"
        for category in CATEGORIES:
            symbols = {s for b in bundle.binaries for s in category.symbols & b.symbols}
            selectors = {
                sel.rstrip(b"\0").decode()
                for b in bundle.binaries
                for sel in category.selectors
                if sel in b.data
            }
            uses = symbols | selectors
            if not uses or _covered(uses, category, own):
                continue
            shown = ", ".join(sorted(uses)[:3])
            if symbols and not _covered(symbols, category, anywhere):
                blockers.append(
                    f"{where}: uses {category.label} ({shown}); no manifest in the app "
                    f"declares {category.id}"
                )
            elif symbols:
                notes.append(
                    f"{where}: uses {category.label} ({shown}); declared only by another "
                    "bundle's manifest"
                )
            elif not _covered(selectors, category, anywhere):
                notes.append(
                    f"{where}: may use {category.label} (selector name {shown} found); "
                    f"nothing declares {category.id}"
                )
    if not blockers and not notes:
        return Finding(
            check, Level.OK, "Every required-reason API the code uses is declared.", source=source
        )
    if blockers:
        return Finding(
            check,
            Level.BLOCKER,
            f"{len(blockers)} required-reason API "
            f"{'use is' if len(blockers) == 1 else 'uses are'} declared nowhere in the app.",
            detail=f"Since {rule['since']} App Store Connect refuses apps that don't declare "
            "these. Found from the symbols each binary imports."
            + (f" Also {len(notes)} weaker notes, listed after." if notes else ""),
            where=tuple(blockers + ["(note) " + n for n in notes]),
            fix="Declare each category with an approved reason in the app's "
            "PrivacyInfo.xcprivacy, or update the SDK to a version that ships its own.",
            source=source,
        )
    return Finding(
        check,
        Level.NOTE,
        "Required-reason API use is covered at the app level, with gaps per bundle.",
        detail="Apple's documented rule asks each framework and extension to declare its own "
        "use; App Store apps have shipped with only the app's manifest covering it.",
        where=tuple(notes),
        fix="For the strict rule, add a PrivacyInfo.xcprivacy to each listed bundle.",
        source=source,
    )


# --- Third-party SDK manifests -----------------------------------------------------------


def sdk_manifests(app: App, rule: dict[str, Any]) -> Finding:
    """Listed SDKs show up as embedded frameworks (dynamic) or as resource bundles named
    after them (static). A static SDK with no bundle at all can't be seen from here."""
    check = "sdk-manifests"
    source: str = rule["sdk_source"]
    listed = set(rule["sdks"])
    found: dict[str, tuple[str, bool]] = {}  # sdk -> (where, has manifest)
    for b in app.bundles:
        if b.kind == "framework" and b.name in listed:
            found[b.name] = (b.path, b.has_manifest)
    for r in app.resource_bundles:
        sdk = r.sdk_name(listed)
        if sdk is not None:
            where, had = found.get(sdk, (r.name, False))
            found[sdk] = (where, had or r.has_manifest)
    if not found:
        return Finding(check, Level.OK, "No SDK from Apple's list found.", source=source)
    without = sorted(where for where, has in found.values() if not has)
    if not without:
        return Finding(
            check,
            Level.OK,
            f"{len(found)} {'SDK' if len(found) == 1 else 'SDKs'} from Apple's list, "
            "each with a privacy manifest.",
            detail=", ".join(sorted(found)),
            source=source,
        )
    return Finding(
        check,
        Level.BLOCKER,
        f"{len(without)} of {len(found)} SDKs on Apple's list ship without a privacy manifest.",
        detail="New apps, and updates that add one of these SDKs, need its privacy manifest "
        "(and a signature for binary SDKs).",
        where=tuple(without),
        fix="Update each SDK to a version that includes PrivacyInfo.xcprivacy.",
        source=source,
    )
