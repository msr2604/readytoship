"""SARIF 2.1.0 output, for GitHub code scanning and other CI viewers.

Each check is a rule; each finding a result located at the app file, with the subject as a
logical location (a built app has no source lines to point at). Findings keep their stable
id as the partial fingerprint, so code scanning tracks them across runs.
"""

from __future__ import annotations

import json
from typing import Any

from storeready import __version__
from storeready.core import Level, Report

_LEVEL = {
    Level.BLOCKER: "error",
    Level.DUE: "error",
    Level.BREAKS: "warning",
    Level.NOTE: "note",
}


def to_dict(report: Report) -> dict[str, Any]:
    files = [str(p) for p in report.app.identity.files]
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
    results = [
        {
            "ruleId": f.check,
            "ruleIndex": index[f.check],
            "level": _LEVEL[f.level],
            "message": {
                "text": " ".join(p for p in (f.title, f.detail, f.fix and f"Fix: {f.fix}") if p)
            },
            "locations": [
                {
                    "physicalLocation": {"artifactLocation": {"uri": files[0] if files else ""}},
                    "logicalLocations": [{"name": f.subject, "kind": "module"}],
                }
            ],
            "partialFingerprints": {"storeready/v1": f.id},
            "properties": {"storereadyLevel": f.level.label, "owner": f.owner, "source": f.source},
        }
        for f in report.findings
        if f.level > Level.OK
    ]
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "storeready",
                        "version": __version__,
                        "informationUri": "https://github.com/msr2604/mobile-storeready",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }


def render(report: Report) -> str:
    return json.dumps(to_dict(report), indent=2) + "\n"
