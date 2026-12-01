"""Opens an iOS app (.ipa or .app folder) and gives the checks what they need:
Info.plist, each code bundle's binaries and privacy manifests, and embedded frameworks."""

from __future__ import annotations

import plistlib
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from storeready.ios import macho

MANIFEST = "PrivacyInfo.xcprivacy"


class AppError(ValueError):
    """The input is not an iOS app this tool can read."""


@dataclass(frozen=True)
class Binary:
    path: str  # relative to the .app
    symbols: frozenset[str]
    data: bytes  # kept to look for Objective-C selector names


@dataclass(frozen=True)
class CodeBundle:
    """The app itself, a framework or an extension: each needs its own privacy manifest."""

    path: str  # "" for the app, e.g. "Frameworks/Flutter.framework"
    name: str
    kind: str  # "app", "framework" or "extension"
    binaries: tuple[Binary, ...]
    manifests: tuple[dict[str, Any], ...]  # its own, plus resource bundles' (static SDKs)

    @property
    def has_manifest(self) -> bool:
        return bool(self.manifests)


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
class App:
    path: Path
    info: dict[str, Any]
    bundles: tuple[CodeBundle, ...]
    resource_bundles: tuple[ResourceBundle, ...] = ()

    @property
    def bundle_id(self) -> str:
        return str(self.info.get("CFBundleIdentifier", "?"))


def open_app(path: Path) -> App:
    if path.is_dir() and path.suffix == ".app":
        names = [p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()]
        return _build(path, names, lambda n: (path / n).read_bytes())
    if path.suffix.lower() == ".ipa":
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise AppError(f"cannot open {path}: {e}") from e
        with zf:
            listing = zf.namelist()
            roots = {
                "/".join(n.split("/")[:2])
                for n in listing
                if n.startswith("Payload/") and n.split("/")[1].endswith(".app")
            }
            if not roots:  # some build scripts zip the .app without the Payload folder
                roots = {n.split("/")[0] for n in listing if n.split("/")[0].endswith(".app")}
            if len(roots) != 1:
                raise AppError(f"{path} must hold exactly one Payload/*.app")
            root = roots.pop() + "/"
            names = [n[len(root) :] for n in zf.namelist() if n.startswith(root) and n != root]
            return _build(
                path, [n for n in names if not n.endswith("/")], lambda n: zf.read(root + n)
            )
    raise AppError(f"{path} is not an .ipa or a .app folder")


def _build(path: Path, names: list[str], read: Callable[[str], bytes]) -> App:
    if "Info.plist" not in names:
        raise AppError(f"{path} has no Info.plist")
    info = _plist(read("Info.plist"))

    def bundle(prefix: str, name: str, kind: str) -> CodeBundle:
        own = [n for n in names if n.startswith(prefix) and _owner(n) == prefix]
        binaries = []
        for n in own:
            if "/" in n[len(prefix) :] and not n.endswith(".dylib"):
                continue  # only top-level files and dylibs are this bundle's code
            data = read(n)
            if macho.is_macho(data):
                try:
                    symbols = frozenset(macho.imported_symbols(data))
                except macho.MachOError:
                    symbols = frozenset()
                binaries.append(Binary(n, symbols, data))
        manifests = [
            _plist(read(n))
            for n in own
            if PurePosixPath(n).name == MANIFEST
            and (n == prefix + MANIFEST or _in_resource_bundle(n, prefix))
        ]
        return CodeBundle(prefix.rstrip("/"), name, kind, tuple(binaries), tuple(manifests))

    bundles = [bundle("", str(info.get("CFBundleName", path.stem)), "app")]
    for prefix in sorted({_owner(n) for n in names} - {""}):
        kind = "framework" if prefix.endswith(".framework/") else "extension"
        bundles.append(bundle(prefix, PurePosixPath(prefix).stem, kind))
    resources = sorted(
        {n.split("/")[0] for n in names if n.split("/")[0].endswith(".bundle") and "/" in n}
    )
    resource_bundles = tuple(ResourceBundle(r, f"{r}/{MANIFEST}" in names) for r in resources)
    return App(path=path, info=info, bundles=tuple(bundles), resource_bundles=resource_bundles)


def _owner(name: str) -> str:
    """The innermost framework or extension folder holding a file, or "" for the app."""
    parts = name.split("/")
    owner = ""
    for i, part in enumerate(parts[:-1]):
        if part.endswith((".framework", ".appex")):
            owner = "/".join(parts[: i + 1]) + "/"
    return owner


def _in_resource_bundle(name: str, prefix: str) -> bool:
    """Static SDKs ship their manifest in a resource bundle, e.g. FirebaseCore_Privacy.bundle."""
    rest = PurePosixPath(name[len(prefix) :])
    return len(rest.parts) == 2 and rest.parts[0].endswith(".bundle")


def _plist(data: bytes) -> dict[str, Any]:
    try:
        value = plistlib.loads(data)
    except (plistlib.InvalidFileException, ValueError) as e:
        raise AppError(f"unreadable property list: {e}") from e
    return value if isinstance(value, dict) else {}
