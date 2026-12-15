"""The human report: one block per check, worst first, each finding with its fix.

Text read from the app (ids, names, paths) can contain any character. Control characters are
escaped before output, and no output line starts with "::", so an app can't inject ANSI
escapes into a terminal or workflow commands into a GitHub Actions log.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence

from readytoship.core import STALE_AFTER_DAYS, Finding, Level, Report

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
    judged = ", judged as a new app" if report.ctx.new_app else ""
    lines = [f"{clean(ident.label)}  — rules as of {report.ctx.today} (UTC){judged}"]
    if frameworks:
        lines.append(f"Frameworks found: {clean(', '.join(frameworks))}")
    lines.append(_summary(report))
    lines.append("")

    for info in sorted(report.checks, key=lambda i: -_worst(report.for_check(i.id))):
        found = report.for_check(info.id)
        problems = [f for f in found if f.level > Level.OK]
        failed = [e for e in report.errors if e.check == info.id]
        if failed:
            lines.append(f"[ERROR] {info.id}: {info.title}")
            for e in failed:
                lines.append(f"  - the check failed: {clean(e.message)}")
                lines.extend(_trace(e.trace, verbose))
        elif not problems and (hidden := [f for f in report.suppressed if f.check == info.id]):
            n = len(hidden)
            lines.append(
                f"[BASELINED] {info.id}: {info.title} ({n} finding{'s' if n > 1 else ''} hidden by "
                "the baseline)"
            )
            continue
        elif not problems:
            ok = next((f for f in found if f.level is Level.OK), None)
            lines.append(f"[OK] {info.id}: {_title(ok) if ok else info.title}")
            if verbose and ok and ok.detail:
                lines.append(f"    {clean(ok.detail)}")
            continue
        else:
            lines.append(f"[{_MARK[_worst(problems)]}] {info.id}: {info.title}")
        for group in _groups(problems):
            lines.extend(_group(group, verbose))
        lines.append("")

    checks = {i.id for i in report.checks}
    for error in report.errors:
        if error.check not in checks:  # enrichers and other non-check failures
            lines.append(f"[ERROR] {clean(error.check)}: {clean(error.message)}")
            lines.extend(_trace(error.trace, verbose))
    if report.suppressed:
        if show_suppressed:
            lines.append("Suppressed by the baseline:")
            lines.extend(f"  - {_title(f)} ({f.id})" for f in report.suppressed)
        else:
            lines.append(
                f"Suppressed by the baseline: {len(report.suppressed)} (--show-suppressed to list)."
            )
    if report.stale_rules:
        lines.append(
            f"Rules not re-checked against their sources for over {STALE_AFTER_DAYS} days: "
            + ", ".join(report.stale_rules)
            + ". Deadlines may have moved."
        )
    return "\n".join(defuse(line) for line in lines).rstrip() + "\n"


def _summary(report: Report) -> str:
    counts = {level: 0 for level in Level if level > Level.OK}
    for f in report.findings:
        if f.level > Level.OK:
            counts[f.level] += 1
    parts = [f"{level.label} {n}" for level, n in sorted(counts.items(), reverse=True) if n]
    if report.errors:
        failed = len({e.check for e in report.errors})
        parts.append(f"{failed} check{'s' if failed > 1 else ''} failed (report incomplete)")
    return "Result: " + (", ".join(parts) if parts else "nothing to fix") + "."


def _trace(trace: str, verbose: bool) -> list[str]:
    if not trace:
        return []
    if not verbose:
        return ["    (run with -v for details)"]
    return [f"    | {clean(line, keep_tabs=True)}" for line in trace.rstrip().splitlines()]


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
        out.append(f"  - ({f.level.label}) {_title(f)}")
        if verbose:
            for e in f.evidence[:6]:
                where = f" @ {clean(e.location)}" if e.location else ""
                out.append(f"      · {clean(e.kind)}: {clean(e.detail)}{where}")
            out.append(f"      id: {f.id}")
    first = group[0]
    if first.detail:
        n = len(group)
        lead = ("For both above: " if n == 2 else f"For all {n} above: ") if n > 1 else ""
        out.extend(_wrap(f"{lead}{clean(first.detail)}"))
    if first.fix:
        owner = f" [{clean(first.owner)}]" if first.owner and first.owner != "app" else ""
        out.extend(_wrap(f"Fix{owner}: {clean(first.fix)}"))
    if verbose and first.source:
        out.append(f"      Rule: {clean(first.source)}")
    return out


def _wrap(text: str) -> list[str]:
    return textwrap.wrap(
        text,
        WIDTH,
        initial_indent=_INDENT,
        subsequent_indent=_INDENT,
        break_long_words=False,  # keep URLs and paths whole
        break_on_hyphens=False,
    )


# C0 and C1 control characters and DEL. Newlines and tabs become spaces: a finding is shown
# on its own lines, and nothing read from the app may start a line of its own.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(text: str, keep_tabs: bool = False) -> str:
    """`text` with control characters escaped (ESC as \\x1b), safe to print on one line."""

    def escape(m: re.Match[str]) -> str:
        c = m.group()
        if c in "\n\r" or (c == "\t" and not keep_tabs):
            return " "
        return c if c == "\t" else f"\\x{ord(c):02x}"

    return _CONTROL.sub(escape, text)


_UNICODE_SPACE = re.compile(r"[^\S\t ]")  # any whitespace other than a plain space or tab


def defuse(line: str) -> str:
    """GitHub Actions reads a log line that starts with "::" (after any whitespace) as a
    workflow command, and "##[" anywhere as a legacy one; break both markers, which only app
    text can produce. The command line's error messages go through here too."""
    line = _UNICODE_SPACE.sub(" ", line).replace("##[", "# #[")
    stripped = line.lstrip()
    if stripped.startswith("::"):
        return line[: len(line) - len(stripped)] + ": :" + stripped[2:]
    return line


def _title(f: Finding) -> str:
    """The finding's title, capitalised when a check wrote it in lower case. A title that
    starts with a name (libfoo.so, com.example) is left as it is."""
    title = clean(f.title)
    first = title.split(" ", 1)[0].rstrip(".,;:")
    if first.isalpha() and first.islower():
        return title[0].upper() + title[1:]
    return title


def _worst(findings: Sequence[Finding]) -> Level:
    return max((f.level for f in findings), default=Level.OK)
