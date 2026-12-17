"""An iPad app that supports multitasking must support all four orientations; App Store
Connect refuses the upload otherwise (ITMS-90474)."""

from __future__ import annotations

from readytoship.core import (
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    is_array,
)
from readytoship.ios.model import IosApp

KEY = "UISupportedInterfaceOrientations"
ALL = (
    "UIInterfaceOrientationPortrait",
    "UIInterfaceOrientationPortraitUpsideDown",
    "UIInterfaceOrientationLandscapeLeft",
    "UIInterfaceOrientationLandscapeRight",
)

DOC = CheckDoc(
    reads=("Info.plist",),
    what="For apps that run on iPad (`UIDeviceFamily` includes 2), checks that "
    "`UISupportedInterfaceOrientations~ipad` (or, without it, "
    "`UISupportedInterfaceOrientations`) lists all four orientations, unless the app opts out "
    "of multitasking with `UIRequiresFullScreen`.",
    why='Apple: "multitasking apps must support all orientations." App Store Connect refuses '
    "an iPad app that supports multitasking and lists fewer orientations, or none, with "
    'ITMS-90474: "Invalid bundle. ... To support iPad multitasking, specify all four '
    'orientations." Apps whose Info.plist is written by hand or generated (XcodeGen, Tauri, '
    "Kotlin Multiplatform) often leave the key out.",
    fix="List all four orientations in `UISupportedInterfaceOrientations~ipad`. The iPhone list "
    "can stay as it is.",
    example="""BLOCKER: the store refuses it now

  Runs on iPad with multitasking but supports only 1 of the 4 orientations; App Store Connect refuses it (ITMS-90474).  [ipad-orientations]
    Fix: List all four orientations in UISupportedInterfaceOrientations~ipad.""",
    limitations=(
        "An app that opts out with `UIRequiresFullScreen` passes; ipad-multitasking reports "
        "that the key is deprecated.",
        "Checked only for iPhone and iPad builds (an `iphoneos` or `iphonesimulator` SDK, or an "
        "unknown one).",
    ),
    since="0.9.0",
)


class IpadOrientations:
    info = CheckInfo(
        id="ipad-orientations",
        platform=Platform.IOS,
        title="iPad apps support all four orientations",
        rules=("ios.ipad_orientations",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.ipad_orientations")
        if not app.is_ios_build or not app.supports_ipad:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Doesn't run on iPad, so the iPad orientation rule doesn't apply.",
                    source=rule.source,
                )
            ]
        if app.setting("UIRequiresFullScreen", "ipad") is True:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Opts out of iPad multitasking (UIRequiresFullScreen), so it needn't "
                    "support all orientations.",
                    source=rule.source,
                )
            ]
        value = app.setting(KEY, "ipad")
        listed = {v for v in value if isinstance(v, str)} if is_array(value) else set()
        missing = [o for o in ALL if o not in listed]
        if not missing:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Supports all four orientations on iPad.",
                    source=rule.source,
                )
            ]
        have = len(ALL) - len(missing)
        title = (
            "Runs on iPad with multitasking but declares no orientations"
            if not listed
            else f"Runs on iPad with multitasking but supports only {have} of the 4 orientations"
        )
        short = ", ".join(o.removeprefix("UIInterfaceOrientation") for o in missing)
        return [
            Finding(
                self.info.id,
                Level.BLOCKER,
                "app",
                title + "; App Store Connect refuses it (ITMS-90474).",
                detail=f"Missing: {short}. Multitasking apps must support all orientations.",
                evidence=(
                    Evidence(
                        "plist",
                        f"{KEY}~ipad not set" if not listed else f"{KEY}: {have} of 4",
                        "Info.plist",
                    ),
                ),
                fix="List all four orientations in UISupportedInterfaceOrientations~ipad (the "
                "iPhone list can stay as it is), or opt out of multitasking with "
                "UIRequiresFullScreen, which is deprecated.",
                source=rule.source,
            )
        ]
