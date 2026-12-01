"""Builds an IosApp from an .ipa file or a .app folder."""

from __future__ import annotations

import plistlib
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from storeready.core import LoadError
from storeready.ios.formats import macho
from storeready.ios.model import Binary, CodeBundle, IosApp, PrivacyManifest, ResourceBundle

MANIFEST = "PrivacyInfo.xcprivacy"


def load(paths: Sequence[Path]) -> IosApp:
    if len(paths) != 1:
        raise LoadError("check one iOS app at a time")
    path = paths[0]
    if path.is_dir() and path.suffix == ".app":
        names = [p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()]
        return _build(path, names, lambda n: (path / n).read_bytes())
    if path.suffix.lower() == ".ipa":
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise LoadError(f"cannot open {path}: {e}") from e
        with zf:
            root = _app_root(path, zf.namelist())
            names = [
                n[len(root) :]
                for n in zf.namelist()
                if n.startswith(root) and n != root and not n.endswith("/")
            ]
            return _build(path, names, lambda n: zf.read(root + n))
    raise LoadError(f"{path} is not an .ipa or a .app folder")


def _app_root(path: Path, listing: list[str]) -> str:
    roots = {
        "/".join(n.split("/")[:2])
        for n in listing
        if n.startswith("Payload/") and n.split("/")[1].endswith(".app")
    }
    if not roots:  # some build scripts zip the .app without the Payload folder
        roots = {n.split("/")[0] for n in listing if n.split("/")[0].endswith(".app")}
    if len(roots) != 1:
        raise LoadError(f"{path} must hold exactly one Payload/*.app")
    return roots.pop() + "/"


def _build(path: Path, names: list[str], read: Callable[[str], bytes]) -> IosApp:
    if "Info.plist" not in names:
        raise LoadError(f"{path} has no Info.plist")
    try:
        info = _plist(read("Info.plist"))
    except ValueError as e:
        raise LoadError(f"{path}: unreadable Info.plist ({e})") from e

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
        manifests = tuple(
            _manifest(n, read)
            for n in own
            if PurePosixPath(n).name == MANIFEST
            and (n == prefix + MANIFEST or _in_resource_bundle(n, prefix))
        )
        return CodeBundle(prefix.rstrip("/"), name, kind, tuple(binaries), manifests)

    bundles = [bundle("", str(info.get("CFBundleName", path.stem)), "app")]
    for prefix in sorted({_owner(n) for n in names} - {""}):
        kind = "framework" if prefix.endswith(".framework/") else "extension"
        bundles.append(bundle(prefix, PurePosixPath(prefix).stem, kind))
    resources = sorted(
        {n.split("/")[0] for n in names if n.split("/")[0].endswith(".bundle") and "/" in n}
    )
    resource_bundles = tuple(ResourceBundle(r, f"{r}/{MANIFEST}" in names) for r in resources)
    return IosApp((path,), info, tuple(bundles), resource_bundles)


def _manifest(name: str, read: Callable[[str], bytes]) -> PrivacyManifest:
    try:
        return PrivacyManifest(name, _plist(read(name)))
    except ValueError as e:
        return PrivacyManifest(name, None, str(e))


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
    except (plistlib.InvalidFileException, ValueError, OverflowError) as e:
        raise ValueError(str(e) or "not a property list") from e
    if not isinstance(value, dict):
        raise ValueError("the top level is not a dictionary")
    return value
