"""Typed access to the rule data in knowledge/rules.toml.

Rules are data: dates, levels and their source pages change every year, the code that
applies them does not. Every section records the day it was last checked against its
source, so the tool can say when its own knowledge may be out of date.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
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


class RuleBook:
    def __init__(self, data: Mapping[str, Any]) -> None:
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

    def rule(self, key: str) -> Rule:
        node: Any = self._data
        for part in key.split("."):
            if not isinstance(node, Mapping) or part not in node:
                raise RuleError(f"rules.toml has no [{key}]")
            node = node[part]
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
        node: Any = self._data
        for part in path.split("."):
            if not isinstance(node, Mapping) or part not in node:
                raise RuleError(f"rules.toml has no {path}")
            node = node[part]
        return node

    def fill(self, text: str) -> str:
        """Replaces {dotted.path} placeholders in documentation with rule values, so docs
        state the dates and levels in the rule data instead of repeating them by hand."""
        return _PLACEHOLDER.sub(lambda m: str(self.value(m.group(1))), text)


_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)\}")
