"""Google Play refuses new apps and updates below its target API level for the form factor."""

from __future__ import annotations

import calendar
from datetime import date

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
    "**blocker** after it, unless Google grants an extension. A `targetSdkVersion` that is a "
    "preview SDK's codename is a blocker: Google Play doesn't accept builds against a preview "
    "SDK.",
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

        required: int = levels["level"]
        deadline: date = levels["deadline"]
        extension: date | None = levels.get("extension_until")
        who = "" if form.value == "phone" else f" for {form.value} apps"
        if target < required:
            title = f"Targets API {target}; Google Play needs API {required}{who}."
            fix = f"Set targetSdk = {required} and test the behaviour changes of each level."
            # The rule starts on its deadline; an extension runs to its last day, inclusive.
            if (ctx.today > extension) if extension else (ctx.today >= deadline):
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
            # Google gives the month; the day in the rule data is assumed, so the rule counts as
            # passed only once that month is over.
            month_end = next_deadline.replace(
                day=calendar.monthrange(next_deadline.year, next_deadline.month)[1]
            )
            title = (
                f"Targets API {target}; Google Play requires API {next_level}{who} from "
                f"{next_deadline:%B %Y}."
            )
            if ctx.today > month_end:
                return [
                    finding(
                        Level.BLOCKER,
                        title,
                        f"Refused for new apps and updates since {next_deadline:%B %Y}, unless "
                        "Google granted an extension. Check Google Play's page.",
                        f"Set targetSdk = {next_level}.",
                    )
                ]
            return [
                finding(
                    Level.DUE,
                    title,
                    f"Meets today's API {required} rule. Google gave the month, not the day.",
                    f"Set targetSdk = {next_level}.",
                )
            ]
        return [finding(Level.OK, f"Targets API {target}; meets Google Play's rule{who}.")]
