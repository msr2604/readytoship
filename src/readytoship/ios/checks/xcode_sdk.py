"""App Store Connect only accepts builds from the current Xcode and SDK, for a minimum iOS."""

from __future__ import annotations

import re
from typing import Any

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

DOC = CheckDoc(
    reads=("Info.plist",),
    what="Reads `DTXcode`, `DTSDKName` and `MinimumOSVersion` from the built app's Info.plist.",
    why="Since {ios.sdk.sdk_since}, App Store Connect accepts only uploads built with Xcode "
    "{ios.sdk.min_xcode} and the iOS {ios.sdk.min_sdk} SDK or later. Since "
    "{ios.sdk.min_os_since}, it also requires a minimum iOS version of {ios.sdk.min_os} or "
    "later.",
    fix="Build with the required Xcode and SDK, and raise the deployment target if it is lower "
    "than the minimum.",
    example="""[BLOCKER] xcode-sdk: Built with the Xcode, SDK and minimum iOS that uploads need
  - (blocker) Built with Xcode 16; uploads need Xcode 26 or later.
      App Store Connect refuses such uploads since 2026-04-28.
      Fix: Build with Xcode 26 or later.""",
    limitations=("A simulator build is reported as a note, because it can't be uploaded.",),
)


class XcodeSdk:
    info = CheckInfo(
        id="xcode-sdk",
        platform=Platform.IOS,
        title="Built with the Xcode, SDK and minimum iOS that uploads need",
        rules=("ios.sdk",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.sdk")
        platform, sdk = app.sdk
        xcode = app.xcode
        min_os = str(app.info.get("MinimumOSVersion", ""))
        evidence = (
            Evidence("plist", f"DTXcode={app.info.get('DTXcode', '')}", "Info.plist"),
            Evidence("plist", f"DTSDKName={app.info.get('DTSDKName', '')}", "Info.plist"),
            Evidence("plist", f"MinimumOSVersion={min_os}", "Info.plist"),
        )
        sdk_name = _SDK_NAMES.get(platform, platform or "iOS")
        # One finding per problem, each with its own start date, so a baseline can't hide a
        # new reason for refusal behind an old one: (subject, what is wrong, enforced from, fix).
        problems: list[tuple[str, str, Any, str]] = []
        if sdk is None or xcode is None:
            problems.append(
                (
                    "unrecorded",
                    "The build doesn't record its Xcode or SDK (DTXcode / DTSDKName).",
                    rule["sdk_since"],
                    "Build and archive with Xcode, which records both.",
                )
            )
        else:
            if xcode < rule["min_xcode"]:
                problems.append(
                    (
                        "xcode",
                        f"Built with Xcode {xcode}; uploads need Xcode {rule['min_xcode']} or "
                        "later.",
                        rule["sdk_since"],
                        f"Build with Xcode {rule['min_xcode']} or later.",
                    )
                )
            if sdk < rule["min_sdk"]:
                problems.append(
                    (
                        "sdk",
                        f"Built with the {sdk_name} {sdk} SDK; uploads need the "
                        f"{sdk_name} {rule['min_sdk']} SDK or later.",
                        rule["sdk_since"],
                        f"Build with the {sdk_name} {rule['min_sdk']} SDK or later.",
                    )
                )
        # The minimum-iOS rule is for iPhone and iPad apps (or a build that doesn't say).
        is_ios = platform in _IOS or sdk is None
        if is_ios and min_os and _version(min_os) < _version(rule["min_os"]):
            problems.append(
                (
                    "minimum-os",
                    f"Minimum iOS {min_os}; uploads must set iOS {rule['min_os']} or later.",
                    rule["min_os_since"],
                    f"Raise the deployment target to iOS {rule['min_os']} or later.",
                )
            )
        simulator = (
            " This is a simulator build, which can't be uploaded; check an archive or .ipa."
            if app.is_simulator_build
            else ""
        )
        if problems:
            return [
                Finding(
                    self.info.id,
                    Level.BLOCKER if ctx.today >= since else Level.DUE,
                    subject=subject,
                    title=text,
                    detail=(
                        f"App Store Connect refuses such uploads since {since}."
                        if ctx.today >= since
                        else f"App Store Connect refuses such uploads from {since}."
                    )
                    + simulator,
                    evidence=evidence,
                    fix=fix,
                    source=rule.source,
                )
                for subject, text, since, fix in problems
            ]
        return [
            Finding(
                self.info.id,
                Level.NOTE if simulator else Level.OK,
                subject="build",
                title=f"Built with Xcode {xcode} and the {sdk_name} {sdk} SDK; "
                "minimum iOS "
                f"{min_os}.",
                detail=simulator.strip(),
                evidence=evidence,
                source=rule.source,
            )
        ]


_SDK_NAMES = {
    "iphoneos": "iOS",
    "iphonesimulator": "iOS Simulator",
    "watchos": "watchOS",
    "watchsimulator": "watchOS Simulator",
    "appletvos": "tvOS",
    "appletvsimulator": "tvOS Simulator",
    "xros": "visionOS",
    "xrsimulator": "visionOS Simulator",
}
_IOS = {"iphoneos", "iphonesimulator"}


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)) or (0,)
