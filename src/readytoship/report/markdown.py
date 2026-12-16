"""The report as Markdown, for a GitHub Actions job summary or a pull request comment.

Text read from the app can contain any character, so all text is escaped: an app can't add
links, images, HTML or @mentions to the page it is shown on.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence

from readytoship.core import Finding, Level, Report
from readytoship.report import layout
from readytoship.report.text import clean


def render(
    report: Report,
    frameworks: Sequence[str] = (),
    partial: bool = False,
    fail_on: Level = Level.BLOCKER,
) -> str:
    verdict = layout.verdict(report, partial, fail_on)
    judged = ", judged as a new app" if report.ctx.new_app else ""
    built = f" Built with {escape(', '.join(frameworks))}." if frameworks else ""
    out = [
        f"## readytoship: {verdict.label}",
        f"**{verdict.text}**",
        f"{escape(report.app.identity.label)}, rules as of {report.ctx.today} (UTC){judged}."
        + built,
    ]
    for error in report.errors:
        out.append(f"**Failed:** {escape(error.check)}: {escape(error.message)}")
    for part in layout.sections(report):
        body = "\n".join(_group(g) for g in layout.groups(part.findings))
        if part.level is Level.NOTE:
            count = layout.plural(len(part.findings), "note")
            out.append(_folded(f"{count} to {part.meaning}", body))
        else:
            out += [f"### {part.name.capitalize()}: {part.meaning}", body]
    if passed := layout.passed(report):
        body = "\n".join(
            f"- `{check}`{': ' + escape(layout.title(ok)) if ok else ''}" for check, ok in passed
        )
        out.append(_folded(f"{layout.plural(len(passed), 'check')} passed", body))
    if report.suppressed:
        n = layout.plural(len(report.suppressed), "finding")
        out.append(f"Hidden by the baseline: {n} ({layout.per_check(report.suppressed)}).")
    if warning := layout.stale(report):
        out.append(warning)
    return "\n\n".join(out) + "\n"


def _group(group: Sequence[Finding]) -> str:
    """One list item: the titles, then what they share."""
    first = group[0]
    shown = layout.shown(group)
    lines = [f"**{escape(layout.title(f))}**" for f in shown]
    lines[0] += f" `{first.check}`"
    if len(shown) < len(group):
        lines.append(f"… and {len(group) - len(shown)} more (`readytoship check -v` lists them)")
    if first.detail:
        lines.append(escape(first.detail))
    if first.fix:
        owner = layout.owner(first)
        lines.append(f"Fix{f' ({escape(owner)})' if owner else ''}: {escape(first.fix)}")
    if first.source:
        lines.append(f"[Rule]({first.source})")
    # All on one line: a run summary turns a line break into one more <br>.
    return "- " + "<br>".join(lines)


def _folded(summary: str, body: str) -> str:
    return f"<details><summary>{summary}</summary>\n\n{body}\n\n</details>"


_FORMATTING = re.compile(r"[\\`*_{}\[\]()~|!]")
# What GitHub acts on by itself, escaped or not: mentions and addresses, issue numbers, maths,
# :emoji: and links. An element of its own takes the character out of the surrounding word.
_LIVE = re.compile(r"[@#$]|:(?=\S)|(?<=www)\.|(?<=GH)-", re.IGNORECASE)
# What makes a line a list when it starts with it.
_LIST = re.compile(r"^(\d*)([-+=.)])")


def escape(text: str) -> str:
    """`text` as plain words in GitHub's Markdown: no formatting, HTML, links or mentions."""
    text = clean(text).strip()
    text = _FORMATTING.sub(lambda m: "\\" + m.group(), html.escape(text, quote=False))
    text = _LIVE.sub(lambda m: f"<span>{m.group()}</span>", text)
    return _LIST.sub(r"\1<span>\2</span>", text)
