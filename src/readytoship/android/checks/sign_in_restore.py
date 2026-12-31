"""Google Play needs apps with sign-in to restore it on a new device (Zero-Tap Sign-In)."""

from __future__ import annotations

import re

from readytoship.android.model import AndroidApp, FormFactor, MavenLibrary
from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
)
from readytoship.core.rulebook import month_end

DOC = CheckDoc(
    reads=("Library versions",),
    what="Looks for sign-in libraries (Credential Manager, Sign in with Google, Firebase "
    "Authentication, AppAuth and others) among the libraries the build names, and for the "
    "libraries that can restore sign-in: `androidx.credentials` "
    "{android.sign_in_restore.restore_from_version} or later (the Restore Credentials API) "
    "and Block Store.",
    why="From April 2027, Google Play requires phone and tablet apps that "
    "support sign-in to keep users signed in when they move to a new device, with the Restore "
    "Credentials API. Block Store counts only for apps that had it in production on or before "
    "{android.sign_in_restore.block_store_until}. Games are out of scope.",
    fix="Add `androidx.credentials` {android.sign_in_restore.restore_from_version} or later, "
    "create a restore credential when the user signs in, and restore it on the new device "
    "(Google's guide recommends doing it in the background from "
    "`BackupAgent.onRestoreFinished()`). See Google's Restore Credentials guide.",
    example="""DUE: the store will refuse it later

  Signs users in (com.google.firebase:firebase-auth) but has no library that can restore
  sign-in on a new device; Google Play needs this from April 2027.  [sign-in-restore]""",
    limitations=(
        "It stays `due` after April 2027: Google says that missing the requirement may affect "
        "the app's visibility and publishing capabilities, not that it refuses uploads.",
        "Google gives the month (April 2027), not the day. readytoship reports it as coming "
        "until April is over, so plan for the start of April.",
        "It sees libraries, not calls: an app that has the Restore Credentials API may still "
        "not create a restore credential, so that case is a note.",
        "An App Bundle lists all of its libraries. An APK names only those that leave a "
        "version file (AndroidX, Google Play services, Firebase), so other sign-in libraries "
        "in an APK go unseen. When a build names no libraries at all, a note says that sign-in "
        "wasn't checked.",
        "A library that can sign users in doesn't prove the app does, and private, enterprise "
        "(MDM) and some regulated apps are exempt; a build doesn't show either.",
        "Whether Block Store was in production by the cut-off date can't be seen from the "
        "build, so that case is a note.",
    ),
    since="0.9.5",
)


class SignInRestore:
    info = CheckInfo(
        id="sign-in-restore",
        platform=Platform.ANDROID,
        title="Sign-in is restored on a new device",
        rules=("android.sign_in_restore",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.sign_in_restore")

        def finding(level: Level, title: str, detail: str = "", fix: str = "",
                    libs: tuple[MavenLibrary, ...] = (),
                    tags: tuple[str, ...] = ()) -> list[Finding]:  # fmt: skip
            evidence = tuple(Evidence("library", lib.coordinate, "dependencies") for lib in libs)
            return [
                Finding(
                    self.info.id, level, "sign-in", title, detail, evidence, fix,
                    source=rule.source, tags=tags,
                )
            ]  # fmt: skip

        if app.manifest.form_factor is not FormFactor.PHONE or app.manifest.is_game:
            return finding(
                Level.OK, "Not a phone or tablet app, or a game; the rule doesn't apply."
            )
        sign_in = tuple(lib for lib in app.libraries if _named(lib, rule["sign_in_libraries"]))
        if not app.libraries:
            return finding(
                Level.NOTE,
                "This build doesn't name the libraries it uses, so readytoship couldn't look for "
                "sign-in.",
                "Google Play requires phone and tablet apps that support sign-in to restore it on "
                f"a new device from {rule['since']:%B %Y}.",
                "If the app signs users in, make sure it uses the Restore Credentials API "
                f"(androidx.credentials {rule['restore_from_version']} or later).",
                tags=(UNCHECKED,),
            )
        if not sign_in:
            return finding(
                Level.OK,
                "No sign-in library in the bundle's list of libraries."
                if app.libraries_listed
                else "No sign-in library among those the build names; it names only some of the "
                "libraries it uses.",
            )
        names = ", ".join(lib.coordinate.rsplit(":", 1)[0] for lib in sign_in[:3])
        restore = next(
            (lib for lib in app.libraries if _named(lib, [rule["restore_library"]])), None
        )
        if restore is not None and _version(restore.version) >= _version(
            rule["restore_from_version"]
        ):
            return finding(
                Level.NOTE,
                f"Has the Restore Credentials API ({restore.coordinate}); make sure the app "
                "creates a restore credential when the user signs in.",
                f"From {rule['since']:%B %Y}, Google Play requires apps that support sign-in to "
                "restore it on a new device.",
                "Create a restore credential at sign-in and read it on the first launch on a new "
                "device (Google's Restore Credentials guide).",
                (restore,),
            )
        block_store = next(
            (lib for lib in app.libraries if _named(lib, [rule["block_store_library"]])), None
        )
        if block_store is not None:
            return finding(
                Level.NOTE,
                f"Restores sign-in with Block Store ({block_store.coordinate}); Google Play "
                f"accepts it only if it was in production by {rule['block_store_until']}.",
                f"From {rule['since']:%B %Y}, Google Play requires the Restore Credentials API for "
                "sign-in restoration; Block Store counts only for apps that already used it.",
                f"If Block Store went live after {rule['block_store_until']}, add the Restore "
                f"Credentials API (androidx.credentials {rule['restore_from_version']} or later).",
                (block_store,),
            )
        started = ctx.today > month_end(rule["since"])  # Google gave the month only
        return finding(
            Level.DUE,  # after the date too: Google doesn't say that it refuses uploads
            f"Signs users in ({names}) but has no library that can restore sign-in on a new "
            f"device; Google Play needs this {'since' if started else 'from'} "
            f"{rule['since']:%B %Y}"
            + ("." if started else " (Google gave the month, not the day)."),
            "Google Play requires phone and tablet apps that support sign-in to restore it on a "
            "new device with the Restore Credentials API; Google says missing it can affect the "
            "app's visibility and publishing capabilities, not that it refuses uploads. Private, enterprise (MDM) and some "
            "regulated apps are exempt.",
            f"Add androidx.credentials {rule['restore_from_version']} or later, create a restore "
            "credential when the user signs in, and restore it on the new device (in the background "
            "from BackupAgent.onRestoreFinished(), or on first launch).",
            sign_in,
        )


def _named(lib: MavenLibrary, coordinates: list[str]) -> bool:
    """Whether a library is one of group:artifact; a library whose group the build doesn't
    give matches on its artifact."""
    for coordinate in coordinates:
        group, _, artifact = coordinate.partition(":")
        if lib.artifact == artifact and lib.group in (group, ""):
            return True
    return False


def _version(text: str) -> tuple[int, ...]:
    """(1, 5, 0) from "1.5.0" or "1.5.0-alpha03"; () when it doesn't start with a number."""
    found = re.match(r"\s*([0-9]{1,6}(?:\.[0-9]{1,6}){0,3})", text)
    return tuple(int(part) for part in found[1].split(".")) if found else ()
