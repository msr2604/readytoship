"""A component with an intent filter must set android:exported in apps that target API 31+."""

from __future__ import annotations

from readytoship.android.model import AndroidApp
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    reads=("Manifest",),
    what="Looks for activities, activity aliases, services and broadcast receivers that have an "
    "`<intent-filter>` but no `android:exported`, including those that libraries add to the "
    "merged manifest.",
    why="Android can't install such an app on Android 12 (API level "
    "{android.exported.applies_from_target}) or higher when it targets that level. Google Play "
    "requires a higher target, so no phone with a current Android version could install it.",
    fix='Set `android:exported="true"` on a launcher activity or a component other apps start, '
    'and `"false"` on the rest. For a component from a library, update the library, or declare '
    'the component in your own manifest with the attribute and `tools:node="merge"`.',
    example="""[BLOCKER] exported-components: Components with intent filters set android:exported
  - (blocker) <receiver> com.acme.push.BootReceiver has an intent filter but doesn't set android:exported.
      Apps that target API 31 or higher can't be installed on Android 12 and later like this.""",
    limitations=(
        "Android Gradle Plugin 7.0 and newer stop such a build, so this mostly finds apps built "
        "with other tools or repackaged after the build.",
        "The check says the attribute is missing. Whether a component should be exported is a "
        "security decision it can't make.",
    ),
    since="0.7.0",
)


class ExportedComponents:
    info = CheckInfo(
        id="exported-components",
        platform=Platform.ANDROID,
        title="Components with intent filters set android:exported",
        rules=("android.exported",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.exported")
        applies: int = rule["applies_from_target"]
        m = app.manifest
        found = m.unexported if m.target_or_assumed(applies) >= applies else ()
        if not found:
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    "Every component with an intent filter sets android:exported."
                    if not m.unexported
                    else f"Doesn't apply: the app targets an API level below {applies}.",
                    source=rule.source,
                )
            ]
        kinds: dict[str, list[str]] = {}  # one name can be declared twice, or as two kinds
        for c in found:
            kinds.setdefault(c.name, []).append(f"<{c.kind}>")
        return [
            Finding(
                self.info.id,
                Level.BLOCKER,
                subject=name,
                title=f"{' and '.join(dict.fromkeys(tags))} {name} has an intent filter but "
                "doesn't set android:exported.",
                detail=f"Apps that target API {applies} or higher can't be installed on Android 12 "
                "and later like this.",
                evidence=tuple(
                    Evidence("manifest", f"{tag} without android:exported", name)
                    for tag in dict.fromkeys(tags)
                ),
                fix='Set android:exported="true" if other apps or the launcher start it, and '
                '"false" if not.'
                if m.is_own_code(name)
                else "It comes from a library: update the library, or declare the component in "
                "your manifest with android:exported set.",
                source=rule.source,
            )
            for name, tags in kinds.items()
        ]
