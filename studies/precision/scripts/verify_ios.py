"""Verify the sampled iOS findings with independent oracles: unzip, /usr/bin/plutil, Xcode's
llvm-nm (imported symbols) and llvm-otool (-v -s __DATA* __objc_selrefs: selectors the code
sends). readytoship's own readers are not used.

Usage: python3 -I verify_ios.py SAMPLE_JSON WORKDIR OUT_JSONL
Writes one JSON line per sampled item with oracle facts and an automatic verdict, reviewed by
hand afterwards. One IPA at a time; each is deleted after use.
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch import BYTES, HTTPRangeFile, fetch_full  # noqa: E402

TC = "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin"
NM, OTOOL = f"{TC}/llvm-nm", f"{TC}/llvm-otool"
RANGE_OVER = 60_000_000

# Apple, "Describing use of required reason API": APIs per category (symbol names as imported).
CATEGORY_APIS = {
    "UserDefaults": {"_OBJC_CLASS_$_NSUserDefaults"},
    "SystemBootTime": {"_mach_absolute_time", "systemUptime"},
    "FileTimestamp": {
        "_stat",
        "_fstat",
        "_fstatat",
        "_lstat",
        "_getattrlist",
        "_getattrlistbulk",
        "_fgetattrlist",
        "_getattrlistat",
        "creationDate",
        "modificationDate",
        "fileModificationDate",
        "_NSFileCreationDate",
        "_NSFileModificationDate",
        "_NSURLContentModificationDateKey",
        "_NSURLCreationDateKey",
    },
    "DiskSpace": {
        "_statfs",
        "_statvfs",
        "_fstatfs",
        "_fstatvfs",
        "_getattrlist",
        "_fgetattrlist",
        "_getattrlistat",
        "_NSFileSystemFreeSize",
        "_NSFileSystemSize",
        "_NSURLVolumeAvailableCapacityKey",
        "_NSURLVolumeAvailableCapacityForImportantUsageKey",
        "_NSURLVolumeAvailableCapacityForOpportunisticUsageKey",
        "_NSURLVolumeTotalCapacityKey",
    },
    "ActiveKeyboards": {"activeInputModes"},
}
# Protected-resource classes / selectors -> acceptable Info.plist keys (for the miss check).
PROTECTED = [
    (
        "location",
        ["_OBJC_CLASS_$_CLLocationManager"],
        ["NSLocationWhenInUseUsageDescription", "NSLocationAlwaysAndWhenInUseUsageDescription"],
    ),
    (
        "camera/microphone capture",
        ["_OBJC_CLASS_$_AVCaptureDevice", "_OBJC_CLASS_$_AVCaptureSession"],
        ["NSCameraUsageDescription", "NSMicrophoneUsageDescription"],
    ),
    (
        "photo library",
        ["_OBJC_CLASS_$_PHPhotoLibrary", "_OBJC_CLASS_$_PHAsset"],
        ["NSPhotoLibraryUsageDescription", "NSPhotoLibraryAddUsageDescription"],
    ),
    ("contacts", ["_OBJC_CLASS_$_CNContactStore"], ["NSContactsUsageDescription"]),
    (
        "calendars",
        [
            "requestFullAccessToEventsWithCompletion:",
            "requestWriteOnlyAccessToEventsWithCompletion:",
            "requestAccessToEntityType:completion:",
        ],
        [
            "NSCalendarsFullAccessUsageDescription",
            "NSCalendarsWriteOnlyAccessUsageDescription",
            "NSRemindersFullAccessUsageDescription",
        ],
    ),
    (
        "bluetooth",
        ["_OBJC_CLASS_$_CBCentralManager", "_OBJC_CLASS_$_CBPeripheralManager"],
        ["NSBluetoothAlwaysUsageDescription"],
    ),
    (
        "motion",
        ["_OBJC_CLASS_$_CMMotionActivityManager", "_OBJC_CLASS_$_CMPedometer"],
        ["NSMotionUsageDescription"],
    ),
    (
        "health",
        ["_OBJC_CLASS_$_HKHealthStore"],
        ["NSHealthShareUsageDescription", "NSHealthUpdateUsageDescription"],
    ),
    ("speech", ["_OBJC_CLASS_$_SFSpeechRecognizer"], ["NSSpeechRecognitionUsageDescription"]),
    (
        "media library",
        ["_OBJC_CLASS_$_MPMediaLibrary", "_OBJC_CLASS_$_MPMediaQuery"],
        ["NSAppleMusicUsageDescription"],
    ),
    (
        "tracking",
        ["requestTrackingAuthorizationWithCompletionHandler:"],
        ["NSUserTrackingUsageDescription"],
    ),
    (
        "microphone (record permission)",
        ["requestRecordPermission:", "requestRecordPermissionWithCompletionHandler:"],
        ["NSMicrophoneUsageDescription"],
    ),
    ("face id", ["evaluatePolicy:localizedReason:reply:"], ["NSFaceIDUsageDescription"]),
    (
        "nfc",
        ["_OBJC_CLASS_$_NFCNDEFReaderSession", "_OBJC_CLASS_$_NFCTagReaderSession"],
        ["NFCReaderUsageDescription"],
    ),
    ("homekit", ["_OBJC_CLASS_$_HMHomeManager"], ["NSHomeKitUsageDescription"]),
]


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    return p.stdout, p.stderr, p.returncode


def plist_key(path, key):
    out, err, rc = run(["/usr/bin/plutil", "-extract", key, "raw", "-o", "-", path])
    return out.strip() if rc == 0 else None


def plist_json(path):
    out, err, rc = run(["/usr/bin/plutil", "-convert", "json", "-o", "-", path])
    if rc == 0:
        return json.loads(out)
    out, err, rc = run(["/usr/bin/plutil", "-p", path])
    return {"_plutil_p": out, "_error": err}


def text_base(path):
    o, _, _ = run([OTOOL, "-l", path])
    m = re.search(r"segname __TEXT\n\s+vmaddr (0x[0-9a-f]+)", o)
    return int(m.group(1), 16) if m else 0


def methname_map(path):
    o, _, _ = run([OTOOL, "-v", "-s", "__TEXT", "__objc_methname", path])
    out = {}
    for l in o.splitlines():
        m = re.match(r"^([0-9a-f]{8,16})\s+(\S+)$", l)
        if m:
            out[int(m.group(1), 16)] = m.group(2)
    return out


def binary_syms(path):
    """Imported symbols (llvm-nm -u) and selectors the code references: __objc_selrefs entries
    (llvm-otool -v; chained-fixup rebase values decoded by hand: low 36 bits = target offset
    from the __TEXT vmaddr) plus objc_msgSend$<selector> stub symbols (llvm-nm)."""
    out, _, _ = run([NM, "-u", "-j", path])
    imports = set(l.strip() for l in out.splitlines() if l.strip())
    sels = set()
    names = None
    base = None
    for seg in ("__DATA", "__DATA_CONST"):
        o, _, _ = run([OTOOL, "-v", "-s", seg, "__objc_selrefs", path])
        for l in o.splitlines():
            m = re.search(r"__objc_methname:(\S+)", l)
            if m:
                sels.add(m.group(1))
                continue
            m = re.match(r"^[0-9a-f]+\s+(0x[0-9a-f]+) \(not in a literal section\)", l)
            if m:
                if names is None:
                    names, base = methname_map(path), text_base(path)
                v = int(m.group(1), 16)
                for cand in (base + (v & 0xFFFFFFFFF), v & 0xFFFFFFFFF):
                    if cand in names:
                        sels.add(names[cand])
                        break
    allsyms, _, _ = run([NM, "-j", path])
    for l in allsyms.splitlines():
        if l.startswith("_objc_msgSend$"):
            sels.add(l[len("_objc_msgSend$") :].strip())
    return imports, sels


def string_sections(path, s):
    """Which Mach-O sections hold the raw bytes of string s (llvm-otool -l section offsets)."""
    data = open(path, "rb").read()
    offs = [m.start() for m in re.finditer(re.escape(s.encode()), data)]
    if not offs:
        return []
    o, _, _ = run([OTOOL, "-l", path])
    secs = []
    for m in re.finditer(
        r"sectname (\S+)\n\s+segname (\S+)\n.*?size (0x[0-9a-f]+)\n\s+offset (\d+)", o, re.S
    ):
        secs.append((m.group(2) + "," + m.group(1), int(m.group(4)), int(m.group(3), 16)))
    found = set()
    for off in offs:
        hit = [n for n, start, size in secs if start <= off < start + size and start > 0]
        found.add(hit[0] if hit else "?")
    return sorted(found)


def methname_strings(path):
    o, _, _ = run([OTOOL, "-v", "-s", "__TEXT", "__objc_methname", path])
    return set(re.findall(r"\s([A-Za-z_][\w:]*)$", o, re.M))


class App:
    def __init__(self, root):
        apps = glob.glob(os.path.join(root, "Payload", "*.app")) or glob.glob(
            os.path.join(root, "*.app")
        )
        self.app = apps[0] if apps else None
        self.root = root

    def bundle(self, owner):
        """owner: 'the app' or 'Frameworks/X.framework' or 'PlugIns/X.appex' (relative to .app)."""
        return self.app if owner in ("the app", "", None) else os.path.join(self.app, owner)

    def exe(self, bundle):
        name = plist_key(os.path.join(bundle, "Info.plist"), "CFBundleExecutable")
        if not name:
            name = os.path.splitext(os.path.basename(bundle))[0]
        return os.path.join(bundle, name)

    def manifests(self):
        return sorted(
            glob.glob(os.path.join(self.app, "**", "PrivacyInfo.xcprivacy"), recursive=True)
        )

    def binaries(self):
        out = []
        for dp, dn, fn in os.walk(self.app):
            for f in fn:
                p = os.path.join(dp, f)
                try:
                    with open(p, "rb") as fh:
                        mg = fh.read(4)
                except OSError:
                    continue
                if mg in (
                    b"\xcf\xfa\xed\xfe",
                    b"\xca\xfe\xba\xbe",
                    b"\xce\xfa\xed\xfe",
                    b"\xbe\xba\xfe\xca",
                ):
                    out.append(p)
        return out


def rel(app, p):
    return os.path.relpath(p, app.app)


def declared_categories(app):
    decl = {}
    for m in app.manifests():
        d = plist_json(m)
        cats = [
            t.get("NSPrivacyAccessedAPIType")
            for t in d.get("NSPrivacyAccessedAPITypes", []) or []
            if isinstance(t, dict)
        ]
        decl[rel(app, m)] = cats
    return decl


def needed_members(items, names):
    """Range mode: entry names to fetch (plists, manifests, named binaries)."""
    want = set(n for n in names if n.endswith(("Info.plist", "PrivacyInfo.xcprivacy")))
    appdir = next(
        (n.split("/")[1] for n in names if n.startswith("Payload/") and n.count("/") >= 2), None
    )
    all_bins = any(i["stratum"].startswith("I6") for i in items)
    for it in items:
        t = it["finding"]["title"]
        for m in re.finditer(r"([\w./+ -]+?): [\w:$_]+", t):
            pass
        for path in re.findall(r"\(([^()]*?):", t) + re.findall(r", ([^,()]*?):", t):
            want.add(f"Payload/{appdir}/{path.strip()}")
        subj = it["finding"]["subject"]
        owner = subj.split(":")[0]
        if owner.startswith(("Frameworks/", "PlugIns/")):
            base = owner.split("/")[-1].rsplit(".", 1)[0]
            want.add(f"Payload/{appdir}/{owner}/{base}")
    if any(
        i["finding"]["subject"].startswith("the app") or i["stratum"].startswith(("I3", "I6"))
        for i in items
    ):
        # main executable: an extensionless file at the bundle root
        for n in names:
            parts = n.split("/")
            if len(parts) == 3 and parts[1] == appdir and "." not in parts[2] and parts[2]:
                want.add(n)
    if all_bins:
        for n in names:
            if re.match(
                rf"^Payload/{re.escape(appdir)}/(?:(?:Frameworks|PlugIns|Extensions)/[^/]+\.(?:framework|appex)/)?[^/.]+$",
                n,
            ):
                want.add(n)
    return [n for n in names if n in want]


def fetch_ipa(it0, items, d):
    url, size = it0["ipa_url"], it0["size"]
    if size <= RANGE_OVER:
        ipa = os.path.join(d, "app.ipa")
        got = fetch_full(url, it0["sha256"], ipa)
        subprocess.run(["unzip", "-qq", "-o", ipa, "-d", os.path.join(d, "x")], capture_output=True)
        os.remove(ipa)
        return got
    import io

    f = HTTPRangeFile(url)
    z = zipfile.ZipFile(io.BufferedReader(f, buffer_size=1 << 16))
    names = [i.filename for i in z.infolist()]
    members = needed_members(items, names)
    for n in members:
        dest = os.path.join(d, "x", n)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as out:
            out.write(z.read(n))
    BYTES["range"] += f.read_bytes
    return {
        "mode": "range",
        "bytes": f.read_bytes,
        "remote_size": f.size,
        "size_ok": f.size == size,
        "members": len(members),
    }


CAT_TITLE = {
    "user defaults": "UserDefaults",
    "system boot time": "SystemBootTime",
    "file timestamps": "FileTimestamp",
    "disk space": "DiskSpace",
    "active keyboards": "ActiveKeyboards",
}


def judge(it, app):
    f, st = it["finding"], it["stratum"]
    t = f["title"]
    out = {}
    info = os.path.join(app.app, "Info.plist")
    if st.startswith("I1"):
        owner, cat = f["subject"].rsplit(":", 1)
        b = app.bundle(owner)
        exe = app.exe(b)
        syms = re.search(r"\(([^)]*)\)", t)
        named = [s.strip() for s in syms.group(1).split(",")] if syms else []
        sel = re.search(r"selector (\w+)", t)
        if sel:
            named = [sel.group(1)]
        imports, sels = binary_syms(exe) if os.path.exists(exe) else (set(), set())
        found = {s: (s in imports or ("_" + s) in imports or s in sels) for s in named}
        in_cat = {s: (s in CATEGORY_APIS[cat] or ("_" + s) in CATEGORY_APIS[cat]) for s in named}
        decl = declared_categories(app)
        declaring = [m for m, cats in decl.items() if f"NSPrivacyAccessedAPICategory{cat}" in cats]
        out["oracle_output"] = {
            "binary": rel(app, exe),
            "exists": os.path.exists(exe),
            "symbols_found": found,
            "symbol_in_apple_category_list": in_cat,
            "manifests": decl,
        }
        if not os.path.exists(exe):
            return "unclear", "binary not found", out
        if not any(found.values()):
            return "incorrect", f"none of {named} imported/sent by {rel(app, exe)}", out
        if not all(in_cat[s] for s in named if found[s]):
            return "unclear", "a named symbol is not on Apple's list for the category", out
        if declaring:
            return "incorrect", f"category declared in {declaring}", out
        return (
            "correct",
            f"{rel(app, exe)} imports {[s for s in named if found[s]]}; no PrivacyInfo.xcprivacy ({len(decl)} in app) declares {cat}",
            out,
        )
    if st.startswith("I2"):
        path = f["subject"].split(":")[0]
        p = os.path.join(app.app, path)
        out["oracle_output"] = {"plutil": plist_json(p) if os.path.exists(p) else None}
        if not os.path.exists(p):
            return "unclear", "manifest not found", out
        v = out["oracle_output"]["plutil"].get("NSPrivacyAccessedAPITypes", "ABSENT")
        if v == []:
            return "correct", "NSPrivacyAccessedAPITypes = [] (plutil)", out
        return "incorrect", f"NSPrivacyAccessedAPITypes = {v!r}", out
    if st.startswith("I3"):
        key = f["subject"].split(":")[-1]
        owner = f["subject"].split(":")[0] if ":" in f["subject"] else "the app"
        b = app.bundle(owner)
        plist = os.path.join(b, "Info.plist")
        keyval = plist_key(plist, key)
        refs = re.search(r"\(([^()]*)\) but ", t).group(1)
        checks = []
        for part in re.split(r", (?=[\w./ -]+: )", refs):
            binpath, names = part.split(": ", 1)
            bp = (
                os.path.join(app.app, binpath) if "/" in binpath else os.path.join(app.app, binpath)
            )
            if not os.path.exists(bp):
                checks.append({"binary": binpath, "exists": False})
                continue
            imports, sels = binary_syms(bp)
            mn = methname_strings(bp)
            for n in [x.strip() for x in names.split(",")]:
                checks.append(
                    {
                        "binary": binpath,
                        "name": n,
                        "class_imported": f"_OBJC_CLASS_$_{n}" in imports,
                        "symbol_imported": n in imports or "_" + n in imports,
                        "selector_referenced": n in sels,
                        "in_methname_only": n in mn and n not in sels,
                        "raw_string_sections": string_sections(bp, n),
                    }
                )
        host_key = plist_key(info, key) if owner != "the app" else None
        out["oracle_output"] = {
            "plist": rel(app, plist),
            "key_value": keyval,
            "host_key": host_key,
            "uses": checks,
            "plutil_keys": [k for k in (plist_json(plist) or {}).keys() if "Usage" in k],
        }
        if keyval is not None:
            return "incorrect", f"{key} present in {rel(app, plist)}", out
        strong = [
            c
            for c in checks
            if c.get("class_imported") or c.get("symbol_imported") or c.get("selector_referenced")
        ]
        if not strong:
            weak = [c for c in checks if c.get("in_methname_only")]
            if weak:
                return (
                    "unclear",
                    "selector name present in __objc_methname but never referenced via __objc_selrefs",
                    out,
                )
            return "incorrect", "no oracle evidence of the class/selector", out
        return (
            "correct",
            f"{key} absent from {rel(app, plist)}; oracle: {[(c['binary'], c['name']) for c in strong]}",
            out,
        )
    if st.startswith("I4"):
        keys = {
            k: plist_key(info, k)
            for k in (
                "DTXcode",
                "DTXcodeBuild",
                "DTSDKName",
                "DTPlatformVersion",
                "MinimumOSVersion",
            )
        }
        out["oracle_output"] = keys
        subj = f["subject"]
        if subj == "sdk":
            m = re.match(r"iphoneos(\d+)", keys["DTSDKName"] or "")
            ok = m and int(m.group(1)) < 26 and f"iOS {m.group(1)} SDK" in t
            return ("correct" if ok else "incorrect"), f"DTSDKName={keys['DTSDKName']}", out
        if subj == "xcode":
            x = keys["DTXcode"]
            major = int(x) // 100 if x and x.isdigit() else None
            ok = major is not None and major < 26 and f"Xcode {major}" in t
            return ("correct" if ok else "incorrect"), f"DTXcode={x} (major {major})", out
        if subj == "minimum-os":
            mo = keys["MinimumOSVersion"]
            ok = mo is not None and tuple(int(x) for x in mo.split(".")) < (13, 0) and mo in t
            return ("correct" if ok else "incorrect"), f"MinimumOSVersion={mo}", out
        if subj == "unrecorded":
            ok = keys["DTXcode"] is None and keys["DTSDKName"] is None
            return (
                ("correct" if ok else "incorrect"),
                f"DTXcode={keys['DTXcode']}, DTSDKName={keys['DTSDKName']}",
                out,
            )
    if st.startswith("I5"):
        keys = {
            k: plist_key(info, k)
            for k in (
                "UIDesignRequiresCompatibility",
                "UIRequiresFullScreen",
                "DTSDKName",
                "DTXcode",
                "UIDeviceFamily",
            )
        }
        keys["UIDeviceFamily"] = plist_json(info).get("UIDeviceFamily")
        keys["UIRequiresFullScreen~ipad"] = plist_key(info, "UIRequiresFullScreen~ipad")
        out["oracle_output"] = keys
        if f["check"] == "liquid-glass":
            ok = keys["UIDesignRequiresCompatibility"] in ("true", "1", "YES")
            return (
                ("correct" if ok else "incorrect"),
                f"UIDesignRequiresCompatibility={keys['UIDesignRequiresCompatibility']}, DTSDKName={keys['DTSDKName']}",
                out,
            )
        ok = keys["UIRequiresFullScreen"] in ("true", "1", "YES") or keys[
            "UIRequiresFullScreen~ipad"
        ] in ("true", "1")
        if "it is built with the iOS 27 SDK" in t and not (keys["DTSDKName"] or "").startswith(
            "iphoneos27"
        ):
            return (
                "incorrect",
                f"title says built with iOS 27 SDK; DTSDKName={keys['DTSDKName']}",
                out,
            )
        return (
            ("correct" if ok else "incorrect"),
            f"UIRequiresFullScreen={keys['UIRequiresFullScreen']}, DTSDKName={keys['DTSDKName']}, UIDeviceFamily={keys['UIDeviceFamily']}",
            out,
        )
    if st.startswith("I6"):
        cands = []
        bundles = {}
        for bp in app.binaries():
            r = rel(app, bp)
            # bundle that owns this binary: nearest .appex / .app (frameworks are judged with the app)
            m = re.match(r"^(PlugIns/[^/]+\.appex)/", r)
            owner = m.group(1) if m else "the app"
            imports, sels = binary_syms(bp)
            for res, names, keys in PROTECTED:
                hit = [n for n in names if n in imports or n in sels]
                if hit:
                    bundles.setdefault((owner, res), {"keys": keys, "hits": []})["hits"].append(
                        (r, hit)
                    )
        for (owner, res), v in bundles.items():
            plist = os.path.join(app.bundle(owner), "Info.plist")
            present = {k: plist_key(plist, k) is not None for k in v["keys"]}
            host = (
                {k: plist_key(info, k) is not None for k in v["keys"]}
                if owner != "the app"
                else None
            )
            cands.append(
                {
                    "bundle": owner,
                    "resource": res,
                    "hits": v["hits"],
                    "keys_present": present,
                    "host_keys": host,
                }
            )
        missing = [c for c in cands if not any(c["keys_present"].values())]
        out["oracle_output"] = {"binaries": len(app.binaries()), "protected_uses": cands}
        if missing:
            return (
                "miss?",
                f"protected-resource references without any matching key: {[(c['bundle'], c['resource'], c['hits']) for c in missing]}",
                out,
            )
        return "correct", f"{len(cands)} protected-resource uses found, each with a key", out
    return "unclear", "no judge", out


def main():
    sample_path, work, out_path = sys.argv[1:4]
    sample = json.load(open(sample_path))
    items = [{**x, "stratum": st} for st, xs in sample["ios"].items() for x in xs]
    by_app = {}
    for it in items:
        by_app.setdefault(it["app"], []).append(it)
    done = {json.loads(l)["id"] for l in open(out_path)} if os.path.exists(out_path) else set()
    with open(out_path, "a") as out:
        for appname, its in by_app.items():
            if all(i["id"] in done for i in its):
                continue
            d = os.path.join(work, appname.replace("/", "__"))
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            got = fetch_ipa(its[0], its, d)
            print(appname, got, file=sys.stderr, flush=True)
            app = App(os.path.join(d, "x"))
            for it in its:
                try:
                    v, why, extra = judge(it, app)
                except Exception as e:  # keep going; record
                    v, why, extra = "unclear", f"verifier error: {e!r}", {}
                rec = {
                    "id": it["id"],
                    "stratum": it["stratum"],
                    "app": appname,
                    "url": it["ipa_url"],
                    "fetch": got,
                    "check": it["finding"]["check"],
                    "level": it["finding"]["level"],
                    "claim": it["finding"]["title"],
                    "subject": it["finding"]["subject"],
                    **extra,
                    "auto_verdict": v,
                    "auto_reason": why,
                }
                out.write(json.dumps(rec, default=list) + "\n")
                out.flush()
            shutil.rmtree(d, ignore_errors=True)
    print("bytes", BYTES, file=sys.stderr)


if __name__ == "__main__":
    main()
