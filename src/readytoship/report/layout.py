"""What the text and Markdown reports share: the verdict, and how findings are grouped."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from readytoship.core import STALE_AFTER_DAYS, UNCHECKED, Finding, Level, Report

MAX_TITLES = 10  # findings listed in one group, unless all are asked for or they are blockers

# Worst first; what each level means for the build being checked.
LEVELS = {
    Level.BLOCKER: "the store refuses it now",
    Level.DUE: "the store can refuse it later",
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


def verdict(report: Report, partial: bool = False, fail_on: Level = Level.BLOCKER) -> Verdict:
    """One line that answers "can I upload this?". It never says "ready": a build can pass every
    check and still be refused for something no build shows. Anything that makes the answer less
    than complete is said here too: failed checks, parts that weren't checked, hidden findings
    and `partial` (not every check ran)."""
    counts = Counter({s.name: len(s.findings) for s in sections(report)})
    blockers = counts[Level.BLOCKER.name]
    failed = len({e.check for e in report.errors})
    hidden = Counter(f.level for f in report.suppressed)
    others = [
        counts[Level.DUE.name] and f"{counts[Level.DUE.name]} due later",
        counts[Level.BREAKS.name] and f"{counts[Level.BREAKS.name]} to test",
        counts[Level.NOTE.name] and plural(counts[Level.NOTE.name], "note"),
    ]
    rest = ", ".join(o for o in others if o)
    missed = any(UNCHECKED in f.tags for f in (*report.findings, *report.suppressed))
    caveats = [
        "Part of the app wasn't checked." if missed else "",
        "Not every check ran." if partial else "",
        _hidden(hidden),
        # The exit code says "failed" when nothing above would explain it.
        f"This run fails because of --fail-on {fail_on.label}."
        if not (blockers or failed) and any(f.level >= fail_on for f in report.findings)
        else "",
    ]
    if blockers:
        label, level = "NOT READY", Level.BLOCKER
        said = [
            f"{plural(blockers, 'blocker')} to fix before you upload.",
            f"Also {rest}." if rest else "",
            f"{plural(failed, 'check')} failed, so there may be more." if failed else "",
        ]
    elif failed:
        label, level = "INCOMPLETE", Level.BLOCKER
        said = [
            f"{plural(failed, 'check')} failed, so this build wasn't fully checked.",
            f"Found {rest}." if rest else "",
        ]
    else:
        label = "NO NEW BLOCKERS" if hidden[Level.BLOCKER] else "NO BLOCKERS"
        clean = not (any(caveats) or counts[Level.DUE.name] or counts[Level.BREAKS.name])
        level = Level.OK if clean else Level.DUE
        ran = plural(len(report.checks), "check")
        nothing = f"{ran} found nothing {'new ' if hidden else ''}to fix."
        said = [f"{rest}." if rest else nothing]
    return Verdict(label, " ".join(filter(None, [*said, *caveats])), level)


def _hidden(levels: Counter[Level]) -> str:
    blockers, total = levels[Level.BLOCKER], levels.total()
    if not total:
        return ""
    if not blockers:
        return f"The baseline hides {plural(total, 'finding')}."
    others = f" and {plural(total - blockers, 'other finding')}" if total > blockers else ""
    return f"The baseline hides {plural(blockers, 'blocker')}{others}."


def sections(report: Report) -> list[Section]:
    """What there is to say, in order: blockers, what wasn't checked, then the other levels."""
    missed: list[Finding] = []
    found: dict[Level, list[Finding]] = {level: [] for level in LEVELS}
    for f in report.findings:
        if f.level is Level.NOTE and UNCHECKED in f.tags:
            missed.append(f)
        elif f.level in found:
            found[f.level].append(f)
    out = [Section(level.name, LEVELS[level], level, found[level]) for level in LEVELS]
    out.insert(
        1, Section("NOT CHECKED", "readytoship couldn't look at this part", Level.DUE, missed)
    )
    return [s for s in out if s.findings]


def shown(group: Sequence[Finding]) -> Sequence[Finding]:
    """The findings of a group to list by default: every blocker, and the first few of others."""
    return group if group[0].level is Level.BLOCKER else group[:MAX_TITLES]


def stale(report: Report) -> str:
    """A warning when the rule data is old, or nothing."""
    if not report.stale_rules:
        return ""
    return (
        f"Deadlines may have moved: {plural(len(report.stale_rules), 'rule section')} not "
        f"re-checked for over {STALE_AFTER_DAYS} days. A newer readytoship may have current ones."
    )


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
