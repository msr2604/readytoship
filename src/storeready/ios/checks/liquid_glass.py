"""UIDesignRequiresCompatibility keeps the pre-iOS 26 look only for builds against iOS 26."""

from __future__ import annotations

from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp, settings

FIX = (
    "Update custom bars, tab bars, sheets and colours for the new design, test them, then "
    "remove UIDesignRequiresCompatibility from Info.plist."
)


DOC = CheckDoc(
    reads=("Info.plist",),
    what="Checks whether Info.plist sets `UIDesignRequiresCompatibility`, which keeps the "
    "design from before Liquid Glass (iOS 26), and which SDK the app was built with.",
    why="Apple ignores the key in apps built with the iOS {ios.liquid_glass.ignored_from_sdk} "
    "SDK or later, so those builds always get the new design.",
    fix="Update custom bars, tab bars, sheets and colours for the new design, test them, then "
    "remove UIDesignRequiresCompatibility from Info.plist.",
    example="""[BREAKS] liquid-glass: Works without UIDesignRequiresCompatibility
  - (breaks) UIDesignRequiresCompatibility keeps the old look only until you build with the iOS 27 SDK.""",
)


class LiquidGlass:
    info = CheckInfo(
        id="liquid-glass",
        platform=Platform.IOS,
        title="Works without UIDesignRequiresCompatibility",
        rules=("ios.liquid_glass",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.liquid_glass")
        ignored_from: int = rule["ignored_from_sdk"]
        plists = [app.info] + [b.info for b in app.bundles if b.kind == "nested-app" and b.info]
        if not any(
            v is True for info in plists for v in settings(info, "UIDesignRequiresCompatibility")
        ):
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
                f"with the iOS {ignored_from} SDK."
            )
        return [
            Finding(
                self.info.id,
                Level.BREAKS,
                "app",
                title,
                detail=f"Apple ignores the key in apps built with the iOS {ignored_from} SDK or later.",
                evidence=evidence,
                fix=FIX,
                source=rule.source,
            )
        ]
