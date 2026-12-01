"""Google Play refuses new apps and updates below its target API level for the form factor."""

from __future__ import annotations

from datetime import date

from readytoship.android.model import AndroidApp
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    reads=("Manifest",),
    what="Compares `targetSdkVersion` with the level Google Play requires for the app's form "
    "factor. The form factor comes from `<uses-feature>`: phone and tablet (the default), Wear "
    "OS, Android TV, Android Automotive OS or Android XR.",
    why="Google Play refuses new apps and app updates below the required level. The level rises "
    "each year: API {android.target_api.phone.level} for phones and tablets from "
    "{android.target_api.phone.deadline}, with extensions available until "
    "{android.target_api.phone.extension_until}.",
    fix="Raise `targetSdk` to the required level and test the behaviour changes of each level "
    "you skip.",
    example="""[BLOCKER] target-api: Targets the API level Google Play requires
  - (blocker) Targets API 35; Google Play needs API 36.
      Refused for new apps and updates since 2026-08-31 (extensions ended 2026-11-01).
      Fix: Set targetSdk = 36 and test the behaviour changes of each level.""",
    limitations=(
        "An app counts as an Android XR app when it requires `android.software.xr.api.spatial` "
        "or `android.software.xr.api.openxr`, as apps on the Android XR track do. A phone app "
        "that also runs on XR devices is held to the phone level.",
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

        if target is None and app.manifest.target_sdk_is_reference:
            return [
                finding(
                    Level.NOTE,
                    "targetSdkVersion is set through a resource reference, which readytoship "
                    "doesn't resolve.",
                    f"Check that it resolves to API {levels['level']} or higher.",
                    "Set targetSdkVersion as a number in the build file.",
                )
            ]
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
                        f"Targets API {target}; Google Play requires API {next_level} from "
                        f"{next_deadline:%B %Y}.",
                        "Google gave the month; the day in readytoship's rule data is assumed. "
                        "Check Google Play's page.",
                        f"Set targetSdk = {next_level}.",
                    )
                ]
            return [
                finding(
                    Level.OK,
                    f"Targets API {target}; meets Google Play's API {required} rule{who}.",
                    f"Next: API {next_level} from August {next_deadline.year} (Google gave the "
                    "month, not the day).",
                )
            ]
        return [finding(Level.OK, f"Targets API {target}; meets Google Play's rule{who}.")]
