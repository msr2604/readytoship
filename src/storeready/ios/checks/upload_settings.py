"""Info.plist settings that block, slow down or complicate an App Store submission."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp

_ATS_OVERRIDES = (
    "NSAllowsArbitraryLoadsForMedia",
    "NSAllowsArbitraryLoadsInWebContent",
    "NSAllowsLocalNetworking",
)


DOC = CheckDoc(
    what="Checks three Info.plist settings that affect submission: a launch screen, the export "
    "compliance key `ITSAppUsesNonExemptEncryption`, and a blanket App Transport Security "
    "exception (`NSAllowsArbitraryLoads`).",
    why="A launch screen is required for submission when building with the iOS 27 SDK. Without "
    "the export compliance key, App Store Connect asks its questions on every upload. A blanket "
    "ATS exception needs a justification in App Review.",
    fix="Add a launch storyboard or `UILaunchScreen`; set `ITSAppUsesNonExemptEncryption`; "
    "replace the blanket exception with per-domain exceptions.",
    example="""[NOTE] upload-settings: Info.plist is set up for a smooth submission
  - (note) App Transport Security allows arbitrary loads.
      App Review asks for a justification when NSAllowsArbitraryLoads is YES.""",
    since="0.2.0",
)


class UploadSettings:
    info = CheckInfo(
        id="upload-settings",
        platform=Platform.IOS,
        title="Info.plist is set up for a smooth submission",
        rules=("ios.upload",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.upload")
        info = app.info
        findings = []

        required_from: int = rule["launch_screen_required_from_sdk"]
        if not app.has_setting("UILaunchStoryboardName") and not app.has_setting("UILaunchScreen"):
            _, sdk = app.sdk
            built_late = sdk is not None and sdk >= required_from
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER if built_late else Level.BREAKS,
                    subject="launch-screen",
                    title="No launch screen (UILaunchStoryboardName or UILaunchScreen).",
                    detail=f"Required for App Store submission from iOS {required_from}"
                    + (
                        " and this build uses that SDK."
                        if built_late
                        else "; needed once you build with that SDK."
                    ),
                    evidence=(
                        Evidence(
                            "plist", "no UILaunchStoryboardName / UILaunchScreen", "Info.plist"
                        ),
                    ),
                    fix="Add a launch storyboard or a UILaunchScreen dictionary.",
                    source=rule.source,
                )
            )

        if "ITSAppUsesNonExemptEncryption" not in info:
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="export-compliance",
                    title="ITSAppUsesNonExemptEncryption isn't set.",
                    detail="App Store Connect asks the export compliance questions on every "
                    "upload.",
                    evidence=(Evidence("plist", "no ITSAppUsesNonExemptEncryption", "Info.plist"),),
                    fix="Set ITSAppUsesNonExemptEncryption (NO if the app only uses exempt "
                    "encryption such as HTTPS; YES plus ITSEncryptionExportComplianceCode "
                    "otherwise).",
                    source=rule["encryption_source"],
                )
            )
        elif (
            info.get("ITSAppUsesNonExemptEncryption") is True
            and "ITSEncryptionExportComplianceCode" not in info
        ):
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="export-compliance-code",
                    title="ITSAppUsesNonExemptEncryption is YES without "
                    "ITSEncryptionExportComplianceCode.",
                    evidence=(
                        Evidence("plist", "ITSAppUsesNonExemptEncryption=true", "Info.plist"),
                    ),
                    fix="Add the compliance code App Store Connect gave you.",
                    source=rule["encryption_source"],
                )
            )

        ats: Any = info.get("NSAppTransportSecurity")
        if (
            isinstance(ats, Mapping)
            and ats.get("NSAllowsArbitraryLoads") is True
            and not any(k in ats for k in _ATS_OVERRIDES)
        ):
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="ats-arbitrary-loads",
                    title="App Transport Security allows arbitrary loads.",
                    detail="App Review asks for a justification when NSAllowsArbitraryLoads "
                    "is YES.",
                    evidence=(Evidence("plist", "NSAllowsArbitraryLoads=true", "Info.plist"),),
                    fix="Use HTTPS, or allow only the domains that need it with "
                    "NSExceptionDomains.",
                    source=rule["ats_source"],
                )
            )

        if not findings:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Launch screen, export compliance and ATS settings are in order.",
                    source=rule.source,
                )
            ]
        return findings
