"""UIRequiresFullScreen is deprecated in iOS 26 and no longer opts an iPad app out of
resizing once it is built with the iOS 27 SDK (TN3192)."""

from __future__ import annotations

import re

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

FIX = (
    "Support any window size on iPad (and all orientations), test resizing, then remove "
    "UIRequiresFullScreen."
)


DOC = CheckDoc(
    reads=("Info.plist",),
    what="Checks whether an app that runs on iPad sets `UIRequiresFullScreen`, including the "
    "`~ipad` variant, and which SDK it was built with.",
    why="`UIRequiresFullScreen` is deprecated in iOS {ios.full_screen.deprecated_in}, where "
    "iPadOS windowed modes already scale such apps instead of showing them full screen. In "
    "apps built with the iOS {ios.full_screen.ignored_from_sdk} SDK it no longer opts the app "
    "out of resizing on iPhone or iPad: the system resizes the app's scene in steps, when a "
    "resize ends. An app that has made its scenes resizable can keep the key for older "
    "versions by setting `UIRequiresFullScreenIgnoredStartingWithVersion`.",
    fix="Support any window size and every orientation on iPad, test resizing, then remove the "
    "key.",
    example="""[BREAKS] ipad-multitasking: Works when iPad windows are resized
  - (breaks) UIRequiresFullScreen stops opting the app out of resizing once it is built with the iOS 27 SDK.""",
)


class IpadMultitasking:
    info = CheckInfo(
        id="ipad-multitasking",
        platform=Platform.IOS,
        title="Works when iPad windows are resized",
        rules=("ios.full_screen",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.full_screen")
        ignored_from: int = rule["ignored_from_sdk"]
        if not app.supports_ipad or app.setting("UIRequiresFullScreen", "ipad") is not True:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Doesn't opt out of iPad multitasking.",
                    source=rule.source,
                )
            ]
        until = app.info.get("UIRequiresFullScreenIgnoredStartingWithVersion")
        version = re.match(r"\d+", str(until)) if until is not None else None
        if version and int(version.group()) <= ignored_from:
            # TN3192: the app has made its scenes resizable and keeps the key only for older
            # versions of iOS and iPadOS.
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    f"UIRequiresFullScreen applies only before iOS {version.group()} "
                    "(UIRequiresFullScreenIgnoredStartingWithVersion).",
                    evidence=(
                        Evidence(
                            "plist",
                            f"UIRequiresFullScreenIgnoredStartingWithVersion={until}",
                            "Info.plist",
                        ),
                    ),
                    source=rule.source,
                )
            ]
        _, sdk = app.sdk
        if sdk is not None and sdk >= ignored_from:
            title = (
                "UIRequiresFullScreen no longer opts this build out of resizing: it is built "
                f"with the iOS {sdk} SDK."
            )
        else:
            title = (
                f"UIRequiresFullScreen stops opting the app out of resizing once it is built "
                f"with the iOS {ignored_from} SDK."
            )
        return [
            Finding(
                self.info.id,
                Level.BREAKS,
                "app",
                title,
                detail=f"Deprecated in iPadOS {rule['deprecated_in']}, where windowed modes "
                "already scale such apps instead of showing them full screen. With the iOS "
                f"{ignored_from} SDK, the system resizes the app on iPhone and iPad.",
                evidence=(Evidence("plist", "UIRequiresFullScreen=true", "Info.plist"),),
                fix=FIX,
                source=rule.source,
            )
        ]
