"""What a check reports: one Finding per subject, with the Evidence behind it."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from enum import IntEnum


class Level(IntEnum):
    """How bad a finding is. Ordered, so `level >= Level.BREAKS` reads naturally."""

    OK = 0  # informational: the rule is met
    NOTE = 1  # good to know; nothing is refused or broken
    BREAKS = 2  # the app will behave differently; test it
    DUE = 3  # the store will refuse it after a known date
    BLOCKER = 4  # the store refuses it now

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, text: str) -> Level:
        try:
            return cls[text.upper()]
        except KeyError:
            names = ", ".join(level.label for level in cls)
            raise ValueError(f"unknown level {text!r}; use one of {names}") from None


@dataclass(frozen=True)
class Evidence:
    """One observation a finding rests on.

    `kind` names the type of observation (for example "symbol", "selector", "manifest",
    "plist", "elf", "zip"). With the check id the kinds form the finding's *signal*, which the
    learning module keeps statistics for, so kinds must be stable strings.
    """

    kind: str
    detail: str
    location: str = ""


@dataclass(frozen=True)
class Learned:
    """What calibration changed, and on how much history. Shown to the user."""

    right: int
    wrong: int
    note: str


@dataclass(frozen=True)
class Finding:
    """A single result about one subject of one check.

    `subject` identifies what the finding is about inside the app (an activity, a library,
    a bundle and API category...). `check` + `subject` give a stable `id`, used by
    baselines, feedback and SARIF, so subjects must not contain run-specific text.
    `strong_level` is the level the finding would carry if its evidence were trusted;
    calibration may promote a finding to it once that evidence has proven reliable.
    """

    check: str
    level: Level
    subject: str
    title: str
    detail: str = ""
    evidence: tuple[Evidence, ...] = ()
    fix: str = ""
    owner: str = ""  # who has to act: "app" or "sdk:<name>"; filled by advice
    source: str = ""  # the rule's source page
    strong_level: Level | None = None
    claim: str = ""  # what kind of statement this is, when one check makes several
    original_level: Level | None = None  # set by calibration when it changes the level
    learned: Learned | None = None
    tags: tuple[str, ...] = field(default=())

    @property
    def id(self) -> str:
        digest = hashlib.sha256(f"{self.check}\0{self.subject}".encode()).hexdigest()
        return f"{self.check}:{digest[:10]}"

    @property
    def signal(self) -> str:
        """The learning key: the check, the claim (when a check makes more than one kind of
        statement) and the kinds of evidence behind it, e.g.
        "privacy-manifest:undeclared/selector". Findings with the same signal share
        statistics, so a signal must stand for one kind of statement on one kind of evidence."""
        kinds = "+".join(sorted({e.kind for e in self.evidence})) or "none"
        claim = f":{self.claim}" if self.claim else ""
        return f"{self.check}{claim}/{kinds}"

    def with_(self, **changes: object) -> Finding:
        return replace(self, **changes)  # type: ignore[arg-type]
