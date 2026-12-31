"""The weekly reminder that rule data is getting old (scripts/check_rule_age.py)."""

from __future__ import annotations

from datetime import date, timedelta

import check_rule_age
import gen_docs
from readytoship.core import RuleBook
from readytoship.core.rulebook import STALE_AFTER_DAYS

DEMO = '[demo]\nsource = "https://example.com/rule"\nchecked = 2026-11-30\n'
CHECKED = date(2026, 11, 30)


def test_a_section_is_named_two_weeks_before_users_are_warned() -> None:
    book = RuleBook.load(DEMO)
    fine = CHECKED + timedelta(days=check_rule_age.WARN_AFTER_DAYS)
    assert check_rule_age.old_sections(book, fine) == []
    [line] = check_rule_age.old_sections(book, fine + timedelta(days=1))
    assert "[demo]" in line and "2026-11-30" in line
    assert not book.rule("demo").stale(fine + timedelta(days=14))
    assert check_rule_age.WARN_AFTER_DAYS < STALE_AFTER_DAYS


def test_the_readmes_next_change_is_reported_once_its_day_is_over() -> None:
    book = RuleBook.load()
    event = gen_docs.next_change(book)
    assert event is not None
    day = gen_docs.last_day(event)
    assert check_rule_age.passed_change(book, day) == []
    [line] = check_rule_age.passed_change(book, day + timedelta(days=1))
    assert gen_docs.shown_date(event) in line


def test_a_month_only_change_lasts_until_the_month_is_over() -> None:
    month_only = (date(2027, 4, 1), "App Store", "A change", "xcode-sdk", "2027-04")
    assert gen_docs.last_day(month_only) == date(2027, 4, 30)
    assert gen_docs.shown_date(month_only) == "April 2027"
