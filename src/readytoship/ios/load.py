"""Builds an IosApp from an .ipa file or a .app folder."""

from __future__ import annotations

import plistlib
import re
import zipfile
import zlib
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from readytoship.core import LoadError, freeze
from readytoship.ios.formats import macho
from readytoship.ios.model import Binary, CodeBundle, IosApp, PrivacyManifest, ResourceBundle

MANIFEST = "PrivacyInfo.xcprivacy"
MAX_FILE = 1 << 30  # 1 GiB: a larger single file is refused (zip bombs, corrupt sizes)
MAX_CODE = 3 << 29  # 1.5 GiB: the most binary code read from one app, all bundles together
_BUNDLE_SUFFIXES = (".framework", ".appex", ".app")  # each has its own code and manifest


class _Source(Protocol):
    """The files of one .app, from a folder or from inside an .ipa."""

    def names(self) -> list[str]: ...
    def size(self, name: str) -> int: ...
    def head(self, name: str, n: int) -> bytes: ...
    def read(self, name: str) -> bytes: ...


class _Folder:
    def __init__(self, root: Path) -> None:
        self.root = root

    def names(self) -> list[str]:
        """Files inside the folder. A symbolic link is followed only when its target is
        inside the folder too, so a crafted .app can't make readytoship read other files."""
        root = self.root.resolve()
        names = []
        for p in self.root.rglob("*"):
            if p.is_file() and p.resolve().is_relative_to(root):
                names.append(p.relative_to(self.root).as_posix())
        return names

    def size(self, name: str) -> int:
        return (self.root / name).stat().st_size

    def head(self, name: str, n: int) -> bytes:
        with (self.root / name).open("rb") as f:
            return f.read(n)

    def read(self, name: str) -> bytes:
        return (self.root / name).read_bytes()


class _Zip:
    def __init__(self, zf: zipfile.ZipFile, root: str) -> None:
        self.zf, self.root = zf, root

    def names(self) -> list[str]:
        return [
            n[len(self.root) :]
            for n in self.zf.namelist()
            if n.startswith(self.root) and n != self.root and not n.endswith("/")
        ]

    def size(self, name: str) -> int:
        return self.zf.getinfo(self.root + name).file_size

    def head(self, name: str, n: int) -> bytes:
        with self.zf.open(self.root + name) as f:
            return f.read(n)

    def read(self, name: str) -> bytes:
        return self.zf.read(self.root + name)


def load(paths: Sequence[Path]) -> IosApp:
    if len(paths) != 1:
        raise LoadError("check one iOS app at a time")
    path = paths[0]
    try:
        return _load(path)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as e:
        # NotImplementedError: unsupported compression; RuntimeError: an encrypted entry.
        raise LoadError(f"unreadable archive: {e}") from e
    except OSError as e:
        raise LoadError(f"cannot read {e.filename or paths[0]}: {e.strerror or e}") from e


def _load(path: Path) -> IosApp:
    if path.is_dir() and path.suffix.lower() == ".app":
        return _build(path, _Folder(path))
    if path.suffix.lower() == ".ipa":
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise LoadError(f"cannot open {path}: {e}") from e
        with zf:
            return _build(path, _Zip(zf, _app_root(path, zf.namelist())))
    raise LoadError(f"{path} is not an .ipa or a .app folder")


def _app_root(path: Path, listing: list[str]) -> str:
    roots = {
        "/".join(n.split("/")[:2])
        for n in listing
        if n.startswith("Payload/") and n.split("/")[1].lower().endswith(".app")
    }
    if not roots:  # some build scripts zip the .app without the Payload folder
        roots = {n.split("/")[0] for n in listing if n.split("/")[0].lower().endswith(".app")}
    if len(roots) != 1:
        raise LoadError(f"{path} must hold exactly one Payload/*.app")
    return roots.pop() + "/"


def _build(path: Path, source: _Source) -> IosApp:
    names = source.names()
    code_read = 0
    if "Info.plist" not in names:
        raise LoadError(f"{path} has no Info.plist")
    try:
        info = _plist(_read(source, "Info.plist"))
    except ValueError as e:
        raise LoadError(f"{path}: unreadable Info.plist ({e})") from e

    owned: dict[str, list[str]] = {}
    for n in names:
        owned.setdefault(_owner(n), []).append(n)
    governed = {  # bundles with their own Info.plist govern the code inside them
        p for p in owned if _kind(p) in ("extension", "nested-app") and p + "Info.plist" in names
    }

    def host_of(prefix: str) -> str:
        """The nearest enclosing extension or nested app with its own Info.plist."""
        parts = prefix.rstrip("/").split("/")
        for i in range(len(parts), 0, -1):
            candidate = "/".join(parts[:i]) + "/"
            if candidate in governed:
                return candidate.rstrip("/")
        return ""

    def bundle(prefix: str, name: str, kind: str) -> CodeBundle:
        own = owned.get(prefix, [])
        binaries = []
        for n in own:
            if "/" in n[len(prefix) :] and not n.endswith(".dylib"):
                continue  # only top-level files and dylibs are this bundle's code
            if not macho.is_macho(source.head(n, 4)):
                continue  # read whole files only when they are code
            nonlocal code_read
            code_read += source.size(n)
            if code_read > MAX_CODE:
                raise LoadError(f"the app has more than {MAX_CODE >> 20} MiB of code; refusing "
                                "to read it all")  # fmt: skip
            data = _read(source, n)
            try:
                binaries.append(
                    Binary(n, frozenset(macho.imported_symbols(data)), Binary.names_in(data))
                )
            except macho.MachOError as e:
                binaries.append(Binary(n, frozenset(), Binary.names_in(data), error=str(e)))
        manifests = tuple(
            _manifest(n, source)
            for n in own
            if PurePosixPath(n).name == MANIFEST
            and (n == prefix + MANIFEST or _in_resource_bundle(n, prefix))
        )
        own_info = None
        if kind in ("extension", "nested-app") and prefix + "Info.plist" in names:
            try:
                own_info = _plist(_read(source, prefix + "Info.plist"))
            except ValueError:
                own_info = None
        localized = frozenset(
            key
            for n in own
            if kind != "framework" and _is_info_strings(n[len(prefix) :])
            for key in _strings_keys(_read(source, n))
        )
        return CodeBundle(
            prefix.rstrip("/"),
            name,
            kind,
            tuple(binaries),
            manifests,
            own_info,
            host_of(prefix),
            localized,
        )

    bundles = [bundle("", str(info.get("CFBundleName", path.stem)), "app")]
    for prefix in sorted(set(owned) - {""}):
        bundles.append(bundle(prefix, PurePosixPath(prefix).stem, _kind(prefix)))
    resources = sorted({_bundle_folder(n) for n in names} - {""})
    resource_bundles = tuple(ResourceBundle(r, f"{r}/{MANIFEST}" in names) for r in resources)
    return IosApp((path,), info, tuple(bundles), resource_bundles)


def _bundle_folder(name: str) -> str:
    """The outermost *.bundle folder holding a file, anywhere in the app ('' if none)."""
    parts = name.split("/")
    for i, part in enumerate(parts[:-1]):
        if part.endswith(".bundle"):
            return "/".join(parts[: i + 1])
    return ""


def _read(source: _Source, name: str) -> bytes:
    if source.size(name) > MAX_FILE:
        raise LoadError(f"{name} is larger than {MAX_FILE >> 20} MiB; refusing to read it")
    return source.read(name)


def _manifest(name: str, source: _Source) -> PrivacyManifest:
    try:
        return PrivacyManifest(name, _plist(_read(source, name)))
    except ValueError as e:
        return PrivacyManifest(name, None, str(e))


def _kind(prefix: str) -> str:
    suffix = PurePosixPath(prefix).suffix
    return {".framework": "framework", ".appex": "extension"}.get(suffix, "nested-app")


def _owner(name: str) -> str:
    """The innermost framework, extension or nested app (App Clip, Watch app) folder holding a
    file, or "" for the app itself."""
    parts = name.split("/")
    owner = ""
    for i, part in enumerate(parts[:-1]):
        if part.endswith(_BUNDLE_SUFFIXES):
            owner = "/".join(parts[: i + 1]) + "/"
    return owner


def _in_resource_bundle(name: str, prefix: str) -> bool:
    """Static SDKs ship their manifest in a resource bundle, e.g. FirebaseCore_Privacy.bundle."""
    rest = PurePosixPath(name[len(prefix) :])
    return len(rest.parts) == 2 and rest.parts[0].endswith(".bundle")


def _is_info_strings(rest: str) -> bool:
    """A bundle's localized Info.plist values: <language>.lproj/InfoPlist.strings."""
    parts = rest.split("/")
    if len(parts) != 2:
        return False
    return parts[0].endswith(".lproj") and parts[1].lower() == "infoplist.strings"


_STRINGS_ENTRY = re.compile(r'"((?:[^"\\]|\\.)+)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;')


def _strings_keys(data: bytes) -> frozenset[str]:
    """Keys with a non-empty value in a .strings file: Xcode compiles them to binary property
    lists; source copies are text (UTF-8 or UTF-16). Unreadable files give no keys."""
    try:
        return frozenset(k for k, v in _plist(data).items() if isinstance(v, str) and v.strip())
    except ValueError:
        pass
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        return frozenset()
    return frozenset(k for k, v in _STRINGS_ENTRY.findall(text) if v.strip())


def _plist(data: bytes) -> Mapping[str, Any]:
    """A property list's top-level dictionary, read-only. Anything wrong is a ValueError."""
    try:
        value = plistlib.loads(data)
        if not isinstance(value, dict):
            raise ValueError("the top level is not a dictionary")
        return freeze(value)  # type: ignore[no-any-return]
    except ValueError:
        raise
    except RecursionError:
        raise ValueError("nested too deeply") from None
    except Exception as e:  # plistlib raises many types on malformed input (expat, binascii...)
        raise ValueError(f"not a property list ({type(e).__name__}: {e})") from e
