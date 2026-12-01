"""On screens of sw600dp or more, Android ignores orientation, resizability and aspect-ratio
limits for apps that target API 36+, with an opt-out that ends at API 37 (games exempt)."""

from __future__ import annotations

from storeready.android.model import AndroidApp
from storeready.core import CheckInfo, Context, Evidence, Finding, Level, Platform

FIX = (
    "Test this screen on a tablet or foldable emulator, in landscape and in resized "
    "windows. Keep state across resizes; don't assume portrait."
)


class LargeScreen:
    info = CheckInfo(
        id="large-screens",
        platform=Platform.ANDROID,
        title="Screens work when large screens ignore orientation and size limits",
        rules=("android.large_screen",),
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.large_screen")
        applies: int = rule["applies_from_target"]
        no_opt_out: int = rule["opt_out_removed_at_target"]
        m = app.manifest
        target = m.target_sdk or 0

        if m.is_game:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="app",
                    title="Marked as a game, so large-screen limits stay.",
                    detail='android:appCategory="game" is exempt.',
                    source=rule.source,
                )
            ]
        limited = [a for a in m.activities if a.restrictions]
        if not limited:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title="No activity locks orientation, size or aspect ratio.",
                    source=rule.source,
                )
            ]

        findings = []
        for activity in limited:
            opted = activity.opts_out_of_resize or m.app_opts_out_of_resize
            if target < applies:
                when = (
                    f"Ignored on tablets and foldables once you target API {applies}, "
                    "which Google Play now requires."
                )
            elif target < no_opt_out and opted:
                when = f"Kept only by the opt-out, which stops working at API {no_opt_out}."
            elif target < no_opt_out:
                when = "Ignored now on screens of sw600dp or more."
            else:
                when = (
                    f"Ignored on screens of sw600dp or more; at API {no_opt_out}+ there "
                    "is no opt-out."
                )
            findings.append(
                Finding(
                    self.info.id,
                    Level.BREAKS,
                    subject=activity.name,
                    title=f"{_short(activity.name)}{' (launcher)' if activity.is_launcher else ''} "
                    f"sets {', '.join(activity.restrictions)}.",
                    detail=when,
                    evidence=tuple(
                        Evidence("manifest", r, activity.name) for r in activity.restrictions
                    ),
                    fix=FIX,
                    source=rule.source,
                    tags=("launcher",) if activity.is_launcher else (),
                )
            )
        return findings


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1] if "." in name else name
