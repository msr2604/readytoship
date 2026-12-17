"""Google Play treats an app that requires android.hardware.type.watch as a Wear OS app, which
must go on a dedicated Wear OS track; a phone app that declares the feature by mistake is
refused on the phone track."""

from __future__ import annotations

from readytoship.android.model import AndroidApp, FormFactor
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

WATCH = "android.hardware.type.watch"

DOC = CheckDoc(
    reads=("Manifest",),
    what='Looks for `<uses-feature android:name="android.hardware.type.watch">` (not marked '
    '`required="false"`) and, when it is there, for what a Wear OS app also declares inside '
    "`<application>`: the `com.google.android.wearable.standalone` `<meta-data>`, or a "
    "`<uses-library>` of the Wear SDK (`com.google.android.wearable`, `wear-sdk`).",
    why="The watch feature is what makes Google Play treat a build as a Wear OS app. Wear OS "
    "releases must use a dedicated Wear OS track, so a phone app that declares the feature "
    "(often copied from a template or added by a library's manifest) is refused on the phone "
    'track: "Remove your Wear OS bundle and create a dedicated Wear OS track". Google also '
    "requires every watch app to declare whether it is standalone, so a build with the watch "
    "feature and none of the Wear OS declarations is most likely a phone app. It is a "
    "**blocker**: either it is a phone app, which the phone track refuses, or a Wear OS app "
    "missing the standalone setting Google requires.",
    fix="If this is a phone app, remove the `android.hardware.type.watch` `<uses-feature>` (find "
    "where it comes from in the merged manifest: Android Studio's Merged Manifest tab). If it "
    "is a Wear OS app, add the `com.google.android.wearable.standalone` `<meta-data>` inside "
    "`<application>` and publish it on the Wear OS track.",
    example="""BLOCKER: the store refuses it now

  Declares the watch feature, so Google Play treats it as a Wear OS app, but nothing else in
  the manifest is for Wear OS.  [wear-feature]
    Fix: If this is a phone app, remove the android.hardware.type.watch <uses-feature>.""",
    limitations=(
        "A Wear OS app that declares neither the standalone setting nor a Wear SDK library is "
        "reported too; Google requires the standalone setting of watch apps, so the fix is "
        "the same.",
        "Wear OS libraries in the code (androidx.wear) are not looked at; only the manifest is.",
        "A watch feature whose `android:required` is set through a resource reference "
        "readytoship can't resolve doesn't count (the target-api check notes it).",
    ),
    since="0.8.0",
)


class WearFeature:
    info = CheckInfo(
        id="wear-feature",
        platform=Platform.ANDROID,
        title="Only Wear OS apps declare the watch feature",
        rules=("android.wear_feature",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.wear_feature")
        m = app.manifest
        if m.form_factor is not FormFactor.WEAR:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title="Doesn't require the watch feature, so Google Play doesn't treat it "
                    "as a Wear OS app.",
                    source=rule.source,
                )
            ]
        feature = Evidence("manifest", f"uses-feature {WATCH}", "AndroidManifest.xml")
        if m.wear_markers:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    subject="app",
                    title="A Wear OS app: declares the watch feature and "
                    + ", ".join(m.wear_markers)
                    + ".",
                    evidence=(feature,),
                    source=rule.source,
                )
            ]
        launcher = [a.name for a in m.activities if a.is_launcher]
        evidence = (feature,) + tuple(
            Evidence("manifest", f"launcher activity {name}", "AndroidManifest.xml")
            for name in launcher[:1]
        )
        return [
            Finding(
                self.info.id,
                Level.BLOCKER,
                subject="app",
                title="Declares the watch feature, so Google Play treats it as a Wear OS app, "
                "but nothing else in the manifest is for Wear OS.",
                detail="Wear OS releases must use a dedicated Wear OS track; Google Play "
                "refuses this build on the phone track. A Wear OS app must also declare "
                "whether it is standalone (com.google.android.wearable.standalone), which "
                "this one doesn't.",
                evidence=evidence,
                fix=f"If this is a phone app, remove the {WATCH} <uses-feature> (check the "
                "merged manifest for the library that adds it). If it is a Wear OS app, add "
                'the com.google.android.wearable.standalone <meta-data android:value="true|'
                'false"> and publish on the Wear OS track.',
                source=rule["track_source"],
            )
        ]
