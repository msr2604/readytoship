"""How a platform plugs into readytoship: what files it accepts, how it loads them, and its
checks. The command line only ever sees platforms through this contract."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from readytoship.core.artifact import Artifact, Platform
from readytoship.core.check import Check
from readytoship.core.engine import Enricher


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
    # Names the dependency behind a finding, given the app and a Gradle user home (Android only).
    trace: Callable[[Any, Path], Enricher] | None = None

    def accepts(self, path: Path) -> bool:
        return path.suffix.lower() in self.suffixes
