"""The iOS app model every iOS check reads. Built by `load`, never by checks."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from readytoship.core import Facts, Identity, Platform, is_array

# A selector-like name between two NULs, as in __objc_methname.
_SELECTOR = re.compile(rb"(?<=\0)[A-Za-z_][A-Za-z0-9_:]{0,255}(?=\0)")
# DTSDKName ("iphoneos26.0") and DTXcode ("2600"). ASCII digits only and only a few of them:
# "\d" also matches digits of other scripts, which int() reads as numbers, and int() refuses
# very long ones. A value that doesn't match reads as missing.
_SDK = re.compile(r"([a-z]+)([0-9]{1,4})(?:\.[0-9]{1,4})*")
_XCODE = re.compile(r"[0-9]{1,6}")
_IOS = ("iphoneos", "iphonesimulator")


@dataclass(frozen=True)
class Binary:
    path: str  # relative to the .app
    symbols: frozenset[str]  # imported (undefined external) symbols
    names: frozenset[bytes] = frozenset()  # Objective-C selectors (__objc_methname)
    error: str = ""  # why the binary couldn't be parsed; its symbols are then unknown
    partial: bool = False  # the error is about some architecture slices; the others were read
    encrypted: bool = False  # by the App Store: its selectors can't be read, its symbols can

    @staticmethod
    def names_in(data: bytes) -> frozenset[bytes]:
        """Every selector-like string in a binary. Used only when the binary, or a slice of
        it, can't be parsed; otherwise names come from its __objc_methname section
        (macho.read)."""
        return frozenset(_SELECTOR.findall(data))

    @property
    def unread(self) -> str:
        """What `error` is about, for a note: the binary, or the part of it left out."""
        return f"part of {self.path}" if self.partial else self.path

    def has_selector(self, name: str) -> bool:
        """Selector names sit NUL-separated in __objc_methname; whole names only, so that
        "systemUptime" doesn't match "_systemUptime"."""
        return name.encode() in self.names


@dataclass(frozen=True)
class PrivacyManifest:
    path: str  # relative to the .app
    content: Mapping[str, Any] | None  # read-only; None when not a readable property list
    error: str = ""
    # In the old NeXTSTEP text format, which Apple's tools read and this reader doesn't.
    unknown_format: bool = False
    # An XML comment that holds "--", which XML forbids. plutil accepts it; App Store Connect
    # refused an upload for it (ITMS-91056, github.com/lollipopkit/ServerBox/pull/1411).
    comment_dashes: bool = False

    @property
    def declared(self) -> frozenset[str]:
        if not self.content:
            return frozenset()
        types = self.content.get("NSPrivacyAccessedAPITypes")
        if not is_array(types):
            return frozenset()  # privacy-reasons reports the malformed value
        return frozenset(
            t["NSPrivacyAccessedAPIType"]
            for t in types
            if isinstance(t, Mapping) and isinstance(t.get("NSPrivacyAccessedAPIType"), str)
        )


@dataclass(frozen=True)
class CodeBundle:
    """The app, a framework or an extension: each is its own bundle with its own code."""

    path: str  # "" for the app, e.g. "Frameworks/Flutter.framework"
    name: str
    kind: str  # "app", "framework", "extension" or "nested-app" (App Clip, Watch app)
    binaries: tuple[Binary, ...]
    manifests: tuple[PrivacyManifest, ...]  # its own, plus its resource bundles' (static SDKs)
    info: Mapping[str, Any] | None = None  # its own Info.plist: extensions and nested apps
    host: str = ""  # the extension or nested app whose Info.plist governs this code ("" = app)
    localized_keys: frozenset[str] = frozenset()  # keys with a value in *.lproj/InfoPlist.strings

    @property
    def label(self) -> str:
        return self.path or "the app"

    @property
    def declared(self) -> frozenset[str]:
        return frozenset().union(*(m.declared for m in self.manifests))


@dataclass(frozen=True)
class ResourceBundle:
    """A *.bundle folder at the top of the app, e.g. Kingfisher_Kingfisher.bundle (Swift
    Package) or FirebaseCore_Privacy.bundle (CocoaPods): how static SDKs ship resources."""

    path: str  # e.g. Kingfisher_Kingfisher.bundle or Frameworks/X.framework/Y.bundle
    has_manifest: bool

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    def sdk_name(self, known: set[str]) -> str | None:
        """The known SDK this bundle belongs to. Bundles are named <SDK>.bundle,
        <SDK>_<Target>.bundle or <SDK>_Privacy.bundle, and SDK names can hold underscores
        (url_launcher_ios_url_launcher_ios.bundle), so take the longest known prefix."""
        stem = self.name.removesuffix(".bundle")
        matches = [s for s in known if stem == s or stem.startswith(s + "_")]
        return max(matches, key=len) if matches else None


@dataclass(frozen=True)
class IconImage:
    file: str  # the source image's name in the icon set ("Icon-1024.png")
    width: int
    opaque: bool | None  # None: Assets.car doesn't say for this image


@dataclass(frozen=True)
class AppIcon:
    """The app icon set that Info.plist names (CFBundleIconName), as compiled into Assets.car."""

    names: tuple[str, ...]  # "AppIcon"; an iPad-only name too when CFBundleIcons~ipad differs
    large: tuple[IconImage, ...]  # its 1024-pixel images in the default look (not dark or tinted)
    error: str = ""  # why Assets.car couldn't be read


@dataclass(frozen=True)
class IosApp:
    files: tuple[Path, ...]
    info: Mapping[str, Any]  # Info.plist, read-only
    bundles: tuple[CodeBundle, ...]
    resource_bundles: tuple[ResourceBundle, ...] = ()
    icon: AppIcon | None = None  # None: Info.plist names no icon set, or there is no Assets.car

    @property
    def unreadable(self) -> list[Binary]:
        """Binaries whose imports couldn't be read, in full or for some architecture slices;
        checks say they weren't checked."""
        return [b for bundle in self.bundles for b in bundle.binaries if b.error]

    @property
    def encrypted(self) -> list[Binary]:
        """Binaries the App Store encrypted; checks say what they couldn't see."""
        return [b for bundle in self.bundles for b in bundle.binaries if b.encrypted]

    @property
    def identity(self) -> Identity:
        return Identity(
            Platform.IOS,
            _text(self.info, "CFBundleIdentifier", "?"),
            _text(self.info, "CFBundleShortVersionString"),
            self.files,
        )

    def facts(self) -> Facts:
        return Facts(frameworks=frozenset(b.name for b in self.bundles if b.kind == "framework"))

    @property
    def declared(self) -> frozenset[str]:
        """Every required-reason category declared by any manifest in the app."""
        return frozenset().union(*(b.declared for b in self.bundles))

    @property
    def sdk(self) -> tuple[str, int | None]:
        """('iphoneos', 26) from DTSDKName 'iphoneos26.0'."""
        return sdk_of(self.info)

    @property
    def xcode(self) -> int | None:
        """26 from DTXcode '2600' (27 from '2720')."""
        value = _text(self.info, "DTXcode")
        return int(value) // 100 if _XCODE.fullmatch(value) else None

    @property
    def is_simulator_build(self) -> bool:
        return self.sdk[0].endswith("simulator")

    @property
    def is_ios_build(self) -> bool:
        """Built for iPhone and iPad, or the build doesn't say: not a tvOS, visionOS or watchOS
        build, which the iPhone and iPad rules don't cover."""
        platform, version = self.sdk
        return platform in _IOS or version is None

    def setting(self, key: str, device: str = "") -> Any:
        """An Info.plist value, honouring device-specific keys: with device="ipad",
        "UIRequiresFullScreen~ipad" wins over "UIRequiresFullScreen"."""
        return setting(self.info, key, device)

    def has_setting(self, key: str) -> bool:
        """Set for any device: the plain key or any "key~device" variant."""
        return bool(settings(self.info, key))

    @property
    def supports_ipad(self) -> bool:
        families = self.info.get("UIDeviceFamily", ())
        return is_array(families) and 2 in families


def sdk_of(info: Mapping[str, Any]) -> tuple[str, int | None]:
    """('iphoneos', 26) from an Info.plist's DTSDKName 'iphoneos26.0'; (the value, None) when
    it isn't a platform name followed by a version."""
    name = _text(info, "DTSDKName")
    m = _SDK.fullmatch(name)
    return (m.group(1), int(m.group(2))) if m else (name, None)


def _text(info: Mapping[str, Any], key: str, default: str = "") -> str:
    """An Info.plist value that Apple documents as a string. Any other type reads as missing:
    turned into text, a crafted array can be far larger than the file it came from."""
    value = info.get(key)
    return value if isinstance(value, str) else default


def setting(info: Mapping[str, Any], key: str, device: str = "") -> Any:
    if device and f"{key}~{device}" in info:
        return info[f"{key}~{device}"]
    return info.get(key)


def settings(info: Mapping[str, Any], key: str) -> list[Any]:
    """The values of a key for every device it is set for ("key" and "key~device")."""
    return [
        v for k, v in info.items() if isinstance(k, str) and (k == key or k.startswith(key + "~"))
    ]
