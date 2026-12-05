"""UIRequiresFullScreen is deprecated in iOS 26 and, once an app is built with the iOS 27 SDK,
no longer opts it out of resizing on iPhone or iPad (TN3192)."""

from __future__ import annotations

import re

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

FIX = (
    "Support any window size (and all orientations), test resizing, then remove "
    "UIRequiresFullScreen."
)


DOC = CheckDoc(
    reads=("Info.plist",),
    what="Checks whether an iPhone or iPad app sets `UIRequiresFullScreen`, including the "
    "`~iphone` and `~ipad` variants, and which SDK it was built with.",
    why="`UIRequiresFullScreen` is deprecated in iOS {ios.full_screen.deprecated_in}, where "
    "iPadOS windowed modes already scale such apps instead of showing them full screen. Before "
    "iOS 27 the key only configured iPad apps. In "
    "apps built with the iOS {ios.full_screen.ignored_from_sdk} SDK it no longer opts the app "
    "out of resizing on iPhone or iPad: the system resizes the app's scene in steps, when a "
    "resize ends. An app that has made its scenes resizable can keep the key for older "
    "versions by setting `UIRequiresFullScreenIgnoredStartingWithVersion`.",
    fix="Support any window size and every orientation, test resizing, then remove the key.",
    example="""[BREAKS] ipad-multitasking: Works when iPhone and iPad windows are resized
  - (breaks) UIRequiresFullScreen stops opting the app out of resizing on iPhone and iPad once it is built with the iOS 27 SDK.""",
    limitations=(
        "An app that runs on iPhone only is reported too: TN3192 says the change applies on "
        "both iOS and iPadOS.",
        "Checked only for iPhone and iPad builds (an `iphoneos` or `iphonesimulator` SDK, or an "
        "unknown one), not for tvOS, visionOS or watchOS.",
    ),
)


class IpadMultitasking:
    info = CheckInfo(
        id="ipad-multitasking",
        platform=Platform.IOS,
        title="Works when iPhone and iPad windows are resized",
        rules=("ios.full_screen",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.full_screen")
        ignored_from: int = rule["ignored_from_sdk"]
        if not app.is_ios_build:  # TN3192 is about iOS and iPadOS
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Not an iPhone or iPad build, so UIRequiresFullScreen doesn't apply.",
                    source=rule.source,
                )
            ]
        # TN3192: from the iOS 27 SDK the key stops opting the app out of resizing "on either
        # platform", so iPhone-only apps count too.
        families = app.info.get("UIDeviceFamily", ())
        names = {1: "iphone", 2: "ipad"}
        devices = (
            [names[f] for f in families if isinstance(f, int) and f in names]
            if is_array(families)
            else []
        )
        devices = devices or ["iphone"]
        full_screen = [d for d in devices if app.setting("UIRequiresFullScreen", d) is True]
        if not full_screen:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Doesn't opt out of resizing (no UIRequiresFullScreen).",
                    source=rule.source,
                )
            ]
        until = app.info.get("UIRequiresFullScreenIgnoredStartingWithVersion")
        version = re.match(r"[0-9]{1,4}", until) if isinstance(until, str) else None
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
        where = " and ".join({"iphone": "iPhone", "ipad": "iPad"}[d] for d in full_screen)
        _, sdk = app.sdk
        if sdk is not None and sdk >= ignored_from:
            title = (
                f"UIRequiresFullScreen no longer opts this build out of resizing on {where}: "
                f"it is built with the iOS {sdk} SDK."
            )
        else:
            title = (
                f"UIRequiresFullScreen stops opting the app out of resizing on {where} once it "
                f"is built with the iOS {ignored_from} SDK."
            )
        return [
            Finding(
                self.info.id,
                Level.BREAKS,
                "app",
                title,
                detail=f"Deprecated in iPadOS {rule['deprecated_in']}, where windowed modes "
                "already scale such apps instead of showing them full screen. With the iOS "
                f"{ignored_from} SDK, the system resizes the app's scene on iPhone and iPad, "
                "in steps when a resize ends.",
                evidence=(Evidence("plist", "UIRequiresFullScreen=true", "Info.plist"),),
                fix=FIX,
                source=rule.source,
            )
        ]
