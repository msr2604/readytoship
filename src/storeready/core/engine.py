"""Runs checks over an app, isolating failures, and passes the findings through enrichers.

Enrichers (advice, calibration, baselines) are plain functions Finding -> Finding applied in
order. The engine knows nothing about what they do.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from storeready.core.artifact import Artifact
from storeready.core.check import Check, CheckInfo, Context
from storeready.core.finding import Finding, Level

Enricher = Callable[[Finding], Finding]

# An enricher that tags a finding with this keeps it out of the results (baselines, feedback)
# but the report still lists it as suppressed.
SUPPRESSED = "suppressed"


@dataclass(frozen=True)
class CheckError:
    check: str
    message: str
    trace: str


@dataclass(frozen=True)
class Report:
    app: Artifact
    ctx: Context
    checks: tuple[CheckInfo, ...]
    findings: tuple[Finding, ...]
    errors: tuple[CheckError, ...] = ()
    suppressed: tuple[Finding, ...] = field(default=())
    stale_rules: tuple[str, ...] = ()

    def worst(self) -> Level:
        return max((f.level for f in self.findings), default=Level.OK)

    def for_check(self, check_id: str) -> list[Finding]:
        return [f for f in self.findings if f.check == check_id]


def run(
    app: Artifact,
    checks: Iterable[Check[Any]],
    ctx: Context,
    enrichers: Sequence[Enricher] = (),
) -> Report:
    infos: list[CheckInfo] = []
    findings: list[Finding] = []
    suppressed: list[Finding] = []
    errors: list[CheckError] = []
    for check in checks:
        infos.append(check.info)
        try:
            produced = list(check.run(app, ctx))
        except Exception as e:  # one broken check must not hide the others
            errors.append(
                CheckError(check.info.id, f"{type(e).__name__}: {e}", traceback.format_exc())
            )
            continue
        for finding in produced:
            if finding.check != check.info.id:
                raise ValueError(f"{check.info.id} returned a finding for {finding.check}")
            for enrich in enrichers:
                finding = enrich(finding)
            (suppressed if SUPPRESSED in finding.tags else findings).append(finding)
    findings.sort(key=lambda f: (-f.level, f.check, f.subject))
    stale = tuple(
        sorted(
            {key for info in infos for key in info.rules if ctx.rules.rule(key).stale(ctx.today)}
        )
    )
    return Report(app, ctx, tuple(infos), tuple(findings), tuple(errors), tuple(suppressed), stale)
