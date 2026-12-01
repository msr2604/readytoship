"""The human report: one block per check, worst first, each finding with its fix."""

from __future__ import annotations

from collections.abc import Sequence

from storeready.core import Finding, Level, Report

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
        lines.append(f"Built with: {', '.join(frameworks)}")
    lines.append(_summary(report))
    lines.append("")

    for info in sorted(report.checks, key=lambda i: -_worst(report.for_check(i.id))):
        found = report.for_check(info.id)
        problems = [f for f in found if f.level > Level.OK]
        failed = [e for e in report.errors if e.check == info.id]
        if failed:
            lines.append(f"[ERROR] {info.id}: {info.title}")
            lines.extend(f"  - the check failed: {e.message}" for e in failed)
        elif not problems:
            ok = next((f for f in found if f.level is Level.OK), None)
            lines.append(f"[OK] {info.id}: {ok.title if ok else info.title}")
            if verbose and ok and ok.detail:
                lines.append(f"    {ok.detail}")
            continue
        else:
            lines.append(f"[{_MARK[_worst(problems)]}] {info.id}: {info.title}")
        for f in problems:
            lines.extend(_finding(f, verbose))
        lines.append("")

    checks = {i.id for i in report.checks}
    for error in report.errors:
        if error.check not in checks:  # enrichers and other non-check failures
            lines.append(f"[ERROR] {error.check}: {error.message}")
    if report.suppressed:
        if show_suppressed:
            lines.append("Suppressed by baseline or feedback:")
            lines.extend(f"  - {f.title} ({f.id})" for f in report.suppressed)
        else:
            lines.append(
                f"Suppressed by baseline or feedback: {len(report.suppressed)} "
                "(--show-suppressed to list)."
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
    parts = [f"{n} {level.label}" for level, n in sorted(counts.items(), reverse=True) if n]
    return "Result: " + (", ".join(parts) if parts else "nothing to fix") + "."


def _finding(f: Finding, verbose: bool) -> list[str]:
    out = [f"  - ({f.level.label}) {f.title}"]
    if f.detail:
        out.append(f"      {f.detail}")
    if f.learned:
        out.append(f"      Learned: {f.learned.note}")
    if f.fix:
        owner = f" [{f.owner}]" if f.owner and f.owner != "app" else ""
        out.append(f"      Fix{owner}: {f.fix}")
    if verbose:
        for e in f.evidence[:6]:
            where = f" @ {e.location}" if e.location else ""
            out.append(f"      · {e.kind}: {e.detail}{where}")
        if f.source:
            out.append(f"      Rule: {f.source}")
        out.append(f"      id: {f.id}")
    return out


def _worst(findings: Sequence[Finding]) -> Level:
    return max((f.level for f in findings), default=Level.OK)
