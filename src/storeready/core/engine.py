"""Runs checks over an app and passes their findings through enrichers.

Nothing a check or an enricher does wrong escapes as an exception: it becomes a CheckError in
the report, the rest still runs, and the exit code says the report is incomplete. Enrichers
(advice, calibration, baselines) are plain functions Finding -> Finding applied in order; the
engine knows nothing about what they do.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from storeready.core.artifact import Artifact
from storeready.core.check import Check, CheckInfo, Context
from storeready.core.finding import Finding, Level
from storeready.core.rulebook import RuleError

Enricher = Callable[[Finding], Finding]

# An enricher that tags a finding with this keeps it out of the results (baselines, feedback)
# but the report still lists it as suppressed.
SUPPRESSED = "suppressed"


@dataclass(frozen=True)
class CheckError:
    check: str  # the check id, or "enricher:<name>"
    message: str
    trace: str = ""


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

    def failed(self, check_id: str) -> bool:
        return any(e.check == check_id for e in self.errors)


def run(
    app: Artifact,
    checks: Iterable[Check[Any]],
    ctx: Context,
    enrichers: Sequence[Enricher] = (),
) -> Report:
    infos: list[CheckInfo] = []
    kept: list[Finding] = []
    suppressed: list[Finding] = []
    errors: list[CheckError] = []
    seen_ids: set[str] = set()
    for check in checks:
        info = check.info
        infos.append(info)
        try:
            produced = list(check.run(app, ctx))
        except Exception as e:  # one broken check must not hide the others
            errors.append(CheckError(info.id, f"{type(e).__name__}: {e}", traceback.format_exc()))
            continue
        for finding in produced:
            problem = _invalid(finding, info.id, seen_ids)
            if problem:
                errors.append(CheckError(info.id, problem))
                continue
            seen_ids.add(finding.id)
            finding = _enrich(finding, enrichers, errors)
            (suppressed if SUPPRESSED in finding.tags else kept).append(finding)
    kept.sort(key=lambda f: (-f.level, f.check, f.subject))
    stale = _stale(infos, ctx, errors)
    return Report(app, ctx, tuple(infos), tuple(kept), tuple(errors), tuple(suppressed), stale)


def _invalid(finding: Finding, check_id: str, seen: set[str]) -> str:
    if finding.check != check_id:
        return f"returned a finding for another check ({finding.check})"
    if finding.id in seen:
        return f"returned two findings with the same subject ({finding.subject!r})"
    return ""


def _enrich(finding: Finding, enrichers: Sequence[Enricher], errors: list[CheckError]) -> Finding:
    for enrich in enrichers:
        try:
            finding = enrich(finding)
        except Exception as e:  # a broken enricher leaves the finding as it was
            name = getattr(enrich, "__qualname__", repr(enrich))
            trace = traceback.format_exc()
            errors.append(CheckError(f"enricher:{name}", f"{type(e).__name__}: {e}", trace))
    return finding


def _stale(infos: list[CheckInfo], ctx: Context, errors: list[CheckError]) -> tuple[str, ...]:
    stale: set[str] = set()
    for info in infos:
        for key in info.rules:
            try:
                if ctx.rules.rule(key).stale(ctx.today):
                    stale.add(key)
            except RuleError as e:
                errors.append(CheckError(info.id, str(e)))
    return tuple(sorted(stale))
