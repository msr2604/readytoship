"""App Store Connect only accepts builds from the current Xcode and SDK, for a minimum iOS."""

from __future__ import annotations

import re
from typing import Any

from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp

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
  - (blocker) App Store Connect will refuse this build: built with Xcode 16; uploads need Xcode 26+.""",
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
        # Each problem has its own start date: (what is wrong, enforced from).
        problems: list[tuple[str, Any]] = []
        if sdk is None or xcode is None:
            problems.append(
                (
                    "the build doesn't record its Xcode or SDK (DTXcode / DTSDKName)",
                    rule["sdk_since"],
                )
            )
        else:
            if xcode < rule["min_xcode"]:
                problems.append(
                    (
                        f"built with Xcode {xcode}; uploads need Xcode {rule['min_xcode']}+",
                        rule["sdk_since"],
                    )
                )
            if sdk < rule["min_sdk"]:
                problems.append(
                    (
                        f"built with the iOS {sdk} SDK; uploads need iOS {rule['min_sdk']}+",
                        rule["sdk_since"],
                    )
                )
        # The minimum-iOS rule is for iPhone and iPad apps, not watchOS or tvOS builds.
        is_ios = platform in _SDK_NAMES
        if is_ios and min_os and _version(min_os) < _version(rule["min_os"]):
            problems.append(
                (
                    f"minimum iOS {min_os}; uploads must target iOS {rule['min_os']}+",
                    rule["min_os_since"],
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
                    Level.BLOCKER
                    if any(ctx.today >= since for _, since in problems)
                    else Level.DUE,
                    subject="build",
                    title="App Store Connect will refuse this build: "
                    + "; ".join(text for text, _ in problems)
                    + ".",
                    detail=f"Xcode/SDK rule since {rule['sdk_since']}; iOS {rule['min_os']} "
                    f"minimum since {rule['min_os_since']}.{simulator}",
                    evidence=evidence,
                    fix=f"Build with Xcode {rule['min_xcode']}+ and a deployment target of iOS "
                    f"{rule['min_os']}+.",
                    source=rule.source,
                )
            ]
        return [
            Finding(
                self.info.id,
                Level.NOTE if simulator else Level.OK,
                subject="build",
                title=f"Built with Xcode {xcode} and the {_SDK_NAMES.get(platform, platform)} {sdk} SDK; "
                "minimum iOS "
                f"{min_os}.",
                detail=simulator.strip(),
                evidence=evidence,
                source=rule.source,
            )
        ]


_SDK_NAMES = {"iphoneos": "iOS", "iphonesimulator": "iOS Simulator"}


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)) or (0,)
