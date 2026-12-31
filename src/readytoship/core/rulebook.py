"""Typed access to the rule data in knowledge/rules.toml.

Rules are data: dates, levels and their source pages change every year, the code that
applies them does not. Every section records the day it was last checked against its
source, so the tool can say when its own knowledge may be out of date.
"""

from __future__ import annotations

import calendar
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from importlib import resources
from typing import Any

from readytoship.core.frozen import freeze

STALE_AFTER_DAYS = 90


class RuleError(KeyError):
    """A check asked for rule data that rules.toml does not have."""


@dataclass(frozen=True)
class Rule:
    """One section of rules.toml, for example android.target_api."""

    key: str
    data: Mapping[str, Any]  # read-only, all the way down

    def __getitem__(self, name: str) -> Any:
        try:
            return self.data[name]
        except KeyError:
            raise RuleError(f"rules.toml [{self.key}] has no {name!r}") from None

    def get(self, name: str, default: Any = None) -> Any:
        return self.data.get(name, default)

    @property
    def source(self) -> str:
        return str(self.data.get("source", ""))

    @property
    def checked(self) -> date | None:
        value = self.data.get("checked")
        return value if isinstance(value, date) else None

    def stale(self, today: date) -> bool:
        return self.checked is None or (today - self.checked).days > STALE_AFTER_DAYS


# The type each kind of rule value must have, by key name; checked when rules load, so a typo
# in rules.toml fails at once with its location instead of inside a check at run time.
_DATE_KEYS = ("checked", "deadline", "since", "effective", "form_factor_deadlines")
_DATE_ENDINGS = ("_since", "_until", "_deadline", "announced")
_INT_KEYS = ("alignment", "level", "next_level", "min_sdk", "min_xcode", "deprecated_in")


def _expected(key: str) -> type | None:
    if key == "source" or key.endswith("_source"):
        return str
    if key in _DATE_KEYS or key.endswith(_DATE_ENDINGS):
        return date
    if key in _INT_KEYS or key.endswith(("_target", "_sdk")):
        return int
    return None


def validate(data: Mapping[str, Any], prefix: str = "", item: bool = False) -> list[str]:
    """Problems in rule data: values of the wrong type for their key, sources that aren't
    https links, and sections with a source but no `checked` date (an item of a list is
    checked with its section). A date key may hold a table of dates, one per form factor."""
    problems: list[str] = []
    if "source" in data and not item and not isinstance(data.get("checked"), date):
        problems.append(f"[{prefix}] has a source but no checked date")
    for key, value in data.items():
        where = f"[{prefix}] {key}" if prefix else key
        if isinstance(value, Mapping):
            if _expected(key) is date:
                problems += [
                    f"{where}.{name} should be date, not {type(day).__name__}"
                    for name, day in value.items()
                    if type(day) is not date
                ]
            else:
                problems += validate(value, f"{prefix}.{key}" if prefix else key)
            continue
        if isinstance(value, list) and all(isinstance(item, Mapping) for item in value):
            for i, entry in enumerate(value):
                where = f"{prefix}.{key}[{i}]" if prefix else f"{key}[{i}]"
                problems += validate(entry, where, item=True)
            continue
        want = _expected(key)
        if want is None:
            continue
        # The exact type: in Python a bool is an int and a date with a time is a date, but
        # neither is a valid value here.
        if type(value) is not want:
            problems.append(f"{where} should be {want.__name__}, not {type(value).__name__}")
        elif isinstance(value, str) and not value.startswith("https://"):
            problems.append(f"{where} should be an https link")
    return problems


def month_end(day: date) -> date:
    """The last day of the month of `day`."""
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def in_force(
    steps: Sequence[Mapping[str, Any]], today: date, key: str
) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    """The step of a dated rule in force on `today`, and the next one known on that day.

    `steps` are oldest first; each starts on its `key` date. A step marked `month_only` (the
    store gave the month, not the day) starts the day after that month ends. A step with an
    `announced` date after `today` wasn't known yet, so neither it nor a later step is the next
    one. This is what
    lets `--as-of` judge a build by the rule of its day instead of today's.
    """
    current: Mapping[str, Any] | None = None
    upcoming: Mapping[str, Any] | None = None
    unknown = False  # a later step than one not yet announced wasn't known either
    for step in steps:
        start: date = step[key]
        if step.get("month_only"):
            start = month_end(start) + timedelta(days=1)
        if start <= today:
            current, upcoming, unknown = step, None, False
        elif upcoming is None and not unknown:
            if step.get("announced", date.min) <= today:
                upcoming = step
            else:
                unknown = True
    return current, upcoming


class RuleBook:
    def __init__(self, data: Mapping[str, Any]) -> None:
        problems = validate(data)
        if problems:
            raise RuleError("rules.toml: " + "; ".join(problems))
        self._data: Mapping[str, Any] = freeze(data)

    @classmethod
    def load(cls, text: str | None = None) -> RuleBook:
        if text is None:
            text = (
                resources.files("readytoship.knowledge")
                .joinpath("rules.toml")
                .read_text(encoding="utf-8")
            )
        return cls(tomllib.loads(text))

    def _walk(self, path: str, missing: str) -> Any:
        node: Any = self._data
        for part in path.split("."):
            if not isinstance(node, Mapping) or part not in node:
                raise RuleError(missing)
            node = node[part]
        return node

    def rule(self, key: str) -> Rule:
        node = self._walk(key, f"rules.toml has no [{key}]")
        if not isinstance(node, Mapping):
            raise RuleError(f"rules.toml [{key}] is not a section")
        return Rule(key, node)

    def sections(self) -> list[str]:
        """Every leaf section (one that has a `source`), e.g. 'ios.privacy'."""
        found: list[str] = []

        def walk(prefix: str, node: Mapping[str, Any]) -> None:
            if "source" in node:
                found.append(prefix)
            for name, child in node.items():
                if isinstance(child, Mapping):
                    walk(f"{prefix}.{name}" if prefix else name, child)

        walk("", self._data)
        return found

    def value(self, path: str) -> Any:
        """A single value by dotted path, e.g. "android.page_size.deadline"."""
        return self._walk(path, f"rules.toml has no {path}")

    def fill(self, text: str) -> str:
        """Replaces {dotted.path} placeholders in documentation with rule values, so docs
        state the dates and levels in the rule data instead of repeating them by hand."""
        return _PLACEHOLDER.sub(lambda m: str(self.value(m.group(1))), text)


_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)\}")
