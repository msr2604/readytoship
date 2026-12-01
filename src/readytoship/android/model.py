"""The Android app model every Android check reads. Built by `load`, never by checks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from readytoship.core import Facts, Identity, Platform

# android:screenOrientation values that Android 16 ignores on large screens (API 36+).
LOCKED_ORIENTATIONS = frozenset(
    {
        "portrait",
        "landscape",
        "reversePortrait",
        "reverseLandscape",
        "sensorPortrait",
        "sensorLandscape",
        "userPortrait",
        "userLandscape",
    }
)

RESIZE_OPT_OUT = "android.window.PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY"

# An attribute set through a resource reference (@integer/..., @string/...), whose value
# depends on the device configuration and isn't read from the manifest.
REFERENCE = "(resource reference)"


class FormFactor(StrEnum):
    """What Google Play treats the app as; its target-API levels differ per form factor."""

    PHONE = "phone"  # phones and tablets
    WEAR = "wear"
    TV = "tv"
    AUTOMOTIVE = "automotive"
    XR = "xr"  # an app for the Android XR track (requires the XR spatial or OpenXR feature)


@dataclass(frozen=True)
class Permission:
    name: str
    max_sdk: int | None = None  # android:maxSdkVersion: only requested up to this level


@dataclass(frozen=True)
class Service:
    name: str
    # android:foregroundServiceType, as type names ("dataSync", "camera"...); None when the
    # attribute is missing, () when it is "none".
    foreground_types: tuple[str, ...] | None
    special_use_subtype: bool = False  # has a PROPERTY_SPECIAL_USE_FGS_SUBTYPE property
    types_by_reference: bool = False  # foregroundServiceType set through a resource reference
    permission: str | None = None  # android:permission: what a caller must hold to bind it


@dataclass(frozen=True)
class Activity:
    name: str
    is_launcher: bool
    orientation: str | None
    resizeable: bool | None
    min_aspect: float | None
    max_aspect: float | None
    opts_out_of_resize: bool
    theme: int | None = None  # resource id of android:theme, if set

    @property
    def restrictions(self) -> tuple[str, ...]:
        """The manifest limits that large screens ignore at API 36+."""
        found = []
        if self.orientation in LOCKED_ORIENTATIONS:
            found.append(f'screenOrientation="{self.orientation}"')
        if self.resizeable is False:
            found.append('resizeableActivity="false"')
        if self.min_aspect is not None:
            found.append(f'minAspectRatio="{self.min_aspect:g}"')
        if self.max_aspect is not None:
            found.append(f'maxAspectRatio="{self.max_aspect:g}"')
        return tuple(found)


@dataclass(frozen=True)
class Manifest:
    package: str
    version_name: str
    split: str | None  # set on config split APKs, None on the base
    min_sdk: int | None
    target_sdk: int | None
    target_sdk_is_reference: bool
    is_game: bool
    form_factor: FormFactor
    app_opts_out_of_resize: bool
    app_theme: int | None
    activities: tuple[Activity, ...]
    permissions: tuple[Permission, ...] = ()
    services: tuple[Service, ...] = ()
    app_class: str | None = None  # <application android:name>, the app's own class

    def requests(self, permission: str) -> bool:
        """The app requests this permission on current Android versions. One capped with
        maxSdkVersion is granted only on devices up to that level, so not on current ones."""
        return any(p.name == permission and p.max_sdk is None for p in self.permissions)

    def is_own_code(self, class_name: str) -> bool:
        """Whether a class is the app's own rather than a library's. Class names use the code
        namespace, which can differ from the application id (com.foo vs com.foo.debug, or
        org.mozilla.fenix vs org.mozilla.firefox), so the namespace is taken from the
        application class and launcher activities as well as the package."""
        names = [self.package, self.app_class or ""]
        names += [a.name for a in self.activities if a.is_launcher]
        roots = {_root(n) for n in names if n.count(".") >= 1}
        return _root(class_name) in roots

    def target_or_assumed(self, assumed: int) -> int:
        """The target API level; when the manifest sets it through a resource reference,
        `assumed` (a check then judges the app as if it met the level it cares about)."""
        if self.target_sdk is not None:
            return self.target_sdk
        return assumed if self.target_sdk_is_reference else 0


def _root(class_name: str) -> str:
    """com.duckduckgo.duckchat.impl.Service -> com.duckduckgo"""
    return ".".join(class_name.split(".")[:2])


@dataclass(frozen=True)
class NativeLib:
    path: str  # lib/arm64-v8a/libfoo.so; in an AAB feature module, <module>/lib/<abi>/x.so
    abi: str
    compressed: bool
    data_offset: int | None  # where its bytes start in the APK; None inside an AAB
    data: bytes  # the file's first bytes, enough for the ELF headers (load.LIB_PREFIX)

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


class PageAlignment(StrEnum):
    """How bundletool will align uncompressed native libraries when it builds APKs."""

    COMPRESSED = "compressed"  # libraries stay compressed; zip alignment doesn't matter
    UNSPECIFIED = "unspecified"  # uncompressed, and bundletool's default (4 KB) applies
    K4 = "4k"
    K16 = "16k"
    K64 = "64k"


@dataclass(frozen=True)
class AndroidApp:
    files: tuple[Path, ...]
    manifest: Manifest
    native_libs: tuple[NativeLib, ...]
    is_bundle: bool = False
    bundle_alignment: PageAlignment | None = None  # from BundleConfig.pb; None if not set
    # Resource ids of styles (themes) that set windowOptOutEdgeToEdgeEnforcement=true,
    # mapped to their names; None when the resource table couldn't be read.
    edge_to_edge_opt_outs: Mapping[int, str] | None = field(default=None)

    @property
    def identity(self) -> Identity:
        return Identity(
            Platform.ANDROID, self.manifest.package, self.manifest.version_name, self.files
        )

    def facts(self) -> Facts:
        return Facts(native_libraries=frozenset(lib.name for lib in self.native_libs))
