"""The machine report (JSON) and the conversions other report modules share."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from readytoship import __version__
from readytoship.core import Finding, Report

SCHEMA = (
    "https://raw.githubusercontent.com/msr2604/readytoship/main/docs/schemas/report-v1.schema.json"
)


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
        "tags": list(f.tags),
    }


def to_dict(report: Report, frameworks: Sequence[str] = ()) -> dict[str, Any]:
    ident = report.app.identity
    return {
        "$schema": SCHEMA,
        "tool": {"name": "readytoship", "version": __version__},
        "app": {
            "platform": ident.platform.value,
            "id": ident.app_id,
            "version": ident.version,
            "files": [str(p) for p in ident.files],
            "frameworks": list(frameworks),
        },
        "as_of": report.ctx.today.isoformat(),
        "new_app": report.ctx.new_app,
        "checks": [{"id": i.id, "title": i.title, "rules": list(i.rules)} for i in report.checks],
        "findings": [finding_dict(f) for f in report.findings],
        "suppressed": [finding_dict(f) for f in report.suppressed],
        "errors": [{"check": e.check, "message": e.message} for e in report.errors],
        "stale_rules": list(report.stale_rules),
    }


def render(report: Report, frameworks: Sequence[str] = ()) -> str:
    return json.dumps(to_dict(report, frameworks), indent=2) + "\n"


def for_log(document: str) -> str:
    """Serialized JSON (this report, or SARIF) that is safe to print in a CI log. GitHub
    Actions reads "##[" anywhere in a log line as a workflow command, and text from the app can
    hold it. So its second "#" is written as a \\u escape, which JSON parsers read back
    unchanged. ("::" needs no care here: it is a command only at the start of a line, and a
    JSON string never starts one.)"""
    return document.replace("##[", "#\\u0023[")
