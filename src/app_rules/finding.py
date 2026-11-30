"""What every check returns, on any platform."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Level(StrEnum):
    BLOCKER = "blocker"  # the store refuses the app or update now
    DUE = "due"  # the store will refuse it after a known date
    BREAKS = "breaks"  # the app will behave differently; test it
    NOTE = "note"  # good to know; nothing to do yet
    OK = "ok"


@dataclass(frozen=True)
class Finding:
    check: str
    level: Level
    title: str
    detail: str = ""
    where: tuple[str, ...] = ()
    fix: str = ""
    source: str = ""
