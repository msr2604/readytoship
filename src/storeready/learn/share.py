"""Sharing what was learned, without sharing anything about anyone's app.

`export` writes per-signal counts and per-signal miss counts, nothing else: no app ids, no
versions, no paths, no symbols. `merge` (for maintainers) combines many exports into the
community prior shipped in knowledge/calibration.toml, with two guards against bad or
malicious data: each export's weight per signal is capped, and a signal only counts once
enough distinct contributors back it (calibration.MIN_CONTRIBUTORS).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

from storeready import __version__
from storeready.learn.calibration import Counts

FORMAT = "storeready-learnings/1"
CAP_PER_EXPORT = 25  # outcomes per signal one export may contribute


def export(counts: dict[str, Counts], misses: dict[str, int]) -> dict[str, Any]:
    body = {
        "format": FORMAT,
        "tool_version": __version__,
        "signals": {s: {"right": c.right, "wrong": c.wrong} for s, c in sorted(counts.items())},
        "misses": dict(sorted(misses.items())),
    }
    # A content id lets a maintainer drop duplicate submissions of the same export.
    body["id"] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return body


def merge(
    exports: Iterable[dict[str, Any]], base: dict[str, Counts] | None = None
) -> dict[str, Counts]:
    totals: dict[str, Counts] = dict(base or {})
    seen: set[str] = set()
    for data in exports:
        if data.get("format") != FORMAT or data.get("id") in seen:
            continue
        seen.add(str(data.get("id")))
        for signal, c in data.get("signals", {}).items():
            right, wrong = int(c.get("right", 0)), int(c.get("wrong", 0))
            scale = min(1.0, CAP_PER_EXPORT / max(1, right + wrong))
            add = Counts(round(right * scale), round(wrong * scale), 1)
            totals[signal] = totals[signal] + add if signal in totals else add
    return totals


def to_toml(counts: dict[str, Counts]) -> str:
    lines = [
        "# Community calibration: how often each signal was right, merged from anonymous",
        "# `storeready learn export` files by `storeready learn merge`. Do not edit by hand.",
        "",
    ]
    for signal, c in sorted(counts.items()):
        lines += [
            f'[signals."{signal}"]',
            f"right = {c.right}",
            f"wrong = {c.wrong}",
            f"contributors = {c.contributors}",
            "",
        ]
    return "\n".join(lines)
