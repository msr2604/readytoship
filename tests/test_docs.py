"""The documentation stays true to the code."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

from helpers import Lib, apk, elf, manifest
from readytoship.android import SUPPORT
from readytoship.core import Context, RuleBook, run
from readytoship.report import data

ROOT = Path(__file__).parent.parent


def test_check_pages_are_generated_from_the_code() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_docs.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_relative_links_in_docs_resolve() -> None:
    pages = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *ROOT.joinpath("docs").rglob("*.md")]
    broken = []
    for page in pages:
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if not (page.parent / target).exists():
                broken.append(f"{page.relative_to(ROOT)} -> {target}")
    assert not broken, "\n".join(broken)


def test_json_report_matches_its_schema(tmp_path: Path) -> None:
    """Every field the schema requires is in a real report, and every field in the report is
    in the schema. (The schema is simple enough to walk without a jsonschema dependency.)"""
    schema = json.loads(
        (ROOT / "docs" / "schemas" / "report-v1.schema.json").read_text(encoding="utf-8")
    )
    lib = Lib("lib/arm64-v8a/x.so", elf([4096]))
    app = SUPPORT.load([apk(tmp_path / "a.apk", manifest("limits"), (lib,))])
    report = run(app, SUPPORT.checks, Context(date(2026, 11, 30), RuleBook.load()))
    doc = data.to_dict(report)
    assert doc["$schema"] == schema["$id"]
    assert doc["findings"], "the example app should produce findings"
    _conforms(doc, schema, schema)


def _conforms(value: Any, node: dict[str, Any], schema: dict[str, Any]) -> None:
    if "$ref" in node:
        node = schema["$defs"][node["$ref"].rsplit("/", 1)[1]]
    if node.get("type") == "object":
        assert isinstance(value, dict)
        properties: dict[str, Any] = node.get("properties", {})
        missing = set(node.get("required", [])) - set(value)
        unknown = set(value) - set(properties)
        assert not missing and not unknown, (missing, unknown)
        for key, sub in properties.items():
            if key in value:
                _conforms(value[key], sub, schema)
    elif node.get("type") == "array":
        assert isinstance(value, list)
        for item in value:
            _conforms(item, node["items"], schema)
    elif "enum" in node:
        assert value in node["enum"]


def test_docs_use_the_current_version() -> None:
    """The action installs the readytoship version it is referenced at, so examples must name a
    release that has the action: the current one. The pages in docs/ also name the tool's
    version in prose ("installs readytoship 1.2.3") and in the JSON example."""
    from readytoship import __version__

    action = r"msr2604/readytoship@v(\d+\.\d+\.\d+)"
    tool = r'readytoship(?: |", "version": ")(\d+\.\d+\.\d+)'
    docs = sorted((ROOT / "docs").glob("*.md"))
    # README.md names older versions on purpose, where it says which ones a study measured.
    for page in [*docs, ROOT / "README.md", ROOT / ".github" / "workflows" / "action-test.yml"]:
        text = page.read_text(encoding="utf-8")
        found = re.findall(action, text) + (re.findall(tool, text) if page in docs else [])
        assert all(v == __version__ for v in found), f"{page.name} names version {found}"
        if page.name in ("ci.md", "output-formats.md"):
            assert re.findall(tool, text), f"{page.name}: the version is no longer found"
