"""Baselines: accept today's findings so CI fails only on new ones.

A baseline is a JSON file of finding ids, with the level each had, for one app. Ids are
stable (check + subject), so a finding stays hidden across builds until what it is about
changes, or until it gets worse: a finding baselined as "due" is shown again once its deadline
passes and it becomes a "blocker".
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path

from readytoship.core import SUPPRESSED, Finding, Level, Report, UsageError

VERSION = 2


def write(report: Report, path: Path) -> int:
    levels = {f.id: f.level.label for f in (*report.findings, *report.suppressed) if f.level > 0}
    path.write_text(
        json.dumps(
            {
                "version": VERSION,
                "platform": report.app.identity.platform.value,
                "app": report.app.identity.app_id,
                "findings": dict(sorted(levels.items())),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return len(levels)


def load(path: Path) -> tuple[str, Mapping[str, Level]]:
    """The app the baseline was written for ("<platform>:<app id>"), and the level of each
    finding it accepts."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise UsageError(f"cannot read baseline {path}: {e}") from e
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise UsageError(f"{path} is not a readytoship baseline (version {VERSION})")
    found = data.get("findings", {})
    app, platform = data.get("app"), data.get("platform")
    if not isinstance(found, dict) or not isinstance(app, str) or not isinstance(platform, str):
        raise UsageError(
            f"{path} is not a readytoship baseline (app, platform or findings missing)"
        )
    try:
        levels = {str(i): Level.parse(str(level)) for i, level in found.items()}
    except ValueError as e:
        raise UsageError(f"{path}: {e}") from e
    return f"{platform}:{app}", levels


def suppressor(accepted: Mapping[str, Level]) -> Callable[[Finding], Finding]:
    """An enricher that hides baselined findings, unless one is now worse than when it was
    accepted."""

    def enrich(f: Finding) -> Finding:
        if f.id in accepted and f.level <= accepted[f.id]:
            return f.with_(tags=(*f.tags, SUPPRESSED, "baseline"))
        return f

    return enrich
