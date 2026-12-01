"""Typed access to knowledge/checklist.toml: store-review items no static tool can check.

These are what a clean report does not cover: answers in App Store Connect and Play Console,
store listings, and how the app behaves for a reviewer. Like the rules, they are data, each with
its official source and the day it was last read there.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from importlib import resources
from typing import Any

STORES = {"appstore": "App Store", "play": "Google Play"}


class ChecklistError(ValueError):
    """checklist.toml has an item without a field it needs."""


@dataclass(frozen=True)
class ChecklistItem:
    id: str
    store: str  # a key of STORES
    title: str
    check: str  # what to verify by hand, one sentence
    ref: str  # the guideline or policy section
    source: str
    checked: date
    when: str = ""  # the condition under which the item applies; empty: always
    checks: tuple[str, ...] = ()  # readytoship checks that cover part of it
    hint: str = ""  # what those checks cover

    @property
    def store_name(self) -> str:
        return STORES[self.store]

    @property
    def sentence(self) -> str:
        """What to verify, with its condition: "If the app ..., offer ..."."""
        if not self.when:
            return self.check
        return f"If {self.when}, {self.check[0].lower()}{self.check[1:]}"


def load_checklist(text: str | None = None) -> tuple[ChecklistItem, ...]:
    """Every item, in the order of the file."""
    if text is None:
        text = (
            resources.files("readytoship.knowledge")
            .joinpath("checklist.toml")
            .read_text(encoding="utf-8")
        )
    return tuple(_item(raw) for raw in tomllib.loads(text).get("item", []))


def _item(raw: dict[str, Any]) -> ChecklistItem:
    name = raw.get("id", "?")
    for key in ("id", "store", "title", "check", "ref", "source"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ChecklistError(f"checklist.toml item {name!r} has no {key!r}")
    if raw["store"] not in STORES:
        raise ChecklistError(f"checklist.toml item {name!r}: unknown store {raw['store']!r}")
    if not isinstance(raw.get("checked"), date):
        raise ChecklistError(f"checklist.toml item {name!r} has no 'checked' date")
    return ChecklistItem(
        id=raw["id"],
        store=raw["store"],
        title=raw["title"],
        check=raw["check"],
        ref=raw["ref"],
        source=raw["source"],
        checked=raw["checked"],
        when=raw.get("when", ""),
        checks=tuple(raw.get("checks", ())),
        hint=raw.get("hint", ""),
    )
