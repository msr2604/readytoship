"""Turns a readytoship 0.5.1 census (scan.jsonl from scan.py) into the study's numbers, for all
six Android checks, next to the original three-problem definition.

    python -I studies/fdroid/summarize_six_checks.py NEW_DIR [--old OLD_SCAN_JSONL] [--index INDEX]

Prints Markdown. Every share says what it is a share of. When a package has several rows
(scan.py --retry-errors appends), the last one counts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize import failing, framework, pct  # noqa: E402  (the original study's definitions)

CHECKS = (
    "target-api",
    "16kb-pages",
    "large-screens",
    "edge-to-edge",
    "foreground-services",
    "play-permissions",
)
LEVELS = ("blocker", "due", "breaks", "note", "ok")
PROBLEM = {"blocker", "due", "breaks"}


def top(counter: Counter[str], k: int | None = None) -> list[tuple[str, int]]:
    """Counter.most_common with ties broken by name, so the output doesn't vary between runs."""
    return sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))[:k]


def rows_of(path: Path) -> list[dict[str, Any]]:
    last: dict[str, dict[str, Any]] = {}
    for line in path.read_text().splitlines():
        if line:
            row = json.loads(line)
            last[row["package"]] = row
    return list(last.values())


def levels(row: dict[str, Any], check: str) -> set[str]:
    return {f["level"] for f in row["findings"] if f["check"] == check}


def worst_any(row: dict[str, Any], wanted: set[str]) -> bool:
    return any(f["level"] in wanted for f in row["findings"])


# --- the original three problems, on the facts each scan recorded ---
def old_target(row: dict[str, Any]) -> bool:
    return (row["target_sdk"] or 0) < 36


def old_16kb(row: dict[str, Any]) -> bool:
    # The old scan marked a non-ELF .so with error "not an ELF file"; this one with is_elf.
    return any(failing(lib) for lib in row["libs_64"] if lib.get("is_elf", True))


def old_limited(row: dict[str, Any]) -> bool:
    return bool(row["limited"]) and not row["is_game"]


# --- the same three problems as readytoship 0.5.1's checks judge them ---
def new_target(row: dict[str, Any]) -> bool:
    """Below the level Google Play requires for the app's form factor (or a preview codename)."""
    return "blocker" in levels(row, "target-api")


def new_16kb(row: dict[str, Any]) -> bool:
    return any(
        f["check"] == "16kb-pages" and f["level"] in PROBLEM and f["subject"] != "all"
        for f in row["findings"]
    )


def new_limited(row: dict[str, Any]) -> bool:
    """An activity of the app's own code limits orientation/size on a phone/tablet app."""
    return "breaks" in levels(row, "large-screens")


def lib_reasons(f: dict[str, Any]) -> set[str]:
    reasons = set()
    for e in f.get("evidence", []):
        if e.startswith("LOAD segment"):
            reasons.add("LOAD alignment")
        elif e.startswith("GNU_RELRO"):
            reasons.add("RELRO end")
        elif e.startswith("stored uncompressed"):
            reasons.add("zip offset")
        elif e.startswith("unreadable ELF"):
            reasons.add("unreadable ELF")
        else:
            reasons.add("other")
    return reasons


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("new_dir", type=Path)
    parser.add_argument("--old", type=Path, default=None)
    parser.add_argument("--index", type=Path, default=None)
    parser.add_argument("--meta", type=Path, default=None, help="JSON with method facts")
    args = parser.parse_args()

    rows = rows_of(args.new_dir / "scan.jsonl")
    ok = [r for r in rows if r["ok"]]
    n = len(ok)
    not_found = sorted(r["package"] for r in rows if r.get("http_status") == 404)
    other_errors = [r for r in rows if not r["ok"] and r.get("http_status") != 404]
    meta = json.loads(args.meta.read_text()) if args.meta else {}
    out: list[str] = []
    p = out.append

    p("# F-Droid census with readytoship 0.5.1: all six Android checks\n")
    p("## Method\n")
    for key, value in meta.items():
        p(f"- **{key}:** {value}")
    if args.index:
        digest = hashlib.sha256(args.index.read_bytes()).hexdigest()
        p(f"- **Index SHA-256:** `{digest}`")
    p(
        f"- **Population:** {len(rows)} apps (newest version published 2025-11-30 to "
        f"2026-11-30; arm64-v8a APK, else universal). Judged as of 2026-11-30."
    )
    p(
        f"- **Scanned:** {n}. **No longer served (HTTP 404):** {len(not_found)}"
        + (f" ({', '.join(not_found)})" if not_found else "")
        + f". **Other errors:** {len(other_errors)}"
    )
    for r in other_errors:
        p(f"  - {r['package']}: {r['error']}")
    match = sum(1 for r in ok if r["index_target_sdk"] == r["target_sdk"])
    p(f"- **Parser check:** targetSdk equals F-Droid's own record for {pct(match, n)} apps.")
    mb = sum(r.get("bytes_read", 0) for r in rows) / 1e9
    reqs = sum(r.get("requests", 0) for r in rows)
    p(
        f"- **Read:** {mb:.2f} GB in {reqs} range requests (the APKs total "
        f"{sum(r['size'] for r in ok) / 1e9:.1f} GB)."
    )
    arsc_missing = sum(1 for r in ok if not r["has_arsc"])
    arsc_bad = sum(1 for r in ok if r["has_arsc"] and not r["arsc_read"])
    p(f"- **resources.arsc:** missing in {arsc_missing}, present but unreadable in {arsc_bad}.")
    check_errors = [r["package"] for r in ok if r["check_errors"]]
    p(f"- **Check errors (a check crashed):** {len(check_errors)} {check_errors[:10]}")
    stale = Counter(s for r in ok for s in r["stale_rules"])
    p(f"- **Stale rules reported:** {dict(stale) or 'none'}\n")

    # --- per check and level ---
    p("## Apps with at least one finding, per check and level\n")
    p(f"Share of the {n} scanned apps. An app counts once per cell.\n")
    p("| Check | " + " | ".join(LEVELS) + " |")
    p("|---|" + "---|" * len(LEVELS))
    for check in CHECKS:
        cells = [pct(sum(1 for r in ok if lv in levels(r, check)), n) for lv in LEVELS]
        p(f"| {check} | " + " | ".join(cells) + " |")
    p("")
    blocker = [r for r in ok if worst_any(r, {"blocker"})]
    due = [r for r in ok if worst_any(r, {"blocker", "due"})]
    breaks = [r for r in ok if worst_any(r, PROBLEM)]
    p(f"- **Any blocker:** {pct(len(blocker), n)}")
    p(f"- **Any blocker or due:** {pct(len(due), n)}")
    p(f"- **Any blocker, due or breaks:** {pct(len(breaks), n)}")
    for check in CHECKS:
        b = sum(1 for r in ok if levels(r, check) & {"blocker", "due"})
        p(f"  - blocker or due from {check}: {pct(b, n)}")
    p("")

    # --- old vs new definition ---
    p("## The original three problems, old run vs this run\n")
    p(
        "*Facts* applies the original study's definition (summarize.py) to the facts each scan "
        "recorded: target below API 36; a 64-bit library with a LOAD segment under 16 KB, a "
        "misaligned stored library, or unreadable ELF headers (non-ELF `.so` files excluded); a "
        "non-game app with any activity limit. *Checks* uses readytoship 0.5.1's verdicts: "
        "target-api blocker (below the level for the app's form factor, or a preview codename); "
        "a 16kb-pages problem on a library (adds the GNU_RELRO rule); a large-screens `breaks` "
        "(the app's own activities only, phone/tablet apps only; library activities are notes).\n"
    )
    old_rows = rows_of(args.old) if args.old else []
    old_ok = {r["package"]: r for r in old_rows if r["ok"]}
    same = [r for r in ok if r["package"] in old_ok]
    m = len(same)
    defs = [
        ("Target API", old_target, new_target),
        ("16 KB pages", old_16kb, new_16kb),
        ("Large screens (non-game)", old_limited, new_limited),
    ]
    p(f"Over the {m} apps scanned in both runs:\n")
    p("| Problem | Old run, facts | This run, facts | This run, checks |")
    p("|---|---|---|---|")
    for name, old_f, new_f in defs:
        a = sum(1 for r in same if old_f(old_ok[r["package"]]))
        b = sum(1 for r in same if old_f(r))
        c = sum(1 for r in same if new_f(r))
        p(f"| {name} | {pct(a, m)} | {pct(b, m)} | {pct(c, m)} |")
    a = sum(1 for r in same if any(f(old_ok[r["package"]]) for _, f, _ in defs))
    b = sum(1 for r in same if any(f(r) for _, f, _ in defs))
    c = sum(1 for r in same if any(g(r) for _, _, g in defs))
    p(f"| **Any of the three** | {pct(a, m)} | {pct(b, m)} | {pct(c, m)} |")
    p("")
    # where facts and checks disagree, and why
    p("Why *facts* and *checks* differ in this run (apps):\n")
    t_ff = sum(
        1 for r in same if old_target(r) and not new_target(r) and r["form_factor"] != "phone"
    )
    t_ref = sum(
        1 for r in same if old_target(r) and not new_target(r) and r["form_factor"] == "phone"
    )
    t_code = sum(1 for r in same if new_target(r) and r["target_sdk_codename"])
    p(
        f"- Target: below 36 but meets its form factor's lower level: {t_ff}; "
        f"other target differences (reference/unknown): {t_ref}; "
        f"preview codename (blocker): {t_code}"
    )
    relro_only = []
    for r in same:
        bad = [
            f
            for f in r["findings"]
            if f["check"] == "16kb-pages" and f["level"] in PROBLEM and f["subject"] != "all"
        ]
        reasons = set().union(*(lib_reasons(f) for f in bad)) if bad else set()
        if reasons == {"RELRO end"}:
            relro_only.append(r)
    p(f"- 16 KB: failing only because of the GNU_RELRO rule (new in the checks): {len(relro_only)}")
    lim_lib = sum(
        1
        for r in same
        if old_limited(r)
        and not new_limited(r)
        and "note" in levels(r, "large-screens")
        and r["form_factor"] == "phone"
    )
    lim_ff = sum(
        1 for r in same if old_limited(r) and not new_limited(r) and r["form_factor"] != "phone"
    )
    p(
        f"- Large screens: limits only on library activities (notes): {lim_lib}; "
        f"not a phone/tablet app: {lim_ff}\n"
    )

    # --- 16 KB detail ---
    p("## 16 KB pages in detail\n")
    native = [r for r in ok if r["libs_64"]]
    bad16 = [r for r in ok if new_16kb(r)]
    p(f"- Apps with 64-bit native libraries: {pct(len(native), n)}")
    p(f"- ... with a 16kb-pages problem: {pct(len(bad16), len(native))}")
    why: Counter[str] = Counter()
    libs: Counter[str] = Counter()
    for r in bad16:
        seen, names = set(), set()
        for f in r["findings"]:
            if f["check"] == "16kb-pages" and f["level"] in PROBLEM and f["subject"] != "all":
                seen |= lib_reasons(f)
                names.add(f["subject"].rsplit("/", 1)[-1])
        why.update(seen)
        libs.update(names)
    p("- Reasons (apps; an app can have several): " + ", ".join(f"{k}: {v}" for k, v in top(why)))
    p(
        f"- **RELRO-only failures** (apps whose only 16 KB problem is a GNU_RELRO end): "
        f"{pct(len([r for r in ok if r in relro_only or _relro_only(r)]), n)}"
    )
    relro_libs: Counter[str] = Counter()
    for r in ok:
        if _relro_only(r):
            relro_libs.update(
                {
                    f["subject"].rsplit("/", 1)[-1]
                    for f in r["findings"]
                    if f["check"] == "16kb-pages"
                    and f["level"] in PROBLEM
                    and f["subject"] != "all"
                }
            )
    p("  - libraries: " + ", ".join(f"{k} ({v})" for k, v in top(relro_libs, 12)))
    p(
        "- Most common failing libraries (apps): "
        + ", ".join(f"{k} ({v})" for k, v in top(libs, 12))
    )
    nonelf = sum(1 for r in ok if any(not lib.get("is_elf", True) for lib in r["libs_64"]))
    p(f"- Apps with a 64-bit `.so` that is not ELF (ignored by the check): {nonelf}")
    p(f"- Apps with 32-bit-only native code: {sum(1 for r in ok if r['libs_32_only'])}")
    lv = Counter(
        f["level"]
        for r in bad16
        for f in r["findings"]
        if f["check"] == "16kb-pages" and f["level"] in PROBLEM
    )
    p(f"- Levels of library findings: {dict(lv)} (breaks = app targets below API 35)\n")

    # --- target API detail ---
    p("## Target API in detail\n")
    targets = Counter(r["target_sdk"] for r in ok)
    p(
        "- Distribution: "
        + ", ".join(f"{t}: {c}" for t, c in sorted(targets.items(), key=lambda x: -(x[0] or 0)))
    )
    codenames = Counter(r["target_sdk_codename"] for r in ok if r["target_sdk_codename"])
    p(f"- Preview codename targets: {dict(codenames) or 'none'}")
    p(f"- Resource-reference targets: {sum(1 for r in ok if r['target_sdk_is_reference'])}\n")

    # --- form factors ---
    p("## Form factors\n")
    ff = Counter(r["form_factor"] for r in ok)
    p("| Form factor | Apps | Target-api blocker | Target-api due |")
    p("|---|---|---|---|")
    for name, c in top(ff):
        g = [r for r in ok if r["form_factor"] == name]
        p(
            f"| {name} | {c} | {pct(sum(1 for r in g if 'blocker' in levels(r, 'target-api')), c)} "
            f"| {pct(sum(1 for r in g if 'due' in levels(r, 'target-api')), c)} |"
        )
    optional = Counter(
        f["name"]
        for r in ok
        for f in r["features"]
        if f["required"] is False and f["name"] in FORM_FEATURES
    )
    p(f"\nForm-factor features declared as optional (app stays a phone app): {dict(optional)}")
    p(f'Games (android:appCategory="game"): {sum(1 for r in ok if r["is_game"])}\n')

    # --- other checks ---
    p("## Edge-to-edge, foreground services, Play permissions\n")
    e2e = Counter(
        f["title"].split(";")[0] if f["level"] == "breaks" else f["level"]
        for r in ok
        for f in r["findings"]
        if f["check"] == "edge-to-edge"
    )
    opt = sum(1 for r in ok if r["e2e_opt_out_themes"])
    p(
        f"- Apps with a theme that opts out of edge-to-edge: {pct(opt, n)}; "
        f"with an unresolved maybe: {sum(1 for r in ok if r['e2e_maybe_themes'])}"
    )
    perm: Counter[str] = Counter()
    for r in ok:
        perm.update(
            {
                f["subject"].split(":")[0]
                for f in r["findings"]
                if f["check"] == "play-permissions" and f["level"] != "ok"
            }
        )
    p("- Play-restricted permissions (apps): " + ", ".join(f"{k}: {v}" for k, v in top(perm)))
    fgs: Counter[str] = Counter()
    for r in ok:
        fgs.update(
            {
                f["level"] + " " + f["subject"].split(":")[-1]
                for f in r["findings"]
                if f["check"] == "foreground-services" and f["level"] in PROBLEM
            }
        )
    p(
        "- Foreground-service problems (apps, by level and subject kind): "
        + (", ".join(f"{k}: {v}" for k, v in top(fgs, 10)) or "none")
    )
    p("")
    _ = e2e

    # --- frameworks ---
    p("## By framework\n")
    p("Framework from the original study's marker list (summarize.py), from 64-bit libraries.\n")
    p(
        "| Built with | Apps | Any blocker | Blocker or due | Target blocker | 16 KB problem "
        "| Large-screen breaks | Edge-to-edge breaks | Old three (facts) |"
    )
    p("|---|---|---|---|---|---|---|---|---|")
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in ok:
        groups.setdefault(framework(r), []).append(r)
    for name, g in sorted(groups.items(), key=lambda x: -len(x[1])):
        k = len(g)
        p(
            f"| {name} | {k} | {pct(sum(worst_any(r, {'blocker'}) for r in g), k)} "
            f"| {pct(sum(worst_any(r, {'blocker', 'due'}) for r in g), k)} "
            f"| {pct(sum(new_target(r) for r in g), k)} | {pct(sum(new_16kb(r) for r in g), k)} "
            f"| {pct(sum(new_limited(r) for r in g), k)} "
            f"| {pct(sum('breaks' in levels(r, 'edge-to-edge') for r in g), k)} "
            f"| {pct(sum(any(f(r) for _, f, _ in defs) for r in g), k)} |"
        )
    tool_fw = Counter(fw for r in ok for fw in r["frameworks"])
    p(f"\nreadytoship's own framework detection (frameworks.toml): {dict(tool_fw)}")
    print("\n".join(out))
    return 0


FORM_FEATURES = {
    "android.hardware.type.watch",
    "android.software.leanback",
    "android.hardware.type.automotive",
    "android.software.xr.api.spatial",
    "android.software.xr.api.openxr",
}


def _relro_only(r: dict[str, Any]) -> bool:
    bad = [
        f
        for f in r["findings"]
        if f["check"] == "16kb-pages" and f["level"] in PROBLEM and f["subject"] != "all"
    ]
    return bool(bad) and set().union(*(lib_reasons(f) for f in bad)) == {"RELRO end"}


if __name__ == "__main__":
    sys.exit(main())
