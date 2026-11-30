"""Platform code stays in its own package so iOS can be added beside Android."""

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


def test_shared_code_imports_no_platform() -> None:
    for name in SHARED:
        bad = {m for m in _imports(SRC / name) if m.startswith("storeready.android")}
        assert not bad, f"{name} imports {bad}"


def test_android_code_imports_only_shared_or_android() -> None:
    for path in (SRC / "android").glob("*.py"):
        for module in _imports(path):
            if module.startswith("storeready"):
                assert module.startswith("storeready.android") or module in {"storeready.finding"}, (
                    f"{path.name} imports {module}"
                )
