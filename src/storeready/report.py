"""Prints findings as plain text or JSON."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

from storeready.finding import Finding, Level

_MARK = {
    Level.BLOCKER: "BLOCKER",
    Level.DUE: "DUE",
    Level.BREAKS: "BREAKS",
    Level.NOTE: "NOTE",
    Level.OK: "OK",
}


def text(app: str, findings: list[Finding], today: date) -> str:
    lines = [f"{app}  (rules as of {today})", ""]
    for f in findings:
        lines.append(f"[{_MARK[f.level]}] {f.check}: {f.title}")
        if f.detail:
            lines.append(f"    {f.detail}")
        for w in f.where:
            lines.append(f"    - {w}")
        if f.fix:
            lines.append(f"    Fix: {f.fix}")
        if f.source and f.level is not Level.OK:
            lines.append(f"    Rule: {f.source}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def as_json(app: str, findings: list[Finding], today: date) -> str:
    return json.dumps(
        {"app": app, "as_of": today.isoformat(), "findings": [asdict(f) for f in findings]},
        indent=2,
    )


def exit_code(findings: list[Finding]) -> int:
    """1 when the store refuses the app now; 0 otherwise."""
    return 1 if any(f.level is Level.BLOCKER for f in findings) else 0
