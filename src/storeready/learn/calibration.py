"""Calibration: how often each signal has been right, and what that changes.

A *signal* is a check plus the kinds of evidence behind a finding (Finding.signal). Every
outcome (the store flagged it, the store accepted it, the user said right or wrong) adds to
that signal's counts. Counts come from two places:

- the community prior shipped in knowledge/calibration.toml, merged from many users'
  anonymous exports, used only once enough distinct contributors back it;
- the local ledger, this machine's own history.

The policy is deliberately simple and visible: the estimated precision is the posterior mean
of a Beta(1, 1) prior, (right + 1) / (right + wrong + 2). With at least MIN_OUTCOMES,
  - a NOTE whose evidence has proven reliable is promoted to its strong_level (precision
    >= 0.9, which with this estimate means at least 8 right and none wrong, or 17 and 1);
  - a BREAKS-or-worse finding whose evidence is usually wrong is demoted to NOTE.
Every change is written into the finding (Finding.learned), so the report says what was
learned and from how much history. Nothing is hidden in a model.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import resources

from storeready.core import Finding, Learned, Level

MIN_OUTCOMES = 5  # outcomes before calibration changes a level
MIN_CONTRIBUTORS = 3  # distinct contributors before the community prior counts at all
PROMOTE_AT = 0.9
DEMOTE_BELOW = 0.5


@dataclass(frozen=True)
class Counts:
    right: int = 0
    wrong: int = 0
    contributors: int = 1

    @property
    def total(self) -> int:
        return self.right + self.wrong

    @property
    def precision(self) -> float:
        return (self.right + 1) / (self.total + 2)

    def __add__(self, other: Counts) -> Counts:
        return Counts(
            self.right + other.right,
            self.wrong + other.wrong,
            self.contributors + other.contributors,
        )


def load_prior(text: str | None = None) -> dict[str, Counts]:
    """The community prior shipped with storeready, keeping only well-supported signals."""
    if text is None:
        text = (
            resources.files("storeready.knowledge")
            .joinpath("calibration.toml")
            .read_text(encoding="utf-8")
        )
    data = tomllib.loads(text).get("signals", {})
    return {
        signal: Counts(
            int(c.get("right", 0)), int(c.get("wrong", 0)), int(c.get("contributors", 0))
        )
        for signal, c in data.items()
        if int(c.get("contributors", 0)) >= MIN_CONTRIBUTORS
    }


@dataclass(frozen=True)
class Calibration:
    prior: Mapping[str, Counts]
    local: Mapping[str, Counts]

    def counts(self, signal: str) -> Counts:
        prior = self.prior.get(signal, Counts(contributors=0))
        local = self.local.get(signal, Counts(contributors=0))
        return prior + local

    def adjust(self, finding: Finding) -> Finding:
        if finding.level is Level.OK:
            return finding
        c = self.counts(finding.signal)
        if c.total == 0:
            return finding
        history = f"evidence like this ({finding.signal}) was right {c.right} of {c.total} times"
        if c.total >= MIN_OUTCOMES:
            if (
                finding.level is Level.NOTE
                and finding.strong_level is not None
                and c.precision >= PROMOTE_AT
            ):
                return finding.with_(
                    level=finding.strong_level,
                    original_level=finding.level,
                    learned=Learned(
                        c.right, c.wrong, f"raised to {finding.strong_level.label}: {history}."
                    ),
                )
            if finding.level >= Level.BREAKS and c.precision < DEMOTE_BELOW:
                return finding.with_(
                    level=Level.NOTE,
                    strong_level=finding.level,
                    original_level=finding.level,
                    learned=Learned(c.right, c.wrong, f"lowered to note: {history}."),
                )
        return finding.with_(learned=Learned(c.right, c.wrong, f"{history}."))


def enricher(calibration: Calibration) -> Callable[[Finding], Finding]:
    return calibration.adjust
