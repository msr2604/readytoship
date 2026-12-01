"""UIRequiresFullScreen is deprecated in iOS 26 and no longer opts an iPad app out of
resizing once it is built with the iOS 27 SDK (TN3192)."""

from __future__ import annotations

from storeready.core import CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp

FIX = (
    "Support any window size on iPad (and all orientations), test resizing, then remove "
    "UIRequiresFullScreen."
)


class IpadMultitasking:
    info = CheckInfo(
        id="ipad-multitasking",
        platform=Platform.IOS,
        title="Works when iPad windows are resized",
        rules=("ios.full_screen",),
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
        _, sdk = app.sdk
        if sdk is not None and sdk >= ignored_from:
            title = (
                "UIRequiresFullScreen no longer keeps this build full screen on iPad: it "
                f"is built with the iOS {sdk} SDK."
            )
        else:
            title = (
                f"UIRequiresFullScreen keeps the app full screen on iPad only until you "
                f"build with the iOS {ignored_from} SDK."
            )
        return [
            Finding(
                self.info.id,
                Level.BREAKS,
                "app",
                title,
                detail=f"Deprecated since iOS {rule['deprecated_in']}; windows can then be "
                "any size.",
                evidence=(Evidence("plist", "UIRequiresFullScreen=true", "Info.plist"),),
                fix=FIX,
                source=rule.source,
            )
        ]
