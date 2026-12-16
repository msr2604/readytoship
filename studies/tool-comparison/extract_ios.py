import json
import pathlib
import re
import sys

O = pathlib.Path(sys.argv[1])
cases = [p.name[: -len(".greenlight.txt")] for p in sorted(O.glob("*.greenlight.txt"))]


def js(t):
    try:
        return json.JSONDecoder().raw_decode(t[t.index("{") :])[0]
    except Exception:
        return {}


def get(k, t):
    if k == "readytoship":
        return re.findall(r"^\s+- \((\w+)\) (.*)$", t, re.M)
    if k == "greenlight":
        return re.findall(r"^\s+\[(\w+)\]\s+(.*)$", t, re.M)
    if k == "devsemih":
        return list(
            dict.fromkeys(
                re.findall(r"^(LIKELY[^:]*|FLAG[^:]*|WARN[^:]*|POSSIBLE[^:]*):\s*(.*)$", t, re.M)
            )
        )
    if k == "preflightios":
        return [
            (f["severity"], r["rule"] + ": " + f["message"])
            for r in js(t).get("runs", [])
            if r["status"] == "fail"
            for f in r["findings"]
        ]
    if k == "rejectproof":
        return [
            (
                f["status"],
                f["id"]
                + " "
                + f["title"]
                + ((": " + str(f.get("detail") or f.get("evidence") or ""))[:80]),
            )
            for f in js(t).get("findings", [])
            if f["status"] in ("fail", "warn")
        ]


T = ["readytoship", "greenlight", "devsemih", "preflightios", "rejectproof"]
base = {k: set(get(k, (O / f"ok-app.{k}.txt").read_text())) for k in T}
for c in cases:
    print("\n###", c)
    for k in T:
        r = get(k, (O / f"{c}.{k}.txt").read_text())
        new = [x for x in r if x not in base[k]] if c != "ok-app" else r
        print(f"  {k:13}", " | ".join(f"{a}: {b[:170]}" for a, b in new) or "-")
