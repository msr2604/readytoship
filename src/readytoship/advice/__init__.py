"""Advice: recognises the framework an app was built with and attaches known, sourced fixes.

Works on core.Facts and core.Finding only, so it serves every platform without importing any.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from importlib import resources
from typing import Any

from readytoship.core import Facts, Finding, Platform


def _knowledge(name: str) -> dict[str, Any]:
    text = resources.files("readytoship.knowledge").joinpath(name).read_text(encoding="utf-8")
    return tomllib.loads(text)


def frameworks(platform: Platform, facts: Facts, data: dict[str, Any] | None = None) -> list[str]:
    """Frameworks the app is built with, most specific first."""
    data = data or _knowledge("frameworks.toml")
    found: set[str] = set()
    if platform is Platform.ANDROID:
        markers = data.get("android", {}).get("native_libraries", {})
        found |= {markers[n] for n in facts.native_libraries if n in markers}
    else:
        markers = data.get("ios", {}).get("frameworks", {})
        found |= {markers[n] for n in facts.frameworks if n in markers}
    order: list[str] = data.get("order", [])
    return sorted(found, key=lambda f: order.index(f) if f in order else len(order))


@dataclass(frozen=True)
class Fix:
    check: str
    owner: str
    text: str
    source: str
    subject_glob: str = "*"
    framework: str = ""
    evidence: str = ""
    inferred: bool = False

    def matches(self, finding: Finding, built_with: frozenset[str]) -> bool:
        return (
            finding.check == self.check
            and _glob(finding.subject, self.subject_glob)
            and (not self.framework or self.framework in built_with)
            and (not self.evidence or any(self.evidence in e.detail for e in finding.evidence))
        )


def load_fixes(data: dict[str, Any] | None = None) -> tuple[Fix, ...]:
    data = data or _knowledge("fixes.toml")
    return tuple(Fix(**entry) for entry in data.get("fix", []))


def advisor(
    built_with: list[str], fixes: tuple[Fix, ...] | None = None
) -> Callable[[Finding], Finding]:
    """An enricher that names the owner and the specific fix of findings it recognises."""
    known = load_fixes() if fixes is None else fixes
    frameworks_set = frozenset(built_with)

    def enrich(finding: Finding) -> Finding:
        if finding.level == 0:
            return finding
        for fix in known:
            if fix.matches(finding, frameworks_set):
                note = " (inferred from the source)" if fix.inferred else ""
                return finding.with_(owner=fix.owner, fix=f"{fix.text}{note} See {fix.source}")
        return finding if finding.owner else finding.with_(owner="app")

    return enrich


def _glob(subject: str, pattern: str) -> bool:
    """fnmatch with {a,b} alternatives."""
    if "{" in pattern and "}" in pattern:
        head, rest = pattern.split("{", 1)
        options, tail = rest.split("}", 1)
        return any(_glob(subject, head + option + tail) for option in options.split(","))
    return fnmatchcase(subject, pattern)
