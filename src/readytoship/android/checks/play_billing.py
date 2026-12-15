"""Google Play refuses apps that use a Play Billing Library version past its deadline."""

from __future__ import annotations

import re
from datetime import date

from readytoship.android.model import AndroidApp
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
    "is needed from {android.play_billing.next_deadline}, with extensions until "
    "{android.play_billing.next_extension_until}.",
    fix="Update `com.android.billingclient:billing`, or the SDK that brings it in, and follow "
    "Google's migration guide.",
    example="""BLOCKER: the store refuses it now

  Uses Play Billing Library 7.1.1; Google Play needs version 8 or later.  [play-billing]
    Required of new apps and updates since 2026-08-31; extensions ended 2026-11-01.""",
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
        rules=("android.play_billing", "android.target_api"),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.play_billing")
        m = app.manifest
        needed: int = rule["min_version"]
        upcoming: int = rule["next_version"]
        update = (
            "Update com.android.billingclient:billing, or the SDK that brings it in, to version "
            f"{upcoming}."
        )

        def finding(
            level: Level,
            title: str,
            detail: str = "",
            fix: str = "",
            version: str = "",
            tags: tuple[str, ...] = (),
        ) -> list[Finding]:
            evidence = Evidence(
                "manifest", f"billingclient.version={version}", "AndroidManifest.xml"
            )
            return [
                Finding(
                    self.info.id,
                    level,
                    "library",
                    title,
                    detail,
                    (evidence,) if version else (),
                    fix,
                    source=rule.source,
                    tags=tags,
                )
            ]

        current: int = ctx.rule("android.target_api")["phone"]["level"]
        if not m.requests(PERMISSION, current):
            return finding(Level.OK, "Doesn't request Google Play billing.")
        # Feature modules can record their own; the oldest one decides.
        readable = [(major, v) for v in m.billing_versions if (major := _major(v)) is not None]
        if not readable:
            recorded = next((v for v in m.billing_versions if v), "")
            return finding(
                Level.NOTE,
                "Requests Google Play billing, but the manifest "
                + (
                    f"records the Play Billing Library version as {recorded!r}, which readytoship "
                    "can't read."
                    if recorded
                    else "doesn't record a Play Billing Library version."
                ),
                f"Google Play needs version {needed} or later. The library adds the entry itself; "
                "manifest merging may have changed or removed it.",
                "Check which version of com.android.billingclient:billing the app uses.",
                recorded,
                tags=(UNCHECKED,),
            )
        major, version = min(readable)
        if major >= upcoming:
            return finding(Level.OK, f"Uses Play Billing Library {version}.", version=version)
        old = major < needed
        target = needed if old else upcoming
        deadline: date = rule["deadline" if old else "next_deadline"]
        extension: date = rule["extension_until" if old else "next_extension_until"]
        # An extension runs to its last day, inclusive.
        late = ctx.today > extension
        title = f"Uses Play Billing Library {version}; Google Play needs version {target} or later"
        return finding(
            Level.BLOCKER if late else Level.DUE,
            f"{title}." if old else f"{title} from {deadline}.",
            f"Required of new apps and updates since {deadline}; extensions ended {extension}."
            if late
            else f"Required {'since' if ctx.today >= deadline else 'from'} {deadline}; extensions "
            f"run to {extension}.",
            update,
            version,
        )


def _major(version: str) -> int | None:
    """7 from "7.1.1"; None when it doesn't start with a version number."""
    found = re.match(r"\s*v?([0-9]{1,4})(?![0-9])", version)
    return int(found[1]) if found else None
