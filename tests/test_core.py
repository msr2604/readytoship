from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from readytoship.core import (
    SUPPRESSED,
    CheckInfo,
    Context,
    Facts,
    Finding,
    Identity,
    Level,
    Platform,
    RuleBook,
    RuleError,
    in_force,
    run,
)

RULES = """
[demo]
source = "https://example.com/rule"
checked = 2026-11-01
limit = 3
"""


@dataclass(frozen=True)
class FakeApp:
    @property
    def identity(self) -> Identity:
        return Identity(Platform.ANDROID, "com.example", "1.0", (Path("a.apk"),))

    def facts(self) -> Facts:
        return Facts()


class Emits:
    def __init__(self, check_id: str, *findings: Finding, boom: bool = False) -> None:
        self.info = CheckInfo(check_id, Platform.ANDROID, f"{check_id} title", ("demo",))
        self._findings = findings
        self._boom = boom

    def run(self, app: FakeApp, ctx: Context) -> list[Finding]:
        if self._boom:
            raise RuntimeError("kaput")
        return list(self._findings)


def ctx(today: date = date(2026, 11, 30)) -> Context:
    return Context(today=today, rules=RuleBook.load(RULES))


# --- Level and Finding ----------------------------------------------------------------


def test_levels_are_ordered_and_parse() -> None:
    assert Level.BLOCKER > Level.DUE > Level.BREAKS > Level.NOTE > Level.OK
    assert Level.parse("Breaks") is Level.BREAKS
    with pytest.raises(ValueError, match="use one of"):
        Level.parse("fatal")


def test_finding_id_depends_only_on_check_and_subject() -> None:
    a = Finding("x", Level.NOTE, "lib/a.so", "one title")
    b = Finding("x", Level.BLOCKER, "lib/a.so", "another title", detail="d")
    assert a.id == b.id and a.id.startswith("x:")
    assert a.id != Finding("x", Level.NOTE, "lib/b.so", "t").id


# --- RuleBook -------------------------------------------------------------------------


def test_rulebook_reads_sections_and_reports_staleness() -> None:
    book = RuleBook.load(RULES)
    rule = book.rule("demo")
    assert rule["limit"] == 3 and rule.source == "https://example.com/rule"
    assert not rule.stale(date(2026, 12, 1))
    assert rule.stale(date(2027, 3, 1))
    assert book.sections() == ["demo"]
    with pytest.raises(RuleError):
        book.rule("missing")
    with pytest.raises(RuleError):
        rule["missing"]


def test_shipped_rules_all_name_a_source_and_check_date() -> None:
    book = RuleBook.load()
    for key in book.sections():
        assert book.rule(key).source.startswith("https://"), key
        assert book.rule(key).checked is not None, key


@pytest.mark.parametrize(
    "line",
    [
        'effective = "2027-01-27"',
        'next_extension_until = "soon"',
        'block_store_until = "2026-09-30"',
        'since = { phone = "2019", tv = 2026-08-01 }',
        "form_factor_deadlines = { wear = 2026 }",
        "deadline = 2027-02-01T00:00:00",  # a date with a time can't be compared with a day
    ],
)
def test_a_date_of_the_wrong_type_fails_when_the_rules_load(line: str) -> None:
    key = line.split(" = ")[0]
    with pytest.raises(RuleError, match=rf"\[x\] {key}.* should be date"):
        RuleBook.load(f"[x]\n{line}\n")


# --- Engine ---------------------------------------------------------------------------


def test_engine_sorts_worst_first_and_isolates_failures() -> None:
    note = Finding("a", Level.NOTE, "s1", "note")
    blocker = Finding("b", Level.BLOCKER, "s2", "blocker")
    report = run(FakeApp(), [Emits("a", note), Emits("b", blocker), Emits("c", boom=True)], ctx())
    assert [f.check for f in report.findings] == ["b", "a"]
    assert report.worst() is Level.BLOCKER
    assert [e.check for e in report.errors] == ["c"] and "kaput" in report.errors[0].message
    assert [i.id for i in report.checks] == ["a", "b", "c"]


def test_engine_applies_enrichers_in_order_and_separates_suppressed() -> None:
    f1 = Finding("a", Level.BREAKS, "keep", "t")
    f2 = Finding("a", Level.BREAKS, "hide", "t")

    def owner(f: Finding) -> Finding:
        return f.with_(owner="app")

    def hide(f: Finding) -> Finding:
        return f.with_(tags=(SUPPRESSED,)) if f.subject == "hide" and f.owner == "app" else f

    report = run(FakeApp(), [Emits("a", f1, f2)], ctx(), [owner, hide])
    assert [f.subject for f in report.findings] == ["keep"]
    assert [f.subject for f in report.suppressed] == ["hide"]


def test_engine_records_bad_findings_and_broken_enrichers_as_errors() -> None:
    wrong_check = Finding("b", Level.NOTE, "s", "t")
    first = Finding("a", Level.NOTE, "same", "one")
    duplicate = Finding("a", Level.NOTE, "same", "two")

    def broken(f: Finding) -> Finding:
        raise RuntimeError("enricher bug")

    report = run(FakeApp(), [Emits("a", wrong_check, first, duplicate)], ctx(), [broken])
    assert [f.title for f in report.findings] == ["one"]  # kept, unenriched
    messages = [e.message for e in report.errors]
    assert any("another check" in m for m in messages)
    assert any("same subject" in m for m in messages)
    assert any("enricher bug" in m for m in messages)


def test_engine_lists_stale_rules() -> None:
    report = run(FakeApp(), [Emits("a")], ctx(date(2027, 6, 1)))
    assert report.stale_rules == ("demo",)


def test_in_force_picks_the_step_of_the_day() -> None:
    steps = [
        {"since": date(2024, 4, 29), "n": 1},
        {"since": date(2025, 4, 24), "n": 2, "announced": date(2024, 9, 9)},
        {"since": date(2027, 4, 1), "n": 3, "month_only": True},
    ]

    def pick(day: date) -> tuple[object, object]:
        now, upcoming = in_force(steps, day, "since")
        return (now and now["n"], upcoming and upcoming["n"])

    assert pick(date(2024, 1, 1)) == (None, 1)
    assert pick(date(2024, 8, 27)) == (1, None)  # step 2 not announced yet
    assert pick(date(2024, 9, 9)) == (1, 2)
    assert pick(date(2027, 4, 30)) == (2, 3)  # month_only: in force once April is over
    assert pick(date(2027, 5, 1)) == (3, None)
