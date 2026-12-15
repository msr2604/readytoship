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
    example="""DUE: the store will refuse it later

  Frameworks/OldAds.framework links UIWebView: refused for new apps, still accepted in updates until Apple sets a date.  [uiwebview]""",
    limitations=(
        "Use is found from the imported class symbol; code that looks the class up by name at "
        "run time (NSClassFromString) is not seen.",
        "UIWebView used only from a storyboard or nib is not seen.",
        "A build doesn't show whether the app is new, so the finding is due: a new app is refused "
        "today, an update is not, and Apple has set no date for updates. With `--new-app` it is "
        "a blocker.",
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
                    Level.BLOCKER if ctx.new_app else Level.DUE,
                    subject=bundle.label,
                    title=f"{bundle.label} links UIWebView: refused for new apps, still "
                    "accepted in updates until Apple sets a date.",
                    detail="The App Store no longer accepts new apps that contain UIWebView. "
                    "For app updates Apple extended its deadline beyond 2020 and has not "
                    "announced a new one."
                    + ("" if ctx.new_app else " readytoship can't tell a new app from an update."),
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
