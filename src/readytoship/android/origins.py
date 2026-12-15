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

from readytoship.android.model import AndroidApp, Dependencies
from readytoship.core import Enricher, Evidence, Finding, Level, UsageError

NATIVE_LIBRARY = "native-library"  # the tag of findings about one library (checks/page_size.py)
_FILES = Path("caches/modules-2/files-2.1")
_PART = re.compile(r"(?!\.+$)[A-Za-z0-9_.+-]{1,200}")
_LIBRARY = re.compile(r"(?:jni|lib)/([^/]+)/([^/]+\.so)")  # in an .aar, or in a .jar


def tracer(app: AndroidApp, gradle_home: Path) -> Enricher:
    if not app.is_bundle:
        raise UsageError("--gradle-home needs an App Bundle (.aab); an APK doesn't list the app's "
                         "dependencies")  # fmt: skip
    if app.dependencies is None:
        raise UsageError(
            "--gradle-home: the bundle doesn't list its dependencies (the Android Gradle Plugin "
            "adds the list unless dependenciesInfo.includeInBundle is false)"
        )
    files = gradle_home / _FILES
    if not files.is_dir():
        raise UsageError(f"--gradle-home: {gradle_home} has no Gradle cache ({_FILES})")
    dependencies = app.dependencies
    holders = _holders(dependencies, files)

    def trace(finding: Finding) -> Finding:
        if NATIVE_LIBRARY not in finding.tags or finding.level is Level.OK:
            return finding
        abi, name = finding.subject.split("/")[-2:]
        found = holders.get((abi, name), [])
        if not found:
            return finding.with_(
                detail=f"{finding.detail} None of the app's Maven dependencies in the Gradle cache "
                "contains it, so it was probably built by the app or added as a local file."
            )
        if len(found) > 1:
            names = ", ".join(dependencies.libraries[i].coordinate for i in found)
            return finding.with_(
                detail=f"{finding.detail} More than one dependency contains this file: {names}."
            )
        chain = [dependencies.libraries[i] for i in _chain(dependencies, found[0])]
        library, root = chain[-1], chain[0]
        through = "" if root is library else f", which {root.coordinate} brings in"
        finding = finding.with_(
            detail=f"{finding.detail} It comes from {library.coordinate}{through}.",
            evidence=(
                *finding.evidence,
                Evidence("dependency", " > ".join(c.coordinate for c in chain), finding.subject),
            ),
        )
        if finding.owner.startswith("sdk:"):
            return finding  # a known fix already names the version that solves it
        return finding.with_(
            owner=f"sdk:{library.group}:{library.artifact}",
            fix=f"Update {root.group}:{root.artifact} to a release whose native code supports "
            "16 KB pages, or ask its maintainers for one.",
        )

    return trace


def _holders(dependencies: Dependencies, files: Path) -> dict[tuple[str, str], list[int]]:
    """(ABI, file name) -> the dependencies that contain such a library."""
    found: dict[tuple[str, str], list[int]] = {}
    for i, library in enumerate(dependencies.libraries):
        parts = (library.group, library.artifact, library.version)
        if not all(_PART.fullmatch(p) for p in parts):
            continue
        for key in {k for archive in _archives(files.joinpath(*parts)) for k in _names(archive)}:
            found.setdefault(key, []).append(i)
    return found


def _archives(version: Path) -> Iterator[Path]:
    """The cache keeps each file in a folder named after its hash."""
    try:
        for folder in version.iterdir():
            if folder.is_dir():
                yield from (f for f in folder.iterdir() if f.suffix in (".aar", ".jar"))
    except OSError:
        return


def _names(archive: Path) -> Iterator[tuple[str, str]]:
    try:
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
    except (OSError, zipfile.BadZipFile, NotImplementedError, ValueError):
        return
    for name in names:
        if m := _LIBRARY.fullmatch(name):
            yield m[1], m[2]


def _chain(dependencies: Dependencies, target: int) -> list[int]:
    """The shortest way from one of the app's direct dependencies to `target`."""
    came_from: dict[int, int | None] = dict.fromkeys(sorted(dependencies.direct))
    todo = deque(came_from)
    while todo and target not in came_from:
        at = todo.popleft()
        for used in dependencies.uses.get(at, ()):
            if used not in came_from:
                came_from[used] = at
                todo.append(used)
    chain = [target]
    while (before := came_from.get(chain[-1])) is not None:
        chain.append(before)
    return chain[::-1]
