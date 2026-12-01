"""Sharing what was learned, without sharing anything about anyone's app.

`export` writes per-signal counts and per-signal miss counts plus a random install id and a
timestamp, nothing else: no app ids, versions, paths, symbols or text from an app. `merge`
(for maintainers) combines exports into the community prior shipped in
knowledge/calibration.toml, guarding against bad or malicious data:

- every export is validated: known format, well-formed signal names, non-negative counts;
- an install counts once, by its latest export, however often it exports;
- each install's weight per signal is capped, so one install can't steer a signal;
- a signal counts only once enough distinct installs back it (calibration.MIN_CONTRIBUTORS).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from storeready import __version__
from storeready.learn.calibration import Counts

FORMAT = "storeready-learnings/2"
CAP_PER_INSTALL = 25  # outcomes per signal one install may contribute
# check[:claim]/evidence-kinds, e.g. "privacy-manifest:undeclared/selector+symbol"
SIGNAL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*(?::[a-z0-9-]+)?/[a-z0-9:+-]+")
MAX_COUNT = 1_000_000


class InvalidExport(ValueError):
    """An export that doesn't follow the format; merge skips it and says why."""


def export(counts: Mapping[str, Counts], misses: Mapping[str, int], install: str) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "tool_version": __version__,
        "install": install,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "signals": {s: {"right": c.right, "wrong": c.wrong} for s, c in sorted(counts.items())},
        "misses": dict(sorted(misses.items())),
    }


def validate(data: Any) -> dict[str, Counts]:
    """The signal counts of one export, or InvalidExport."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise InvalidExport(f"not a {FORMAT} export")
    if not isinstance(data.get("install"), str) or not re.fullmatch(
        r"[0-9a-f]{32}", data["install"]
    ):
        raise InvalidExport("missing or malformed install id")
    signals = data.get("signals")
    if not isinstance(signals, dict):
        raise InvalidExport("signals must be an object")
    counts = {}
    for signal, c in signals.items():
        if not isinstance(signal, str) or not SIGNAL.fullmatch(signal):
            raise InvalidExport(f"malformed signal name {signal!r}")
        if not isinstance(c, dict):
            raise InvalidExport(f"{signal}: counts must be an object")
        right, wrong = c.get("right"), c.get("wrong")
        for n in (right, wrong):
            if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= MAX_COUNT:
                raise InvalidExport(f"{signal}: counts must be whole numbers 0..{MAX_COUNT}")
        counts[signal] = Counts(right, wrong, 1)  # type: ignore[arg-type]
    return counts


def merge(exports: Iterable[Any]) -> tuple[dict[str, Counts], list[str]]:
    """The merged counts, and why any exports were skipped."""
    latest: dict[str, tuple[str, dict[str, Counts]]] = {}
    skipped: list[str] = []
    for i, data in enumerate(exports):
        try:
            counts = validate(data)
        except InvalidExport as e:
            skipped.append(f"export {i + 1}: {e}")
            continue
        when = str(data.get("exported_at", ""))
        install = data["install"]
        if install not in latest or when >= latest[install][0]:
            latest[install] = (when, counts)
    totals: dict[str, Counts] = {}
    for _, counts in latest.values():
        for signal, c in counts.items():
            scale = min(1.0, CAP_PER_INSTALL / max(1, c.total))
            add = Counts(round(c.right * scale), round(c.wrong * scale), 1)
            totals[signal] = totals[signal] + add if signal in totals else add
    return totals, skipped


def to_toml(counts: Mapping[str, Counts]) -> str:
    lines = [
        "# Community calibration: how often each signal was right, merged from anonymous",
        "# `storeready learn export` files by `storeready learn merge`. Do not edit by hand.",
        "",
    ]
    for signal, c in sorted(counts.items()):
        if not SIGNAL.fullmatch(signal):
            raise InvalidExport(f"malformed signal name {signal!r}")
        lines += [
            f"[signals.{json.dumps(signal)}]",
            f"right = {c.right}",
            f"wrong = {c.wrong}",
            f"contributors = {c.contributors}",
            "",
        ]
    return "\n".join(lines)
