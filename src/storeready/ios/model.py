"""The iOS app model every iOS check reads. Built by `load`, never by checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from storeready.core import Facts, Identity, Platform


@dataclass(frozen=True)
class Binary:
    path: str  # relative to the .app
    symbols: frozenset[str]  # imported (undefined external) symbols
    data: bytes  # kept to look for Objective-C selector names

    def has_selector(self, name: str) -> bool:
        return name.encode() + b"\0" in self.data


@dataclass(frozen=True)
class PrivacyManifest:
    path: str  # relative to the .app
    content: dict[str, Any] | None  # None when the file isn't a readable property list
    error: str = ""

    @property
    def declared(self) -> frozenset[str]:
        if not self.content:
            return frozenset()
        types = self.content.get("NSPrivacyAccessedAPITypes") or []
        return frozenset(
            t["NSPrivacyAccessedAPIType"]
            for t in types
            if isinstance(t, dict) and isinstance(t.get("NSPrivacyAccessedAPIType"), str)
        )


@dataclass(frozen=True)
class CodeBundle:
    """The app, a framework or an extension: each is its own bundle with its own code."""

    path: str  # "" for the app, e.g. "Frameworks/Flutter.framework"
    name: str
    kind: str  # "app", "framework" or "extension"
    binaries: tuple[Binary, ...]
    manifests: tuple[PrivacyManifest, ...]  # its own, plus its resource bundles' (static SDKs)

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

    name: str
    has_manifest: bool

    def sdk_name(self, known: set[str]) -> str | None:
        """The known SDK this bundle belongs to. Bundles are named <SDK>.bundle,
        <SDK>_<Target>.bundle or <SDK>_Privacy.bundle, and SDK names can hold underscores
        (url_launcher_ios_url_launcher_ios.bundle), so take the longest known prefix."""
        stem = self.name.removesuffix(".bundle")
        matches = [s for s in known if stem == s or stem.startswith(s + "_")]
        return max(matches, key=len) if matches else None


@dataclass(frozen=True)
class IosApp:
    files: tuple[Path, ...]
    info: dict[str, Any]
    bundles: tuple[CodeBundle, ...]
    resource_bundles: tuple[ResourceBundle, ...] = ()

    @property
    def identity(self) -> Identity:
        return Identity(
            Platform.IOS,
            str(self.info.get("CFBundleIdentifier", "?")),
            str(self.info.get("CFBundleShortVersionString", "")),
            self.files,
        )

    def facts(self) -> Facts:
        return Facts(
            frameworks=frozenset(b.name for b in self.bundles if b.kind == "framework"),
            resource_bundles=frozenset(r.name for r in self.resource_bundles),
        )

    @property
    def declared(self) -> frozenset[str]:
        """Every required-reason category declared by any manifest in the app."""
        return frozenset().union(*(b.declared for b in self.bundles))

    @property
    def sdk(self) -> tuple[str, int | None]:
        """('iphoneos', 26) from DTSDKName 'iphoneos26.0'."""
        name = str(self.info.get("DTSDKName", ""))
        m = re.fullmatch(r"([a-z]+)(\d+)(?:\.\d+)*", name)
        return (m.group(1), int(m.group(2))) if m else (name, None)

    @property
    def xcode(self) -> int | None:
        """26 from DTXcode '2600' (27 from '2720')."""
        value = str(self.info.get("DTXcode", ""))
        return int(value) // 100 if value.isdigit() else None

    @property
    def is_simulator_build(self) -> bool:
        return self.sdk[0].endswith("simulator")

    @property
    def supports_ipad(self) -> bool:
        families = self.info.get("UIDeviceFamily", [])
        return isinstance(families, list) and 2 in families

    def imports(self, *symbols: str) -> list[str]:
        """Binaries (paths) anywhere in the app that import any of these symbols."""
        wanted = set(symbols)
        return [b.path for bundle in self.bundles for b in bundle.binaries if b.symbols & wanted]
