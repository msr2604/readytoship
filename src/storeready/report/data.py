"""The machine report (JSON) and the conversions other report modules share."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from storeready import __version__
from storeready.core import Finding, Report

SCHEMA = "https://github.com/msr2604/mobile-storeready/schemas/report-v1.json"


def finding_dict(f: Finding) -> dict[str, Any]:
    return {
        "id": f.id,
        "check": f.check,
        "level": f.level.label,
        "subject": f.subject,
        "title": f.title,
        "detail": f.detail,
        "fix": f.fix,
        "owner": f.owner,
        "source": f.source,
        "evidence": [
            {"kind": e.kind, "detail": e.detail, "location": e.location} for e in f.evidence
        ],
        "learned": None
        if f.learned is None
        else {"right": f.learned.right, "wrong": f.learned.wrong, "note": f.learned.note},
        "tags": list(f.tags),
    }


def to_dict(report: Report, frameworks: Sequence[str] = ()) -> dict[str, Any]:
    ident = report.app.identity
    return {
        "$schema": SCHEMA,
        "tool": {"name": "storeready", "version": __version__},
        "app": {
            "platform": ident.platform.value,
            "id": ident.app_id,
            "version": ident.version,
            "files": [str(p) for p in ident.files],
            "frameworks": list(frameworks),
        },
        "as_of": report.ctx.today.isoformat(),
        "checks": [{"id": i.id, "title": i.title, "rules": list(i.rules)} for i in report.checks],
        "findings": [finding_dict(f) for f in report.findings],
        "suppressed": [finding_dict(f) for f in report.suppressed],
        "errors": [{"check": e.check, "message": e.message} for e in report.errors],
        "stale_rules": list(report.stale_rules),
    }


def render(report: Report, frameworks: Sequence[str] = ()) -> str:
    return json.dumps(to_dict(report, frameworks), indent=2) + "\n"
