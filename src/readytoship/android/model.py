"""The Android app model every Android check reads. Built by `load`, never by checks."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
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

# The target level a preview SDK's codename counts as: newer than any released level.
PREVIEW_TARGET = 10_000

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
    unknown_types: int = 0  # the foregroundServiceType bits readytoship has no name for


@dataclass(frozen=True)
class Component:
    """An <activity>, <activity-alias>, <service> or <receiver>."""

    kind: str  # the element's name
    name: str


@dataclass(frozen=True)
class Provider:
    name: str
    exported: bool | None  # android:exported; None when not set
    is_file_provider: bool  # androidx (or support-library) FileProvider, or a subclass named so


@dataclass(frozen=True)
class NetworkConfig:
    """A compiled network security config: res/xml/*.xml with a <network-security-config> root."""

    path: str
    cleartext: tuple[
        str, ...
    ] = ()  # where cleartextTrafficPermitted="true": "base-config", "domain-config (example.com)"
    user_certs: tuple[
        str, ...
    ] = ()  # where <certificates src="user"> is trusted outside <debug-overrides>


@dataclass(frozen=True)
class Signer:
    """A signing certificate: where it was found and its subject name."""

    where: str  # "META-INF/CERT.RSA" (a JAR signature) or "APK Signature Scheme v2"
    subject: tuple[tuple[str, str], ...]  # (attribute, value) pairs: ("CN", "Android Debug")

    @property
    def is_debug(self) -> bool:
        """The Android SDK's debug certificate (CN=Android Debug, O=Android, C=US), which the
        build tools create in ~/.android/debug.keystore."""
        names = dict(self.subject)
        return names.get("CN") == "Android Debug" and names.get("O") == "Android"

    @property
    def name(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in self.subject)


@dataclass(frozen=True)
class SharedPaths:
    """A FileProvider paths file (res/xml/*.xml whose root is <paths>)."""

    path: str
    broad: tuple[str, ...] = ()  # entries that share the device root or a whole storage area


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
    # What is set through a resource reference the loader couldn't resolve, so its value isn't
    # known: "resizeableActivity", "minAspectRatio", "maxAspectRatio", or RESIZE_OPT_OUT.
    by_reference: tuple[str, ...] = ()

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
    # targetSdkVersion given as a preview SDK's codename ("CinnamonBun"); target_sdk is then None.
    target_sdk_codename: str | None = None
    # Split APKs the app can't run without: <manifest android:isSplitRequired> and the split
    # types bundletool records in android:requiredSplitTypes ("base__abi", "base__density").
    is_split_required: bool = False
    required_split_types: tuple[str, ...] = ()
    debuggable: bool | None = None  # <application android:debuggable>
    uses_cleartext_traffic: bool | None = None  # <application android:usesCleartextTraffic>
    has_network_security_config: bool = False  # <application android:networkSecurityConfig>
    providers: tuple[Provider, ...] = ()
    test_only: bool | None = None  # <application android:testOnly>
    max_sdk: int | None = None  # <uses-sdk android:maxSdkVersion>: not installed above it
    # What marks the app as built for Wear OS besides the watch feature: the
    # com.google.android.wearable.standalone <meta-data>, or a <uses-library> of the Wear SDK.
    wear_markers: tuple[str, ...] = ()
    # Components that have an intent filter but don't set android:exported.
    unexported: tuple[Component, ...] = ()
    # The Play Billing Library versions the manifest and its feature modules record ("7.1.1").
    billing_versions: tuple[str, ...] = ()
    # The intent actions of <queries>: the intents whose handlers the app can see.
    queried_actions: frozenset[str] = frozenset()
    # What is set through a resource reference the loader couldn't resolve, so its value isn't
    # known: an <application> attribute ("debuggable", "usesCleartextTraffic", "testOnly",
    # "resizeableActivity"), its RESIZE_OPT_OUT property, or "required" on the <uses-feature>
    # of a form factor (the app is then judged as a phone app).
    by_reference: tuple[str, ...] = ()

    def requests(self, permission: str, current: int) -> bool:
        """The app requests this permission on current Android versions; `current` is the API
        level Google Play requires apps to target. One capped with maxSdkVersion below that
        is granted only on older devices (Google documents the pattern, for example
        SCHEDULE_EXACT_ALARM with maxSdkVersion="32"), so it doesn't count."""
        return self._highest_level.get(permission, -1) >= current

    @cached_property
    def _highest_level(self) -> Mapping[str, float]:
        """The last API level on which each permission is requested."""
        highest: dict[str, float] = {}
        for p in self.permissions:
            level = math.inf if p.max_sdk is None else p.max_sdk
            highest[p.name] = max(level, highest.get(p.name, level))
        return highest

    def is_own_code(self, class_name: str) -> bool:
        """Whether a class is the app's own rather than a library's. Class names use the code
        namespace, which can differ from the application id (com.foo vs com.foo.debug, or
        org.mozilla.fenix vs org.mozilla.firefox), so the namespace is taken from the
        application class and launcher activities as well as the package."""
        classes = [self.app_class or ""] + [a.name for a in self.activities if a.is_launcher]
        roots = {_root(n) for n in classes if n.count(".") >= 1}
        if self.package.count(".") >= 1:
            roots.add(_root(self.package, is_class=False))
        return _root(class_name) in roots

    def target_or_assumed(self, assumed: int) -> int:
        """The target API level; when the manifest sets it through a resource reference,
        `assumed` (a check then judges the app as if it met the level it cares about). A preview
        SDK's codename counts as newer than every released level."""
        if self.target_sdk is not None:
            return self.target_sdk
        if self.target_sdk_codename is not None:
            return max(assumed, PREVIEW_TARGET)
        return assumed if self.target_sdk_is_reference else 0


# Namespaces shared by many unrelated owners: code hosting (io.github.alice, io.github.bob), or
# companies whose libraries are in most apps (com.google.firebase in com.google.android.apps.x).
# A class's root takes one more segment while it is one of these.
SHARED_NAMESPACES = frozenset(
    {
        "io.github",
        "com.github",
        "io.gitlab",
        "com.gitlab",
        "org.bitbucket",
        "com.google",
        "com.google.android",
        "com.google.android.apps",
        "com.android",
        "org.jetbrains",
        "com.microsoft",
        "com.amazon",
        "com.facebook",
        "com.squareup",
        "org.apache",
    }
)


def _root(name: str, is_class: bool = True) -> str:
    """com.duckduckgo.duckchat.impl.Service -> com.duckduckgo;
    io.github.alice.notes.Sync -> io.github.alice. A class name's last segment is the class, so
    it never counts towards the root; a package's does."""
    parts = name.split(".")
    size, limit = 2, len(parts) - 1 if is_class else len(parts)
    while size < limit and ".".join(parts[:size]) in SHARED_NAMESPACES:
        size += 1
    return ".".join(parts[:size])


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


@dataclass(frozen=True)
class MavenLibrary:
    group: str
    artifact: str
    version: str

    @property
    def coordinate(self) -> str:
        return f"{self.group}:{self.artifact}:{self.version}"


@dataclass(frozen=True)
class Dependencies:
    """The app's Maven dependencies, as the Android Gradle Plugin records them in a bundle. The
    other fields hold positions in `libraries`."""

    libraries: tuple[MavenLibrary, ...]
    uses: Mapping[int, tuple[int, ...]]  # what each library depends on
    direct: frozenset[int]  # what the app's own modules depend on


@dataclass(frozen=True)
class DexMarker:
    """The marker D8 or R8 writes into each DEX file it produces (formats/dex.py)."""

    tool: str  # "D8", "R8" or "L8"
    backend: str  # "dex" (it built this file) or "cf" (library code it processed earlier)
    mode: str  # "release" or "debug"; "" when the marker doesn't say


@dataclass(frozen=True)
class Dex:
    """The app's DEX files (classes*.dex), in every module or split given, taken together."""

    files: int = 0
    size: int = 0  # uncompressed bytes
    unread: int = 0  # files over the size limit or malformed; not in the counts below
    markers: frozenset[DexMarker] = frozenset()
    classes: int = 0  # classes defined in the files read
    short_names: int = 0  # of those, the ones with an obfuscator's name ("a", "bc")
    mapping: bool = False  # a bundle with R8's mapping file (proguard.map) in its metadata

    @property
    def built_by_r8(self) -> bool:
        return any(m.tool == "R8" and m.backend == "dex" for m in self.markers)


class PageAlignment(StrEnum):
    """How bundletool will align uncompressed native libraries when it builds APKs."""

    COMPRESSED = "compressed"  # libraries stay compressed; zip alignment doesn't matter
    # Uncompressed, with no alignment asked for: bundletool before 1.17.0 then aligns to 4 KB.
    UNSPECIFIED = "unspecified"
    K4 = "4k"
    K16 = "16k"
    K64 = "64k"


@dataclass(frozen=True)
class AndroidApp:
    files: tuple[Path, ...]
    manifest: Manifest
    native_libs: tuple[NativeLib, ...]
    is_bundle: bool = False
    # How bundletool will store native libraries, from BundleConfig.pb and the defaults of the
    # bundletool version that built the bundle; None when BundleConfig.pb is missing or unreadable.
    bundle_alignment: PageAlignment | None = None
    bundletool_version: str | None = None  # BundleConfig.bundletool.version, if set
    # Resource ids of styles (themes) that set windowOptOutEdgeToEdgeEnforcement=true,
    # mapped to their names; None when the resource table couldn't be read.
    edge_to_edge_opt_outs: Mapping[int, str] | None = field(default=None)
    # Styles that set it through a resource reference readytoship couldn't resolve.
    edge_to_edge_maybe: Mapping[int, str] = field(default_factory=dict)
    # dependencies.pb as it is in a bundle that has one; read only to trace a library (origins).
    dependencies: bytes | None = None
    split_names: tuple[str, ...] = ()  # android:split of each split APK given ("config.x86_64")
    network_configs: tuple[NetworkConfig, ...] = ()
    shared_paths: tuple[SharedPaths, ...] = ()
    # The certificates of the base APK's or the bundle's signatures (JAR, v2, v3); () when
    # unsigned.
    signers: tuple[Signer, ...] = ()
    unread_signatures: tuple[str, ...] = ()  # where a signature is that couldn't be read
    dex: Dex = field(default_factory=Dex)
    # Libraries the build names, from a bundle's dependencies.pb and from the version files
    # libraries leave in the app (META-INF/<group>_<artifact>.version, <artifact>.properties).
    # The group is "" when a properties file doesn't say and can't be inferred.
    libraries: tuple[MavenLibrary, ...] = ()
    # Whether dependencies.pb was read, so `libraries` holds all of them; version files name
    # only some.
    libraries_listed: bool = False

    @property
    def identity(self) -> Identity:
        return Identity(
            Platform.ANDROID, self.manifest.package, self.manifest.version_name, self.files
        )

    def facts(self) -> Facts:
        return Facts(native_libraries=frozenset(lib.name for lib in self.native_libs))
