from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest

from readytoship.core import Context, RuleBook

TODAY = date(2026, 11, 30)
RULES = RuleBook.load()


@pytest.fixture
def ctx() -> Callable[..., Context]:
    def make(today: date = TODAY, new_app: bool = False) -> Context:
        return Context(today=today, rules=RULES, new_app=new_app)

    return make
