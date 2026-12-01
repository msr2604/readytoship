"""UIDesignRequiresCompatibility keeps the pre-iOS 26 look only for builds against iOS 26."""

from __future__ import annotations

from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp

FIX = (
    "Update custom bars, tab bars, sheets and colours for the new design, test them, then "
    "remove UIDesignRequiresCompatibility from Info.plist."
)


DOC = CheckDoc(
    what="Checks whether Info.plist sets `UIDesignRequiresCompatibility`, which keeps the "
    "pre-iOS 26 look, and which SDK the app was built with.",
    why="Apple ignores the key in apps built for iOS 27 or later, so those builds always get "
    "the new design.",
    fix="Update custom bars, tab bars, sheets and colours for the new design, test them, then "
    "remove the key.",
    example="""[BREAKS] liquid-glass: Ready for the current system design
  - (breaks) UIDesignRequiresCompatibility keeps the old look only until you build for iOS 27.""",
)


class LiquidGlass:
    info = CheckInfo(
        id="liquid-glass",
        platform=Platform.IOS,
        title="Ready for the current system design",
        rules=("ios.liquid_glass",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.liquid_glass")
        ignored_from: int = rule["ignored_from_sdk"]
        if app.info.get("UIDesignRequiresCompatibility") is not True:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Uses the current system design (no compatibility key).",
                    source=rule.source,
                )
            ]
        evidence = (Evidence("plist", "UIDesignRequiresCompatibility=true", "Info.plist"),)
        _, sdk = app.sdk
        if sdk is not None and sdk >= ignored_from:
            title = (
                "UIDesignRequiresCompatibility is set but ignored: this build already "
                "uses the new design."
            )
        else:
            title = (
                f"UIDesignRequiresCompatibility keeps the old look only until you build "
                f"for iOS {ignored_from}."
            )
        return [
            Finding(
                self.info.id,
                Level.BREAKS,
                "app",
                title,
                detail=f"Apple ignores the key in apps built for iOS {ignored_from}+.",
                evidence=evidence,
                fix=FIX,
                source=rule.source,
            )
        ]
