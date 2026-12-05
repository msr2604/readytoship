"""App Store Connect only accepts builds from the current Xcode and SDK, for a minimum iOS."""

from __future__ import annotations

import calendar
import re
from datetime import date

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

DOC = CheckDoc(
    reads=("Info.plist",),
    what="Reads `DTXcode`, `DTSDKName` and `MinimumOSVersion` from the built app's Info.plist.",
    why="Since {ios.sdk.sdk_since}, App Store Connect accepts only uploads built with Xcode "
    "{ios.sdk.min_xcode} and the iOS {ios.sdk.min_sdk} SDK or later. Since "
    "{ios.sdk.min_os_since}, it also requires a minimum iOS version of {ios.sdk.min_os} or "
    "later. Apple has announced the next step, from {ios.sdk.next_deadline} (Apple gives the "
    "month; the day is assumed): uploads then need version {ios.sdk.next_min_sdk} or later of "
    "their platform's SDK (iOS, tvOS, visionOS or watchOS), and iPhone and iPad apps a minimum "
    "iOS version of {ios.sdk.next_min_os} or later.",
    fix="Build with the required Xcode and SDK, and raise the deployment target if it is lower "
    "than the minimum.\n\n"
    "A build that meets today's rule but not the announced one is **due** until the end of the "
    "announced month and a **blocker** after it.",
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
        next_sdk: int | None = rule.get("next_min_sdk")
        next_os: str | None = rule.get("next_min_os")
        deadline: date | None = rule.get("next_deadline")
        # One finding per problem, each with its own start date, so a baseline can't hide a
        # new reason for refusal behind an old one: (subject, what is wrong, enforced from, fix).
        problems: list[tuple[str, str, date, str]] = []
        # The same for the announced next step, where the build meets today's rule:
        # (subject, what is wrong, the rule it meets today, fix).
        announced: list[tuple[str, str, str, str]] = []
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
            elif next_sdk and deadline and sdk < next_sdk:
                announced.append(
                    (
                        "next-sdk",
                        f"Built with the {sdk_name} {sdk} SDK; uploads need the {sdk_name} "
                        f"{next_sdk} SDK or later from {deadline:%B %Y}.",
                        f"{sdk_name} {rule['min_sdk']} SDK",
                        f"Build with the {sdk_name} {next_sdk} SDK or later.",
                    )
                )
        # The minimum-iOS rules are for iPhone and iPad apps (or a build that doesn't say).
        version = _version(min_os)
        if app.is_ios_build and version is not None:
            if version < _required(rule["min_os"]):
                problems.append(
                    (
                        "minimum-os",
                        f"Minimum iOS {min_os}; uploads must set iOS {rule['min_os']} or later.",
                        rule["min_os_since"],
                        f"Raise the deployment target to iOS {rule['min_os']} or later.",
                    )
                )
            elif next_os and deadline and version < _required(next_os):
                announced.append(
                    (
                        "next-minimum-os",
                        f"Minimum iOS {min_os}; uploads must set iOS {next_os} or later from "
                        f"{deadline:%B %Y}.",
                        f"iOS {rule['min_os']}",
                        f"Raise the deployment target to iOS {next_os} or later.",
                    )
                )
        simulator = (
            " This is a simulator build, which can't be uploaded; check an archive or .ipa."
            if app.is_simulator_build
            else ""
        )
        findings = [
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
        if announced and deadline:
            # Apple gives the month; the day in the rule data is assumed, so the rule counts as
            # in force only once that month is over.
            month_end = deadline.replace(day=calendar.monthrange(deadline.year, deadline.month)[1])
            findings += [
                Finding(
                    self.info.id,
                    Level.BLOCKER if ctx.today > month_end else Level.DUE,
                    subject=subject,
                    title=text,
                    detail=(
                        f"App Store Connect refuses such uploads since {deadline:%B %Y}."
                        if ctx.today > month_end
                        else f"Meets today's {meets} rule. Apple gave the month, not the day."
                    )
                    + simulator,
                    evidence=evidence,
                    fix=fix,
                    source=rule["next_source"],
                )
                for subject, text, meets, fix in announced
            ]
        if findings:
            return findings
        # MinimumOSVersion is the version of the platform the build is for.
        os_name = sdk_name.removesuffix(" Simulator")
        minimum = (
            f"minimum {os_name} {min_os}"
            if version is not None
            else f"no minimum {os_name} version recorded (MinimumOSVersion)"
        )
        return [
            Finding(
                self.info.id,
                Level.NOTE if simulator else Level.OK,
                subject="build",
                title=f"Built with Xcode {xcode} and the {sdk_name} {sdk} SDK; {minimum}.",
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
# A version such as "15.0": ASCII digits only, and few enough of them for int().
_VERSION = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}")


def _version(text: str) -> tuple[int, ...] | None:
    """(15, 0, 0, 0) from "15.0", so that "15" and "15.0" compare equal; None when the text
    isn't a version."""
    if not _VERSION.fullmatch(text):
        return None
    parts = [int(p) for p in text.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def _required(text: str) -> tuple[int, ...]:
    """A version from the rule data."""
    version = _version(text)
    if version is None:
        raise ValueError(f"rules.toml [ios.sdk]: {text!r} is not a version")
    return version
