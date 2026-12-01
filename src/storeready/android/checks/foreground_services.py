"""Foreground services in apps that target API 34+ need a type and the permissions that go with
it, or starting them throws."""

from __future__ import annotations

import re
from collections.abc import Sequence

from storeready.android.model import AndroidApp, Manifest, Service
from storeready.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform, Rule

FOREGROUND_SERVICE = "android.permission.FOREGROUND_SERVICE"
JOB_SERVICE = "android.permission.BIND_JOB_SERVICE"  # a job, never started in the foreground
# Types whose prerequisite can be met outside the manifest; a missing permission is a note.
MET_ELSEWHERE = {"connectedDevice": "a USB permission request", "phoneCall": "the dialer role"}

DOC = CheckDoc(
    since="0.3.0",
    reads=("Manifest",),
    what="For each `<service>` with `android:foregroundServiceType`, checks that the app "
    "requests `FOREGROUND_SERVICE`, the `FOREGROUND_SERVICE_<TYPE>` permission of each type, "
    "and the permission each type depends on (for example `CAMERA` for `camera`). Also notes "
    "the time limit on `dataSync` and `mediaProcessing` services and the Play Console "
    "declaration.",
    why="For apps that target API {android.foreground_services.types_required_from_target} "
    "or higher, `startForeground()` throws a `SecurityException` when a type's permission or "
    "prerequisite is missing, which crashes the app. From API "
    "{android.foreground_services.timeout_from_target}, `dataSync` and `mediaProcessing` "
    "services may run 6 hours a day; one that doesn't stop after `onTimeout()` crashes the "
    "app. Google Play asks for a declaration of each foreground service type in Play Console.",
    fix="Add the missing `<uses-permission>` elements, or remove a type the service doesn't "
    "use. Implement `Service.onTimeout()` for `dataSync` and `mediaProcessing` services.",
    example="""[BREAKS] foreground-services: Foreground services have the permissions their types need
  - (breaks) Tracker (type location) is missing FOREGROUND_SERVICE_LOCATION.
      For apps that target API 34 or higher, starting it in the foreground with this type throws
      a SecurityException.
      Fix: Add <uses-permission android:name="android.permission.FOREGROUND_SERVICE_LOCATION"/>
      to the manifest, or remove the type if the service doesn't use it.""",
    limitations=(
        "Services without `foregroundServiceType` aren't checked: the manifest doesn't say "
        "which services are started in the foreground.",
        "Runtime permissions such as `CAMERA` must also be granted by the user; storeready "
        "checks only that the app requests them.",
        "A missing permission is a note, not a break, when the service comes from a library "
        "(outside the app's package), which may never be started in the foreground, or when "
        "the service has another type with everything it needs, since the app can start it "
        "with that type alone. Job services are skipped.",
    ),
)


def type_permission(service_type: str) -> str:
    """dataSync -> android.permission.FOREGROUND_SERVICE_DATA_SYNC"""
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", service_type).upper()
    return f"{FOREGROUND_SERVICE}_{snake}"


class ForegroundServices:
    info = CheckInfo(
        id="foreground-services",
        platform=Platform.ANDROID,
        title="Foreground services have the permissions their types need",
        rules=("android.foreground_services",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.foreground_services")
        m = app.manifest
        typed = [s for s in m.services if s.foreground_types and s.permission != JOB_SERVICE]
        target = m.target_sdk or 0
        applies: int = rule["types_required_from_target"]
        if not typed:
            return [self._ok("No service declares a foreground service type.", rule.source)]
        if target < applies:
            return [
                self._ok(
                    f"Targets API {target}; foreground service type rules apply from API "
                    f"{applies}.",
                    rule.source,
                )
            ]

        findings: list[Finding] = []
        for service in typed:
            findings += self._missing(service, m, rule)
            findings += self._advice(service, rule, target)
        declared = sorted(
            {t for s in typed for t in s.foreground_types or ()} - set(rule["declaration_exempt"])
        )
        if declared:
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="play-declaration",
                    title="Google Play asks for a declaration of the foreground service types "
                    f"used: {', '.join(declared)}.",
                    detail="Apps that target API 34 or higher declare each type in Play "
                    "Console (App content), with a description, the impact of interrupting "
                    "the task, and a video.",
                    fix="Complete the foreground service declaration in Play Console.",
                    source=rule["declaration_source"],
                )
            )
        return findings

    def _missing(self, s: Service, m: Manifest, r: Rule) -> list[Finding]:
        """Permissions without which startForeground() throws. Breaks only when it must throw:
        a service in the app's own package with no type it can start with. A library's service
        may never be started in the foreground (plugins tell the app to add the permission when
        it does), and a service with a usable type can be started with that type alone (Knit's
        mesh service, connectedDevice|location, passes only connectedDevice on API 34+)."""
        own = s.name.startswith(m.package + ".")
        types = s.foreground_types or ()
        gaps = {t: self._gaps(t, m, r) for t in types}
        # Several types: the app can start the service with only the ones it has everything
        # for (startForeground takes a subset), so gaps in the others are only notes.
        usable = [t for t in types if not gaps[t]]
        crash = Level.BREAKS if own and not usable else Level.NOTE
        needed: list[tuple[str, str, str, Level]] = []  # (id, what is missing, why, level)
        if not m.requests(FOREGROUND_SERVICE):
            fgs = _short(FOREGROUND_SERVICE)
            needed.append(
                (fgs, fgs, "every foreground service", Level.BREAKS if own else Level.NOTE)
            )
        for t in types:
            for key, missing, elsewhere in gaps[t]:
                why = f"type {t}" + (f", unless granted through {elsewhere}" if elsewhere else "")
                needed.append((key, missing, why, Level.NOTE if elsewhere else crash))
        if own and usable and any(gaps.values()):
            note = (
                f" The service also declares {', '.join(usable)}, which has what it needs, so "
                "this matters only if the app starts it with this type."
            )
        elif not own:
            note = (
                " The service comes from a library, so this happens only if the app starts it "
                "in the foreground."
            )
        else:
            note = ""
        return [
            Finding(
                self.info.id,
                level,
                subject=f"{s.name}:{key}",
                title=f"{_short(s.name)} ({why}) is missing {missing}.",
                detail=f"For apps that target API {r['types_required_from_target']} or higher, "
                "starting it in the foreground with this type throws a SecurityException." + note,
                evidence=(
                    Evidence(
                        "manifest",
                        f"foregroundServiceType={'|'.join(s.foreground_types or ())}",
                        s.name,
                    ),
                ),
                fix=f"Add the {missing} permission to the manifest, or remove the type if the "
                "service doesn't use it.",
                source=r.source,
            )
            for key, missing, why, level in needed
        ]

    def _gaps(self, t: str, m: Manifest, r: Rule) -> list[tuple[str, str, str | None]]:
        """What type t lacks: (id, missing permission, where else it can come from)."""
        out: list[tuple[str, str, str | None]] = []
        if t not in r["no_type_permission"]:
            perm = type_permission(t)
            if not m.requests(perm):
                out.append((_short(perm), _short(perm), None))
        options: Sequence[str] = r["prerequisites"].get(t, ())
        if options and not any(m.requests(p) for p in options):
            names = " or ".join(_short(p) for p in options[:4])
            if len(options) > 4:
                names += " or another listed permission"
            out.append((f"{t}:prerequisite", names, MET_ELSEWHERE.get(t)))
        return out

    def _advice(self, s: Service, r: Rule, target: int) -> list[Finding]:
        out = []
        limited = [t for t in s.foreground_types or () if t in r["timeout_types"]]
        if limited and target >= r["timeout_from_target"]:
            out.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject=f"{s.name}:timeout",
                    title=f"{_short(s.name)} ({', '.join(limited)}) may run 6 hours a day.",
                    detail="After 6 hours in 24 the system calls Service.onTimeout(); a "
                    "service that doesn't stop then crashes the app.",
                    fix="Implement onTimeout() and call stopSelf() from it, or move the work to "
                    "WorkManager.",
                    source=r["timeout_source"],
                )
            )
        if "specialUse" in (s.foreground_types or ()) and not s.special_use_subtype:
            out.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject=f"{s.name}:special-use",
                    title=f"{_short(s.name)} (type specialUse) doesn't describe its use.",
                    detail="Google Play reviews the use described in the "
                    "PROPERTY_SPECIAL_USE_FGS_SUBTYPE property.",
                    fix='Add <property android:name="android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE" '
                    'android:value="..."/> to the service, saying what it does.',
                    source=r.source,
                )
            )
        return out

    def _ok(self, title: str, source: str) -> Finding:
        return Finding(self.info.id, Level.OK, subject="app", title=title, source=source)


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1]
