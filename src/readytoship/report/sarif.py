"""SARIF 2.1.0 output, for GitHub code scanning and other CI viewers.

Each check is a rule; each finding a result located at the app file, with the subject as a
logical location (a built app has no source lines to point at). Findings keep their stable id
as a partial fingerprint, and a hash of it as the one GitHub code scanning tracks alerts by
(primaryLocationLineHash). Baselined findings are emitted with a `suppressions` entry rather
than dropped, as SARIF asks.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from readytoship import __version__
from readytoship.core import Finding, Level, Report

_LEVEL = {
    Level.BLOCKER: "error",
    Level.DUE: "warning",
    Level.BREAKS: "warning",
    Level.NOTE: "note",
}


def _uri(path: Path) -> str:
    """A relative path as a forward-slash URI reference; an absolute one as a file: URI."""
    if path.is_absolute():
        return path.as_uri()
    # surrogateescape: a file name that is not UTF-8 is quoted byte for byte, as as_uri does.
    return quote(path.as_posix(), errors="surrogateescape")


def to_dict(report: Report) -> dict[str, Any]:
    files = [_uri(p) for p in report.app.identity.files]
    rules = [
        {
            "id": info.id,
            "name": info.id.replace("-", " ").title().replace(" ", ""),
            "shortDescription": {"text": info.title},
            "properties": {"platform": info.platform.value, "rules": list(info.rules)},
        }
        for info in report.checks
    ]
    index = {info.id: i for i, info in enumerate(report.checks)}

    def result(f: Finding, suppressed: bool) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ruleId": f.check,
            "ruleIndex": index[f.check],
            "level": _LEVEL[f.level],
            "message": {
                "text": " ".join(p for p in (f.title, f.detail, f.fix and f"Fix: {f.fix}") if p)
            },
            "locations": [
                {
                    # A built app has no lines, but GitHub code scanning requires one.
                    "physicalLocation": {
                        "artifactLocation": {"uri": files[0] if files else ""},
                        "region": {"startLine": 1},
                    },
                    "logicalLocations": [{"name": f.subject, "kind": "module"}],
                }
            ],
            # GitHub code scanning tells results apart by primaryLocationLineHash alone, and
            # without one derives it from the source line, which all findings here share.
            "partialFingerprints": {
                "readytoship/v1": f.id,
                "primaryLocationLineHash": f"{hashlib.sha256(f.id.encode()).hexdigest()[:16]}:1",
            },
            "properties": {"readytoshipLevel": f.level.label, "owner": f.owner, "source": f.source},
        }
        if suppressed:
            out["suppressions"] = [{"kind": "external", "justification": "baseline"}]
        return out

    results = [result(f, False) for f in report.findings if f.level > Level.OK]
    results += [result(f, True) for f in report.suppressed if f.level > Level.OK]
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "readytoship",
                        "version": __version__,
                        "informationUri": "https://github.com/msr2604/readytoship",
                        "rules": rules,
                    }
                },
                "results": results,
                "invocations": [
                    {
                        "executionSuccessful": not report.errors,
                        "toolExecutionNotifications": [
                            {"level": "error", "message": {"text": f"{e.check}: {e.message}"}}
                            for e in report.errors
                        ],
                    }
                ],
            }
        ],
    }


def render(report: Report) -> str:
    return json.dumps(to_dict(report), indent=2) + "\n"
