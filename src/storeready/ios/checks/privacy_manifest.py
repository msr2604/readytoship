"""Code that uses a required-reason API must say why in a privacy manifest (since May 2024).

Blocker when a category is clearly used (an imported symbol) and declared nowhere in the app.
Apple's documented rule asks every bundle to declare its own use, but App Store apps ship
where only the app's manifest covers a framework's use, so per-bundle gaps are notes, as are
uses seen only as an Objective-C selector name. Calibration can promote those notes once
they prove reliable.
"""

from __future__ import annotations

from storeready.core import CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios import privacy
from storeready.ios.model import IosApp

FIX = (
    "Declare the category, with an approved reason, in the app's PrivacyInfo.xcprivacy, "
    "or update the SDK to a version that ships its own manifest."
)


class PrivacyManifest:
    info = CheckInfo(
        id="privacy-manifest",
        platform=Platform.IOS,
        title="Required-reason API use is declared",
        rules=("ios.privacy",),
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
                            Level.BLOCKER,
                            subject,
                            title=f"{bundle.label} uses {cat.label} ({shown}); nothing in the app "
                            "declares it.",
                            detail=f"App Store Connect refuses apps with undeclared use since "
                            f"{rule['since']} ({cat.id}).",
                            evidence=evidence,
                            fix=FIX,
                            source=rule.source,
                            claim="undeclared",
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
                            strong_level=Level.BLOCKER,
                            claim="declared-elsewhere",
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
                            strong_level=Level.BLOCKER,
                            claim="undeclared",
                        )
                    )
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
