"""Turns scan.jsonl into the study's numbers.

    python -I studies/fdroid/summarize.py DATA_DIR

Prints Markdown. Every share says what it is a share of.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

FRAMEWORKS = {  # a native library that marks how the app was built
    "libflutter.so": "Flutter",
    "libreactnative.so": "React Native",
    "libreactnativejni.so": "React Native",
    "libreact_featureflagsjni.so": "React Native",
    "libhermes.so": "React Native",
    "libunity.so": "Unity",
    "libmonodroid.so": ".NET / Xamarin",
    "libgodot_android.so": "Godot",
    "libSDL2.so": "SDL",
    "libgojni.so": "Go mobile",
}


# Small libraries that AndroidX (Compose, DataStore, CameraX) adds to ordinary Kotlin/Java apps.
ANDROIDX = {
    "libandroidx.graphics.path.so",
    "libdatastore_shared_counter.so",
    "libimage_processing_util_jni.so",
    "libsurface_util_jni.so",
}


def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.1f}%)" if whole else f"{part}/0"


def framework(row: dict[str, Any]) -> str:
    names = {lib["path"].rsplit("/", 1)[1] for lib in row["libs_64"]}
    for lib, name in FRAMEWORKS.items():
        if lib in names:
            return name
    if not names:
        return "Kotlin/Java, no native code"
    if names <= ANDROIDX:
        return "Kotlin/Java, AndroidX libs only"
    return "Kotlin/Java + own native code"


def failing(lib: dict[str, Any]) -> list[str]:
    if "error" in lib:
        # Scripts and archives named .so (so Android unpacks them) are never loaded.
        return [] if lib["error"] == "not an ELF file" else ["unreadable ELF"]
    reasons = []
    if lib["min_load_align"] is not None and lib["min_load_align"] < 16384:
        reasons.append("LOAD alignment")
    if not lib["zip_offset_ok"]:
        reasons.append("zip offset")
    return reasons


def main() -> int:
    data_dir = Path(sys.argv[1])
    rows = [json.loads(line) for line in (data_dir / "scan.jsonl").read_text().splitlines()]
    ok = [r for r in rows if r["ok"]]
    errors = Counter(r["error"].split(":")[0] for r in rows if not r["ok"])
    n = len(ok)
    out: list[str] = []
    p = out.append

    p("# F-Droid scan: what breaks under 2026 store rules\n")
    p(
        f"Apps whose latest version was published 2025-11-30 to 2026-11-30: {len(rows)}. "
        f"Read: {n}. Failed: {len(rows) - n} {dict(errors) if errors else ''}\n"
    )
    match = sum(1 for r in ok if r["index_target_sdk"] == r["target_sdk"])
    p(f"Parser check: our targetSdk equals F-Droid's own record for {pct(match, n)} apps.\n")
    mb = sum(r.get("bytes_read", 0) for r in ok) / 1e6
    p(
        f"Downloaded {mb:.0f} MB with range requests (the APKs total "
        f"{sum(r['size'] for r in ok) / 1e9:.1f} GB).\n"
    )

    # --- target API ---
    p("## Target API\n")
    targets = Counter(r["target_sdk"] for r in ok)
    below36 = sum(1 for r in ok if (r["target_sdk"] or 0) < 36)
    below35 = sum(1 for r in ok if (r["target_sdk"] or 0) < 35)
    p(f"- Below API 36 (Google Play refuses updates since 2026-11-01): {pct(below36, n)}")
    p(f"- Below API 35: {pct(below35, n)}")
    p(
        "- Distribution: "
        + ", ".join(f"{t}: {c}" for t, c in sorted(targets.items(), key=lambda x: -(x[0] or 0))[:8])
    )
    p("")

    # --- large screens ---
    p("## Large screens (orientation, resizability, aspect-ratio limits)\n")
    non_games = [r for r in ok if not r["is_game"]]
    limited = [r for r in non_games if r["limited"]]
    launcher = [r for r in limited if any(a["launcher"] for a in r["limited"])]
    kinds: Counter[str] = Counter()
    for r in limited:
        seen = set()
        for a in r["limited"]:
            for lim in a["limits"]:
                seen.add(
                    lim.split("=")[0]
                    + (
                        "=portrait*"
                        if "ortrait" in lim
                        else "=landscape*"
                        if "andscape" in lim
                        else ""
                    )
                )
        kinds.update(seen)
    p(f"- Non-game apps with at least one limited activity: {pct(len(limited), len(non_games))}")
    p(f"- ... where the launcher activity itself is limited: {pct(len(launcher), len(non_games))}")
    p("- Kinds of limit (apps): " + ", ".join(f"{k}: {v}" for k, v in kinds.most_common()))
    at36 = [r for r in limited if (r["target_sdk"] or 0) >= 36]
    opted = [r for r in at36 if r["app_opt_out"] or any(a["opt_out"] for a in r["limited"])]
    at37 = [r for r in limited if (r["target_sdk"] or 0) >= 37]
    p(
        f"- Of limited apps, already target 36+ (limits ignored on tablets now): "
        f"{pct(len(at36), len(limited))}"
    )
    p(f"- ... of those, using the opt-out that ends at API 37: {pct(len(opted), len(at36))}")
    p(f"- ... target 37+ (no opt-out possible): {pct(len(at37), len(limited))}")
    p(f"- Games (exempt): {len(ok) - len(non_games)}\n")

    # --- 16 KB ---
    p("## 16 KB pages (64-bit native libraries)\n")
    native = [r for r in ok if r["libs_64"]]
    bad_apps = [r for r in native if any(failing(lib) for lib in r["libs_64"])]
    only32 = sum(1 for r in ok if r["libs_32_only"])
    p(f"- Apps with 64-bit native libraries: {pct(len(native), n)}")
    p(f"- ... with at least one library that fails 16 KB: {pct(len(bad_apps), len(native))}")
    reasons: Counter[str] = Counter()
    lib_names: Counter[str] = Counter()
    for r in bad_apps:
        seen_reasons, seen_libs = set(), set()
        for lib in r["libs_64"]:
            why = failing(lib)
            seen_reasons.update(why)
            if why:
                seen_libs.add(lib["path"].rsplit("/", 1)[1])
        reasons.update(seen_reasons)
        lib_names.update(seen_libs)
    p("- Why (apps): " + ", ".join(f"{k}: {v}" for k, v in reasons.most_common()))
    p(
        "- Most common failing libraries (apps): "
        + ", ".join(f"{k} ({v})" for k, v in lib_names.most_common(12))
    )
    p(f"- Apps with 32-bit-only native code: {only32}\n")

    p("### By framework\n")
    p("| Built with | Apps | Fail 16 KB | Limited activity | Target < 36 |")
    p("|---|---|---|---|---|")
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in ok:
        groups.setdefault(framework(r), []).append(r)
    for name, group in sorted(groups.items(), key=lambda g: -len(g[1])):
        fails = sum(1 for r in group if any(failing(lib) for lib in r["libs_64"]))
        lim = sum(1 for r in group if r["limited"] and not r["is_game"])
        old = sum(1 for r in group if (r["target_sdk"] or 0) < 36)
        g = len(group)
        p(f"| {name} | {g} | {pct(fails, g)} | {pct(lim, g)} | {pct(old, g)} |")
    p("")

    # --- combined ---
    p("## Combined\n")
    any_issue = [
        r
        for r in ok
        if (r["target_sdk"] or 0) < 36
        or any(failing(lib) for lib in r["libs_64"])
        or (r["limited"] and not r["is_game"])
    ]
    p(f"- Apps with at least one of the three problems: {pct(len(any_issue), n)}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
