"""Google Play refuses new apps and updates below its target API level for the form factor."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from readytoship.android.model import AndroidApp
from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    in_force,
)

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
    "you skip.\n\n"
    "When Google has announced the next level, an app below it is **due** until the end of the "
    "announced month (Google gives the month; the day in the rule data is assumed) and a "
    "**blocker** after it. During Google's extension period it stays a blocker that names the "
    "extension: apps without one are refused from the deadline. A `targetSdkVersion` that is a "
    "preview SDK's codename is a blocker: Google Play doesn't accept builds against a preview "
    "SDK.\n\n"
    "With `--as-of` a past day, the build is judged by the level in force on that day (back to "
    "API 31 in 2022 for phones), from the rule data's history of Google Play's page.",
    example="""BLOCKER: the store refuses it now

  Targets API 35; Google Play needs API 36.  [target-api]
    Refused for new apps and updates since 2026-08-31 (extensions ended 2026-11-01).
    Fix: Set targetSdk = 36 and test the behaviour changes of each level.""",
    limitations=(
        "Apps that are permanently private to one organization are exempt from Google Play's "
        "rule, which a build can't show. Accept the finding with a baseline.",
        "An app counts as an Android XR app when it requires `android.software.xr.api.spatial` "
        "or `android.software.xr.api.openxr`, as apps on the Android XR track do. A phone app "
        "that also runs on XR devices is held to the phone level.",
        "A form factor's `<uses-feature>` whose `android:required` is set through a resource "
        "reference readytoship can't resolve doesn't count: the app is held to the phone "
        "level, and a note says so.",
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
        findings = self._level(app, ctx)
        if "required" in app.manifest.by_reference:
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="form-factor",
                    title="A form factor's <uses-feature> sets android:required through a "
                    "resource reference, which readytoship couldn't resolve.",
                    detail="The app is judged as a phone app, whose level is the highest. If "
                    "the feature is required, the level of that form factor applies instead.",
                    fix="Set android:required to true or false in the manifest.",
                    source=ctx.rule("android.target_api").source,
                    tags=(UNCHECKED,),
                )
            )
        return findings

    def _level(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.target_api")
        form = app.manifest.form_factor
        levels = rule[form.value]
        target = app.manifest.target_sdk
        evidence = (Evidence("manifest", f"targetSdkVersion={target}", "AndroidManifest.xml"),)

        def finding(
            level: Level, title: str, detail: str = "", fix: str = "", tags: tuple[str, ...] = ()
        ) -> Finding:
            return Finding(
                self.info.id,
                level,
                subject=form.value,
                title=title,
                detail=detail,
                evidence=evidence,
                fix=fix,
                source=rule.source,
                tags=tags,
            )

        if target is None and app.manifest.target_sdk_is_reference:
            return [
                finding(
                    Level.NOTE,
                    "targetSdkVersion is set through a resource reference, which readytoship "
                    "doesn't resolve.",
                    f"Check that it resolves to API {levels['level']} or higher.",
                    "Set targetSdkVersion as a number in the build file.",
                    tags=(UNCHECKED,),
                )
            ]
        codename = app.manifest.target_sdk_codename
        if codename is not None:
            return [
                Finding(
                    self.info.id,
                    Level.BLOCKER,
                    subject=form.value,
                    title=f'Targets the preview SDK "{codename}"; Google Play doesn\'t accept '
                    "apps built against a preview SDK.",
                    detail="A codename instead of a number means the app was built with a "
                    "preview (beta) SDK.",
                    evidence=(
                        Evidence("manifest", f"targetSdkVersion={codename}", "AndroidManifest.xml"),
                    ),
                    fix=f"Build against a released SDK and set targetSdk = {levels['level']} or "
                    "higher.",
                    source=rule.source,
                )
            ]
        if target is None:
            return [finding(Level.BLOCKER, "No target SDK in the manifest.")]

        # The levels in force over time, oldest first, so that --as-of judges the build by the
        # rule of that day. Google gives only the month of the announced next level, so that
        # one counts as passed once the month is over.
        steps: list[Mapping[str, Any]] = [*levels.get("history", ()), levels]
        if levels.get("next_level") and levels.get("next_deadline"):
            steps.append(
                {"level": levels["next_level"], "deadline": levels["next_deadline"],
                 "month_only": True}
            )  # fmt: skip
        current, upcoming = in_force(steps, ctx.today, "deadline")
        who = "" if form.value == "phone" else f" for {form.value} apps"

        def when(step: Mapping[str, Any]) -> str:
            day: date = step["deadline"]
            return f"{day:%B %Y}" if step.get("month_only") else str(day)

        if current is not None and target < current["level"]:
            required: int = current["level"]
            deadline: date = current["deadline"]
            extension: date | None = current.get("extension_until")
            title = f"Targets API {target}; Google Play needs API {required}{who}."
            fix = f"Set targetSdk = {required} and test the behaviour changes of each level."
            if current.get("month_only"):
                return [
                    finding(
                        Level.BLOCKER,
                        f"Targets API {target}; Google Play requires API {required}{who} from "
                        f"{when(current)}.",
                        f"Refused for new apps and updates since {when(current)}, unless "
                        "Google granted an extension. Check Google Play's page.",
                        f"Set targetSdk = {required}.",
                    )
                ]
            # Past the deadline the store refuses the build unless the developer asked for an
            # extension, which a build can't show. Refused apps in the recall study had none.
            if extension is None:
                detail = f"Refused for new apps and updates since {deadline}."
            elif ctx.today > extension:
                detail = f"Refused for new apps and updates since {deadline} (extensions ended {extension})."
            else:
                detail = (
                    f"Refused for new apps and updates since {deadline}, unless you asked Google "
                    f"for an extension (they run to {extension})."
                )
            return [finding(Level.BLOCKER, title, detail, fix)]

        if upcoming is not None and target < upcoming["level"]:
            next_level: int = upcoming["level"]
            meets = (
                f"Meets the API {current['level']} rule in force on {ctx.today}."
                if current is not None
                else ""
            )
            if upcoming.get("month_only"):
                return [
                    finding(
                        Level.DUE,
                        f"Targets API {target}; Google Play requires API {next_level}{who} from "
                        f"{when(upcoming)}.",
                        f"{meets} Google gave the month, not the day.".strip(),
                        f"Set targetSdk = {next_level}.",
                    )
                ]
            return [
                finding(
                    Level.DUE,
                    f"Targets API {target}; Google Play needs API {next_level}{who}.",
                    f"Required from {when(upcoming)}. {meets}".strip(),
                    f"Set targetSdk = {next_level} and test the behaviour changes of each level.",
                )
            ]
        return [finding(Level.OK, f"Targets API {target}; meets Google Play's rule{who}.")]
