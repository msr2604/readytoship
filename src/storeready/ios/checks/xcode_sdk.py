"""App Store Connect only accepts builds from the current Xcode and SDK, for a minimum iOS."""

from __future__ import annotations

import re

from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp

DOC = CheckDoc(
    what="Reads `DTXcode`, `DTSDKName` and `MinimumOSVersion` from the built app's Info.plist.",
    why="App Store Connect only accepts uploads built with the current Xcode and SDK, and with "
    "a minimum iOS version it still supports. Older builds are refused at upload.",
    fix="Build with the required Xcode and SDK, and raise the deployment target if needed.",
    example="""[BLOCKER] xcode-sdk: Built with the Xcode, SDK and minimum iOS that uploads need
  - (blocker) App Store Connect will refuse this build: built with Xcode 16; uploads need Xcode 26+.""",
    limitations=("A simulator build is reported as a note: it can't be uploaded anyway.",),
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
        problems = []
        if sdk is None or xcode is None:
            problems.append("the build doesn't record its Xcode or SDK (DTXcode / DTSDKName)")
        else:
            if xcode < rule["min_xcode"]:
                problems.append(
                    f"built with Xcode {xcode}; uploads need Xcode {rule['min_xcode']}+"
                )
            if sdk < rule["min_sdk"]:
                problems.append(
                    f"built with the iOS {sdk} SDK; uploads need iOS {rule['min_sdk']}+"
                )
        if min_os and _version(min_os) < _version(rule["min_os"]):
            problems.append(f"minimum iOS {min_os}; uploads must target iOS {rule['min_os']}+")
        simulator = (
            " This is a simulator build, which can't be uploaded; check an archive or .ipa."
            if app.is_simulator_build
            else ""
        )
        if problems:
            return [
                Finding(
                    self.info.id,
                    Level.BLOCKER if ctx.today >= rule["sdk_since"] else Level.DUE,
                    subject="build",
                    title="App Store Connect will refuse this build: " + "; ".join(problems) + ".",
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
                title=f"Built with Xcode {xcode} and the {platform} {sdk} SDK; minimum iOS "
                f"{min_os}.",
                detail=simulator.strip(),
                evidence=evidence,
                source=rule.source,
            )
        ]


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)) or (0,)
