"""Google Play refuses apps that use a Play Billing Library version past its deadline."""

from __future__ import annotations

import re
from datetime import date

from readytoship.android.model import AndroidApp
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

PERMISSION = "com.android.vending.BILLING"

DOC = CheckDoc(
    reads=("Manifest",),
    what="Reads the Play Billing Library version that the library records in the merged manifest "
    "(`com.google.android.play.billingclient.version`), in apps that request the "
    "`com.android.vending.BILLING` permission.",
    why="Each version of the library has a two-year cycle. Since {android.play_billing.deadline}, "
    "Google Play accepts new apps and updates only with version "
    "{android.play_billing.min_version} or later, with extensions until "
    "{android.play_billing.extension_until}. Version {android.play_billing.next_version} or later "
    "is needed from {android.play_billing.next_deadline}.",
    fix="Update `com.android.billingclient:billing`, or the SDK that brings it in, and follow "
    "Google's migration guide.",
    example="""[BLOCKER] play-billing: Play Billing Library is a supported version
  - (blocker) Uses Play Billing Library 7.1.1; Google Play needs version 8 or later.
      Refused for new apps and updates since 2026-08-31 (extensions ended 2026-11-01).""",
    limitations=(
        "The version is the one the library's manifest entry records. If manifest merging "
        "removed the entry, a note says so.",
        "Whether the app sells something that must go through Google Play's billing can't be "
        "seen from the build.",
    ),
    since="0.7.0",
)


class PlayBilling:
    info = CheckInfo(
        id="play-billing",
        platform=Platform.ANDROID,
        title="Play Billing Library is a supported version",
        rules=("android.play_billing",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.play_billing")
        version = app.manifest.billing_version

        def finding(level: Level, title: str, detail: str = "", fix: str = "") -> list[Finding]:
            evidence = (
                (Evidence("manifest", f"billingclient.version={version}", "AndroidManifest.xml"),)
                if version is not None
                else ()
            )
            return [
                Finding(
                    self.info.id, level, "library", title, detail, evidence, fix, source=rule.source
                )
            ]

        if not any(p.name == PERMISSION for p in app.manifest.permissions):
            return finding(Level.OK, "Doesn't request Google Play billing.")
        number = re.match(r"[0-9]{1,4}(?![0-9])", version or "")
        if number is None:
            return finding(
                Level.NOTE,
                "Requests Google Play billing, but the manifest doesn't record a Play Billing "
                "Library version.",
                f"Google Play needs version {rule['min_version']} or later. The library adds the "
                "entry itself; manifest merging may have removed it.",
                "Check which version of com.android.billingclient:billing the app uses.",
            )
        major = int(number.group())
        needed: int = rule["min_version"]
        deadline: date = rule["deadline"]
        extension: date = rule["extension_until"]
        upcoming: int = rule["next_version"]
        next_deadline: date = rule["next_deadline"]
        if major < needed:
            late = ctx.today > extension
            return finding(
                Level.BLOCKER if late else Level.DUE,
                f"Uses Play Billing Library {version}; Google Play needs version {needed} or later.",
                f"Refused for new apps and updates since {deadline} (extensions ended {extension})."
                if late
                else f"Required {'since' if ctx.today >= deadline else 'from'} {deadline}; "
                f"extensions run to {extension}.",
                f"Update com.android.billingclient:billing, or the SDK that brings it in, to "
                f"version {upcoming}.",
            )
        if major < upcoming:
            late = ctx.today >= next_deadline
            return finding(
                Level.BLOCKER if late else Level.DUE,
                f"Uses Play Billing Library {version}; Google Play needs version {upcoming} or "
                f"later from {next_deadline}.",
                "Refused for new apps and updates, unless Google granted an extension."
                if late
                else f"Meets today's rule (version {needed} or later).",
                f"Update com.android.billingclient:billing, or the SDK that brings it in, to "
                f"version {upcoming}.",
            )
        return finding(Level.OK, f"Uses Play Billing Library {version}.")
