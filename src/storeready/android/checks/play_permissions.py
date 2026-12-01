"""Google Play restricts some permissions to some kinds of app, and allows others only with a
declaration in Play Console."""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase
from typing import Any

from storeready.android.model import AndroidApp, Manifest
from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    since="0.3.0",
    reads=("Manifest",),
    what="Lists the permissions in the manifest that Google Play restricts or allows only "
    "with a Play Console declaration: exact alarms, photos and videos, all installed apps, "
    "all files, background location, installing packages, SMS and Call Log, full-screen "
    "intents, Health Connect, and AccessibilityService. Permissions capped below the app's "
    "target by `maxSdkVersion`, and rules that start at a higher target, are left out.",
    why="Google Play reviews these permissions. An app that requests one without the matching "
    "declaration, or without a use the policy allows, can have updates blocked or be removed. "
    "SDKs often add such permissions to the merged manifest without the app's developers "
    "noticing.",
    fix="Remove the permission when the app doesn't need it (look for the SDK that adds it in "
    "the merged manifest), or complete the declaration in Play Console.",
    example="""[NOTE] play-permissions: Permissions Google Play restricts are accounted for
  - (note) Requests QUERY_ALL_PACKAGES.
      Google Play allows it only for apps that must see every installed app (device search,
      antivirus, file managers, browsers), with a Permissions Declaration Form; other apps can
      be removed.
      Fix: Declare the specific apps the app talks to with <queries> and remove
      QUERY_ALL_PACKAGES, or complete the Permissions Declaration Form in Play Console.""",
    limitations=(
        "storeready can't see Play Console, so it can't tell whether a declaration was made; "
        "every finding is a note.",
        "Whether an app qualifies (for example, is a calendar app) is a judgement storeready "
        "leaves to you.",
    ),
)


class PlayPermissions:
    info = CheckInfo(
        id="play-permissions",
        platform=Platform.ANDROID,
        title="Permissions Google Play restricts are accounted for",
        rules=("android.play_permissions",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.play_permissions")
        m = app.manifest
        target = m.target_sdk or 0
        findings = []
        for entry in rule["restricted"]:
            if target < entry["from_target"]:
                continue
            found = _found(m, entry)
            if not found:
                continue
            names = ", ".join(n.rsplit(".", 1)[-1] for n in found)
            what = "Has an AccessibilityService" if "bound_by" in entry else f"Requests {names}"
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject=entry["id"],
                    title=f"{what}.",
                    detail=entry["need"],
                    evidence=tuple(
                        Evidence("manifest", name, "AndroidManifest.xml") for name in found
                    ),
                    fix=entry["fix"],
                    source=entry["source"],
                )
            )
        return findings or [
            Finding(
                self.info.id,
                Level.OK,
                subject="app",
                title="Requests no permission that Google Play restricts.",
                source=rule.source,
            )
        ]


def _found(m: Manifest, entry: Mapping[str, Any]) -> list[str]:
    """The manifest entries this rule is about: requested permissions matching its patterns,
    or services bound by its permission."""
    if "bound_by" in entry:
        return [s.name for s in m.services if s.permission == entry["bound_by"]]
    names = dict.fromkeys(p.name for p in m.permissions)  # in manifest order, once each
    return [
        name
        for name in names
        if m.requests(name) and any(fnmatchcase(name, pattern) for pattern in entry["permissions"])
    ]
