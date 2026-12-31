"""Warns maintainers before readytoship's rule data, or the README's next store change, is out
of date.

    python scripts/check_rule_age.py

A report tells its reader when a rule section hasn't been checked for 90 days. This says so two
weeks earlier, to the people who can do something about it. The weekly workflow
.github/workflows/rule-watch.yml runs it. It exits 1 when there is something to do, and never
uses the network.
"""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime

import gen_docs
from readytoship.core import RuleBook
from readytoship.core.rulebook import STALE_AFTER_DAYS

WARN_AFTER_DAYS = STALE_AFTER_DAYS - 15  # two weekly runs before users see the warning


def old_sections(book: RuleBook, today: date) -> list[str]:
    """The rule sections to read against their source again."""
    found = []
    for key in book.sections():
        checked = book.rule(key).checked
        if checked is None or (today - checked).days > WARN_AFTER_DAYS:
            found.append(
                f"rules.toml [{key}] was last checked on {checked}: read its sources again and "
                "set `checked`"
            )
    return found


def passed_change(book: RuleBook, today: date) -> list[str]:
    """The README's "Next" store change, when it is no longer next."""
    event = gen_docs.next_change(book)
    if event is None or today <= gen_docs.last_day(event):
        return []
    return [
        f"README.md still says that the change of {gen_docs.shown_date(event)} is next: check the "
        "rules again, set `checked`, and run scripts/gen_docs.py"
    ]


def main() -> int:
    book, today = RuleBook.load(), datetime.now(UTC).date()
    problems = old_sections(book, today) + passed_change(book, today)
    for problem in problems:
        print(problem)
    if not problems:
        print(f"Every rule section was checked in the last {WARN_AFTER_DAYS} days.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
