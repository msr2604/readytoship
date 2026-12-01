"""Apple's required-reason API categories and how storeready recognises their use in a binary.

Shared by the privacy checks. The category ids and the APIs each covers come from Apple's
NSPrivacyAccessedAPIType documentation; the approved reason codes live in rules.toml.
"""

from __future__ import annotations

from dataclasses import dataclass

from storeready.ios.model import CodeBundle

FILE_TIMESTAMP = "NSPrivacyAccessedAPICategoryFileTimestamp"
BOOT_TIME = "NSPrivacyAccessedAPICategorySystemBootTime"
DISK_SPACE = "NSPrivacyAccessedAPICategoryDiskSpace"
ACTIVE_KEYBOARDS = "NSPrivacyAccessedAPICategoryActiveKeyboards"
USER_DEFAULTS = "NSPrivacyAccessedAPICategoryUserDefaults"


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    symbols: frozenset[str]  # imported C symbols and Foundation constants / classes
    selectors: tuple[str, ...] = ()  # Objective-C selector names (weaker evidence)

    @property
    def short(self) -> str:
        return self.id.removeprefix("NSPrivacyAccessedAPICategory")


# getattrlist and friends are listed under both file timestamps and disk space, so they
# count for whichever of the two a manifest declares.
SHARED = frozenset({"_getattrlist", "_fgetattrlist", "_getattrlistat"})

CATEGORIES = (
    Category(
        FILE_TIMESTAMP,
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
        ("fileModificationDate",),
    ),
    Category(BOOT_TIME, "system boot time", frozenset({"_mach_absolute_time"}), ("systemUptime",)),
    Category(
        DISK_SPACE,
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
    Category(ACTIVE_KEYBOARDS, "active keyboards", frozenset(), ("activeInputModes",)),
    Category(USER_DEFAULTS, "user defaults", frozenset({"_OBJC_CLASS_$_NSUserDefaults"})),
)

BY_ID = {c.id: c for c in CATEGORIES}


@dataclass(frozen=True)
class Use:
    """How one bundle's code uses one category."""

    category: Category
    symbols: frozenset[str]
    selectors: frozenset[str]

    @property
    def all(self) -> frozenset[str]:
        return self.symbols | self.selectors


def uses(bundle: CodeBundle) -> list[Use]:
    found = []
    for category in CATEGORIES:
        symbols = frozenset(s for b in bundle.binaries for s in category.symbols & b.symbols)
        selectors = frozenset(
            s for b in bundle.binaries for s in category.selectors if b.has_selector(s)
        )
        if symbols or selectors:
            found.append(Use(category, symbols, selectors))
    return found


def covered(names: frozenset[str], category: Category, declared: frozenset[str]) -> bool:
    if category.id in declared:
        return True
    return names <= SHARED and bool(declared & {FILE_TIMESTAMP, DISK_SPACE})
