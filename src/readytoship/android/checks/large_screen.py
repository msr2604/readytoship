"""On screens of sw600dp or more, Android ignores orientation, resizability and aspect-ratio
limits for apps that target API 36+, with an opt-out that ends at API 37 (games exempt)."""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from datetime import date

from readytoship.android.model import (
    REFERENCE,
    RESIZE_OPT_OUT,
    Activity,
    AndroidApp,
    FormFactor,
)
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

OPT_OUT = "PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY"
FIX = (
    "Make this screen work in landscape and in resized windows and keep its state across "
    "configuration changes, then remove the limit. Test on a tablet or foldable emulator."
)
LIBRARY_FIX = (
    "Update the SDK, or override the attribute in your manifest with tools:replace "
    '(for example screenOrientation="unspecified").'
)
# Form factors whose screens are never sw600dp, so the change doesn't reach them.
NOT_LARGE = {
    FormFactor.WEAR: "Wear OS watches",
    FormFactor.TV: "Android TV (a TV's smallest width is under 600dp)",
}
KEPT = (
    " A limit that still applies usually shows as one of them on a foldable; the manifest "
    "can't confirm it"
)
GAME_CATEGORY_NOTE = (
    "If the app is in a game category in Play Console, Google Play sets "
    'android:appCategory="game" in the APKs it builds from this bundle and games are exempt.'
)


DOC = CheckDoc(
    reads=("Manifest",),
    what="Lists the activities that lock their orientation (`screenOrientation`), refuse to "
    'resize (`resizeableActivity="false"`) or limit their aspect ratio, and says whether '
    "each limit still applies at the app's target API.",
    why="On displays with a smallest width of 600dp or more (tablets, unfolded foldables, "
    "desktop windows), Android "
    "ignores these limits for apps that target API {android.large_screen.applies_from_target}. "
    "The `PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY` property is an opt-out until the app "
    "targets API {android.large_screen.opt_out_removed_at_target}, though Google's pages "
    "disagree on whether it keeps orientation locks. A screen built for one orientation can "
    "then be stretched, cut off or lose its state. Games are exempt.\n\n"
    "Google Play also requires new apps and updates to meet its adaptive quality bar on "
    "foldables (no letterboxing or compatibility modes) from "
    "{android.large_screen.play_adaptive_since}, and games to meet theirs from "
    "{android.large_screen.play_games_since} (Google gives only the month; the day is "
    "assumed). A limit that still applies on large screens, in an app below API "
    "{android.large_screen.applies_from_target} or one that uses the opt-out, is **due** for "
    "that reason, before the date and after it. It is never a blocker: the manifest shows the "
    "limit, not whether the screen is letterboxed.",
    fix="Make each listed screen work in landscape and in resized windows and keep its state "
    "across configuration changes, then remove the limit. Test on a tablet or foldable "
    "emulator.",
    example="""DUE: the store will refuse it later

  MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".  [large-screens]
    The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which stops working
    when it targets API 37. Google's pages disagree on whether it keeps orientation locks before
    then. From April 2027 (Google gave the month, not the day), Google Play requires new apps
    and updates to fill foldable displays without letterboxing or compatibility modes. A limit
    that still applies usually shows as one of them on a foldable; the manifest can't confirm
    it.""",
    limitations=(
        "Only limits declared in the manifest are seen. Calls to `setRequestedOrientation()` in "
        "code are not.",
        "Limits on activities that come from libraries (an SDK's scanner screen, say) are "
        "notes, since the fix is in the SDK or a `tools:replace` override.",
        "Wear OS and Android TV apps are skipped: their screens are never sw600dp.",
        'Google Play sets `android:appCategory="game"` for bundles in a game category in Play '
        "Console. readytoship can't see the category, so for an App Bundle without the "
        "attribute the findings say so.",
        "The check reports limits. Whether a layout copes without them can only be seen on a "
        "device.",
        "A limit set through a resource reference (`@bool/...`) is read from the app's "
        "resource table when it has one value for every configuration; otherwise a note says "
        "the value couldn't be read.",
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
        play = (
            f"{_when(rule['play_adaptive_since'], ctx.today)}, Google Play requires new apps and "
            "updates to fill foldable displays without letterboxing or compatibility modes."
        )
        # Once the date has passed, say why this still isn't a blocker.
        passed = _over(rule["play_adaptive_since"], ctx.today)
        kept_note = KEPT + (", so this stays due rather than a blocker." if passed else ".")
        m = app.manifest
        target = m.target_or_assumed(applies)  # unknown: judge as if the rule applies

        if m.form_factor in NOT_LARGE:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title=f"Doesn't apply to {NOT_LARGE[m.form_factor]}: the change is for "
                    "screens of sw600dp or more.",
                    source=rule.source,
                )
            ]
        if m.is_game:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="app",
                    title="Marked as a game, so Android keeps its large-screen limits.",
                    detail='Games (android:appCategory="game") are exempt from the Android change. '
                    f"{_when(rule['play_games_since'], ctx.today)}, Google Play requires games "
                    "to meet its quality standard for foldables.",
                    source=rule["play_games_source"],
                )
            ]
        findings = [self._by_reference(a, rule.source) for a in m.activities
                    if a.orientation == REFERENCE]  # fmt: skip
        findings += [
            self._unread(a.name, _short(a.name), a.by_reference, rule.source)
            for a in m.activities
            if a.by_reference
        ]
        app_wide = [n for n in m.by_reference if n in ("resizeableActivity", RESIZE_OPT_OUT)]
        if app_wide:
            findings.append(self._unread("app", "<application>", app_wide, rule.source))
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
            own = m.is_own_code(activity.name)
            opted = activity.opts_out_of_resize or m.app_opts_out_of_resize
            # The limit still applies on large screens, which is what Google Play's rule is
            # about; once Android ignores it, the screen fills the display and may break.
            kept = target < applies or (opted and target < no_opt_out)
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
            if not own:
                when = f"{activity.name} comes from a library. {when}"
            if app.is_bundle:
                when = f"{when} {GAME_CATEGORY_NOTE}"
            findings.append(
                Finding(
                    self.info.id,
                    (Level.DUE if kept else Level.BREAKS) if own else Level.NOTE,
                    subject=activity.name,
                    title=f"{_short(activity.name)}{' (launcher)' if activity.is_launcher else ''} "
                    f"sets {', '.join(activity.restrictions)}.",
                    detail=f"{when} {play}{kept_note if kept else ''}",
                    evidence=(
                        *(Evidence("manifest", r, activity.name) for r in activity.restrictions),
                        *((Evidence("manifest", OPT_OUT, activity.name),) if opted else ()),
                    ),
                    fix=FIX if own else LIBRARY_FIX,
                    source=rule["play_source"] if own and kept else rule.source,
                    tags=(
                        *(("launcher",) if activity.is_launcher else ()),
                        *(() if own else ("library",)),
                    ),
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
            tags=(UNCHECKED,),
        )

    def _unread(self, where: str, who: str, names: Sequence[str], source: str) -> Finding:
        shown = ", ".join("the opt-out property" if n == RESIZE_OPT_OUT else n for n in names)
        return Finding(
            self.info.id,
            Level.NOTE,
            subject=f"{where}:reference",
            title=f"{who} sets {shown} through a resource reference, which readytoship "
            "couldn't resolve.",
            detail="The value isn't read from the manifest, so a limit or an opt-out set this "
            "way wasn't checked.",
            evidence=tuple(Evidence("manifest", f"{n}=@...", where) for n in names),
            fix="Check the value the reference resolves to, or set it in the manifest.",
            source=source,
            tags=(UNCHECKED,),
        )


def _when(day: date, today: date) -> str:
    """How a sentence about a Google Play date starts: "From April 2027 (...)" until that
    month is over, "Since April 2027" after it. Google gives the month; the day in the rule
    data is assumed."""
    if _over(day, today):
        return f"Since {day:%B %Y}"
    return f"From {day:%B %Y} (Google gave the month, not the day)"


def _over(day: date, today: date) -> bool:
    """Whether the month `day` falls in is over."""
    return today > day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1] if "." in name else name
