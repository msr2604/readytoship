"""Draw the stratified random sample of census findings for the precision study.

Usage: python3 -I sample.py > ../sample.json
Deterministic: random.Random(SEED); populations are sorted before sampling.
"""

import json
import os
import random
import sys
from pathlib import Path

SEED = 20261201
DATA = Path(os.environ.get("READYTOSHIP_DATA", "DATA"))  # the census outputs (see README)
ANDROID = DATA / "fdroid/v0.5.1/scan.jsonl"
IOS = DATA / "ios-census/v0.5.2/scan.jsonl"


def load(p):
    return [json.loads(line) for line in open(p)]


def pick(rng, pool, n, distinct_app=True):
    """Sample n items (each a dict with 'app') from a sorted pool, one per app if asked."""
    pool = sorted(pool, key=lambda x: (x["app"], json.dumps(x["finding"], sort_keys=True)))
    order = rng.sample(range(len(pool)), len(pool))
    out, seen = [], set()
    for i in order:
        it = pool[i]
        if distinct_app and it["app"] in seen:
            continue
        seen.add(it["app"])
        out.append(it)
        if len(out) == n:
            break
    return out


def android(rng):
    rows = load(ANDROID)
    meta = {r["package"]: r for r in rows}
    items = lambda pred: [  # noqa: E731
        {"app": r["package"], "finding": f} for r in rows for f in r["findings"] if pred(r, f)
    ]
    kb_problem = lambda r, f: (
        f["check"] == "16kb-pages" and f["level"] in ("due", "breaks", "blocker")
    )  # noqa: E731
    relro_only = lambda r, f: (
        kb_problem(r, f) and all(e.startswith("GNU_RELRO") for e in f["evidence"])
    )  # noqa: E731
    strata = {}
    s_relro = pick(rng, items(relro_only), 5)
    used = {(x["app"], x["finding"]["subject"]) for x in s_relro}
    rest = [
        x
        for x in items(kb_problem)
        if (x["app"], x["finding"]["subject"]) not in used
        and x["app"] not in {y["app"] for y in s_relro}
    ]
    strata["A1a 16kb-pages problem, RELRO-only evidence"] = s_relro
    strata["A1b 16kb-pages problem, any"] = pick(rng, rest, 10)
    ok64 = [
        {"app": r["package"], "finding": f}
        for r in rows
        for f in r["findings"]
        if f["check"] == "16kb-pages"
        and f["level"] == "ok"
        and any(lib.get("is_elf") for lib in r.get("libs_64") or [])
    ]
    strata["A2 16kb-pages ok with 64-bit libs (misses)"] = pick(rng, ok64, 10)
    strata["A3 large-screens breaks"] = pick(
        rng, items(lambda r, f: f["check"] == "large-screens" and f["level"] == "breaks"), 10
    )
    strata["A4 large-screens note, library activity"] = pick(
        rng,
        items(
            lambda r, f: (
                f["check"] == "large-screens" and f["level"] == "note" and f["subject"] != "app"
            )
        ),
        5,
    )
    e2e = lambda r, f: f["check"] == "edge-to-edge" and f["level"] == "breaks"  # noqa: E731
    strata["A5a edge-to-edge breaks, target below 35"] = pick(
        rng, items(lambda r, f: e2e(r, f) and f["subject"] == "app"), 5
    )
    strata["A5b edge-to-edge breaks, theme opt-out (targets 35-37)"] = pick(
        rng, items(lambda r, f: e2e(r, f) and f["subject"] != "app"), 5
    )
    strata["A6a foreground-services breaks"] = pick(
        rng, items(lambda r, f: f["check"] == "foreground-services" and f["level"] == "breaks"), 2
    )
    strata["A6b foreground-services note"] = pick(
        rng, items(lambda r, f: f["check"] == "foreground-services" and f["level"] == "note"), 1
    )
    strata["A6c play-permissions note"] = pick(
        rng, items(lambda r, f: f["check"] == "play-permissions" and f["level"] == "note"), 2
    )
    nonphone = items(
        lambda r, f: (
            f["check"] == "target-api" and f["level"] == "blocker" and f["subject"] != "phone"
        )
    )
    strata[
        "A7 target-api blocker"
        + (" (non-phone)" if nonphone else " (phone; no non-phone blockers exist)")
    ] = pick(
        rng,
        nonphone or items(lambda r, f: f["check"] == "target-api" and f["level"] == "blocker"),
        5,
    )
    for xs in strata.values():
        for x in xs:
            r = meta[x["app"]]
            x.update(file=r["file"], sha256=r["sha256"], size=r["size"], target_sdk=r["target_sdk"])
    return strata


def ios(rng):
    rows = [r for r in load(IOS) if (r.get("ipa_date") or "") >= "2024-12-01"]
    items = lambda pred: [  # noqa: E731
        {"app": r["repo"], "finding": f} for r in rows for f in r["findings"] if pred(f)
    ]
    strata = {
        "I1 privacy-manifest note": pick(
            rng, items(lambda f: f["check"] == "privacy-manifest" and f["level"] == "note"), 10
        ),
        "I2 privacy-reasons empty-types note": pick(
            rng,
            items(
                lambda f: (
                    f["check"] == "privacy-reasons"
                    and f["level"] == "note"
                    and f["subject"].endswith(":empty")
                )
            ),
            5,
        ),
        "I3 usage-descriptions blocker+note (all)": items(
            lambda f: f["check"] == "usage-descriptions" and f["level"] in ("blocker", "note")
        ),
        "I4 xcode-sdk blocker (all)": items(
            lambda f: f["check"] == "xcode-sdk" and f["level"] == "blocker"
        ),
        "I5 liquid-glass + ipad-multitasking breaks (all)": items(
            lambda f: f["check"] in ("liquid-glass", "ipad-multitasking") and f["level"] == "breaks"
        ),
        "I6 usage-descriptions ok (misses)": pick(
            rng, items(lambda f: f["check"] == "usage-descriptions" and f["level"] == "ok"), 5
        ),
    }
    meta = {r["repo"]: r for r in rows}
    for xs in strata.values():
        for x in xs:
            r = meta[x["app"]]
            x.update(ipa_url=r["ipa_url"], sha256=r["sha256"], size=r["ipa_size"])
    return strata


def main():
    rng = random.Random(SEED)
    a = android(rng)
    i = ios(rng)
    n = 0
    for strata in (a, i):
        for xs in strata.values():
            for x in xs:
                n += 1
                x["id"] = f"{'A' if strata is a else 'I'}{n:03d}"
    out = {
        "seed": SEED,
        "rng": "python random.Random(seed); pools sorted by (app, finding JSON); one finding per app per stratum",
        "android_census": str(ANDROID),
        "ios_census": str(IOS) + " (ipa_date >= 2024-12-01)",
        "android": a,
        "ios": i,
    }
    json.dump(out, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
