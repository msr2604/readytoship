"""What the text and Markdown reports share: the verdict, and how findings are grouped."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from readytoship.core import UNCHECKED, Finding, Level, Report

# Worst first; what each level means for the build being checked.
LEVELS = {
    Level.BLOCKER: "the store refuses it now",
    Level.DUE: "the store will refuse it later",
    Level.BREAKS: "works differently under a new rule; test it",
    Level.NOTE: "review once",
}


@dataclass(frozen=True)
class Section:
    name: str
    meaning: str
    level: Level  # for its colour
    findings: list[Finding]


@dataclass(frozen=True)
class Verdict:
    label: str
    text: str
    level: Level  # OK when there is nothing that must or will have to be fixed


def verdict(report: Report, partial: bool = False) -> Verdict:
    """One line that answers "can I upload this?". It never says "ready": a build can pass every
    check and still be refused for something no build shows. `partial`: not every check ran."""
    missed = len(unchecked(report))
    counts = Counter(f.level for f in report.findings)
    failed = len({e.check for e in report.errors})
    others = [
        counts[Level.DUE] and f"{counts[Level.DUE]} due later",
        counts[Level.BREAKS] and f"{counts[Level.BREAKS]} to test",
        missed and f"{missed} not checked",
        counts[Level.NOTE] > missed and plural(counts[Level.NOTE] - missed, "note"),
    ]
    rest = ", ".join(o for o in others if o)
    incomplete = f"{plural(failed, 'check')} failed, so there may be more." if failed else ""
    if n := counts[Level.BLOCKER]:
        text = f"{plural(n, 'blocker')} to fix before you upload."
        return Verdict(
            "NOT READY", _join(text, rest and f"Also {rest}.", incomplete), Level.BLOCKER
        )
    if failed:
        text = f"{plural(failed, 'check')} failed, so this build wasn't fully checked."
        return Verdict("INCOMPLETE", _join(text, rest and f"Found {rest}."), Level.BLOCKER)
    found = f"{rest[0].upper()}{rest[1:]}." if rest else "Nothing to fix."
    scope = "Not every check ran." if partial else ""
    level = report.worst() if report.worst() > Level.NOTE else Level.OK
    if hidden := sum(f.level is Level.BLOCKER for f in report.suppressed):
        text = f"The baseline hides {plural(hidden, 'blocker')}."
        return Verdict("NO NEW BLOCKERS", _join(text, found, scope), Level.DUE)
    return Verdict("NO BLOCKERS", _join(found, scope), level)


def unchecked(report: Report) -> list[Finding]:
    return [f for f in report.findings if f.level is Level.NOTE and UNCHECKED in f.tags]


def sections(report: Report) -> list[Section]:
    """What there is to say, in order: blockers, what wasn't checked, then the other levels."""
    missed = unchecked(report)
    out = [
        Section(
            level.name,
            meaning,
            level,
            [f for f in report.findings if f.level is level and f not in missed],
        )
        for level, meaning in LEVELS.items()
    ]
    out.insert(1, Section("NOT CHECKED", "part of the app wasn't looked at", Level.DUE, missed))
    return [s for s in out if s.findings]


def groups(findings: Iterable[Finding]) -> list[list[Finding]]:
    """Findings that share their explanation and fix, kept together in first-seen order, so a
    report with twenty portrait-locked screens explains the problem once, not twenty times."""
    found: dict[tuple[object, ...], list[Finding]] = {}
    for f in findings:
        found.setdefault((f.level, f.check, f.detail, f.fix, f.owner, f.source), []).append(f)
    return list(found.values())


def per_check(findings: Sequence[Finding]) -> str:
    """ "release-build 2, play-permissions 1", most first."""
    counts = Counter(f.check for f in findings)
    return ", ".join(f"{check} {n}" for check, n in counts.most_common())


def passed(report: Report) -> list[tuple[str, Finding | None]]:
    """The checks that ran and found nothing to report, with what they say about the build."""
    failed = {e.check for e in report.errors}
    hidden = {f.check for f in report.suppressed}
    out = []
    for info in report.checks:
        found = report.for_check(info.id)
        if info.id not in failed | hidden and all(f.level is Level.OK for f in found):
            out.append((info.id, found[0] if found else None))
    return out


def title(f: Finding) -> str:
    """The finding's title, capitalised when a check wrote it in lower case. A title that
    starts with a name (libfoo.so, com.example) is left as it is."""
    first = f.title.split(" ", 1)[0].rstrip(".,;:")
    if first.isalpha() and first.islower():
        return f.title[0].upper() + f.title[1:]
    return f.title


def owner(f: Finding) -> str:
    """Who has to make the change, when it isn't the app's own code."""
    return f.owner if f.owner != "app" else ""


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)
