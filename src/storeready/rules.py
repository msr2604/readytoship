"""Loads the rule data (dates, levels, sources) from rules.toml."""

from __future__ import annotations

import tomllib
from importlib import resources
from typing import Any


def load() -> dict[str, Any]:
    text = resources.files("storeready").joinpath("rules.toml").read_text(encoding="utf-8")
    return tomllib.loads(text)
