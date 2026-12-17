"""Google Play restricts some permissions to some kinds of app, and allows others only with a
declaration in Play Console."""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase
from typing import Any

from readytoship.android.model import AndroidApp, Manifest
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    since="0.3.0",
    reads=("Manifest",),
    what="Lists the permissions and services in the manifest that Google Play restricts or "
    "allows only with a Play Console declaration: `USE_EXACT_ALARM`, photos and videos, all "
    "installed apps, all files, precise and background location, contacts, the local network, "
    "installing packages, silent self-updates, SMS and Call Log, full-screen intents, Health Connect and body "
    "sensors, AccessibilityService and VpnService. Rules that start at a higher target are "
    "left out, and so are permissions capped with `maxSdkVersion` below the API level Google "
    "Play requires apps to target: those are requested only on older Android versions.",
    why="Google Play reviews these permissions. An app that requests one without the matching "
    "declaration, or without a use the policy allows, can have updates blocked or be removed. "
    "SDKs often add such permissions to the merged manifest without the app's developers "
    "noticing.",
    fix="Remove the permission when the app doesn't need it (look for the SDK that adds it in "
    "the merged manifest), or complete the declaration in Play Console.",
    example="""NOTE: review once

  Requests QUERY_ALL_PACKAGES.  [play-permissions]
    Google Play allows it only for apps that must see every installed app (device search,
    antivirus, file managers, browsers), with a Permissions Declaration Form; other apps can
    be removed.
    Fix: Declare the specific apps the app talks to with <queries> and remove
    QUERY_ALL_PACKAGES, or complete the Permissions Declaration Form in Play Console.""",
    limitations=(
        "readytoship can't see Play Console, so it can't tell whether a declaration was made "
        "or approved. Every finding is a note, though Play can refuse or remove an app that "
        "doesn't qualify, except `UPDATE_PACKAGES_WITHOUT_USER_ACTION`: Play Console refuses "
        "it outright and has no declaration for it, so that one is a blocker.",
        "Whether an app qualifies (for example, is a calendar app) is a judgement readytoship "
        "leaves to you.",
        "A rule Google Play has announced for a later date is listed with that date in its "
        "text, from the day it is in the rule data.",
    ),
)


class PlayPermissions:
    info = CheckInfo(
        id="play-permissions",
        platform=Platform.ANDROID,
        title="Restricted permissions have a Play Console declaration",
        rules=("android.play_permissions", "android.target_api"),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.play_permissions")
        m = app.manifest
        # A target set through a resource reference is judged as if every rule applies.
        target = m.target_or_assumed(max(e["from_target"] for e in rule["restricted"]))
        # A permission counts when it is requested on the Android versions apps must target.
        current: int = ctx.rule("android.target_api")[m.form_factor.value]["level"]
        findings = []
        for entry in rule["restricted"]:
            if target < entry["from_target"]:
                continue
            # One finding per permission or service, so a baseline doesn't hide one the app
            # adds later; the text report still explains the group once.
            for name in _found(m, entry, current):
                short = name.rsplit(".", 1)[-1]
                what = (
                    f"{short} is bound by {entry['bound_by'].rsplit('.', 1)[-1]}"
                    if "bound_by" in entry
                    else f"Requests {short}"
                )
                findings.append(
                    Finding(
                        self.info.id,
                        Level.BLOCKER if entry.get("refused") else Level.NOTE,
                        subject=f"{entry['id']}:{name}",
                        title=f"{what}.",
                        detail=_need(entry, ctx),
                        evidence=(Evidence("manifest", name, "AndroidManifest.xml"),),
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


def _need(entry: Mapping[str, Any], ctx: Context) -> str:
    """What Google Play asks; a rule with a date says whether it already applies."""
    text: str = entry["need"]
    if "effective" not in entry:
        return text
    return text.replace("{from}", "Since" if ctx.today >= entry["effective"] else "From", 1)


def _found(m: Manifest, entry: Mapping[str, Any], current: int) -> list[str]:
    """The manifest entries this rule is about: requested permissions matching its patterns,
    or services bound by its permission."""
    if "bound_by" in entry:
        return [s.name for s in m.services if s.permission == entry["bound_by"]]
    names = dict.fromkeys(p.name for p in m.permissions)  # in manifest order, once each
    return [
        name
        for name in names
        if m.requests(name, current)
        and any(fnmatchcase(name, pattern) for pattern in entry["permissions"])
    ]
