"""The module boundaries, enforced. See docs/architecture.md.

Each package may import only the packages listed for it. This is what keeps every part
usable (and replaceable) on its own: a check sees its platform's model and core, never
another check; platform-free modules never see a platform; only the CLI wires things up.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "readytoship"

# package -> readytoship packages it may import ("readytoship" is the root, for __version__)
ALLOWED: dict[str, set[str]] = {
    "core": {"core"},
    "knowledge": set(),
    "android.model": {"core"},
    "ios.model": {"core"},
    "ios.privacy": {"ios.model", "core"},
    "ios.unread": {"ios.model", "core"},
    "android.formats": {"android.formats", "android.model", "core"},
    "android": {"android", "android.formats", "android.model", "android.checks", "core"},
    "android.checks": {"android.checks", "android.model", "android.formats", "core"},
    "ios.formats": {"ios.formats", "core"},
    "ios": {"ios", "ios.formats", "ios.model", "ios.privacy", "ios.checks", "core"},
    "ios.checks": {"ios.checks", "ios.model", "ios.privacy", "ios.unread", "core"},
    "advice": {"core"},
    "report": {"report", "core", "readytoship"},
    "cli": {"*"},
    "readytoship": {"readytoship", "cli"},
}


def _package(path: Path) -> str:
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or parts == ["__main__"]:
        return "readytoship"
    if parts[0] in ("android", "ios") and len(parts) > 1 and parts[1] in _OWN_NAME:
        return ".".join(parts[:2])
    return parts[0]


def _imports(path: Path) -> set[str]:
    """Every readytoship module a file imports. `from readytoship.ios import privacy` counts as
    readytoship.ios.privacy (a module), `from readytoship.core import Level` as readytoship.core."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            raise AssertionError(f"{path.relative_to(SRC)}: use absolute imports")
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("readytoship")
        ):
            for alias in node.names:
                candidate = f"{node.module}.{alias.name}"
                is_module = (
                    SRC.joinpath(*candidate.split(".")[1:]).with_suffix(".py").exists()
                    or SRC.joinpath(*candidate.split(".")[1:]).is_dir()
                )
                found.add(candidate if is_module else node.module)
        elif isinstance(node, ast.Import):
            found |= {a.name for a in node.names if a.name.startswith("readytoship")}
    return found


# Inside a platform, these get their own name: the formats and checks packages, and the
# modules checks share (the model, and iOS's privacy categories and notes on unread code).
# Everything else inside a platform (load, manifest) counts as the platform itself, which
# checks may not import.
_OWN_NAME = {"formats", "checks", "model", "privacy", "unread"}


def _target(module: str) -> str:
    parts = module.split(".")[1:]
    if not parts:
        return "readytoship"
    if parts[0] in ("android", "ios") and len(parts) > 1 and parts[1] in _OWN_NAME:
        return ".".join(parts[:2])
    return parts[0]


@pytest.mark.parametrize("path", sorted(SRC.rglob("*.py")), ids=lambda p: str(p.relative_to(SRC)))
def test_imports_stay_inside_allowed_packages(path: Path) -> None:
    package = _package(path)
    allowed = ALLOWED[package]
    if "*" in allowed:
        return
    for module in _imports(path):
        target = _target(module)
        assert target in allowed, f"{path.relative_to(SRC)} ({package}) imports {module}"


def test_checks_do_no_io_of_their_own() -> None:
    """A check gets the loaded app and returns findings: it never prints or opens files."""
    for path in SRC.glob("*/checks/*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"print", "open", "input"}, (
                    f"{path.name}: {node.func.id}"
                )


def test_checks_do_not_import_each_other() -> None:
    for platform in ("android", "ios"):
        for path in (SRC / platform / "checks").glob("*.py"):
            if path.stem == "__init__":
                continue  # the registry imports them all, by design
            for module in _imports(path):
                assert f"{platform}.checks." not in module, f"{path.name} imports {module}"


def test_every_check_is_registered_once_with_a_unique_id() -> None:
    from readytoship.android import SUPPORT as ANDROID
    from readytoship.ios import SUPPORT as IOS

    ids = [c.info.id for s in (ANDROID, IOS) for c in s.checks]
    assert len(ids) == len(set(ids))
    for support in (ANDROID, IOS):
        modules = {
            p.stem
            for p in (SRC / support.platform.value / "checks").glob("*.py")
            if p.stem != "__init__"
        }
        assert len(modules) == len(support.checks), "a check module is not registered"
        for check in support.checks:
            assert check.info.platform is support.platform
            for rule in check.info.rules:
                from readytoship.core import RuleBook

                RuleBook.load().rule(rule)  # every rule a check names exists


# How a check says that it couldn't look at something.
UNREAD = re.compile(
    r"couldn't (read|resolve)|doesn't (resolve|know)|can't read|(isn't|wasn't|weren't) "
    r"(read|checked|given)",
    re.IGNORECASE,
)
CHECKS = [*SRC.glob("*/checks/*.py"), SRC / "ios" / "unread.py"]


@pytest.mark.parametrize("path", CHECKS, ids=lambda p: p.name)
def test_a_finding_about_an_unread_part_is_tagged(path: Path) -> None:
    """The report folds notes away, except those tagged UNCHECKED: without the tag, an app that
    was only partly read looks fine."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id not in ("Finding", "finding"):
            continue
        inside = list(ast.walk(node))
        said = "".join(
            n.value for n in inside if isinstance(n, ast.Constant) and isinstance(n.value, str)
        )
        names = {n.id for n in inside if isinstance(n, ast.Name)}
        where = f"{path.name}:{node.lineno}"
        assert not UNREAD.search(said) or "UNCHECKED" in names, where
