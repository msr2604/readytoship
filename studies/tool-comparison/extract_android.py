import json
import pathlib
import re
import sys

O = pathlib.Path(sys.argv[1])
cases = [p.name[: -len(".aac.apk.txt")] for p in sorted(O.glob("*.aac.apk.txt"))]


def js(t):
    i = min([x for x in (t.find("{"), t.find("[")) if x >= 0], default=-1)
    try:
        return json.JSONDecoder().raw_decode(t[i:])[0]
    except Exception:
        return None


def get(tool, t):
    if tool == "readytoship":
        return re.findall(r"^\s+- \((\w+)\) (.*)$", t, re.M)
    d = js(t)
    if tool == "greenlight":
        return [(f["severity"], f["title"]) for f in (d or {}).get("findings", [])]
    if tool == "gpc":
        return [(f["severity"], f["title"]) for f in (d or {}).get("findings", [])]
    if tool == "playpreflight":
        return [
            (c["status"], c["id"] + ": " + c["detail"])
            for c in (d or {}).get("checks", [])
            if c["status"] not in ("pass", "skip")
        ]
    if tool == "aac":
        return [
            (
                x["status"],
                x["path"].split("!")[-1]
                + " load=%s relro=%s zip=%s"
                % (
                    x.get("loadAlign"),
                    [r["ok"] for r in x.get("relro") or []],
                    x.get("zip", {}).get("ok"),
                ),
            )
            for x in d or []
            if x["status"] != "OK"
        ]
    if tool == "devsemih":
        return [
            (m[0], m[1])
            for m in re.findall(
                r"^(LIKELY[^:]*|FLAG[^:]*|WARN[^:]*|REJECT[^:]*|FAIL[^:]*|BLOCK[^:]*|\[[A-Z ]+\]|POSSIBLE[^:]*):?\s*(.*)$",
                t,
                re.M,
            )
        ]


TOOLS = [
    "readytoship.apk",
    "readytoship.aab",
    "greenlight.apk",
    "greenlight.aab",
    "devsemih.apk",
    "devsemih.aab",
    "playpreflight.apk",
    "gpc.aab",
    "aac.apk",
]
base = {k: set(get(k.split(".")[0], (O / f"ok-phone.{k}.txt").read_text())) for k in TOOLS}
for c in cases:
    print("\n###", c)
    for k in TOOLS:
        r = get(k.split(".")[0], (O / f"{c}.{k}.txt").read_text())
        new = [x for x in r if x not in base[k]] if c != "ok-phone" else r
        print(f"  {k:18}", " | ".join(f"{a}: {b[:150]}" for a, b in new) or "-")
