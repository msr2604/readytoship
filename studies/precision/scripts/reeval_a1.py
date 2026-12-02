"""Re-apply the final RELRO rule (verify_android.relro_rule) to the A1 rows of a first-pass
android_raw.jsonl, from the llvm-objdump -p program-header excerpt stored in each row (LOAD and
RELRO header lines, each followed by its filesz/memsz/flags line). The first pass used only the
literal reading of Google's condition (3); this adds the intent reading without re-downloading.

Usage: python3 -I reeval_a1.py ANDROID_RAW_IN ANDROID_RAW_OUT
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify_android import expected_level_16k, relro_rule  # noqa: E402


def segments(excerpt):
    lines = excerpt.splitlines()
    segs = []
    for i, line in enumerate(lines):
        m = re.match(
            r"^\s*(LOAD|RELRO|GNU_RELRO)\s+off\s+\S+\s+vaddr\s+(0x[0-9a-f]+)\s+paddr\s+\S+\s+align\s+2\*\*(\d+)",
            line,
        )
        if m:
            m2 = re.search(r"filesz\s+\S+\s+memsz\s+(0x[0-9a-f]+)\s+flags\s+(\S+)", lines[i + 1])
            segs.append(
                {
                    "type": m.group(1),
                    "vaddr": int(m.group(2), 16),
                    "align": 1 << int(m.group(3)),
                    "memsz": int(m2.group(1), 16),
                    "flags": m2.group(2),
                }
            )
    return segs


def main():
    src, dst = sys.argv[1:3]
    out = []
    for line in open(src):
        r = json.loads(line)
        if r["stratum"].startswith("A1"):
            segs = segments(r["oracle_output"]["objdump"])
            loads = [s for s in segs if s["type"] == "LOAD"]
            relro = [relro_rule(s, loads) for s in segs if s["type"] != "LOAD"]
            r["oracle_output"]["relro_eval"] = relro
            load_ok = min(s["align"] for s in loads) >= 16384
            z = r["oracle_output"]["zipalign"] or {}
            probs = []
            if not load_ok:
                probs.append(f"LOAD align {min(s['align'] for s in loads)}")
            probs += [
                f"RELRO end {x['end']}: writable data on the same 16 KB page (intent reading)"
                for x in relro
                if not x["google_compliant"]
            ]
            if z and not z["status"].startswith("OK"):
                probs.append(f"zipalign {z['status']} at {z['offset']}")
            checks = []
            for ev, _ in r["evidence_confirmed"]:
                if ev.startswith("LOAD segment aligned"):
                    checks.append((ev, not load_ok))
                elif ev.startswith("GNU_RELRO ends at"):
                    endv = re.search(r"ends at (0x[0-9a-f]+)", ev).group(1)
                    checks.append(
                        (
                            ev,
                            any(x["end"] == endv and not x["google_compliant"] for x in relro),
                            {
                                "literal": any(
                                    x["end"] == endv and not x["google_compliant_literal"]
                                    for x in relro
                                )
                            },
                        )
                    )
                else:
                    checks.append((ev, not z.get("status", "OK").startswith("OK")))
            r["evidence_confirmed"] = checks
            r["oracle_problems"] = probs
            lvl = expected_level_16k(r["oracle_target"])
            if not probs:
                v, why = "incorrect", "oracle finds the library 16 KB compliant"
            elif not all(c[1] for c in checks):
                v, why = "unclear", "library fails but not every evidence line is confirmed"
            elif r["level"] != lvl:
                v, why = "wrong-level", f"expected {lvl} for target {r['oracle_target']}"
            else:
                v, why = (
                    "correct",
                    f"oracle: {'; '.join(probs)}; target {r['oracle_target']} -> {lvl}",
                )
            r["auto_verdict"], r["auto_reason"] = v, why
        out.append(json.dumps(r))
    open(dst, "w").write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
