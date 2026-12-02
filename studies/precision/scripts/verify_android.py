"""Verify the sampled Android findings with independent oracles (Android SDK build-tools 36.0.0
aapt2 + zipalign, Xcode's llvm-objdump). readytoship's own readers are not used.

Usage: python3 -I verify_android.py SAMPLE_JSON WORKDIR OUT_JSONL
Writes one JSON line per sampled item with the oracle facts and an automatic verdict; the
verdicts are then reviewed by hand (see RESULTS.md). Downloads one APK at a time and deletes it.
"""

import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch import BYTES, fetch_full, fetch_range  # noqa: E402

BT = os.path.expanduser("~/Library/Android/sdk/build-tools/36.0.0")
AAPT2 = f"{BT}/aapt2"
ZIPALIGN = f"{BT}/zipalign"
OBJDUMP = "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/llvm-objdump"
REPO = "https://f-droid.org/repo"
RANGE_OVER = 60_000_000  # bytes; larger APKs are range-read unless 16 KB facts are needed

ATTR = {
    "0x0101001e": "screenOrientation",
    "0x010104f6": "resizeableActivity",
    "0x01010560": "maxAspectRatio",
    "0x0101059b": "minAspectRatio",
    "0x01010545": "appCategory",
    "0x01010599": "foregroundServiceType",
    "0x01010000": "theme",
    "0x01010003": "name",
    "0x01010270": "targetSdkVersion",
    "0x01010271": "maxSdkVersion",
    "0x0101028e": "required",
}
OPTOUT_ATTR = (
    "0x0101069a"  # android:attr/windowOptOutEdgeToEdgeEnforcement (android-37 android.jar)
)
ORIENT = {
    0: "landscape",
    1: "portrait",
    2: "user",
    3: "behind",
    4: "sensor",
    5: "nosensor",
    6: "sensorLandscape",
    7: "sensorPortrait",
    8: "reverseLandscape",
    9: "reversePortrait",
    10: "fullSensor",
    11: "userLandscape",
    12: "userPortrait",
    13: "fullUser",
    14: "locked",
    -1: "unspecified",
}
# Values Android 16 ignores on sw600dp (behavior-changes-16, "Implementation details")
IGNORED_ORIENT = {
    "portrait",
    "reversePortrait",
    "sensorPortrait",
    "userPortrait",
    "landscape",
    "reverseLandscape",
    "sensorLandscape",
    "userLandscape",
}
FGS_FLAGS = {
    "dataSync": 0x1,
    "mediaPlayback": 0x2,
    "phoneCall": 0x4,
    "location": 0x8,
    "connectedDevice": 0x10,
    "mediaProjection": 0x20,
    "camera": 0x40,
    "microphone": 0x80,
    "health": 0x100,
    "remoteMessaging": 0x200,
    "systemExempted": 0x400,
    "shortService": 0x800,
    "mediaProcessing": 0x2000,
    "specialUse": 0x40000000,
}


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    return p.stdout + (("\n[stderr] " + p.stderr) if p.stderr.strip() else "")


# ---------------------------------------------------------------- manifest (aapt2 xmltree)
def parse_xmltree(text):
    """Return a list of elements: dict(tag, depth, attrs, children-index list) in order."""
    elems, stack = [], []
    for line in text.splitlines():
        m = re.match(r"^(\s*)E: (\S+)", line)
        if m:
            depth = len(m.group(1))
            while stack and stack[-1]["depth"] >= depth:
                stack.pop()
            e = {
                "tag": m.group(2),
                "depth": depth,
                "attrs": {},
                "parent": stack[-1] if stack else None,
            }
            elems.append(e)
            stack.append(e)
            continue
        m = re.match(
            r"^\s*A: (?:http://schemas.android.com/apk/res/android:)?(\w+)(?:\((0x[0-9a-f]+)\))?=(.*)$",
            line,
        )
        if m and stack:
            name, rid, val = m.groups()
            if rid in ATTR:
                name = ATTR[rid]
            val = val.strip()
            mm = re.match(r'^"(.*)" \(Raw: .*\)$', val)
            if mm:
                val = mm.group(1)
            stack[-1]["attrs"][name] = val
    return elems


def manifest_facts(apk):
    xml = run([AAPT2, "dump", "xmltree", "--file", "AndroidManifest.xml", apk])
    els = parse_xmltree(xml)
    root = next(e for e in els if e["tag"] == "manifest")
    pkg = root["attrs"].get("package")
    app = next((e for e in els if e["tag"] == "application"), None)
    sdk = next((e for e in els if e["tag"] == "uses-sdk"), None)
    target = (
        int(sdk["attrs"]["targetSdkVersion"])
        if sdk and re.fullmatch(r"\d+", sdk["attrs"].get("targetSdkVersion", ""))
        else None
    )
    perms = [
        (e["attrs"].get("name"), e["attrs"].get("maxSdkVersion"))
        for e in els
        if e["tag"] in ("uses-permission", "uses-permission-sdk-23")
    ]
    feats = [
        (e["attrs"].get("name"), e["attrs"].get("required"))
        for e in els
        if e["tag"] == "uses-feature"
    ]
    acts = []
    for e in els:
        if e["tag"] in ("activity", "activity-alias"):
            launcher = any(
                c["tag"] == "category"
                and c["attrs"].get("name") == "android.intent.category.LAUNCHER"
                for c in els
                if _ancestor(c, e)
            )
            acts.append({"tag": e["tag"], **e["attrs"], "launcher": launcher})
    svcs = [dict(e["attrs"]) for e in els if e["tag"] == "service"]
    props = [
        (
            e["parent"]["tag"],
            e["parent"]["attrs"].get("name"),
            e["attrs"].get("name"),
            e["attrs"].get("value"),
        )
        for e in els
        if e["tag"] == "property"
    ]
    return {
        "package": pkg,
        "target": target,
        "permissions": perms,
        "features": feats,
        "app_attrs": dict(app["attrs"]) if app else {},
        "activities": acts,
        "services": svcs,
        "properties": props,
        "xmltree_excerpt_len": len(xml),
    }, xml


def _ancestor(c, e):
    p = c["parent"]
    while p is not None:
        if p is e:
            return True
        p = p["parent"]
    return False


def int_val(v):
    if v is None:
        return None
    try:
        return int(v, 0)
    except ValueError:
        try:
            return int(float(v))
        except ValueError:
            return v


# ---------------------------------------------------------------- styles (aapt2 dump resources)
def styles(apk):
    text = run([AAPT2, "dump", "resources", apk])
    res, cur, cfg = {}, None, None
    for line in text.splitlines():
        m = re.match(r"^\s*resource (0x[0-9a-f]+) style/(\S+)", line)
        if m:
            cur = {"id": m.group(1), "name": m.group(2), "configs": []}
            res[m.group(1)] = cur
            continue
        if re.match(r"^\s*resource ", line):
            cur = None
            continue
        if cur is None:
            continue
        m = re.match(
            r"^\s*\((.*?)\) \(style\).*?(?:parent=(\S+)(?: \((0x[0-9a-f]+)\))?)?\s*$", line
        )
        if m:
            cfg = {
                "config": m.group(1),
                "parent_raw": m.group(2),
                "parent": m.group(3) or m.group(2),
                "attrs": {},
            }
            cur["configs"].append(cfg)
            continue
        m = re.match(r"^\s+(\S+?)(?:\((0x[0-9a-f]+)\))?=(.*)$", line)
        if m and cur["configs"]:
            key = m.group(2) or m.group(1)
            cur["configs"][-1]["attrs"][key] = m.group(3)
    return res, text


def optout_styles(res):
    """style id -> list of configs in which the style (or an ancestor in the same or default
    config) sets windowOptOutEdgeToEdgeEnforcement=true."""
    out = {}

    def resolve(sid, depth=0):
        s = res.get(sid)
        if s is None or depth > 30:
            return []
        hits = []
        for c in s["configs"]:
            v = c["attrs"].get(OPTOUT_ATTR) or c["attrs"].get(
                "android:attr/windowOptOutEdgeToEdgeEnforcement"
            )
            if v is not None:
                if v.strip() == "true":
                    hits.append(f"{c['config'] or 'default'}:own")
                continue
            p = c["parent"]
            if p and p.startswith("0x7f"):
                for h in resolve(p, depth + 1):
                    hits.append(f"{c['config'] or 'default'}:via {res[p]['name']}[{h}]")
        return hits

    for sid in res:
        h = resolve(sid)
        if h:
            out[sid] = h
    return out


# ---------------------------------------------------------------- ELF (llvm-objdump -p)
def relro_rule(r, loads):
    """Google, page-sizes "Check the RELRO security flag": compliant if (1) no GNU_RELRO, (2) the
    RELRO end (VirtAddr+MemSiz) is a multiple of 0x4000, or (3) GNU_RELRO occupies the rest of
    its containing LOAD. Two readings of (3) are recorded:
      literal: LOAD.VirtAddr+LOAD.MemSiz == RELRO.VirtAddr+RELRO.MemSiz
      intent : RELRO covers the rest of its LOAD (RELRO end >= LOAD end) and no other writable
               LOAD starts before the next 16 KB boundary (the page's Example 4 / SIGSEGV hazard)
    `google_compliant` is the intent reading, the primary oracle in this study."""
    end = r["vaddr"] + r["memsz"]
    page_end = (end + 0x3FFF) & ~0x3FFF
    cont = next((s for s in loads if s["vaddr"] <= r["vaddr"] < s["vaddr"] + s["memsz"]), None)
    cont_end = cont["vaddr"] + cont["memsz"] if cont else None
    aligned = end % 0x4000 == 0
    literal3 = cont_end == end
    covers = cont_end is not None and cont_end <= end
    other_w = [
        s
        for s in loads
        if s is not cont
        and "w" in (s["flags"] or "")
        and s["vaddr"] < page_end
        and s["vaddr"] + s["memsz"] > end
    ]
    intent3 = covers and not other_w
    nxt = min((s["vaddr"] for s in loads if s["vaddr"] >= end), default=None)
    return {
        "end": hex(end),
        "containing_load_end": hex(cont_end) if cont_end else None,
        "end_16k_aligned": aligned,
        "relro_fills_load_literal": literal3,
        "relro_covers_rest_of_load": covers,
        "writable_load_on_same_16k_page": [hex(s["vaddr"]) for s in other_w],
        "google_compliant_literal": aligned or literal3,
        "google_compliant": aligned or intent3,
        "next_load_vaddr": hex(nxt) if nxt is not None else None,
    }


def elf_facts(path):
    with open(path, "rb") as f:
        if f.read(4) != b"\x7fELF":
            return {"is_elf": False}
    text = run([OBJDUMP, "-p", path])
    segs = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(
            r"^\s*(LOAD|RELRO|GNU_RELRO|DYNAMIC|TLS|NOTE|EH_FRAME|STACK|PHDR|INTERP|\S+)\s+off\s+(0x[0-9a-f]+)\s+vaddr\s+(0x[0-9a-f]+)\s+paddr\s+(0x[0-9a-f]+)\s+align\s+2\*\*(\d+)",
            line,
        )
        if m and i + 1 < len(lines):
            m2 = re.search(
                r"filesz\s+(0x[0-9a-f]+)\s+memsz\s+(0x[0-9a-f]+)\s+flags\s+(\S+)", lines[i + 1]
            )
            segs.append(
                {
                    "type": m.group(1),
                    "vaddr": int(m.group(3), 16),
                    "align": 1 << int(m.group(5)),
                    "memsz": int(m2.group(2), 16) if m2 else None,
                    "flags": m2.group(3) if m2 else None,
                }
            )
    loads = [s for s in segs if s["type"] == "LOAD"]
    relro = [s for s in segs if s["type"] in ("RELRO", "GNU_RELRO")]
    min_align = min((s["align"] for s in loads), default=None)
    relro_eval = [relro_rule(r, loads) for r in relro]
    excerpt = "\n".join(l for l in lines if re.search(r"LOAD|RELRO|filesz", l))[:1500]
    return {
        "is_elf": True,
        "min_load_align": min_align,
        "load_ok": min_align is not None and min_align >= 16384,
        "relro": relro_eval,
        "relro_ok": all(x["google_compliant"] for x in relro_eval),
        "objdump_excerpt": excerpt,
    }


def zipalign_facts(apk):
    text = run([ZIPALIGN, "-c", "-P", "16", "-v", "4", apk])
    libs = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s+(lib/\S+\.so)\s+\((.*)\)\s*$", line)
        if m:
            libs[m.group(2)] = {"offset": int(m.group(1)), "status": m.group(3)}
    tail = text.strip().splitlines()[-1] if text.strip() else ""
    return libs, tail


# ---------------------------------------------------------------- per-app facts
def needs_full(items):
    return any(it["stratum"].startswith(("A1", "A2")) for it in items)


def app_facts(apk, items, work):
    facts = {}
    man, xml = manifest_facts(apk)
    facts["manifest"] = man
    facts["badging"] = run([AAPT2, "dump", "badging", apk])[:20000]
    if any(it["stratum"].startswith("A5b") for it in items):
        res, _ = styles(apk)
        facts["styles"] = {
            sid: {"name": s["name"], "configs": s["configs"]} for sid, s in res.items()
        }
        facts["optout"] = optout_styles(res)
    if needs_full(items):
        libdir = os.path.join(work, "libs")
        os.makedirs(libdir, exist_ok=True)
        subprocess.run(
            ["unzip", "-qq", "-o", apk, "lib/arm64-v8a/*", "lib/x86_64/*", "-d", libdir],
            capture_output=True,
        )
        elfs = {}
        for abi in ("arm64-v8a", "x86_64"):
            d = os.path.join(libdir, "lib", abi)
            if os.path.isdir(d):
                for fn in sorted(os.listdir(d)):
                    if fn.endswith(".so"):
                        elfs[f"lib/{abi}/{fn}"] = elf_facts(os.path.join(d, fn))
        facts["elf"] = elfs
        facts["zipalign"], facts["zipalign_tail"] = zipalign_facts(apk)
    return facts


# ---------------------------------------------------------------- judging
def lib_problems(path, facts):
    e = facts["elf"].get(path)
    if e is None:
        return None, "library not found in APK"
    if not e["is_elf"]:
        return [], "not ELF"
    probs = []
    if not e["load_ok"]:
        probs.append(f"LOAD align {e['min_load_align']}")
    for r in e["relro"]:
        if not r["google_compliant"]:
            probs.append(
                f"RELRO end {r['end']} not 16K-aligned, containing LOAD ends {r['containing_load_end']}"
            )
    z = facts["zipalign"].get(path)
    if z and not z["status"].startswith("OK"):
        probs.append(f"zipalign {z['status']} at {z['offset']}")
    return probs, None


def expected_level_16k(target):
    return "due" if target is not None and target >= 35 else "breaks"


def judge(it, facts):
    f = it["finding"]
    st = it["stratum"]
    man = facts["manifest"]
    target = man["target"]
    out = {"oracle_target": target}
    if st.startswith("A1"):
        path = f["subject"]
        probs, err = lib_problems(path, facts)
        e = facts["elf"].get(path, {})
        out["oracle_output"] = {
            "objdump": e.get("objdump_excerpt"),
            "relro_eval": e.get("relro"),
            "zipalign": facts["zipalign"].get(path),
        }
        ev_checks = []
        for ev in f["evidence"]:
            if ev.startswith("LOAD segment aligned"):
                ev_checks.append((ev, not e.get("load_ok", True)))
            elif ev.startswith("GNU_RELRO ends at"):
                endv = re.search(r"ends at (0x[0-9a-f]+)", ev).group(1)
                ok = any(r["end"] == endv and not r["google_compliant"] for r in e.get("relro", []))
                ev_checks.append((ev, ok))
            elif ev.startswith("stored uncompressed at offset"):
                off = int(re.search(r"offset (\d+)", ev).group(1))
                z = facts["zipalign"].get(path) or {}
                ev_checks.append((ev, not z.get("status", "OK").startswith("OK")))
            else:
                ev_checks.append((ev, None))
        out["evidence_confirmed"] = ev_checks
        out["oracle_problems"] = probs
        lvl = expected_level_16k(target)
        if err:
            v, why = "unclear", err
        elif not probs:
            v, why = "incorrect", "oracle finds the library 16 KB compliant"
        elif not all(c for _, c in ev_checks):
            v, why = "unclear", "library fails but not every evidence line is confirmed"
        elif f["level"] != lvl:
            v, why = "wrong-level", f"expected {lvl} for target {target}"
        else:
            v, why = "correct", f"oracle: {'; '.join(probs)}; target {target} -> {lvl}"
        return v, why, out
    if st.startswith("A2"):
        misses = {}
        for path in facts["elf"]:
            probs, err = lib_problems(path, facts)
            if probs:
                misses[path] = probs
        literal = {
            p: [r for r in e.get("relro", []) if not r["google_compliant_literal"]]
            for p, e in facts["elf"].items()
            if e.get("is_elf")
        }
        literal = {p: v for p, v in literal.items() if v}
        out["oracle_output"] = {
            "libs_checked": len(facts["elf"]),
            "literal_reading_failures": literal,
            "elf_libs": sum(1 for x in facts["elf"].values() if x["is_elf"]),
            "zipalign_tail": facts["zipalign_tail"],
            "problems": misses,
        }
        if misses:
            return "miss", f"oracle finds problems the tool reported ok: {misses}", out
        return (
            "correct",
            f"all {out['oracle_output']['elf_libs']} 64-bit ELF libs pass LOAD align, RELRO rule and zipalign -P 16",
            out,
        )
    if st.startswith(("A3", "A4")):
        name = f["subject"]
        act = next((a for a in man["activities"] if a.get("name") == name), None)
        game = int_val(man["app_attrs"].get("appCategory")) == 0
        req_feats = [
            n
            for n, r in man["features"]
            if r not in ("false", "0x0", "0")
            and n
            in (
                "android.software.leanback",
                "android.hardware.type.watch",
                "android.hardware.type.automotive",
            )
        ]
        out["oracle_output"] = {
            "activity": act,
            "appCategory": man["app_attrs"].get("appCategory"),
            "required_formfactor_features": req_feats,
            "package": man["package"],
            "app_class": man["app_attrs"].get("name"),
            "launchers": [a["name"] for a in man["activities"] if a["launcher"]],
            "properties": man["properties"],
        }
        if act is None:
            return "incorrect", "activity not in manifest", out
        limits = []
        o = int_val(act.get("screenOrientation"))
        if isinstance(o, int) and ORIENT.get(o) in IGNORED_ORIENT:
            limits.append(f'screenOrientation="{ORIENT[o]}"')
        elif isinstance(o, str):
            limits.append(f"screenOrientation={o} (reference)")
        if act.get("resizeableActivity") in ("false", "0x0"):
            limits.append('resizeableActivity="false"')
        if act.get("maxAspectRatio"):
            limits.append(f"maxAspectRatio={act['maxAspectRatio']}")
        if act.get("minAspectRatio"):
            limits.append(f"minAspectRatio={act['minAspectRatio']}")
        out["oracle_limits"] = limits
        claimed = [ev for ev in f["evidence"]]
        missing = [
            c
            for c in claimed
            if not any(c.split("=")[0] in l and c.split("=")[1].strip('"') in l for l in limits)
        ]
        if missing:
            return "incorrect", f"claimed limits not found: {missing}; oracle limits {limits}", out
        if game:
            return "incorrect", "app is appCategory=game (exempt)", out
        if req_feats:
            return "unclear", f"not a phone app: {req_feats}", out
        if "(launcher)" in f["title"] and not act["launcher"]:
            return "unclear", "title says launcher but activity has no LAUNCHER filter", out
        return (
            "correct",
            f"manifest: {name} sets {', '.join(limits)}; target {target}; not a game",
            out,
        )
    if st.startswith("A5a"):
        tv = any(
            n == "android.software.leanback" and r not in ("false", "0x0")
            for n, r in man["features"]
        )
        out["oracle_output"] = {"targetSdkVersion": target, "leanback_required": tv}
        if target is None or target >= 35:
            return "incorrect", f"target {target}", out
        if tv:
            return "incorrect", "TV app", out
        return "correct", f"targetSdkVersion={target} < 35; phone app", out
    if st.startswith("A5b"):
        sname = f["subject"].split("/", 1)[1]
        sid = next((k for k, s in facts["styles"].items() if s["name"] == sname), None)
        m = re.search(r"\(used by (.+)\)", f["title"])
        user = m.group(1) if m else None
        acts = [
            a
            for a in man["activities"]
            if a.get("name", "").split(".")[-1] == user
            or a.get("name", "").endswith("$" + str(user))
        ]
        app_theme = man["app_attrs"].get("theme")
        themes = [(a["name"], a.get("theme") or f"(app) {app_theme}") for a in acts]
        out["oracle_output"] = {
            "style_id": sid,
            "optout_hits": facts["optout"].get(sid),
            "activity_themes": themes,
            "app_theme": app_theme,
            "target": target,
        }
        if sid is None or sid not in facts["optout"]:
            return "incorrect", "style does not set windowOptOutEdgeToEdgeEnforcement=true", out
        uses = [n for n, t in themes if t.endswith(f"@{sid}")]
        if not uses:
            return "incorrect", f"no activity named {user} uses {sid}: {themes}", out
        if target is None or target < 35:
            return "wrong-level", f"target {target}", out
        return (
            "correct",
            f"{sname} ({sid}) opts out [{facts['optout'][sid]}]; {uses[0]} uses it; target {target}",
            out,
        )
    if st.startswith("A6"):
        perms = {n: mx for n, mx in man["permissions"]}
        out["oracle_output"] = {
            "services": [s for s in man["services"] if "foregroundServiceType" in s],
            "permissions": man["permissions"],
            "target": target,
        }
        subj = f["subject"]
        if f["check"] == "play-permissions":
            p = f["evidence"][0]
            if p in perms and perms[p] is None:
                return "correct", f"uses-permission {p} (no maxSdkVersion)", out
            return (
                "incorrect",
                f"{p} not requested on current Android ({perms.get(p, 'absent')})",
                out,
            )
        if subj.startswith("play-declaration:"):
            typ = subj.split(":")[1]
            svcs = [
                s
                for s in man["services"]
                if int_val(s.get("foregroundServiceType", "0"))
                and int_val(s["foregroundServiceType"]) & FGS_FLAGS[typ]
            ]
            if svcs and target and target >= 34:
                return (
                    "correct",
                    f"{svcs[0].get('name')} has foregroundServiceType {typ}; target {target}",
                    out,
                )
            return "incorrect", f"no service of type {typ} (target {target})", out
        svc, perm = subj.split(":")
        s = next((x for x in man["services"] if x.get("name") == svc), None)
        has = perm in perms and perms[perm] is None
        out["oracle_output"]["service"] = s
        if s is None:
            return "incorrect", "service not found", out
        if has:
            return "incorrect", f"{perm} is requested", out
        return (
            "correct",
            f"{svc} foregroundServiceType={s.get('foregroundServiceType')}; {perm} not requested ({perms.get(perm, 'absent')}); target {target}",
            out,
        )
    if st.startswith("A7"):
        req = [
            n
            for n, r in man["features"]
            if r not in ("false", "0x0")
            and n
            in (
                "android.software.leanback",
                "android.hardware.type.watch",
                "android.hardware.type.automotive",
            )
        ]
        out["oracle_output"] = {"targetSdkVersion": target, "required_formfactor_features": req}
        if target is None or target >= 36:
            return "incorrect", f"target {target}", out
        if req:
            return "wrong-level", f"form factor features {req}", out
        return (
            "correct",
            f"targetSdkVersion={target} < 36 (phone level since 2026-08-31, extension to 2026-11-01)",
            out,
        )
    return "unclear", "no judge", out


def main():
    sample_path, work, out_path = sys.argv[1:4]
    sample = json.load(open(sample_path))
    items = []
    for st, xs in sample["android"].items():
        for x in xs:
            items.append({**x, "stratum": st})
    by_app = {}
    for it in items:
        by_app.setdefault(it["app"], []).append(it)
    done = set()
    if os.path.exists(out_path):
        done = {json.loads(l)["id"] for l in open(out_path)}
    with open(out_path, "a") as out:
        for app, its in by_app.items():
            if all(i["id"] in done for i in its):
                continue
            d = os.path.join(work, app)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            apk = os.path.join(d, "app.apk")
            url = REPO + its[0]["file"]
            if its[0]["size"] > RANGE_OVER and not needs_full(its):
                got = fetch_range(
                    url,
                    its[0]["size"],
                    lambda n: n in ("AndroidManifest.xml", "resources.arsc"),
                    apk,
                )
                got.pop("all_names", None)
            else:
                got = fetch_full(url, its[0]["sha256"], apk)
            print(
                app,
                got.get("mode"),
                got.get("bytes"),
                got.get("sha256_ok", got.get("size_ok")),
                file=sys.stderr,
                flush=True,
            )
            facts = app_facts(apk, its, d)
            for it in its:
                v, why, extra = judge(it, facts)
                rec = {
                    "id": it["id"],
                    "stratum": it["stratum"],
                    "app": app,
                    "url": url,
                    "fetch": got,
                    "check": it["finding"]["check"],
                    "level": it["finding"]["level"],
                    "claim": it["finding"]["title"],
                    "subject": it["finding"]["subject"],
                    "evidence": it["finding"].get("evidence"),
                    "oracle_commands": oracle_cmds(it),
                    **extra,
                    "auto_verdict": v,
                    "auto_reason": why,
                }
                out.write(json.dumps(rec) + "\n")
                out.flush()
            shutil.rmtree(d, ignore_errors=True)
    print("bytes", BYTES, file=sys.stderr)


def oracle_cmds(it):
    st = it["stratum"]
    c = ["aapt2 dump xmltree --file AndroidManifest.xml APK", "aapt2 dump badging APK"]
    if st.startswith(("A1", "A2")):
        c += [
            "unzip APK lib/arm64-v8a/* lib/x86_64/*",
            "llvm-objdump -p LIB.so",
            "zipalign -c -P 16 -v 4 APK",
        ]
    if st.startswith("A5b"):
        c += ["aapt2 dump resources APK"]
    return c


if __name__ == "__main__":
    main()
