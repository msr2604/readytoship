"""Each platform's code stays in its own package; shared code knows no platform."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "storeready"

# Shared modules: no platform imports. Only the command line wires platforms in.
SHARED = ("finding.py", "report.py", "rules.py")


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    return names


PLATFORMS = ("android", "ios")


def test_shared_code_imports_no_platform() -> None:
    for name in SHARED:
        bad = {
            m
            for m in _imports(SRC / name)
            if m.startswith(("storeready.android", "storeready.ios"))
        }
        assert not bad, f"{name} imports {bad}"


def test_platform_code_imports_only_itself_and_shared_findings() -> None:
    for platform in PLATFORMS:
        for path in (SRC / platform).glob("*.py"):
            for module in _imports(path):
                if module.startswith("storeready"):
                    assert module.startswith(f"storeready.{platform}") or module == (
                        "storeready.finding"
                    ), f"{platform}/{path.name} imports {module}"
