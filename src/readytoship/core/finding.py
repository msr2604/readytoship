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
    DUE = 3  # the store will refuse it later: after a known date, or one it has yet to set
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


# A note with this tag says that part of the build wasn't checked (a split APK that wasn't given,
# a file that can't be read), so reports always show it.
UNCHECKED = "unchecked"


@dataclass(frozen=True)
class Evidence:
    """One observation a finding rests on, shown with `--verbose`.

    `kind` names the type of observation: "symbol", "selector", "manifest", "plist", "elf",
    "zip", "resources", "bundle", "bundle-config" or "asset".
    """

    kind: str
    detail: str
    location: str = ""


@dataclass(frozen=True)
class Finding:
    """A single result about one subject of one check.

    `subject` identifies what the finding is about inside the app (an activity, a library, a
    bundle and API category...). `check` + `subject` give a stable `id`, used by baselines and
    SARIF, so subjects never contain run-specific text.
    """

    check: str
    level: Level
    subject: str
    title: str
    detail: str = ""
    evidence: tuple[Evidence, ...] = ()
    fix: str = ""
    owner: str = ""  # who has to act: "app", "ndk" or "sdk:<name>"; filled in by advice
    source: str = ""  # the page the rule comes from
    tags: tuple[str, ...] = field(default=())

    @property
    def id(self) -> str:
        # A name read from the app can hold surrogates (bytes of a file name that are not
        # UTF-8); "surrogatepass" encodes those too, and every other name as before.
        text = f"{self.check}\0{self.subject}"
        digest = hashlib.sha256(text.encode(errors="surrogatepass")).hexdigest()
        return f"{self.check}:{digest[:10]}"

    def with_(self, **changes: object) -> Finding:
        return replace(self, **changes)  # type: ignore[arg-type]
