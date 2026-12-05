"""Code that uses a required-reason API must say why in a privacy manifest (since May 2024).

Blocker when a category is clearly used (an imported symbol) and declared nowhere in the app.
Apple's documented rule asks every bundle to declare its own use, but App Store apps ship
where only the app's manifest covers a framework's use, so per-bundle gaps are notes, as are
uses seen only as an Objective-C selector name. Calibration can promote those notes once
they prove reliable.
"""

from __future__ import annotations

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios import privacy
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
    "so readytoship reports it as a note. Declare it anyway; Apple can enforce the rule at any "
    "time.",
    fix="Declare the category and an approved reason in the app's privacy manifest, or update "
    "the SDK that uses the API to a version that ships its own manifest.",
    example="""[NOTE] privacy-manifest: Required-reason API use is declared
  - (note) the app uses user defaults (NSUserDefaults); nothing in the app declares it.""",
    limitations=(
        "Use is found from imported symbols and selector names, so code that reaches an API "
        "another way, such as `dlsym`, is missed.",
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
                            "declare its own use; App Store apps have shipped like this.",
                            evidence=evidence,
                            fix=f"For the strict rule, add {cat.id} to a PrivacyInfo.xcprivacy "
                            f"in {bundle.label}.",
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
        findings += _unreadable(self.info.id, app, rule.source)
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


def _unreadable(check: str, app: IosApp, source: str) -> list[Finding]:
    return [
        Finding(
            check,
            Level.NOTE,
            subject=f"{b.path}:unreadable",
            title=f"Couldn't read {b.unread}; the APIs it uses weren't checked.",
            detail=f"The Mach-O file is malformed or of an unknown kind ({b.error}).",
            source=source,
        )
        for b in app.unreadable
    ]
