"""Google Play refuses new apps and updates below its target API level for the form factor."""

from __future__ import annotations

from datetime import date

from storeready.android.model import AndroidApp
from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    what="Reads `targetSdkVersion` from the manifest and compares it with the level Google Play "
    "requires for the app's form factor: phones and tablets, Wear OS, Android TV or Android "
    "Automotive OS (recognised from `<uses-feature>`).",
    why="Google Play refuses new apps and app updates that target an API level below its "
    "current requirement. The requirement rises every August; developers can ask for a short "
    "extension.",
    fix="Raise `targetSdk` to the required level, then test the behaviour changes of every "
    "level you skipped.",
    example="""[BLOCKER] target-api: Targets the API level Google Play requires
  - (blocker) Targets API 35; Google Play needs API 36.
      Refused for new apps and updates since 2026-08-31 (extensions ended 2026-11-01).
      Fix: Set targetSdk = 36 and test the behaviour changes of each level.""",
    limitations=(
        "Android XR apps are checked against the phone and tablet level: Google's pages don't "
        "say how Play recognises them.",
    ),
)


class TargetApi:
    info = CheckInfo(
        id="target-api",
        platform=Platform.ANDROID,
        title="Targets the API level Google Play requires",
        rules=("android.target_api",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.target_api")
        form = app.manifest.form_factor
        levels = rule[form.value]
        target = app.manifest.target_sdk
        evidence = (Evidence("manifest", f"targetSdkVersion={target}", "AndroidManifest.xml"),)

        def finding(level: Level, title: str, detail: str = "", fix: str = "") -> Finding:
            return Finding(
                self.info.id,
                level,
                subject=form.value,
                title=title,
                detail=detail,
                evidence=evidence,
                fix=fix,
                source=rule.source,
            )

        if target is None:
            return [finding(Level.BLOCKER, "No target SDK in the manifest.")]

        required: int = levels["level"]
        deadline: date = levels["deadline"]
        extension: date | None = levels.get("extension_until")
        who = "" if form.value == "phone" else f" for {form.value} apps"
        if target < required:
            title = f"Targets API {target}; Google Play needs API {required}{who}."
            fix = f"Set targetSdk = {required} and test the behaviour changes of each level."
            if ctx.today >= (extension or deadline):
                ended = f" (extensions ended {extension})" if extension else ""
                return [
                    finding(
                        Level.BLOCKER,
                        title,
                        f"Refused for new apps and updates since {deadline}{ended}.",
                        fix,
                    )
                ]
            when = (
                f"Required since {deadline}; extensions run to {extension}."
                if ctx.today >= deadline
                else f"Required from {deadline}."
            )
            return [finding(Level.DUE, title, when, fix)]

        next_level: int | None = levels.get("next_level")
        next_deadline: date | None = levels.get("next_deadline")
        if next_level and next_deadline and target < next_level:
            if ctx.today >= next_deadline:
                return [
                    finding(
                        Level.DUE,
                        f"Targets API {target}; API {next_level} was expected to be required by "
                        f"{next_deadline}.",
                        "That date was announced as anticipated; check Google Play's page and "
                        "update rules.toml.",
                        f"Set targetSdk = {next_level}.",
                    )
                ]
            return [
                finding(
                    Level.OK,
                    f"Targets API {target}; meets Google Play's API {required} rule{who}.",
                    f"Next: API {next_level}, expected by {next_deadline} (announced as "
                    "anticipated).",
                )
            ]
        return [finding(Level.OK, f"Targets API {target}; meets Google Play's rule{who}.")]
