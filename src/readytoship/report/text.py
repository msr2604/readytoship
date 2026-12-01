"""The human report: one block per check, worst first, each finding with its fix."""

from __future__ import annotations

import textwrap
from collections.abc import Sequence

from readytoship.core import Finding, Level, Report

WIDTH = 100
_INDENT = " " * 6
_MARK = {
    Level.BLOCKER: "BLOCKER",
    Level.DUE: "DUE",
    Level.BREAKS: "BREAKS",
    Level.NOTE: "NOTE",
    Level.OK: "OK",
}


def render(
    report: Report,
    frameworks: Sequence[str] = (),
    verbose: bool = False,
    show_suppressed: bool = False,
) -> str:
    ident = report.app.identity
    lines = [f"{ident.label}  — rules as of {report.ctx.today}"]
    if frameworks:
        lines.append(f"Frameworks found: {', '.join(frameworks)}")
    lines.append(_summary(report))
    lines.append("")

    for info in sorted(report.checks, key=lambda i: -_worst(report.for_check(i.id))):
        found = report.for_check(info.id)
        problems = [f for f in found if f.level > Level.OK]
        failed = [e for e in report.errors if e.check == info.id]
        if failed:
            lines.append(f"[ERROR] {info.id}: {info.title}")
            lines.extend(f"  - the check failed: {e.message}" for e in failed)
        elif not problems and (hidden := [f for f in report.suppressed if f.check == info.id]):
            n = len(hidden)
            lines.append(
                f"[BASELINED] {info.id}: {info.title} ({n} finding{'s' if n > 1 else ''} hidden by "
                "the baseline)"
            )
            continue
        elif not problems:
            ok = next((f for f in found if f.level is Level.OK), None)
            lines.append(f"[OK] {info.id}: {ok.title if ok else info.title}")
            if verbose and ok and ok.detail:
                lines.append(f"    {ok.detail}")
            continue
        else:
            lines.append(f"[{_MARK[_worst(problems)]}] {info.id}: {info.title}")
        for group in _groups(problems):
            lines.extend(_group(group, verbose))
        lines.append("")

    checks = {i.id for i in report.checks}
    for error in report.errors:
        if error.check not in checks:  # enrichers and other non-check failures
            lines.append(f"[ERROR] {error.check}: {error.message}")
    if report.suppressed:
        if show_suppressed:
            lines.append("Suppressed by the baseline:")
            lines.extend(f"  - {f.title} ({f.id})" for f in report.suppressed)
        else:
            lines.append(
                f"Suppressed by the baseline: {len(report.suppressed)} (--show-suppressed to list)."
            )
    if report.stale_rules:
        lines.append(
            "Rules not re-checked against their sources for over 90 days: "
            + ", ".join(report.stale_rules)
            + ". Deadlines may have moved."
        )
    return "\n".join(lines).rstrip() + "\n"


def _summary(report: Report) -> str:
    counts = {level: 0 for level in Level if level > Level.OK}
    for f in report.findings:
        if f.level > Level.OK:
            counts[f.level] += 1
    parts = [f"{level.label} {n}" for level, n in sorted(counts.items(), reverse=True) if n]
    return "Result: " + (", ".join(parts) if parts else "nothing to fix") + "."


def _groups(findings: Sequence[Finding]) -> list[list[Finding]]:
    """Findings that share their explanation and fix, kept together in first-seen order, so a
    report with twenty portrait-locked screens explains the problem once, not twenty times."""
    groups: dict[tuple[object, ...], list[Finding]] = {}
    for f in findings:
        groups.setdefault((f.level, f.detail, f.fix, f.owner, f.source), []).append(f)
    return list(groups.values())


def _group(group: Sequence[Finding], verbose: bool) -> list[str]:
    out: list[str] = []
    for f in group:
        out.append(f"  - ({f.level.label}) {f.title}")
        if verbose:
            for e in f.evidence[:6]:
                where = f" @ {e.location}" if e.location else ""
                out.append(f"      · {e.kind}: {e.detail}{where}")
            out.append(f"      id: {f.id}")
    first = group[0]
    if first.detail:
        lead = f"For all {len(group)} above: " if len(group) > 1 else ""
        out.extend(_wrap(f"{lead}{first.detail}"))
    if first.fix:
        owner = f" [{first.owner}]" if first.owner and first.owner != "app" else ""
        out.extend(_wrap(f"Fix{owner}: {first.fix}"))
    if verbose and first.source:
        out.append(f"      Rule: {first.source}")
    return out


def _wrap(text: str) -> list[str]:
    return textwrap.wrap(text, WIDTH, initial_indent=_INDENT, subsequent_indent=_INDENT)


def _worst(findings: Sequence[Finding]) -> Level:
    return max((f.level for f in findings), default=Level.OK)
