"""Code that uses a required-reason API must say why in a privacy manifest (since May 2024).

Every finding is a note. Apple documents the rule and sends an ITMS-91053 notice, but accepts
apps that break it (studies/appstore-crosscheck), so nothing here is refused today. Each
finding says how strong it is: use seen in an imported symbol and declared nowhere, use that
only another bundle's manifest declares, or use seen only as an Objective-C selector name.
"""

from __future__ import annotations

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios import privacy, unread
from readytoship.ios.model import IosApp

FIX = (
    "Declare the category, with an approved reason, in the app's PrivacyInfo.xcprivacy, "
    "or update the SDK to a version that ships its own manifest."
)


DOC = CheckDoc(
    reads=("Binaries", "Privacy manifests"),
    what="Finds the required-reason APIs (file timestamps, system boot time, disk space, active "
    "keyboards, user defaults) that each binary in the app imports, and checks that a privacy "
    "manifest declares each category.",
    why="Since {ios.privacy.since}, Apple's documentation requires apps whose code uses a "
    "required-reason API to declare it, with an approved reason, in a `PrivacyInfo.xcprivacy`, "
    "and App Store Connect sends an ITMS-91053 notice when it finds undeclared use. In practice "
    "it isn't a refusal: App Store apps were updated in 2026 with no privacy manifest at all "
    "(https://github.com/msr2604/readytoship/blob/main/studies/appstore-crosscheck/README.md), "
    "some of them first released after the rule began, so readytoship reports it as a note, also "
    "with `--new-app`. Declare it anyway; Apple can enforce the rule at any "
    "time.",
    fix="Declare the category and an approved reason in the app's privacy manifest, or update "
    "the SDK that uses the API to a version that ships its own manifest.",
    example="""NOTE: review once

  The app uses user defaults (NSUserDefaults); nothing in the app declares it.  [privacy-manifest]""",
    limitations=(
        "Use is found from imported symbols and selector names, so code that reaches an API "
        "another way, such as `dlsym`, is missed.",
        "In an app downloaded from the App Store the selector names are encrypted, so use that "
        "shows only there (`systemUptime`, for example) can't be seen. A note says so. The "
        "`.ipa` you export for upload isn't encrypted.",
        "Apple's documentation asks each framework to declare its own use, but App Store apps "
        "are accepted when the app's manifest covers it. Per-framework gaps are therefore notes.",
        "Apple doesn't publish how its upload scan works. On the two SDK binaries named in "
        "public rejection emails, every category readytoship reported was also in Apple's email "
        "(3 of 3); Apple found 3 more in the apps' own code.",
    ),
)


class PrivacyManifest:
    info = CheckInfo(
        id="privacy-manifest",
        platform=Platform.IOS,
        title="Required-reason API use is declared",
        rules=("ios.privacy",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.privacy")
        anywhere = app.declared
        findings = []
        for bundle in app.bundles:
            for use in privacy.uses(bundle):
                cat = use.category
                if privacy.covered(use.all, cat, bundle.declared):
                    continue
                evidence = tuple(
                    [Evidence("symbol", s, bundle.label) for s in sorted(use.symbols)]
                    + [Evidence("selector", s, bundle.label) for s in sorted(use.selectors)]
                )
                shown = ", ".join(sorted(use.all)[:3])
                subject = f"{bundle.label}:{cat.short}"
                if use.symbols and not privacy.covered(use.symbols, cat, anywhere):
                    findings.append(
                        Finding(
                            self.info.id,
                            Level.NOTE,
                            subject,
                            title=f"{bundle.label} uses {cat.label} ({shown}); nothing in the app "
                            "declares it.",
                            detail=f"Apple requires declaring {cat.id} since {rule['since']} and "
                            "App Store Connect sends an ITMS-91053 notice, but accepted App Store "
                            "apps ship without the declaration, so it isn't refused today.",
                            evidence=evidence,
                            fix=FIX,
                            source=rule.source,
                        )
                    )
                elif use.symbols:
                    findings.append(
                        Finding(
                            self.info.id,
                            Level.NOTE,
                            subject,
                            title=f"{bundle.label} uses {cat.label} ({shown}); only another "
                            "bundle's manifest declares it.",
                            detail="Apple's documented rule asks each framework and extension to "
                            f"declare its own use ({cat.id}); App Store apps have shipped like "
                            "this.",
                            evidence=evidence,
                            fix="For the strict rule, declare the category in that bundle's own "
                            "PrivacyInfo.xcprivacy.",
                            source=rule.source,
                        )
                    )
                elif not privacy.covered(use.selectors, cat, anywhere):
                    findings.append(
                        Finding(
                            self.info.id,
                            Level.NOTE,
                            subject,
                            title=f"{bundle.label} may use {cat.label} (selector {shown}); "
                            "nothing declares it.",
                            detail="A selector name is weaker evidence than an imported symbol: "
                            "the code may never call it.",
                            evidence=evidence,
                            fix=FIX,
                            source=rule.source,
                        )
                    )
        findings += unread.notes(self.info.id, app, rule.source)
        if not findings:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Every required-reason API the code uses is declared.",
                    source=rule.source,
                )
            ]
        return findings
