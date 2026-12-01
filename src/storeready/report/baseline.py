"""Baselines: accept today's findings so CI fails only on new ones.

A baseline is a JSON file of finding ids per app. Ids are stable (check + subject), so a
finding stays baselined across builds until what it is about changes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from storeready.core import SUPPRESSED, Finding, Report, UsageError

VERSION = 1


def write(report: Report, path: Path) -> int:
    ids = sorted({f.id for f in report.findings if f.level > 0} | {f.id for f in report.suppressed})
    path.write_text(
        json.dumps(
            {
                "version": VERSION,
                "app": report.app.identity.app_id,
                "findings": ids,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return len(ids)


def load(path: Path) -> tuple[str, frozenset[str]]:
    """The app the baseline was written for, and its finding ids."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise UsageError(f"cannot read baseline {path}: {e}") from e
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise UsageError(f"{path} is not a storeready baseline (version {VERSION})")
    ids = data.get("findings", [])
    if not isinstance(ids, list) or not isinstance(data.get("app"), str):
        raise UsageError(f"{path} is not a storeready baseline (app and findings missing)")
    return data["app"], frozenset(str(i) for i in ids)


def suppressor(ids: frozenset[str]) -> Callable[[Finding], Finding]:
    """An enricher that suppresses the baselined findings."""

    def enrich(f: Finding) -> Finding:
        return f.with_(tags=(*f.tags, SUPPRESSED, "baseline")) if f.id in ids else f

    return enrich
