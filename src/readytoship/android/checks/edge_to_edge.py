"""Apps that target API 35+ are drawn edge to edge; the theme opt-out
(windowOptOutEdgeToEdgeEnforcement) stops working when they target API 36."""

from __future__ import annotations

from collections.abc import Mapping

from readytoship.android.model import AndroidApp, FormFactor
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

FIX = (
    "Handle window insets (status bar, navigation bar, display cutout) on every screen, "
    "then remove windowOptOutEdgeToEdgeEnforcement from the theme."
)


DOC = CheckDoc(
    reads=("Manifest", "Resources"),
    what="Reads the app's resource table and lists the themes, including those that inherit it "
    "from a parent, that set `windowOptOutEdgeToEdgeEnforcement`, and which activities use them.",
    why="Apps that target API {android.edge_to_edge.enforced_from_target} or higher are drawn "
    "edge to edge, under the status and navigation bars. The theme opt-out is ignored once an "
    "app targets API {android.edge_to_edge.opt_out_removed_at_target} and runs on Android 16 "
    "or later, the level Google Play requires for new phone and tablet apps and updates from "
    "{android.target_api.phone.deadline}.",
    fix="Handle window insets on every screen (status bar, navigation bar, display cutout), then "
    "remove the opt-out from the theme.",
    example="""BREAKS: works differently under a new rule; test it

  Theme AppTheme opts out of edge-to-edge (used by MainActivity).  [edge-to-edge]
    Works until the app targets API 36.""",
    limitations=(
        "Themes set in code are not seen. An opt-out theme that no activity uses directly is "
        "reported as a note.",
        "An opt-out set through a resource reference (`@bool/...`) is followed within the app's "
        "own tables, including feature splits'; one that can't be resolved is a note.",
        "Android TV apps get a note: TVs show no status or navigation bar over apps.",
    ),
    since="0.2.0",
)


class EdgeToEdge:
    info = CheckInfo(
        id="edge-to-edge",
        platform=Platform.ANDROID,
        title="Screens handle being drawn edge to edge",
        rules=("android.edge_to_edge",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.edge_to_edge")
        enforced: int = rule["enforced_from_target"]
        removed: int = rule["opt_out_removed_at_target"]
        target = app.manifest.target_or_assumed(removed)  # unknown: judge as current
        opt_outs = app.edge_to_edge_opt_outs

        if app.manifest.form_factor is FormFactor.TV:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="app",
                    title="Android TV app: TVs show no status or navigation bar over apps, so "
                    "edge-to-edge enforcement changes little.",
                    detail="Check any screens that also run on phones or tablets.",
                    source=rule.source,
                )
            ]
        if target < enforced:
            return [
                Finding(
                    self.info.id,
                    Level.BREAKS,
                    subject="app",
                    title=f"Targets API {target}; screens are drawn edge to edge once it targets "
                    f"API {enforced}.",
                    detail="Content will then draw under the status and navigation bars "
                    "unless the app handles window "
                    "insets.",
                    evidence=(
                        Evidence("manifest", f"targetSdkVersion={target}", "AndroidManifest.xml"),
                    ),
                    fix=FIX.split(", then")[0] + ".",
                    source=rule.source,
                )
            ]
        if opt_outs is None:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="app",
                    title="Couldn't read the resource table to look for the edge-to-edge opt-out.",
                    source=rule.source,
                    tags=(UNCHECKED,),
                )
            ]
        maybe = app.edge_to_edge_maybe
        used = self._themes_in_use(app, {**opt_outs, **maybe})
        maybe_findings = [
            Finding(
                self.info.id,
                Level.NOTE,
                subject=_style_subject(style_id, name),
                title=f"Theme {name} may opt out of edge-to-edge"
                + (f" (used by {used[style_id]})." if style_id in used else "."),
                detail="It sets windowOptOutEdgeToEdgeEnforcement through a resource reference "
                "that readytoship couldn't resolve. If it is true, the opt-out "
                + (
                    f"is ignored on Android 16 and later for apps that target API {removed}."
                    if target >= removed
                    else f"works until the app targets API {removed}."
                ),
                evidence=(
                    Evidence(
                        "resources", "windowOptOutEdgeToEdgeEnforcement=@...", f"style/{name}"
                    ),
                ),
                fix=FIX,
                source=rule.source,
                tags=(UNCHECKED,),
            )
            for style_id, name in sorted(maybe.items(), key=lambda kv: kv[1])
        ]
        if not opt_outs and maybe_findings:
            return maybe_findings
        if not opt_outs:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title="No theme opts out of edge-to-edge.",
                    source=rule.source,
                )
            ]
        findings = []
        for style_id, name in sorted(opt_outs.items(), key=lambda kv: kv[1]):
            where = used.get(style_id)
            if target >= removed:
                level, when = (
                    Level.BREAKS,
                    (
                        f"Ignored on Android 16 and later for apps that target API {removed} or higher."
                    ),
                )
            else:
                level, when = (
                    Level.BREAKS,
                    (f"Works until the app targets API {removed}."),
                )
            if where is None:
                level = Level.NOTE
                when += " No activity in the manifest uses this theme directly."
            findings.append(
                Finding(
                    self.info.id,
                    level,
                    subject=_style_subject(style_id, name),
                    title=f"Theme {name} opts out of edge-to-edge"
                    + (f" (used by {where})." if where else "."),
                    detail=when,
                    evidence=(
                        Evidence(
                            "resources", "windowOptOutEdgeToEdgeEnforcement=true", f"style/{name}"
                        ),
                    ),
                    fix=FIX,
                    source=rule.source,
                )
            )
        return findings + maybe_findings

    @staticmethod
    def _themes_in_use(app: AndroidApp, opt_outs: Mapping[int, str]) -> dict[int, str]:
        used: dict[int, str] = {}
        m = app.manifest
        for activity in m.activities:
            theme = activity.theme or m.app_theme
            if theme is not None and theme in opt_outs:
                used.setdefault(theme, activity.name.rsplit(".", 1)[-1])
        if m.app_theme is not None and m.app_theme in opt_outs:
            used.setdefault(m.app_theme, "the application")
        return used


def _style_subject(style_id: int, name: str) -> str:
    """Style names are stable across builds, ids are not, so name the subject by the style's
    name, unless a resource shrinker obfuscated it."""
    if not name or name == "?" or "obfuscated" in name:
        return f"style/0x{style_id:08x}"
    return f"style/{name}"
