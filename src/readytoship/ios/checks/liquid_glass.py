"""UIDesignRequiresCompatibility keeps the pre-iOS 26 look only for builds against iOS 26."""

from __future__ import annotations

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp, settings

FIX = (
    "Update custom bars, tab bars, sheets and colours for the new design, test them, then "
    "remove UIDesignRequiresCompatibility from each Info.plist that sets it."
)


DOC = CheckDoc(
    reads=("Info.plist",),
    what="Checks whether the app's Info.plist, or that of an App Clip or Watch app inside it, "
    "sets `UIDesignRequiresCompatibility`, which keeps the design from before Liquid Glass "
    "(iOS 26), and which SDK the app was built with.",
    why="Apple ignores the key in apps built with the iOS {ios.liquid_glass.ignored_from_sdk} "
    "SDK or later, so those builds always get the new design.",
    fix=FIX,
    example="""[BREAKS] liquid-glass: Works without UIDesignRequiresCompatibility
  - (breaks) UIDesignRequiresCompatibility (Info.plist) keeps the old look only until you build with the iOS 27 SDK.""",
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
        plists = [("Info.plist", app.info)] + [
            (f"{b.path}/Info.plist", b.info)
            for b in app.bundles
            if b.kind == "nested-app" and b.info
        ]
        setting_it = [
            name
            for name, info in plists
            if any(v is True for v in settings(info, "UIDesignRequiresCompatibility"))
        ]
        if not setting_it:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Uses the current system design (no compatibility key).",
                    source=rule.source,
                )
            ]
        evidence = tuple(
            Evidence("plist", "UIDesignRequiresCompatibility=true", name) for name in setting_it
        )
        _, sdk = app.sdk
        if sdk is not None and sdk >= ignored_from:
            title = (
                f"UIDesignRequiresCompatibility is set ({', '.join(setting_it)}) but ignored: "
                "this build already uses the new design."
            )
        else:
            title = (
                f"UIDesignRequiresCompatibility ({', '.join(setting_it)}) keeps the old look "
                f"only until you build with the iOS {ignored_from} SDK."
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
