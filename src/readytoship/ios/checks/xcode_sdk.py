"""App Store Connect only accepts builds from the current Xcode and SDK, for a minimum iOS."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from readytoship.core import (
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    Rule,
    in_force,
)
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
    "announced month and a **blocker** after it.\n\n"
    "With `--as-of` a past day, the build is judged by the Xcode and SDK rule in force on that "
    "day (back to Xcode 13 in 2022), and a later rule only once Apple had announced it.",
    example="""BLOCKER: the store refuses it now

  Built with Xcode 16; uploads need Xcode 26 or later.  [xcode-sdk]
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
        base = _DEVICE_PLATFORMS.get(platform, platform)
        sdk_now, sdk_next = in_force(_sdk_steps(rule), ctx.today, "since")
        os_now, os_next = in_force(_os_steps(rule), ctx.today, "since")
        # One finding per problem, each with its own start date, so a baseline can't hide a
        # new reason for refusal behind an old one. A step in force is a blocker; the next one
        # known on the day is due.
        problems: list[_Problem] = []
        if sdk is None or xcode is None:
            step = sdk_now or sdk_next
            if step is not None:
                problems.append(
                    _Problem(
                        "unrecorded",
                        "The build doesn't record its Xcode or SDK (DTXcode / DTSDKName).",
                        step,
                        "Build and archive with Xcode, which records both.",
                        step is sdk_now,
                    )
                )
        else:
            for step in (sdk_now, sdk_next):
                if step is None:
                    continue
                active = step is sdk_now
                prefix = "next-" if step.get("next") else ""
                since = _when(step)
                after = f" from {since}" if step.get("month_only") else ""
                want_xcode: int | None = step.get("min_xcode")
                if (
                    want_xcode
                    and xcode < want_xcode
                    and not any(p.subject.endswith("xcode") for p in problems)
                ):
                    problems.append(
                        _Problem(
                            f"{prefix}xcode",
                            f"Built with Xcode {xcode}; uploads need Xcode {want_xcode} or "
                            f"later{after}.",
                            step,
                            f"Build with Xcode {want_xcode} or later.",
                            active,
                        )
                    )
                want_sdk = _min_sdk(step, base)
                if (
                    want_sdk
                    and sdk < want_sdk
                    and not any(p.subject.endswith("sdk") for p in problems)
                ):
                    problems.append(
                        _Problem(
                            f"{prefix}sdk",
                            f"Built with the {sdk_name} {sdk} SDK; uploads need the "
                            f"{sdk_name} {want_sdk} SDK or later{after}.",
                            step,
                            f"Build with the {sdk_name} {want_sdk} SDK or later.",
                            active,
                        )
                    )
        # The minimum-iOS rules are for iPhone and iPad apps (or a build that doesn't say).
        version = _version(min_os)
        if app.is_ios_build and version is not None:
            for step in (os_now, os_next):
                if step is None or version >= _required(step["min_os"]):
                    continue
                prefix = "next-" if step.get("next") else ""
                after = f" from {_when(step)}" if step.get("month_only") else ""
                problems.append(
                    _Problem(
                        f"{prefix}minimum-os",
                        f"Minimum iOS {min_os}; uploads must set iOS {step['min_os']} or "
                        f"later{after}.",
                        step,
                        f"Raise the deployment target to iOS {step['min_os']} or later.",
                        step is os_now,
                    )
                )
                break  # below today's minimum is today's blocker only, not also the next rule
        simulator = (
            " This is a simulator build, which can't be uploaded; check an archive or .ipa."
            if app.is_simulator_build
            else ""
        )
        meets = f"{sdk_name} {sdk_now['min_sdk']} SDK" if sdk_now else ""
        findings = []
        for p in problems:
            since = _when(p.step)
            if p.active:
                detail = f"App Store Connect refuses such uploads since {since}."
            elif p.step.get("month_only"):
                today_rule = (
                    meets if p.subject.endswith("sdk") or not os_now else f"iOS {os_now['min_os']}"
                )
                detail = (
                    f"Meets today's {today_rule} rule. Apple gave the month, not the day."
                    if today_rule
                    else "Apple gave the month, not the day."
                )
            else:
                detail = f"App Store Connect refuses such uploads from {since}."
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER if p.active else Level.DUE,
                    subject=p.subject,
                    title=p.text,
                    detail=detail + simulator,
                    evidence=evidence,
                    fix=p.fix,
                    source=p.step.get("source", rule.source),
                )
            )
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


@dataclass(frozen=True)
class _Problem:
    subject: str
    text: str
    step: Mapping[str, Any]  # the rule step the build fails
    fix: str
    active: bool  # the step is in force on the day judged


def _sdk_steps(rule: Rule) -> list[Mapping[str, Any]]:
    """The SDK and Xcode rules over time, oldest first: the history, today's rule and the
    announced next one (Apple gave its month; it names no Xcode, so today's Xcode carries on)."""
    steps: list[Mapping[str, Any]] = [
        *rule.get("history", ()),
        {
            "since": rule["sdk_since"],
            "min_xcode": rule["min_xcode"],
            "min_sdk": rule["min_sdk"],
            "announced": rule.get("sdk_announced", date.min),
            "source": rule.source,
        },
    ]
    if rule.get("next_min_sdk") and rule.get("next_deadline"):
        steps.append(
            {
                "since": rule["next_deadline"],
                "min_xcode": rule["min_xcode"],
                "min_sdk": rule["next_min_sdk"],
                "announced": rule.get("next_announced", date.min),
                "source": rule["next_source"],
                "month_only": True,
                "next": True,
            }
        )
    return steps


def _os_steps(rule: Rule) -> list[Mapping[str, Any]]:
    """The minimum-iOS rules over time: today's and the announced next one."""
    steps: list[Mapping[str, Any]] = [
        {
            "since": rule["min_os_since"],
            "min_os": rule["min_os"],
            "announced": rule.get("min_os_announced", date.min),
            "source": rule.source,
        }
    ]
    if rule.get("next_min_os") and rule.get("next_deadline"):
        steps.append(
            {
                "since": rule["next_deadline"],
                "min_os": rule["next_min_os"],
                "announced": rule.get("next_announced", date.min),
                "source": rule["next_source"],
                "month_only": True,
                "next": True,
            }
        )
    return steps


def _when(step: Mapping[str, Any]) -> str:
    day: date = step["since"]
    return f"{day:%B %Y}" if step.get("month_only") else str(day)


def _min_sdk(step: Mapping[str, Any], platform: str) -> int | None:
    """The SDK a step requires for the platform. Before 2026 watchOS and visionOS had their own
    numbers (`other_sdks`); a platform the step leaves out had no rule then."""
    others: Mapping[str, int] | None = step.get("other_sdks")
    if others is None or platform in ("iphoneos", "appletvos"):
        return int(step["min_sdk"])
    return others.get(platform)


# The device platform of each SDK name, simulators included.
_DEVICE_PLATFORMS = {
    "iphonesimulator": "iphoneos",
    "watchsimulator": "watchos",
    "appletvsimulator": "appletvos",
    "xrsimulator": "xros",
}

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
