"""The App Store no longer accepts new apps that contain UIWebView; Apple extended the deadline
for app updates without giving a new date."""

from __future__ import annotations

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

SYMBOL = "_OBJC_CLASS_$_UIWebView"

DOC = CheckDoc(
    reads=("Executables",),
    what="Looks for code that links the `UIWebView` class, in the app and in every framework "
    "and extension inside it, and names the framework it comes from.",
    why="UIWebView was deprecated in iOS 12. Apple stopped accepting new apps that contain it, "
    "and has said app updates that contain it will be refused once a new deadline is set.",
    fix="Move to WKWebView. When the use is in a framework, update the SDK it comes from; most "
    "removed UIWebView in 2020.",
    example="""[BLOCKER] uiwebview: No code uses UIWebView
  - (blocker) Frameworks/OldAds.framework links UIWebView.
      New apps that contain UIWebView aren't accepted by the App Store.""",
    limitations=(
        "Use is found from the imported class symbol; code that looks the class up by name at "
        "run time (NSClassFromString) is not seen.",
        "readytoship can't tell a new app from an update, so it reports what Apple says about "
        "new apps.",
    ),
    since="0.6.0",
)


class UIWebViewUse:
    info = CheckInfo(
        id="uiwebview",
        platform=Platform.IOS,
        title="No code uses UIWebView",
        rules=("ios.uiwebview",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.uiwebview")
        findings = []
        for bundle in app.bundles:
            users = [b for b in bundle.binaries if SYMBOL in b.symbols]
            if not users:
                continue
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER,
                    subject=bundle.label,
                    title=f"{bundle.label} links UIWebView.",
                    detail="New apps that contain UIWebView aren't accepted by the App Store; "
                    "Apple extended the deadline for app updates without a new date.",
                    evidence=tuple(Evidence("symbol", SYMBOL, b.path) for b in users),
                    fix="Move to WKWebView, or update the SDK that brings in this code."
                    if bundle.kind == "framework"
                    else "Move to WKWebView.",
                    source=rule.source,
                )
            )
        if findings:
            return findings
        return [
            Finding(
                self.info.id,
                Level.OK,
                subject="app",
                title="No code links UIWebView.",
                source=rule.source,
            )
        ]
