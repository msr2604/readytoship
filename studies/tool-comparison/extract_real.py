import json
import pathlib
import re
import sys

H = pathlib.Path(__file__).parent
O = pathlib.Path(sys.argv[1])


def mod(n):
    src = re.split(r"^(?:TOOLS|T) = \[", (H / n).read_text(), flags=re.M)[0]
    ns = {}
    sys.argv = ["x", str(O)]
    exec(src, ns)
    return ns["get"]


A, I = mod("extract_android.py"), mod("extract_ios.py")
t = json.load(open(O / "truth.json"))
for app, v in t.items():
    print("\n###", app)
    if "target" in v:
        print(
            "  TRUTH target",
            v["target"],
            "debuggable",
            v["debuggable"],
            "zip16",
            v["zipalign16"],
            "LOAD<16K",
            len(v["load_fail"]),
            "RELRO bad",
            len(v["relro_fail"]),
            "no RELRO",
            len(v["no_relro"]),
            "of",
            v["libs64"],
        )
    else:
        print("  TRUTH", {k: x for k, x in v["info"].items() if x not in (None,)})
        print("   purpose", v["purpose"])
        print("   symbols", sorted({s for x in v["symbols"].values() for s in x}))
        print(
            "   declared",
            sorted(
                {
                    c[0][34:]
                    for x in v["manifests"].values()
                    if isinstance(x, list)
                    for c in x
                    if c[0]
                }
            ),
        )
    for p in sorted(O.glob(app + ".*.txt")):
        k = p.name[len(app) + 1 : -4]
        g = (A if "target" in v else I)(k, p.read_text()) or []
        if k == "gpc":
            g = [x for x in g if x[0] != "info"]
        print(f"  {k:13}", len(g), " | ".join(f"{a}: {b[:120]}" for a, b in g[:9]))
