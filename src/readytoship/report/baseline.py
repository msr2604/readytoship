"""Baselines: accept today's findings so CI fails only on new ones.

A baseline is a JSON file of finding ids, with the level each had, for one app. Ids are
stable (check + subject), so a finding stays hidden across builds until what it is about
changes, or until it gets worse: a finding baselined as "due" is shown again once its deadline
passes and it becomes a "blocker". The baseline also keeps a short hash of each finding's
title, so a finding is shown again when what it says changes, for example when the rule data
moves a requirement on ("Targets API 35; needs 36" becomes "...; needs 37").

The file stays at version 2: the hashes are in a separate "titles" table, which older
readytoship releases ignore, and entries without a hash (baselines written before it existed)
are matched by id and level alone.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from readytoship.core import SUPPRESSED, Finding, Level, Report, UsageError

VERSION = 2


class Accepted(dict[str, Level]):
    """The level each baselined finding id had, and (when recorded) its title hash."""

    def __init__(self, levels: Mapping[str, Level], titles: Mapping[str, str] | None = None):
        super().__init__(levels)
        self.titles: dict[str, str] = dict(titles or {})


def title_hash(f: Finding) -> str:
    return hashlib.sha256(f.title.encode(errors="surrogatepass")).hexdigest()[:8]


def write(report: Report, path: Path) -> int:
    kept = [f for f in (*report.findings, *report.suppressed) if f.level > 0]
    levels = {f.id: f.level.label for f in kept}
    titles = {f.id: title_hash(f) for f in kept}
    path.write_text(
        json.dumps(
            {
                "version": VERSION,
                "platform": report.app.identity.platform.value,
                "app": report.app.identity.app_id,
                "findings": dict(sorted(levels.items())),
                "titles": dict(sorted(titles.items())),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return len(levels)


def load(path: Path) -> tuple[str, Accepted]:
    """The app the baseline was written for ("<platform>:<app id>"), and the level (and title
    hash, when recorded) of each finding it accepts."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
    except RecursionError as e:
        raise UsageError(f"cannot read baseline {path}: it is nested too deeply") from e
    except (OSError, ValueError) as e:  # ValueError: not JSON, not UTF-8, or a repeated key
        raise UsageError(f"cannot read baseline {path}: {e}") from e
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise UsageError(f"{path} is not a readytoship baseline (version {VERSION})")
    found = data.get("findings", {})
    titles = data.get("titles", {})
    app, platform = data.get("app"), data.get("platform")
    if not isinstance(found, dict) or not isinstance(app, str) or not isinstance(platform, str):
        raise UsageError(
            f"{path} is not a readytoship baseline (app, platform or findings missing)"
        )
    if not isinstance(titles, dict):
        raise UsageError(f"{path}: 'titles' is not a table of finding ids")
    try:
        levels = {str(i): Level.parse(str(level)) for i, level in found.items()}
    except ValueError as e:
        raise UsageError(f"{path}: {e}") from e
    hashes = {str(i): str(h) for i, h in titles.items() if str(i) in levels}
    return f"{platform}:{app}", Accepted(levels, hashes)


def _no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object as a dict, refusing a key that appears twice. JSON keeps the last one,
    so a reviewer could read `"id": "note"` while a later `"id": "blocker"` is what applies."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} appears twice")
        out[key] = value
    return out


def suppressor(
    accepted: Mapping[str, Level], titles: Mapping[str, str] | None = None
) -> Callable[[Finding], Finding]:
    """An enricher that hides baselined findings, unless one is now worse than when it was
    accepted or its title has changed. `titles` defaults to the hashes the baseline recorded."""
    if titles is None:
        titles = accepted.titles if isinstance(accepted, Accepted) else {}

    def enrich(f: Finding) -> Finding:
        if f.id not in accepted or f.level > accepted[f.id]:
            return f
        if f.id in titles and titles[f.id] != title_hash(f):
            return f  # the finding now says something else: show it again
        return f.with_(tags=(*f.tags, SUPPRESSED, "baseline"))

    return enrich
