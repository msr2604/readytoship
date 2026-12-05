"""Merge the automatic oracle verdicts with the hand review (review.json) into results.jsonl and
print the counts behind the tables in ../README.md. The pooled proportions and Wilson intervals
it also prints assume a simple random sample; the sample is stratified, so the README reports
counts per stratum instead.

Usage: python3 -I summarize.py ANDROID_RAW IOS_RAW REVIEW_JSON OUT_RESULTS_JSONL

review.json maps an item id to {"verdict": ..., "reason": ...}; it overrides the automatic
verdict where the hand review disagreed or refined it. Verdicts: correct, incorrect (false
positive), wrong-level, unclear; for the ok samples: correct (no miss) or miss.
"""

import json
import math
import sys
from collections import Counter, defaultdict


def wilson(k, n, z=1.959964):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def excerpt(o, limit=600):
    s = json.dumps(o, default=list)
    return s if len(s) <= limit else s[:limit] + "..."


def main():
    a_raw, i_raw, rev_path, out_path = sys.argv[1:5]
    review = json.load(open(rev_path))
    rows = []
    for plat, path in (("android", a_raw), ("ios", i_raw)):
        for line in open(path):
            r = json.loads(line)
            rv = review.get(r["id"], {})
            verdict = rv.get("verdict", r["auto_verdict"])
            reason = rv.get("reason", r["auto_reason"])
            rows.append(
                {
                    "id": r["id"],
                    "platform": plat,
                    "stratum": r["stratum"],
                    "app": r["app"],
                    "check": r["check"],
                    "level": r["level"],
                    "subject": r["subject"],
                    "claim": r["claim"],
                    "evidence": r.get("evidence"),
                    "fetch": {
                        k: r["fetch"].get(k) for k in ("mode", "bytes", "sha256_ok", "size_ok")
                    },
                    "oracle_command": r.get("oracle_commands") or oracle_cmd_ios(r),
                    "oracle_output_excerpt": excerpt(r.get("oracle_output")),
                    "auto_verdict": r["auto_verdict"],
                    "verdict": verdict,
                    "reason": reason,
                    "evidence_from_metadata_only": rv.get("evidence_from_metadata_only", False),
                }
            )
    rows.sort(key=lambda x: x["id"])
    with open(out_path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    findings = [r for r in rows if r["level"] != "ok"]
    oks = [r for r in rows if r["level"] == "ok"]
    print("| Platform | Check | Sampled | Correct | FP | Wrong level | Unclear |")
    print("|---|---|---|---|---|---|---|")
    groups = defaultdict(Counter)
    for r in findings:
        groups[(r["platform"], r["check"] + " " + r["level"])][r["verdict"]] += 1
    for (plat, chk), c in sorted(groups.items()):
        n = sum(c.values())
        print(
            f"| {plat} | {chk} | {n} | {c['correct']} | {c['incorrect']} | {c['wrong-level']} | {c['unclear']} |"
        )
    print()
    print(
        "| Scope | Findings | Correct | FP | Wrong level | Unclear | Precision (fact) | Wilson 95% | Precision (fact+level) | Wilson 95% |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for scope, sel in (("Android", "android"), ("iOS", "ios"), ("Overall", None)):
        xs = [r for r in findings if sel is None or r["platform"] == sel]
        c = Counter(r["verdict"] for r in xs)
        decided = c["correct"] + c["incorrect"] + c["wrong-level"]
        fact_ok = c["correct"] + c["wrong-level"]
        lo, hi = wilson(fact_ok, decided)
        lo2, hi2 = wilson(c["correct"], decided)
        print(
            f"| {scope} | {len(xs)} | {c['correct']} | {c['incorrect']} | {c['wrong-level']} | {c['unclear']} | "
            f"{fact_ok}/{decided} = {fact_ok / decided:.3f} | [{lo:.3f}, {hi:.3f}] | "
            f"{c['correct']}/{decided} = {c['correct'] / decided:.3f} | [{lo2:.3f}, {hi2:.3f}] |"
        )
    xs = [r for r in findings if r["platform"] == "ios"]
    strict_ok = sum(
        1 for r in xs if r["verdict"] == "correct" and not r["evidence_from_metadata_only"]
    )
    dec = sum(1 for r in xs if r["verdict"] != "unclear")
    lo, hi = wilson(strict_ok, dec)
    print(
        f"iOS strict (metadata-only evidence counted as FP): {strict_ok}/{dec} = {strict_ok / dec:.3f} [{lo:.3f}, {hi:.3f}]"
    )
    xs = findings
    strict_all = sum(
        1 for r in xs if r["verdict"] == "correct" and not r["evidence_from_metadata_only"]
    )
    dec = sum(1 for r in xs if r["verdict"] != "unclear")
    lo, hi = wilson(strict_all, dec)
    print(f"Overall strict: {strict_all}/{dec} = {strict_all / dec:.3f} [{lo:.3f}, {hi:.3f}]")
    print()
    print("ok samples:", Counter((r["platform"], r["check"], r["verdict"]) for r in oks))
    print("bytes:", sum((r["fetch"]["bytes"] or 0) for r in {r["app"]: r for r in rows}.values()))


def oracle_cmd_ios(r):
    s = r["stratum"]
    if s.startswith("I1"):
        return [
            "llvm-nm -u -j BINARY",
            "llvm-otool -v -s __DATA[_CONST] __objc_selrefs BINARY",
            "plutil -convert json -o - */PrivacyInfo.xcprivacy",
        ]
    if s.startswith("I2"):
        return ["plutil -convert json -o - MANIFEST"]
    if s.startswith(("I3", "I6")):
        return [
            "llvm-nm -u -j BINARY",
            "llvm-otool -v -s __DATA[_CONST] __objc_selrefs BINARY",
            "llvm-otool -v -s __TEXT __objc_methname BINARY",
            "plutil -extract KEY raw Info.plist",
        ]
    return ["plutil -extract KEY raw -o - Payload/*.app/Info.plist"]


if __name__ == "__main__":
    main()
