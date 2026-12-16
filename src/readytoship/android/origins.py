"""Names the dependency a native library comes from: the question "which SDK ships this file?".

An App Bundle built with the Android Gradle Plugin lists the app's Maven dependencies and which
of them brings in which. It doesn't say which files each one holds, so the library's file name
is looked up in the same versions in a local Gradle cache. Only the names inside those files
are read. Coordinates come from the bundle, so they are checked before they become a path.
"""

from __future__ import annotations

import re
import zipfile
from collections import deque
from collections.abc import Iterator
from pathlib import Path

from readytoship.android.formats import bundle
from readytoship.android.model import AndroidApp, Dependencies, MavenLibrary
from readytoship.core import Enricher, Evidence, Finding, Level, UsageError

NATIVE_LIBRARY = "native-library"  # the tag of findings about one library (checks/page_size.py)
_SHOWN = 5  # dependencies named in one finding
_FILES = Path("caches/modules-2/files-2.1")
_PART = re.compile(r"(?!\.+$)[A-Za-z0-9_.+-]{1,200}")
# In an .aar (the second form is for libraries that C++ code links to), or in a .jar.
_LIBRARY = re.compile(r"(?:(?:jni|lib)/|prefab/modules/[^/]+/libs/android\.)([^/]+)/([^/]+\.so)")


def tracer(app: AndroidApp, gradle_home: Path) -> Enricher:
    if not app.is_bundle:
        raise UsageError(
            "--gradle-home needs an App Bundle (.aab); an APK doesn't list the app's dependencies"
        )
    if app.dependencies is None:
        raise UsageError(
            "--gradle-home: the bundle doesn't list its dependencies (the Android Gradle Plugin "
            "adds the list unless dependenciesInfo.includeInBundle is false)"
        )
    try:
        listed = bundle.dependencies(app.dependencies)
    except bundle.ProtoError as e:
        raise UsageError(f"--gradle-home: can't read the bundle's dependency list ({e})") from e
    try:
        files = gradle_home.expanduser() / _FILES
        found_cache = files.is_dir()
    except (OSError, RuntimeError) as e:  # RuntimeError: ~user names no one
        raise UsageError(f"--gradle-home: cannot read {gradle_home}: {e}") from e
    if not found_cache:
        raise UsageError(f"--gradle-home: {gradle_home} has no Gradle cache ({_FILES})")
    origins = _Origins(listed, files)
    return origins.trace


class _Origins:
    def __init__(self, dependencies: Dependencies, files: Path) -> None:
        self._libraries = dependencies.libraries
        self._came_from = _paths(dependencies)
        self._holders: dict[tuple[str, str], list[int]] = {}  # (ABI, file) -> who contains it
        self._total = self._absent = 0
        seen: set[MavenLibrary] = set()
        for i, library in enumerate(self._libraries):
            if library in seen:
                continue
            seen.add(library)
            self._total += 1
            parts = (library.group, library.artifact, library.version)
            if not all(_PART.fullmatch(p) for p in parts):
                self._absent += 1
                continue
            version = files.joinpath(*parts)
            archives = list(_archives(version))
            # Without an archive, Gradle fetched only the library's description, unless it has
            # none to fetch.
            self._absent += not archives and not _has_no_archive(version)
            for key in {key for archive in archives for key in _names(archive)}:
                self._holders.setdefault(key, []).append(i)

    def trace(self, finding: Finding) -> Finding:
        if NATIVE_LIBRARY not in finding.tags or finding.level is Level.OK:
            return finding
        abi, name = finding.subject.split("/")[-2:]
        holders = self._holders.get((abi, name), [])
        if len(holders) != 1:
            return finding.with_(detail=f"{finding.detail} {self._unclear(finding, holders)}")
        chain = [self._libraries[i] for i in self._chain(holders[0])]
        library, root = chain[-1], chain[0]
        through = "" if root is library else f", which {root.coordinate} brings in"
        # The build refuses the same library from two places unless it is told to pick one, as
        # apps often do for libc++_shared.so. So one holder is the origin, except for that file,
        # whose copy in the bundle may be the app's own: its NDK fix stays.
        shared = finding.owner == "ndk"
        origin = f"{library.coordinate}{through}"
        finding = finding.with_(
            detail=f"{finding.detail} "
            + (f"A copy of this file is in {origin}." if shared else f"It comes from {origin}."),
            evidence=(
                *finding.evidence,
                Evidence("dependency", " > ".join(c.coordinate for c in chain), finding.subject),
            ),
        )
        if shared or finding.owner.startswith("sdk:"):
            return finding  # the known fix is the better one
        return finding.with_(
            owner=f"sdk:{library.group}:{library.artifact}",
            fix=f"Update {root.group}:{root.artifact} to a release whose native code supports "
            "16 KB pages, or ask its maintainers for one.",
        )

    def _unclear(self, finding: Finding, holders: list[int]) -> str:
        if holders:
            names = ", ".join(self._libraries[i].coordinate for i in holders[:_SHOWN])
            more = f" and {len(holders) - _SHOWN} more" if len(holders) > _SHOWN else ""
            return f"More than one dependency contains this file: {names}{more}."
        if self._absent:
            return (
                f"The dependency it comes from wasn't found: {self._absent} of the app's "
                f"{self._total} dependencies aren't in this Gradle cache."
            )
        if finding.owner not in ("", "app"):
            return "None of the app's Maven dependencies contains it."
        return (
            "None of the app's Maven dependencies contains it, so it was probably built by the "
            "app or added as a local file."
        )

    def _chain(self, target: int) -> list[int]:
        """The shortest way from one of the app's direct dependencies to `target`."""
        chain = [target]
        while (before := self._came_from.get(chain[-1])) is not None:
            chain.append(before)
        return chain[::-1]


def _paths(dependencies: Dependencies) -> dict[int, int | None]:
    """For each library, the one before it on the shortest way from a direct dependency."""
    came_from: dict[int, int | None] = dict.fromkeys(sorted(dependencies.direct))
    todo = deque(came_from)
    while todo:
        at = todo.popleft()
        for used in dependencies.uses.get(at, ()):
            if used not in came_from:
                came_from[used] = at
                todo.append(used)
    return came_from


def _archives(version: Path) -> Iterator[Path]:
    """The cache keeps each file in a folder named after its hash."""
    try:
        for folder in version.iterdir():
            if folder.is_dir():
                yield from (f for f in folder.iterdir() if f.suffix in (".aar", ".jar"))
    except OSError:
        return


_DESCRIPTION_MAX = 1024 * 1024


def _has_no_archive(version: Path) -> bool:
    """A platform (BOM) only lists versions, and a multiplatform library only points at its
    Android one; their descriptions say so."""
    try:
        for file in version.glob("*/*"):
            if file.suffix not in (".pom", ".module"):
                continue
            with file.open("rb") as f:
                text = f.read(_DESCRIPTION_MAX)
            if b"<packaging>pom</packaging>" in text or b'"available-at"' in text:
                return True
    except OSError:
        pass
    return False


def _names(archive: Path) -> Iterator[tuple[str, str]]:
    try:
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
    except (OSError, zipfile.BadZipFile, NotImplementedError, ValueError):
        return
    for name in names:
        if m := _LIBRARY.fullmatch(name):
            yield m[1], m[2]
