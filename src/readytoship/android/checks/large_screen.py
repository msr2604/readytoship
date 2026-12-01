"""On screens of sw600dp or more, Android ignores orientation, resizability and aspect-ratio
limits for apps that target API 36+, with an opt-out that ends at API 37 (games exempt)."""

from __future__ import annotations

from readytoship.android.model import REFERENCE, Activity, AndroidApp
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

OPT_OUT = "PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY"
FIX = (
    "Make this screen work in landscape and in resized windows and keep its state across "
    "configuration changes, then remove the limit. Test on a tablet or foldable emulator."
)


DOC = CheckDoc(
    reads=("Manifest",),
    what="Lists the activities that lock their orientation (`screenOrientation`), refuse to "
    'resize (`resizeableActivity="false"`) or limit their aspect ratio, and says whether '
    "each limit still applies at the app's target API.",
    why="On displays at least 600dp wide (tablets, unfolded foldables, desktop windows), Android "
    "ignores these limits for apps that target API {android.large_screen.applies_from_target}. "
    "The `PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY` property is an opt-out until the app "
    "targets API {android.large_screen.opt_out_removed_at_target}, though Google's pages "
    "disagree on whether it keeps orientation locks. A screen built for one orientation can "
    "then be stretched, cut off or lose its state. Games are exempt.\n\n"
    "From {android.large_screen.play_adaptive_from}, Google Play also requires new apps and "
    "updates to meet its adaptive quality bar on foldables (no letterboxing), and games from "
    "{android.large_screen.play_games_from}.",
    fix="Make each listed screen work in landscape and in resized windows and keep its state "
    "across configuration changes, then remove the limit. Test on a tablet or foldable "
    "emulator.",
    example="""[BREAKS] large-screens: Screens work when large screens ignore orientation and size limits
  - (breaks) MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".
      The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which stops working
      when it targets API 37. Google's pages disagree on whether it keeps orientation locks before
      then. Google Play also requires apps to fill foldable displays without letterboxing from April
      2027.""",
    limitations=(
        "Only limits declared in the manifest are seen. Calls to `setRequestedOrientation()` in "
        "code are not.",
        "The check reports limits. Whether a layout copes without them can only be seen on a "
        "device.",
    ),
)


class LargeScreen:
    info = CheckInfo(
        id="large-screens",
        platform=Platform.ANDROID,
        title="Screens work when large screens ignore orientation and size limits",
        rules=("android.large_screen",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.large_screen")
        applies: int = rule["applies_from_target"]
        no_opt_out: int = rule["opt_out_removed_at_target"]
        play = (f"Google Play also requires apps to fill foldable displays without letterboxing "
                f"from {rule['play_adaptive_from']}.")  # fmt: skip
        m = app.manifest
        target = m.target_or_assumed(applies)  # unknown: judge as if the rule applies

        if m.is_game:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="app",
                    title="Marked as a game, so Android keeps its large-screen limits.",
                    detail='Games (android:appCategory="game") are exempt from the Android change, '
                    "but Google Play requires games to meet its foldable quality standard from "
                    f"{rule['play_games_from']}.",
                    source=rule["play_source"],
                )
            ]
        findings = [self._by_reference(a, rule.source) for a in m.activities
                    if a.orientation == REFERENCE]  # fmt: skip
        limited = [a for a in m.activities if a.restrictions]
        if not limited:
            return findings or [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title="No activity locks orientation, size or aspect ratio.",
                    source=rule.source,
                )
            ]

        for activity in limited:
            opted = activity.opts_out_of_resize or m.app_opts_out_of_resize
            if target < applies:
                when = f"Tablets and foldables ignore this once the app targets API {applies}."
            elif target < no_opt_out and opted:
                when = (
                    "The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which "
                    f"stops working when it targets API {no_opt_out}. Google's pages disagree on "
                    "whether it keeps orientation locks before then."
                )
            elif target < no_opt_out:
                when = "Screens of sw600dp or more ignore this limit."
            else:
                when = (
                    f"Screens of sw600dp or more ignore this limit, and from API {no_opt_out} "
                    "there is no opt-out."
                )
            findings.append(
                Finding(
                    self.info.id,
                    Level.BREAKS,
                    subject=activity.name,
                    title=f"{_short(activity.name)}{' (launcher)' if activity.is_launcher else ''} "
                    f"sets {', '.join(activity.restrictions)}.",
                    detail=f"{when} {play}",
                    evidence=(
                        *(Evidence("manifest", r, activity.name) for r in activity.restrictions),
                        *((Evidence("manifest", OPT_OUT, activity.name),) if opted else ()),
                    ),
                    fix=FIX,
                    source=rule.source,
                    tags=("launcher",) if activity.is_launcher else (),
                )
            )
        return findings

    def _by_reference(self, activity: Activity, source: str) -> Finding:
        return Finding(
            self.info.id,
            Level.NOTE,
            subject=f"{activity.name}:orientation-reference",
            title=f"{_short(activity.name)} sets screenOrientation through a resource reference.",
            detail="The value depends on the device configuration and isn't read from the "
            "manifest. If it locks the orientation, large screens ignore it.",
            evidence=(Evidence("manifest", "screenOrientation=@...", activity.name),),
            fix="Check the value the reference resolves to on large screens.",
            source=source,
        )


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1] if "." in name else name
