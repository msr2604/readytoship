"""Foreground services in apps that target API 34+ need a type and the permissions that go with
it, or starting them throws."""

from __future__ import annotations

import re
from collections.abc import Sequence

from readytoship.android.model import AndroidApp, Manifest, Service
from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    Rule,
)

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
    "the background time limit on `dataSync` and `mediaProcessing` services and the Play "
    "Console declaration of each type.",
    why="For apps that target API {android.foreground_services.types_required_from_target} or "
    "higher, starting a foreground service whose type lacks its permission or prerequisite "
    "throws a `SecurityException`, which crashes the app.\n\n"
    "From API {android.foreground_services.timeout_from_target}, `dataSync` and "
    "`mediaProcessing` services may run 6 hours in 24 while the app is in the background; a "
    "service that doesn't stop after `onTimeout()` crashes the app.\n\n"
    "Google Play asks apps to declare each foreground service type they use in Play Console.",
    fix="Add the missing `<uses-permission>` elements, or remove a type the service doesn't "
    "use. Implement `Service.onTimeout()` for `dataSync` and `mediaProcessing` services.",
    example="""BREAKS: works differently under a new rule; test it

  Tracker (type location) is missing FOREGROUND_SERVICE_LOCATION.  [foreground-services]
    For apps that target API 34 or higher, starting it in the foreground with this type throws
    a SecurityException.
    Fix: Add the FOREGROUND_SERVICE_LOCATION permission to the manifest, or remove the type if
    the service doesn't use it.""",
    limitations=(
        "Services without `foregroundServiceType` aren't checked: the manifest doesn't say "
        "which services are started in the foreground.",
        "Runtime permissions such as `CAMERA` must also be granted by the user; readytoship "
        "checks only that the app requests them.",
        "A missing permission is a note, not a break, when the service comes from a library "
        "(a class outside the app's own namespace), which may never be started in the "
        "foreground, or when the service has another type with everything it needs, since the "
        "app can start it with that type alone. Job services are skipped.",
        "A permission capped with `maxSdkVersion` below the API level Google Play requires "
        "apps to target counts as missing: it isn't granted on current Android versions.",
        "A `foregroundServiceType` value readytoship has no name for (a type newer than its "
        "list) is a note, and its permissions aren't checked.",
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
        rules=("android.foreground_services", "android.target_api"),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.foreground_services")
        m = app.manifest
        applies: int = rule["types_required_from_target"]
        # A target set through a resource reference is judged as if the rules apply.
        target = m.target_or_assumed(max(applies, rule["timeout_from_target"]))
        # A permission counts when it is requested on the Android versions apps must target.
        current: int = ctx.rule("android.target_api")[m.form_factor.value]["level"]
        services = [s for s in m.services if s.permission != JOB_SERVICE]
        typed = [s for s in services if s.foreground_types]
        findings = [self._by_reference(s, rule) for s in services if s.types_by_reference]
        findings += [self._unknown_type(s, rule) for s in services if s.unknown_types]
        if not typed:
            return findings or [
                self._ok("No service declares a foreground service type.", rule.source)
            ]
        if target < applies:
            return findings or [
                self._ok(
                    f"Targets API {target}; foreground service type rules apply from API "
                    f"{applies}.",
                    rule.source,
                )
            ]

        for service in typed:
            findings += self._missing(service, m, rule, target, current)
            findings += self._advice(service, rule, target)
        # One finding per type, so a baseline doesn't hide a type the app adds later.
        for t in sorted({t for s in typed for t in s.foreground_types or ()}):
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject=f"play-declaration:{t}",
                    title=f"Google Play asks for a declaration of foreground service type {t}.",
                    detail="Apps that target API 34 or higher declare each type they use in "
                    "Play Console (App content), with a description, the impact of interrupting "
                    "the task, and a video.",
                    fix="Complete the foreground service declaration in Play Console.",
                    source=rule["declaration_source"],
                )
            )
        return findings

    def _missing(
        self, s: Service, m: Manifest, r: Rule, target: int, current: int
    ) -> list[Finding]:
        """Permissions without which startForeground() throws. Breaks only when it must throw:
        a service in the app's own code with no type it can start with. A library's service
        may never be started in the foreground (plugins tell the app to add the permission when
        it does), and a service with a usable type can be started with that type alone (Knit's
        mesh service, connectedDevice|location, passes only connectedDevice on API 34+)."""
        own = m.is_own_code(s.name)
        types = s.foreground_types or ()
        gaps = {t: self._gaps(t, m, r, target, current) for t in types}
        # Several types: the app can start the service with only the ones it has everything
        # for (startForeground takes a subset), so gaps in the others are only notes.
        usable = [t for t in types if not gaps[t]]
        crash = Level.BREAKS if own and not usable else Level.NOTE
        needed: list[tuple[str, str, str, Level]] = []  # (id, what is missing, why, level)
        if not m.requests(FOREGROUND_SERVICE, current):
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

    def _gaps(
        self, t: str, m: Manifest, r: Rule, target: int, current: int
    ) -> list[tuple[str, str, str | None]]:
        """What type t lacks: (id, missing permission, where else it can come from)."""
        out: list[tuple[str, str, str | None]] = []
        if t not in r["no_type_permission"]:
            perm = type_permission(t)
            if not m.requests(perm, current):
                out.append((_short(perm), _short(perm), None))
        cap = r["prerequisite_max_target"]
        options: Sequence[str] = [
            p for p in r["prerequisites"].get(t, ()) if target <= cap.get(p, target)
        ]
        if options and not any(m.requests(p, current) for p in options):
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
                    title=f"{_short(s.name)} ({', '.join(limited)}) may run 6 hours in 24 while "
                    "the app is in the background.",
                    detail="The limit counts each type separately and resets when the user "
                    "opens the app. At the limit the system calls Service.onTimeout(); a "
                    "service that doesn't stop then crashes the app, and starting another of "
                    "that type throws ForegroundServiceStartNotAllowedException.",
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

    def _by_reference(self, s: Service, r: Rule) -> Finding:
        return Finding(
            self.info.id,
            Level.NOTE,
            subject=f"{s.name}:type-reference",
            title=f"{_short(s.name)} sets foregroundServiceType through a resource reference, "
            "which readytoship doesn't resolve.",
            detail="Its types and their permissions weren't checked.",
            fix="Set foregroundServiceType directly in the manifest.",
            source=r.source,
            tags=(UNCHECKED,),
        )

    def _unknown_type(self, s: Service, r: Rule) -> Finding:
        return Finding(
            self.info.id,
            Level.NOTE,
            subject=f"{s.name}:type-unknown",
            title=f"{_short(s.name)} sets a foregroundServiceType readytoship doesn't know "
            f"(0x{s.unknown_types:x}).",
            detail="It may be a type newer than readytoship's list. The permissions that type "
            "needs weren't checked.",
            evidence=(
                Evidence("manifest", f"foregroundServiceType=0x{s.unknown_types:x}", s.name),
            ),
            fix="Check the type's permissions on Android's foreground service types page.",
            source=r.source,
            tags=(UNCHECKED,),
        )

    def _ok(self, title: str, source: str) -> Finding:
        return Finding(self.info.id, Level.OK, subject="app", title=title, source=source)


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1]
