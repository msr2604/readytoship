from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from storeready.core import Context, RuleBook

TODAY = date(2026, 11, 30)
RULES = RuleBook.load()


@pytest.fixture(autouse=True)
def _private_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets its own empty learning ledger."""
    monkeypatch.setenv("STOREREADY_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("STOREREADY_NO_LEARN", raising=False)


@pytest.fixture
def ctx() -> Callable[..., Context]:
    def make(today: date = TODAY) -> Context:
        return Context(today=today, rules=RULES)

    return make
