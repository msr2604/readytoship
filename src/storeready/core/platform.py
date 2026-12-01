"""How a platform plugs into storeready: what files it accepts, how it loads them, and its
checks. The command line only ever sees platforms through this contract."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from storeready.core.artifact import Artifact, Platform
from storeready.core.check import Check


class LoadError(ValueError):
    """The input is not an app this platform can read. The message is shown to the user."""


class UsageError(ValueError):
    """The command was used wrongly (bad option, unknown check, wrong baseline...). The
    message is shown to the user."""


@dataclass(frozen=True)
class PlatformSupport:
    platform: Platform
    suffixes: frozenset[str]  # lower-case, e.g. {".apk", ".aab"}
    load: Callable[[Sequence[Path]], Artifact]
    checks: tuple[Check[Any], ...]

    def accepts(self, path: Path) -> bool:
        return path.suffix.lower() in self.suffixes

    def check(self, check_id: str) -> Check[Any]:
        for check in self.checks:
            if check.info.id == check_id:
                return check
        raise KeyError(check_id)
