"""Builds an IosApp from an .ipa file, a .zip of a .app or a .app folder."""

from __future__ import annotations

import codecs
import contextlib
import json
import plistlib
import re
import unicodedata
import zipfile
import zlib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Protocol

from readytoship.core import LoadError, freeze
from readytoship.ios.formats import car, macho
from readytoship.ios.model import (
    AppIcon,
    Binary,
    CodeBundle,
    IconImage,
    IosApp,
    PrivacyManifest,
    ResourceBundle,
)

MANIFEST = "PrivacyInfo.xcprivacy"
MAX_FILE = 1 << 30  # 1 GiB: a larger single file is refused (zip bombs, corrupt sizes)
MAX_CODE = 3 << 29  # 1.5 GiB: the most binary code read from one app, all bundles together
MAX_DATA_FILE = 16 << 20  # 16 MiB: the largest property list or .strings file read
MAX_DATA = 64 << 20  # 64 MiB: the most property-list and .strings bytes read from one app
MAX_CATALOG = 256 << 20  # 256 MiB: the largest Assets.car read for the app icon
MAX_TEXT = 256  # characters kept of an Info.plist value that names or versions the app
# Info.plist values the report shows or parses as versions. Apple documents each as a string.
_TEXT_KEYS = (
    "CFBundleIdentifier",
    "CFBundleName",
    "CFBundleExecutable",
    "CFBundleShortVersionString",
    "DTXcode",
    "DTSDKName",
    "MinimumOSVersion",
    "UIRequiresFullScreenIgnoredStartingWithVersion",
)
_BUNDLE_SUFFIXES = (".framework", ".appex", ".app")  # each has its own code and manifest


class _Source(Protocol):
    """The files of one .app, from a folder or from inside an .ipa."""

    def names(self) -> list[str]: ...
    def size(self, name: str) -> int: ...
    def head(self, name: str, n: int) -> bytes: ...
    def read(self, name: str) -> bytes: ...


def _same(name: str) -> str:
    """One spelling for a name: "é" can be one character or an "e" and an accent, and Info.plist
    and the file system don't always agree."""
    return unicodedata.normalize("NFC", name)


class _Folder:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._paths: dict[str, Path] = {}

    def names(self) -> list[str]:
        """Files inside the folder. A symbolic link is followed only when its target is
        inside the folder too, so a crafted .app can't make readytoship read other files."""
        root = self.root.resolve()
        for p in self.root.rglob("*"):
            if p.is_file() and p.resolve().is_relative_to(root):
                self._paths[_same(p.relative_to(self.root).as_posix())] = p
        return list(self._paths)

    def size(self, name: str) -> int:
        return self._paths[name].stat().st_size

    def head(self, name: str, n: int) -> bytes:
        with self._paths[name].open("rb") as f:
            return f.read(n)

    def read(self, name: str) -> bytes:
        return self._paths[name].read_bytes()


_UTF8_NAME = 0x800  # the zip flag that says an entry's name is UTF-8


def _entry_name(info: zipfile.ZipInfo) -> str:
    """macOS's ditto and zip write UTF-8 names without saying so, and zipfile then reads them as
    cp437: "Café" becomes "Caf├⌐"."""
    name = info.filename
    if not info.flag_bits & _UTF8_NAME and not name.isascii():
        with contextlib.suppress(UnicodeError):  # it really was cp437
            name = name.encode("cp437").decode("utf-8")
    return _same(name)


class _Zip:
    def __init__(self, zf: zipfile.ZipFile, root: str) -> None:
        self.zf, self.root = zf, root
        self._entries = {
            name[len(root) :]: info
            for info in zf.infolist()
            if (name := _entry_name(info)).startswith(root)
            and name != root
            and not name.endswith("/")
        }

    def names(self) -> list[str]:
        return list(self._entries)

    def size(self, name: str) -> int:
        return self._entries[name].file_size

    def head(self, name: str, n: int) -> bytes:
        with self.zf.open(self._entries[name]) as f:
            return f.read(n)

    def read(self, name: str) -> bytes:
        return self.zf.read(self._entries[name])


def load(paths: Sequence[Path]) -> IosApp:
    if len(paths) != 1:
        raise LoadError("check one iOS app at a time")
    path = paths[0]
    try:
        return _load(path)
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        UnicodeDecodeError,
    ) as e:
        # NotImplementedError: unsupported compression. UnicodeDecodeError: zipfile found an
        # entry name that is marked as UTF-8 and isn't.
        raise LoadError(f"unreadable archive: {e}") from e
    except RuntimeError as e:
        # zipfile raises a bare RuntimeError for an encrypted entry. Any other RuntimeError
        # (RecursionError included) is a bug in readytoship, not bad input, so it propagates.
        if type(e) is not RuntimeError or "encrypted" not in str(e):
            raise
        raise LoadError(f"unreadable archive: {e}") from e
    except OSError as e:
        raise LoadError(f"cannot read {e.filename or paths[0]}: {e.strerror or e}") from e


def _load(path: Path) -> IosApp:
    if path.is_dir() and path.suffix.lower() == ".app":
        return _build(path, _Folder(path))
    # A .zip of a .app (with or without Payload/) or of an Xcode archive is read like an .ipa.
    if path.suffix.lower() in (".ipa", ".zip"):
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise LoadError(f"cannot open {path}: {e}") from e
        with zf:
            return _build(path, _Zip(zf, _app_root(path, [_entry_name(i) for i in zf.infolist()])))
    raise LoadError(f"{path} is not an .ipa, a .zip of a .app or a .app folder")


def _app_root(path: Path, listing: list[str]) -> str:
    # macOS's ditto keeps a file's extended attributes in a "._" file beside it: ._My.app is
    # not a second app.
    listing = [n for n in listing if not any(part.startswith("._") for part in n.split("/")[:2])]
    roots = {
        "/".join(n.split("/")[:2])
        for n in listing
        if n.startswith("Payload/") and n.split("/")[1].lower().endswith(".app")
    }
    if not roots:  # some build scripts zip the .app without the Payload folder
        roots = {n.split("/")[0] for n in listing if n.split("/")[0].lower().endswith(".app")}
    if not roots:  # a zipped Xcode archive: <name>.xcarchive/Products/Applications/<app>.app
        parts = [n.split("/") for n in listing]
        roots = {
            "/".join(p[:4])
            for p in parts
            if len(p) > 4
            and p[0].lower().endswith(".xcarchive")
            and p[1:3] == ["Products", "Applications"]
            and p[3].lower().endswith(".app")
        }
    if len(roots) != 1:
        where = "Payload/*.app" if path.suffix.lower() == ".ipa" else ".app (in Payload/ or not)"
        raise LoadError(f"{path} must hold exactly one {where}")
    return roots.pop() + "/"


class _Budget:
    """Reads files from one app within the per-file and per-app limits above."""

    def __init__(self, source: _Source) -> None:
        self.source = source
        self.code_read = 0
        self.data_read = 0

    def data(self, name: str) -> bytes:
        """A property list or .strings file."""
        size = self.source.size(name)
        if size > MAX_DATA_FILE:
            raise LoadError(f"{name} is larger than {MAX_DATA_FILE >> 20} MiB; refusing to "
                            "read it")  # fmt: skip
        self.data_read += size
        if self.data_read > MAX_DATA:
            raise LoadError(f"the app has more than {MAX_DATA >> 20} MiB of property lists and "
                            ".strings files; refusing to read them all")  # fmt: skip
        return self.source.read(name)

    def code(self, name: str) -> bytes:
        """A Mach-O binary."""
        size = self.source.size(name)
        if size > MAX_FILE:
            raise LoadError(f"{name} is larger than {MAX_FILE >> 20} MiB; refusing to read it")
        self.code_read += size
        if self.code_read > MAX_CODE:
            raise LoadError(f"the app has more than {MAX_CODE >> 20} MiB of code; refusing "
                            "to read it all")  # fmt: skip
        return self.source.read(name)


class _Layout:
    """Which files belong to which code bundle. Pure: computed from the file names alone."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = frozenset(names)
        self.owned: dict[str, list[str]] = {}
        for n in names:
            self.owned.setdefault(_owner(n), []).append(n)
        # Bundles with their own Info.plist govern the code inside them.
        self.governed = frozenset(
            p
            for p in self.owned
            if _kind(p) in ("extension", "nested-app") and p + "Info.plist" in self.names
        )

    def host_of(self, prefix: str) -> str:
        """The nearest enclosing extension or nested app with its own Info.plist."""
        parts = prefix.rstrip("/").split("/")
        for i in range(len(parts), 0, -1):
            candidate = "/".join(parts[:i]) + "/"
            if candidate in self.governed:
                return candidate.rstrip("/")
        return ""

    def resource_bundles(self) -> tuple[ResourceBundle, ...]:
        folders = sorted({_bundle_folder(n) for n in self.names} - {""})
        return tuple(ResourceBundle(r, f"{r}/{MANIFEST}" in self.names) for r in folders)


def _build(path: Path, source: _Source) -> IosApp:
    layout = _Layout(source.names())
    if "Info.plist" not in layout.names:
        raise LoadError(f"{path} has no Info.plist")
    budget = _Budget(source)
    try:
        info = _info(budget.data("Info.plist"))
    except ValueError as e:
        raise LoadError(f"{path}: unreadable Info.plist ({e})") from e
    bundles = [_bundle(budget, layout, "", str(info.get("CFBundleName", path.stem)), "app")]
    _require_executable(path, info, layout, bundles[0])
    for prefix in sorted(set(layout.owned) - {""}):
        bundles.append(_bundle(budget, layout, prefix, PurePosixPath(prefix).stem, _kind(prefix)))
    return IosApp(
        (path,), info, tuple(bundles), layout.resource_bundles(), _icon(budget, layout, info)
    )


def _icon(budget: _Budget, layout: _Layout, info: Mapping[str, Any]) -> AppIcon | None:
    """The app icon set's large images, from the asset catalog at the top of the app."""
    names: list[str] = []
    for key in ("CFBundleIcons", "CFBundleIcons~ipad"):
        icons = info.get(key)
        primary = icons.get("CFBundlePrimaryIcon") if isinstance(icons, Mapping) else None
        name = primary.get("CFBundleIconName") if isinstance(primary, Mapping) else None
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    if not names or "Assets.car" not in layout.names:
        return None
    if budget.source.size("Assets.car") > MAX_CATALOG:
        return AppIcon(tuple(names), (), f"Assets.car is larger than {MAX_CATALOG >> 20} MiB")
    try:
        found = car.renditions(budget.source.read("Assets.car"), frozenset(names))
    except car.CarError as e:
        return AppIcon(tuple(names), (), f"Assets.car: {e}")
    large = tuple(
        IconImage(r.file, r.width, r.opaque) for r in found if r.appearance == 0 and r.width >= 1024
    )
    return AppIcon(tuple(names), large)


def _bundle(budget: _Budget, layout: _Layout, prefix: str, name: str, kind: str) -> CodeBundle:
    own = layout.owned.get(prefix, [])
    binaries = []
    for n in own:
        if "/" in n[len(prefix) :] and not n.endswith(".dylib"):
            continue  # only top-level files and dylibs are this bundle's code
        if not macho.is_macho(budget.source.head(n, 8)):
            continue  # read whole files only when they are code
        binaries.append(_binary(n, budget.code(n)))
    manifests = tuple(
        _manifest(n, budget.data(n))
        for n in own
        if PurePosixPath(n).name == MANIFEST
        and (n == prefix + MANIFEST or _in_resource_bundle(n, prefix))
    )
    own_info = None
    if kind in ("extension", "nested-app") and prefix + "Info.plist" in layout.names:
        try:
            own_info = _info(budget.data(prefix + "Info.plist"))
        except LoadError:
            raise  # a size limit: refuse the app, as for every other file
        except ValueError:
            own_info = None
    localized = frozenset(
        key
        for n in own
        if kind != "framework" and _is_info_strings(n[len(prefix) :])
        for key in _strings_keys(budget.data(n))
    )
    return CodeBundle(
        prefix.rstrip("/"),
        name,
        kind,
        tuple(binaries),
        manifests,
        own_info,
        layout.host_of(prefix),
        localized,
    )


def _binary(name: str, data: bytes) -> Binary:
    try:
        symbols, names, skipped = macho.read(data)
    except macho.MachOError as e:
        return Binary(name, frozenset(), Binary.names_in(data), error=str(e))
    encrypted = macho.is_encrypted(data)
    if not skipped:
        return Binary(name, frozenset(symbols), frozenset(names), encrypted=encrypted)
    # The selectors of the slices left out are unknown, so every selector-like string counts.
    return Binary(
        name,
        frozenset(symbols),
        frozenset(names) | Binary.names_in(data),
        error="; ".join(skipped),
        partial=True,
        encrypted=encrypted,
    )


def _require_executable(
    path: Path, info: Mapping[str, Any], layout: _Layout, app: CodeBundle
) -> None:
    """Refuses an app whose main executable (CFBundleExecutable) can't be read at all. Every
    check that looks at code would otherwise call an app fine that nobody read. Other binaries
    that can't be read are left to the checks, which say so in a note."""
    name = info.get("CFBundleExecutable")
    if isinstance(name, str):
        name = _same(name)
    if not isinstance(name, str) or not name:
        raise LoadError(
            f"{path}: Info.plist doesn't name the app's executable (CFBundleExecutable)"
        )
    if name not in layout.names:
        raise LoadError(f"{path}: the app's executable {name} (CFBundleExecutable) isn't in it")
    if "/" in name:
        return
    binary = next((b for b in app.binaries if b.path == name), None)
    if binary is None:
        raise LoadError(f"{path}: cannot read the app's executable {name} (not a Mach-O file)")
    if binary.error and not binary.partial:
        raise LoadError(f"{path}: cannot read the app's executable {name} ({binary.error})")


def _bundle_folder(name: str) -> str:
    """The outermost *.bundle folder holding a file, anywhere in the app ('' if none)."""
    parts = name.split("/")
    for i, part in enumerate(parts[:-1]):
        if part.endswith(".bundle"):
            return "/".join(parts[: i + 1])
    return ""


def _manifest(name: str, data: bytes) -> PrivacyManifest:
    try:
        return PrivacyManifest(name, _plist(data), comment_dashes=_comment_dashes(data))
    except ValueError as e:
        # NeXTSTEP text, which Apple's tools read and plistlib doesn't.
        old_style = _after_leading(data).startswith((b"{", b"/*", b"//")) and not _is_json(data)
        return PrivacyManifest(name, None, str(e), unknown_format=old_style)


def _comment_dashes(data: bytes) -> bool:
    """Whether an XML comment holds "--" or ends in "-", which the XML spec forbids."""
    if data.startswith(b"bplist00"):
        return False
    return any(
        b"--" in body or body.endswith(b"-")
        for body in _COMMENT_BODY.findall(data.removeprefix(codecs.BOM_UTF8))
    )


def _is_json(data: bytes) -> bool:
    try:
        json.loads(data)
    except (ValueError, RecursionError):
        return False
    return True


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


# One token of a text .strings file, after any whitespace. Every alternative moves forward
# without backtracking, and an unclosed comment or string runs to the end of the file, so the
# scan is linear in the file size (a single pattern for a whole entry is quadratic on "\"\"\"...).
_STRINGS_TOKEN = re.compile(
    r"""\s*+(?:(?P<comment>//[^\n]*+|/\*(?:[^*]++|\*(?!/))*+(?:\*/)?)
    |"(?P<quoted>(?:[^"\\]++|\\.?)*+)(?P<closed>"?)
    |(?P<word>[\w$+/:.\-]++)
    |(?P<mark>.)
    |\Z)""",
    re.VERBOSE | re.DOTALL,
)
_STRINGS_ESCAPE = re.compile(r"\\(U[0-9a-fA-F]{4}|.)", re.DOTALL)
_STRINGS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


def _unescape(text: str) -> str:
    def one(m: re.Match[str]) -> str:
        e = m.group(1)
        return chr(int(e[1:], 16)) if len(e) == 5 else _STRINGS_ESCAPES.get(e, e)

    return _STRINGS_ESCAPE.sub(one, text)


def _strings_entries(text: str) -> Iterator[tuple[str, str]]:
    """The `key = value;` pairs of an old-style .strings file, in one pass. Keys and values are
    quoted (with backslash escapes) or bare words; comments are skipped. A malformed entry is
    dropped and scanning carries on at the next string."""
    key = value = None
    step = 0  # 0: want a key, 1: want "=", 2: want a value, 3: want ";"
    for m in _STRINGS_TOKEN.finditer(text):
        kind = m.lastgroup
        if kind in ("quoted", "closed"):
            if not m["closed"]:
                return  # the file ends inside a string
            token: str | None = _unescape(m["quoted"])
        elif kind == "word":
            token = m["word"]
        elif kind == "mark":
            token = None
        else:
            continue  # a comment, or the end of the file
        mark = m["mark"]
        if step == 1 and mark == "=":
            step = 2
        elif step == 2 and token is not None:
            value, step = token, 3
        elif step == 3 and mark == ";":
            assert key is not None and value is not None
            yield key, value
            step = 0
        elif token is not None:
            key, step = token, 1  # a new entry starts here
        else:
            step = 0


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
    return frozenset(k for k, v in _strings_entries(text) if v.strip())


def _info(data: bytes) -> Mapping[str, Any]:
    """An Info.plist whose naming and version values (_TEXT_KEYS) are strings no longer than
    MAX_TEXT. Any other type is dropped, so it reads as missing: turned into text, an array
    that repeats one long string would be thousands of times the size of the file it came
    from."""
    info = dict(_plist(data))
    for key in _TEXT_KEYS:
        value = info.pop(key, None)
        if isinstance(value, str):
            info[key] = value[:MAX_TEXT]
    return MappingProxyType(info)


class _FirstWins(dict[str, Any]):
    """A dictionary that keeps the first value given for a key."""

    def __setitem__(self, key: str, value: Any) -> None:
        self.setdefault(key, value)


# What may come before the XML declaration or the root element. Each part starts with a different
# character and a comment ends at its first "-->", so this takes linear time.
_LEADING = re.compile(rb"(?:\s+|<!--.*?-->)+", re.DOTALL)
_COMMENT = re.compile(rb"<!--.*?-->", re.DOTALL)
_COMMENT_BODY = re.compile(rb"<!--(.*?)-->", re.DOTALL)


def _after_leading(data: bytes) -> bytes:
    text = data.removeprefix(codecs.BOM_UTF8)
    lead = _LEADING.match(text)
    return text[lead.end() :] if lead else text


def _xml_plist(data: bytes) -> Any:
    """An XML property list, read as leniently as Apple's parser does where that is known
    (`plutil -lint` accepts each of these): space or a comment before the XML declaration, no
    declaration at all, and anything in a comment, such as "--" or bytes that aren't UTF-8."""
    try:
        return plistlib.loads(data)
    except Exception:
        text = _after_leading(data)
        if not text.startswith(b"<"):
            raise
        text = _COMMENT.sub(b"", text)
        return plistlib.loads(text, fmt=plistlib.FMT_XML)


def _plist(data: bytes) -> Mapping[str, Any]:
    """A property list's top-level dictionary, read-only. Anything wrong is a ValueError."""
    try:
        # A binary property list can repeat a key. Apple's CoreFoundation keeps the first value
        # and plistlib the last, so tell plistlib to keep the first. For a repeated key in an
        # XML property list both keep the last.
        binary = data.startswith(b"bplist00")
        value = plistlib.loads(data, dict_type=_FirstWins) if binary else _xml_plist(data)
        if not isinstance(value, dict):
            raise ValueError("the top level is not a dictionary")
        return freeze(value)  # type: ignore[no-any-return]
    except ValueError:
        raise
    except RecursionError:
        raise ValueError("nested too deeply") from None
    except Exception as e:  # plistlib raises many types on malformed input (expat, binascii...)
        raise ValueError(f"not a property list ({type(e).__name__}: {e})") from e
