"""The human report: the verdict first, then what to fix, worst first, then the rest in a few lines.

Text read from the app (ids, names, paths) can contain any character. Control characters are
escaped before output, and no output line starts with "::", so an app can't inject ANSI
escapes into a terminal or workflow commands into a GitHub Actions log. Colour is added only to
readytoship's own words.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence

from readytoship.core import STALE_AFTER_DAYS, Finding, Level, Report
from readytoship.report import layout

WIDTH = 100
MAX_TITLES = 10  # findings listed in one group without --verbose
_TITLE = " " * 2
_INDENT = " " * 4
# ANSI colours (SGR): bold red, yellow, cyan, blue and green.
_COLOURS = {
    Level.BLOCKER: "1;31",
    Level.DUE: "1;33",
    Level.BREAKS: "1;36",
    Level.NOTE: "1;34",
    Level.OK: "1;32",
}


def render(
    report: Report,
    frameworks: Sequence[str] = (),
    verbose: bool = False,
    show_suppressed: bool = False,
    notes: bool = False,
    colour: bool = False,
    partial: bool = False,
) -> str:
    """`notes` lists the notes instead of counting them, as `verbose` does. `partial` says that
    not every check ran."""

    def labelled(label: str, level: Level, text: str) -> list[str]:
        """ "LABEL: text", wrapped, with the label in the level's colour."""
        first, *more = _wrap(f"{label}: {text}", "")
        if colour:
            first = f"\x1b[{_COLOURS[level]}m{label}\x1b[0m{first[len(label) :]}"
        return [first, *more]

    verdict = layout.verdict(report, partial)
    lines = labelled(verdict.label, verdict.level, verdict.text)
    judged = ", judged as a new app" if report.ctx.new_app else ""
    lines.append(
        f"{clean(report.app.identity.label)}  — rules as of {report.ctx.today} (UTC){judged}"
    )
    if frameworks:
        lines.append(f"Built with {clean(', '.join(frameworks))}")
    lines.append("")

    for error in report.errors:
        what = f"{clean(error.check)}: {clean(error.message)}"
        lines += [*labelled("FAILED", Level.BLOCKER, what), *_trace(error.trace, verbose), ""]
    for part in layout.sections(report):
        if part.level is Level.NOTE and not (notes or verbose):
            count = f"{len(part.findings)} to {part.meaning} ({layout.per_check(part.findings)})."
            lines += [*labelled(part.name, part.level, f"{count} Add --notes to show them."), ""]
            continue
        lines += [*labelled(part.name, part.level, part.meaning), ""]
        for group in layout.groups(part.findings):
            lines += [*_group(group, verbose), ""]

    if passed := layout.passed(report):
        if verbose:
            lines += labelled("PASSED", Level.OK, "")
            for check, ok in passed:
                said = f"{layout.title(ok)} {ok.detail}".rstrip() if ok else ""
                lines += _wrap(clean(f"{check}: {said}"), _TITLE, _INDENT)
        else:
            lines += labelled("PASSED", Level.OK, ", ".join(check for check, _ in passed))
        lines.append("")
    if report.suppressed:
        n = layout.plural(len(report.suppressed), "finding")
        if show_suppressed:
            lines.append(f"Hidden by the baseline: {n}")
            lines += [f"{_TITLE}{clean(layout.title(f))} ({f.id})" for f in report.suppressed]
        else:
            per_check = layout.per_check(report.suppressed)
            lines += _wrap(
                f"Hidden by the baseline: {n} ({per_check}). Add --show-suppressed to list them.",
                "",
            )
    if report.stale_rules:
        n = layout.plural(len(report.stale_rules), "rule section")
        names = f" ({', '.join(report.stale_rules)})" if verbose else ""
        lines += _wrap(
            f"Deadlines may have moved: {n} not re-checked for over {STALE_AFTER_DAYS} days"
            f"{names}. A newer readytoship may have current ones.",
            "",
        )
    return "\n".join(defuse(line) for line in lines).rstrip() + "\n"


def _trace(trace: str, verbose: bool) -> list[str]:
    if not trace:
        return []
    if not verbose:
        return [f"{_TITLE}(run with -v for details)"]
    return [f"{_TITLE}| {clean(line, keep_tabs=True)}" for line in trace.rstrip().splitlines()]


def _group(group: Sequence[Finding], verbose: bool) -> list[str]:
    out: list[str] = []
    shown = group if verbose else group[:MAX_TITLES]
    for i, f in enumerate(shown):
        check = f"  [{f.check}]" if i == 0 else ""
        out += _wrap(clean(layout.title(f)) + check, _TITLE)
        if verbose:
            for e in f.evidence[:6]:
                where = f" @ {clean(e.location)}" if e.location else ""
                out.append(f"{_INDENT}· {clean(e.kind)}: {clean(e.detail)}{where}")
            out.append(f"{_INDENT}id: {f.id}")
    if len(shown) < len(group):
        out.append(f"{_TITLE}… and {len(group) - len(shown)} more (add -v to list them)")
    first = group[0]
    if first.detail:
        n = len(group)
        lead = "" if n == 1 else "For both: " if n == 2 else f"For all {n}: "
        out += _wrap(f"{lead}{clean(first.detail)}")
    if first.fix:
        owner = layout.owner(first)
        out += _wrap(f"Fix{f' [{clean(owner)}]' if owner else ''}: {clean(first.fix)}")
    if verbose and first.source:
        out.append(f"{_INDENT}Rule: {clean(first.source)}")
    return out


def _wrap(text: str, first: str = _INDENT, rest: str | None = None) -> list[str]:
    return textwrap.wrap(
        text,
        WIDTH,
        initial_indent=first,
        subsequent_indent=first if rest is None else rest,
        break_long_words=False,  # keep URLs and paths whole
        break_on_hyphens=False,
    ) or [first]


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
