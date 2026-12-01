"""What every platform's loaded app offers to platform-free modules (advice, learn, report).

Checks get the platform's own model; everything outside a platform package sees an app only
through this protocol, so it never depends on Android or iOS types.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable


class Platform(StrEnum):
    ANDROID = "android"
    IOS = "ios"


@dataclass(frozen=True)
class Identity:
    """Who the app is: enough to match runs of the same app over time."""

    platform: Platform
    app_id: str  # package name or bundle identifier
    version: str
    files: tuple[Path, ...]

    @property
    def label(self) -> str:
        names = ", ".join(p.name for p in self.files)
        return f"{self.app_id} {self.version} ({names})"


@dataclass(frozen=True)
class Facts:
    """Platform-neutral facts that advice uses to recognise frameworks and SDKs."""

    native_libraries: frozenset[str] = frozenset()  # file names, e.g. libflutter.so
    frameworks: frozenset[str] = frozenset()  # bundle names, e.g. Flutter, hermes
    resource_bundles: frozenset[str] = frozenset()  # e.g. Kingfisher_Kingfisher.bundle
    strings: frozenset[str] = field(default=frozenset())  # marker strings found in code


@runtime_checkable
class Artifact(Protocol):
    @property
    def identity(self) -> Identity: ...

    def facts(self) -> Facts: ...
