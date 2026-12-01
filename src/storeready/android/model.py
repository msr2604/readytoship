"""The Android app model every Android check reads. Built by `load`, never by checks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from storeready.core import Facts, Identity, Platform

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
