"""Google Play refuses apps that use a Play Billing Library version past its deadline."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Any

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
    in_force,
)

PERMISSION = "com.android.vending.BILLING"
# Every Play Billing Library manifest since 5.1.0 declares a <queries> intent with this action
# (read from the AARs on Google's Maven repository: 5.0.0 doesn't, 5.1.0 to 8.3.0 do). Without
# it, the library's manifest wasn't merged and the version entry was written by hand. Google
# Play refused such a bundle in July 2024 as "Play Billing Library version AIDL", although it
# recorded version 6.0.1 (github.com/brave/brave-browser/issues/39841; fixed in
# github.com/brave/brave-core/pull/24721 by merging the library's manifest).
BIND = "com.android.vending.billing.InAppBillingService.BIND"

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
        "Since version 5.1.0 the library's manifest also declares a `<queries>` intent "
        "(`com.android.vending.billing.InAppBillingService.BIND`). A manifest that records 5.1 "
        "or later without it didn't merge the library's manifest, and Google Play has refused "
        "such an app as using AIDL billing; that is a blocker.",
        "With `--as-of`, the version required on that day is used, back to version 6 (needed "
        "from 2024-08-31); Google's table doesn't date older versions.",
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

        phone_level: int = ctx.rule("android.target_api")["phone"]["level"]
        if not m.requests(PERMISSION, phone_level):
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
        if _minor_version(version) >= (5, 1) and BIND not in m.queried_actions:
            return finding(
                Level.BLOCKER,
                f"The manifest records Play Billing Library {version}, but the library's own "
                "manifest wasn't merged; Google Play reads this as AIDL billing.",
                f"Each version since 5.1.0 also declares a <queries> intent for {BIND}, which "
                "this manifest lacks, so the version entry was written by hand. Google Play "
                'refused such an app as using "Play Billing Library version AIDL".',
                "Let the build merge the library's manifest (don't ignore or replace it), and "
                "remove any hand-written com.google.android.play.billingclient.version entry.",
                version,
            )
        # The versions required over time, oldest first, so that --as-of judges the build by
        # the rule of that day.
        steps: list[Mapping[str, Any]] = [
            *rule.get("history", ()),
            {k: rule[k] for k in ("min_version", "deadline", "extension_until")},
            {
                "min_version": upcoming,
                "deadline": rule["next_deadline"],
                "extension_until": rule["next_extension_until"],
            },
        ]
        current, coming = in_force(steps, ctx.today, "deadline")
        step = (
            current
            if current is not None and major < current["min_version"]
            else coming
            if coming is not None and major < coming["min_version"]
            else None
        )
        if step is None:
            return finding(Level.OK, f"Uses Play Billing Library {version}.", version=version)
        target: int = step["min_version"]
        deadline: date = step["deadline"]
        extension: date = step["extension_until"]
        # Past the deadline the store refuses the build unless the developer asked for an
        # extension, which a build can't show. An extension runs to its last day, inclusive.
        started = ctx.today >= deadline
        title = f"Uses Play Billing Library {version}; Google Play needs version {target} or later"
        if not started:
            detail = f"Required from {deadline}; extensions run to {extension}."
        elif ctx.today > extension:
            detail = (
                f"Required of new apps and updates since {deadline}; extensions ended {extension}."
            )
        else:
            detail = (
                f"Required of new apps and updates since {deadline}, unless you asked Google for an "
                f"extension (they run to {extension})."
            )
        return finding(
            Level.BLOCKER if started else Level.DUE,
            f"{title}." if step is current else f"{title} from {deadline}.",
            detail,
            "Update com.android.billingclient:billing, or the SDK that brings it in, to version "
            f"{(coming or step)['min_version']}.",
            version,
        )


def _minor_version(version: str) -> tuple[int, int]:
    """(5, 1) from "5.1.0"; (0, 0) when it doesn't start with major.minor."""
    found = re.match(r"\s*v?([0-9]{1,4})\.([0-9]{1,4})", version)
    return (int(found[1]), int(found[2])) if found else (0, 0)


def _major(version: str) -> int | None:
    """7 from "7.1.1"; None when it doesn't start with a version number."""
    found = re.match(r"\s*v?([0-9]{1,4})(?![0-9])", version)
    return int(found[1]) if found else None
