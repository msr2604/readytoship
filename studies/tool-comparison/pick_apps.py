"""Picks the real apps with a fixed seed, from the app lists of the November 2026 study."""

import json
import random
import sys

D = sys.argv[1]
rnd = random.Random(20261215)
idx = json.load(open(f"{D}/fdroid/index-v2.json"))["packages"]
sha = {
    v["file"]["name"]: v["file"]["sha256"]
    for p in idx.values()
    for v in p["versions"].values()
    if "file" in v
}
rows = sorted((json.loads(l) for l in open(f"{D}/fdroid/scan.jsonl")), key=lambda r: r["package"])
rows = [r for r in rows if r.get("ok") and r.get("libs_64") and r["size"] <= 70e6]
bad = lambda r: any(
    f["check"] == "16kb-pages" and f["level"] not in ("ok", "note") for f in r["findings"]
)
a = rnd.sample([r for r in rows if bad(r)], 3) + rnd.sample([r for r in rows if not bad(r)], 3)
ios = sorted(
    (json.loads(l) for l in open(f"{D}/ios-census/population.jsonl")), key=lambda r: r["repo"] or ""
)
ios = [
    r
    for r in ios
    if r["repo"]
    and r.get("status") == "ipa"
    and r["ipa_url"].startswith("https://github.com/")
    and r.get("recent")
    and r.get("open_license")
    and r["ipa_size"] <= 80e6
]
i = rnd.sample(ios, 4)
json.dump(
    {
        "android": [
            {
                "id": r["package"],
                "version": r["version"],
                "url": "https://f-droid.org/repo" + r["file"],
                "sha256": sha.get(r["file"]),
                "size": r["size"],
            }
            for r in a
        ],
        "ios": [
            {"id": r["repo"], "version": r["tag"], "url": r["ipa_url"], "size": r["ipa_size"]}
            for r in i
        ],
    },
    sys.stdout,
    indent=1,
)
