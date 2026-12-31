"""App Store Connect refuses an upload whose large app icon has an alpha channel
(ITMS-90717), even when every pixel is opaque."""

from __future__ import annotations

from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
)
from readytoship.ios.model import IosApp

DOC = CheckDoc(
    reads=("Info.plist", "Assets.car"),
    what="Finds the app icon set Info.plist names (`CFBundleIconName`) in the compiled asset "
    "catalog, `Assets.car`, and checks whether its 1024-pixel images have an alpha channel. "
    "Dark and tinted variants are left out: they are meant to be transparent.",
    why='App Store Connect refuses such an upload with ITMS-90717: "Invalid large app icon. '
    "The large app icon in the asset catalog can't be transparent or contain an alpha "
    'channel." An alpha channel is enough, even when every pixel is opaque. Icon generators '
    "(flutter_launcher_icons, Tauri, design tools) often export RGBA images.",
    fix="Export the 1024×1024 icon without an alpha channel (in Preview: File > Export, untick "
    "Alpha; or `sips -s format jpeg` then back to PNG), put it back in the icon set and rebuild.",
    example="""BLOCKER: the store refuses it now

  The 1024-pixel app icon has an alpha channel; App Store Connect refuses it (ITMS-90717).  [app-icon]
    Fix: Export the 1024×1024 icon without an alpha channel and rebuild.""",
    limitations=(
        "Apps that give their icons as loose files (`CFBundleIconFiles`, no asset catalog) "
        "aren't checked.",
        "Whether an image has an alpha channel is read from a flag actool writes into "
        "Assets.car; Apple doesn't document the format. The flag matched Apple's `assetutil` "
        "on every 1024-pixel icon in 34 public apps.",
        "Icons made in Icon Composer are compiled differently and may not be found; they are "
        "then reported as not checked.",
    ),
    since="0.9.0",
)

FIX = "Export the 1024×1024 icon without an alpha channel (Preview: File > Export, untick Alpha), put it back in the icon set and rebuild."


class AppIcon:
    info = CheckInfo(
        id="app-icon",
        platform=Platform.IOS,
        title="The large app icon has no alpha channel",
        rules=("ios.app_icon",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.app_icon")
        icon = app.icon
        if icon is None:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Names no app icon set in an asset catalog, so there is no large icon to look at.",
                    source=rule.source,
                )
            ]
        if icon.error:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    "app",
                    "Couldn't read the app icon from Assets.car, so it wasn't checked.",
                    detail=icon.error,
                    tags=(UNCHECKED,),
                    source=rule.source,
                )
            ]
        known = [r for r in icon.large if r.opaque is not None]
        if not known:
            return [
                Finding(
                    self.info.id,
                    Level.NOTE,
                    "app",
                    f"Couldn't tell whether the {icon.names[0]} icon has an alpha channel, so it "
                    "wasn't checked.",
                    detail="Assets.car has no 1024-pixel image in this icon set that says whether "
                    "it has one. Icons made in Icon Composer can look like this.",
                    fix="Look at the 1024×1024 icon yourself: in Preview, Tools > Show Inspector "
                    "lists an alpha channel if it has one.",
                    tags=(UNCHECKED,),
                    source=rule.source,
                )
            ]
        alpha = [r for r in known if not r.opaque]
        if not alpha:
            title = "The 1024-pixel app icon has no alpha channel."
            return [Finding(self.info.id, Level.OK, "app", title, source=rule.source)]
        files = sorted({r.file for r in alpha if r.file})
        return [
            Finding(
                self.info.id,
                Level.BLOCKER,
                "app",
                "The 1024-pixel app icon has an alpha channel; App Store Connect refuses it "
                "(ITMS-90717).",
                detail="Apple refuses the upload even when every pixel is opaque: the image "
                "must have no alpha channel at all.",
                evidence=tuple(
                    Evidence("asset", f"{icon.names[0]}: {f} has an alpha channel", "Assets.car")
                    for f in files[:3]
                ),
                fix=FIX,
                source=rule.source,
            )
        ]
