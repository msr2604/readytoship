"""The contract every check implements.

A check is a module with one job: apply one store rule to one platform's app model. It reads
nothing but its inputs (the app, the Context) and returns Findings; it never prints, never
touches the disk and never imports another check. That is what lets each check be run,
tested and replaced on its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from readytoship.core.artifact import Platform
from readytoship.core.finding import Finding
from readytoship.core.rulebook import Rule, RuleBook


@dataclass(frozen=True)
class CheckDoc:
    """A check's user documentation. It is the single source for `readytoship explain` and for
    the pages in docs/checks/, which are generated from it (scripts/gen_docs.py)."""

    what: str  # what the check looks at, in one or two sentences
    why: str  # the store rule behind it and what happens if it is broken
    fix: str  # what to change
    example: str = ""  # text output the check produces
    limitations: tuple[str, ...] = ()
    reads: tuple[str, ...] = ()  # the parts of the build it reads, e.g. ("Native libraries",)
    since: str = "0.2.0"  # the first public release


@dataclass(frozen=True)
class CheckInfo:
    id: str  # stable, kebab-case, e.g. "16kb-pages"; never reused
    platform: Platform
    title: str  # one line, e.g. "Native code supports 16 KB memory pages"
    rules: tuple[str, ...]  # rules.toml sections it reads, e.g. ("android.page_size",)
    doc: CheckDoc | None = None


@dataclass(frozen=True)
class Context:
    today: date
    rules: RuleBook
    # The build is the app's first submission. A build can't show that, so the user says it; some
    # rules bind new apps only.
    new_app: bool = False

    def rule(self, key: str) -> Rule:
        return self.rules.rule(key)


class Check[App](Protocol):
    info: CheckInfo

    def run(self, app: App, ctx: Context) -> Sequence[Finding]:
        """Return the problems and notes found; an empty result means the rule is met."""
        ...
