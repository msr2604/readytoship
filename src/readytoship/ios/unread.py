"""Notes about code the binary checks couldn't look at, shared by every check that reads
symbols or selectors: an app must never pass because nobody could read it."""

from __future__ import annotations

from readytoship.core import UNCHECKED, Evidence, Finding, Level
from readytoship.ios.model import IosApp


def notes(check: str, app: IosApp, source: str) -> list[Finding]:
    """One note for each binary that couldn't be parsed, and one for the app when any of its
    code is encrypted."""
    found = [
        Finding(
            check,
            Level.NOTE,
            subject=f"{b.path}:unreadable",
            title=f"Couldn't read {b.unread}; the APIs it uses weren't checked.",
            detail=f"The Mach-O file is malformed or of an unknown kind ({b.error}).",
            source=source,
            tags=(UNCHECKED,),
        )
        for b in app.unreadable
    ]
    if app.encrypted:
        found.append(
            Finding(
                check,
                Level.NOTE,
                subject="encrypted",
                title="The app's code is encrypted, as in a copy downloaded from the App Store, so "
                "this check is incomplete.",
                detail="Encryption hides the Objective-C method names the code calls. Imported "
                "classes and functions can still be read and were checked.",
                evidence=tuple(Evidence("binary", "encrypted", b.path) for b in app.encrypted),
                fix="Check the .ipa you export for upload, which isn't encrypted.",
                source=source,
                tags=(UNCHECKED,),
            )
        )
    return found
