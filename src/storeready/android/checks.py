"""The Android rule checks. Each takes the APK, the rule data and a date."""

from __future__ import annotations

from datetime import date
from typing import Any

from storeready.android import elf
from storeready.android.apk import Apk, NativeLib
from storeready.finding import Finding, Level


def run_all(apk: Apk, rules: dict[str, Any], today: date) -> list[Finding]:
    android = rules["android"]
    return [
        target_api(apk, android["target_api"], today),
        page_size(apk, android["page_size"], today),
        large_screen(apk, android["large_screen"]),
    ]


def target_api(apk: Apk, rule: dict[str, Any], today: date) -> Finding:
    check = "target-api"
    target = apk.manifest.target_sdk
    level: int = rule["level"]
    deadline: date = rule["deadline"]
    extension: date = rule["extension_until"]
    source: str = rule["source"]

    if target is None:
        return Finding(check, Level.BLOCKER, "No target SDK found in the manifest.", source=source)
    if target < level:
        title = f"Targets API {target}; Google Play needs API {level}."
        if today >= extension:
            return Finding(
                check,
                Level.BLOCKER,
                title,
                detail=f"New apps and updates below API {level} have been refused since "
                f"{deadline} (extensions ended {extension}).",
                fix=f"Set targetSdk = {level} and test the behaviour changes of each level "
                "you skip.",
                source=source,
            )
        if today >= deadline:
            return Finding(
                check,
                Level.DUE,
                title,
                detail=f"Required since {deadline}; only apps with an extension can update "
                f"until {extension}.",
                fix=f"Set targetSdk = {level}.",
                source=source,
            )
        return Finding(
            check,
            Level.DUE,
            title,
            detail=f"Required for new apps and updates from {deadline}.",
            fix=f"Set targetSdk = {level}.",
            source=source,
        )
    next_level: int = rule["next_level"]
    next_deadline: date = rule["next_deadline"]
    if target < next_level and today >= next_deadline:
        return Finding(
            check,
            Level.DUE,
            f"Targets API {target}; API {next_level} was expected to be required by "
            f"{next_deadline}.",
            detail="That date was announced as anticipated. Check Google Play's page and "
            "update rules.toml.",
            fix=f"Set targetSdk = {next_level}.",
            source=source,
        )
    if target < next_level:
        return Finding(
            check,
            Level.OK,
            f"Targets API {target}; meets Google Play's API {level} rule.",
            detail=f"Next: API {next_level}, expected by {rule['next_deadline']} "
            "(announced as anticipated).",
            source=source,
        )
    return Finding(check, Level.OK, f"Targets API {target}.", source=source)


def page_size(apk: Apk, rule: dict[str, Any], today: date) -> Finding:
    check = "16kb-pages"
    source: str = rule["source"]
    alignment: int = rule["alignment"]
    deadline: date = rule["deadline"]
    abis: list[str] = rule["abis"]

    if not apk.native_libs:
        return Finding(
            check,
            Level.OK,
            "No native libraries found, so 16 KB pages don't apply.",
            detail="Apps installed from Google Play keep native code in split APKs "
            "(split_config.arm64_v8a.apk); pass those too, or check a universal APK.",
            source=source,
        )
    libs = [lib for lib in apk.native_libs if lib.abi in abis]
    if not libs:
        return Finding(
            check,
            Level.NOTE,
            "Native libraries are 32-bit only.",
            detail=f"The 16 KB rule covers {', '.join(abis)}. Google Play also requires "
            "64-bit libraries.",
            source=source,
        )

    problems = [p for lib in libs if (p := _page_problem(lib, alignment))]
    if not problems:
        return Finding(
            check,
            Level.OK,
            "The 64-bit native library supports 16 KB pages."
            if len(libs) == 1
            else f"All {len(libs)} 64-bit native libraries support 16 KB pages.",
            source=source,
        )

    level = Level.BLOCKER if today >= deadline else Level.DUE
    return Finding(
        check,
        level,
        f"{len(problems)} of {len(libs)} 64-bit native libraries don't support 16 KB pages.",
        detail=f"Google Play refuses updates without 16 KB support from {deadline}. "
        "On 16 KB devices these libraries may fail to load.",
        where=tuple(problems),
        fix="Build with NDK r28+ (or link with -Wl,-z,max-page-size=16384), update or "
        "replace prebuilt .so files from SDKs, and package with AGP 8.5.1+.",
        source=source,
    )


def _page_problem(lib: NativeLib, alignment: int) -> str | None:
    if not lib.data.startswith(b"\x7fELF"):
        return None  # a script or archive named .so so Android unpacks it; never loaded
    reasons = []
    try:
        parsed = elf.parse(lib.data)
    except elf.ElfError as e:
        return f"{lib.path}: can't read ({e})"
    low = [s.align for s in parsed.load_segments if s.align < alignment]
    if low:
        reasons.append(f"LOAD segments aligned to {min(low)} bytes, need {alignment}")
    if not lib.compressed and lib.data_offset % alignment:
        reasons.append(
            f"stored uncompressed at zip offset {lib.data_offset}, not a multiple of {alignment}"
        )
    return f"{lib.path}: {'; '.join(reasons)}" if reasons else None


def _activities(n: int) -> str:
    """'1 activity sets' / '2 activities set'."""
    return f"{n} activity sets" if n == 1 else f"{n} activities set"


def large_screen(apk: Apk, rule: dict[str, Any]) -> Finding:
    check = "large-screens"
    source: str = rule["source"]
    applies: int = rule["applies_from_target"]
    no_opt_out: int = rule["opt_out_removed_at_target"]
    m = apk.manifest
    target = m.target_sdk or 0

    if m.is_game:
        return Finding(
            check,
            Level.NOTE,
            "Marked as a game, so large-screen limits stay.",
            detail='android:appCategory="game" is exempt.',
            source=source,
        )

    limited = [a for a in m.activities if a.restrictions]
    if not limited:
        return Finding(
            check, Level.OK, "No activity locks orientation, size or aspect ratio.", source=source
        )

    def line(a: Any, note: str = "") -> str:
        tag = " (launcher)" if a.is_launcher else ""
        return f"{a.name}{tag}: {', '.join(a.restrictions)}{note}"

    fix = (
        "Test these screens on a tablet or foldable emulator, in landscape and in "
        "resized windows. Keep state across resizes; don't assume portrait."
    )

    if target < applies:
        return Finding(
            check,
            Level.BREAKS,
            f"{_activities(len(limited))} limits that tablets and "
            f"foldables will ignore once you target API {applies}.",
            detail=f"On screens of sw600dp or more, Android ignores these for apps that "
            f"target API {applies}+, which Google Play now requires.",
            where=tuple(line(a) for a in limited),
            fix=fix,
            source=source,
        )

    if target < no_opt_out:
        opted = [a for a in limited if a.opts_out_of_resize or m.app_opts_out_of_resize]
        ignored = [a for a in limited if a not in opted]
        where = [line(a, " — ignored now") for a in ignored]
        where += [line(a, f" — kept by the opt-out until API {no_opt_out}") for a in opted]
        return Finding(
            check,
            Level.BREAKS,
            f"{_activities(len(limited))} limits that large screens "
            + ("ignore now." if ignored else f"will ignore at API {no_opt_out}."),
            detail="The PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out stops "
            f"working when you target API {no_opt_out}."
            if opted
            else "On screens of sw600dp or more these limits are ignored.",
            where=tuple(where),
            fix=fix,
            source=source,
        )

    return Finding(
        check,
        Level.BREAKS,
        f"{_activities(len(limited))} limits that large screens ignore.",
        detail=f"At API {no_opt_out}+ there is no opt-out.",
        where=tuple(line(a) for a in limited),
        fix=fix,
        source=source,
    )
