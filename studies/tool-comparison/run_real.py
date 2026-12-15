"""Downloads each real app, runs every tool and Google's/Apple's own tools on it, then deletes it.
python run_real.py BENCH_DIR"""

import hashlib
import json
import os
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import time
import zipfile

B = pathlib.Path(sys.argv[1])
H = pathlib.Path(__file__).parent
O = B / "out/real"
O.mkdir(parents=True, exist_ok=True)
SDK = pathlib.Path(os.environ["ANDROID_HOME"])
BT = SDK / "build-tools/36.0.0"
RE = SDK / "ndk/28.2.13676358/toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf"
N = B / "tools/npm/node_modules"
box = str(B / "box")


def sh(*a):
    return subprocess.run([str(x) for x in a], capture_output=True, text=True, errors="replace")


def tool(app, name, *a):
    s = time.time()
    r = sh(*a)
    (O / f"{app}.{name}.txt").write_text(r.stdout + r.stderr)
    log.append(
        {"app": app, "tool": name, "exit": r.returncode, "seconds": round(time.time() - s, 2)}
    )


log, truth = [], {}


def android_truth(f):
    b = sh(BT / "aapt2", "dump", "badging", f).stdout
    t = re.search(r"targetSdkVersion:'(\d+)'", b)
    d = B / "work/x"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    libs = {}
    with zipfile.ZipFile(f) as z:
        for n in z.namelist():
            if re.fullmatch(r"lib/(arm64-v8a|x86_64)/[^/]+\.so", n):
                p = d / "l.so"
                p.write_bytes(z.read(n))
                rows = [
                    l.split()
                    for l in sh(RE, "-lW", p).stdout.splitlines()
                    if re.match(r"\s+(LOAD|GNU_RELRO)\s", l)
                ]
                L = [(int(r[2], 16), int(r[5], 16), int(r[-1], 16)) for r in rows if r[0] == "LOAD"]
                R = [(int(r[2], 16) + int(r[5], 16)) for r in rows if r[0] == "GNU_RELRO"]
                e = R[0] if R else 0
                pe = (e + 16383) // 16384 * 16384
                libs[n] = {
                    "load": min((x[2] for x in L), default=None),
                    "relro_ok": not R
                    or e % 16384 == 0
                    or not any(v < pe and v + m > e and m for v, m, _ in L),
                    "relro": bool(R),
                }
    return {
        "target": int(t[1]) if t else None,
        "debuggable": "application-debuggable" in b,
        "perms": re.findall(r"uses-permission: name='([^']+)'", b),
        "zipalign16": sh(BT / "zipalign", "-c", "-P", "16", "4", f).returncode == 0,
        "load_fail": sorted(n for n, v in libs.items() if v["load"] and v["load"] < 16384),
        "relro_fail": sorted(n for n, v in libs.items() if not v["relro_ok"]),
        "no_relro": sorted(n for n, v in libs.items() if not v["relro"]),
        "libs64": len(libs),
    }


def ios_truth(f):
    d = B / "work/i"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    sh("/usr/bin/unzip", "-q", "-o", f, "-d", d)
    app = next((d / "Payload").glob("*.app"))
    info = plistlib.loads((app / "Info.plist").read_bytes())
    man = {}
    syms = {}
    for p in app.rglob("PrivacyInfo.xcprivacy"):
        try:
            man[str(p.relative_to(app))] = [
                (t.get("NSPrivacyAccessedAPIType"), t.get("NSPrivacyAccessedAPITypeReasons"))
                for t in plistlib.loads(p.read_bytes()).get("NSPrivacyAccessedAPITypes", [])
            ]
        except Exception as e:
            man[str(p.relative_to(app))] = str(e)
    for p in app.rglob("*"):
        if (
            p.is_file()
            and not p.is_symlink()
            and p.open("rb").read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
        ):
            s = set(sh("xcrun", "nm", "-u", p).stdout.split())
            keep = sorted(
                x
                for x in s
                if re.search(
                    r"NSUserDefaults$|^_f?l?stat(at)?$|mach_absolute_time$|statv?fs$|getattrlist|NSFile(Creation|Modification)Date$|NSURL(Content|Creation|Volume).*Key$|UIWebView$|AVCapture|CLLocationManager$|PHPhotoLibrary$|PHAsset$|CBCentralManager$|CBPeripheralManager$|CNContactStore$|LAContext$|AVAudioRecorder$|SFSpeechRecognizer$|CMPedometer$|CMMotionActivityManager$|EKEventStore$|ATTrackingManager$",
                    x,
                )
            )
            syms[str(p.relative_to(app))] = keep
    keys = [
        "DTSDKName",
        "DTXcode",
        "MinimumOSVersion",
        "UILaunchScreen",
        "UILaunchStoryboardName",
        "UIDesignRequiresCompatibility",
        "UIRequiresFullScreen",
        "ITSAppUsesNonExemptEncryption",
        "UIDeviceFamily",
    ]
    return {
        "info": {k: info.get(k) for k in keys},
        "purpose": sorted(k for k in info if "UsageDescription" in k),
        "manifests": man,
        "symbols": syms,
    }


apps = json.load(open(H / "real_apps.json"))
for kind, rows in apps.items():
    for r in rows:
        n = re.sub(r"\W+", "_", r["id"])
        f = B / f"apps/{n}.{'apk' if kind == 'android' else 'ipa'}"
        subprocess.run(["curl", "-sfL", "-o", f, r["url"]], check=True)
        h = hashlib.sha256(f.read_bytes()).hexdigest()
        r["sha256"] = r.get("sha256") or h
        assert h == r["sha256"], n
        tool(n, "readytoship", "uvx", "readytoship@0.6.3", "check", f)
        if kind == "android":
            tool(
                n,
                "greenlight",
                box,
                B / "tools/gl/greenlight",
                "playscan",
                "--apk",
                f,
                "--format",
                "json",
            )
            tool(
                n,
                "devsemih",
                box,
                "/bin/bash",
                B / "tools/devsemih/scripts/inspect-android-build.sh",
                f,
            )
            tool(
                n,
                "playpreflight",
                box,
                "node",
                N / "play-preflight/dist/cli.js",
                "check",
                "--apk",
                f,
                "--offline",
                "--json",
            )
            tool(n, "aac", box, B / "tools/aac/apk-alignment-checker", "-json", f)
            tool(n, "gpc", box, "node", N / "@gpc-cli/cli/dist/bin.js", "preflight", f, "--json")
            truth[n] = android_truth(f)
        else:
            tool(n, "greenlight", box, B / "tools/gl/greenlight", "ipa", f)
            tool(
                n,
                "devsemih",
                box,
                "/bin/bash",
                B / "tools/devsemih/scripts/inspect-ios-build.sh",
                f,
            )
            tool(
                n,
                "preflightios",
                box,
                "node",
                N / "preflight-ios/dist/cli.js",
                "--ipa",
                f,
                "--format",
                "json",
            )
            tool(
                n,
                "rejectproof",
                box,
                "node",
                N / "rejectproof/dist/index.js",
                f,
                "--json",
                "--no-network",
                "--all",
            )
            truth[n] = ios_truth(f)
        f.unlink()
        print("done", kind, n, flush=True)
json.dump(apps, open(H / "real_apps.json", "w"), indent=1)
json.dump(truth, open(O / "truth.json", "w"), indent=1)
json.dump(log, open(O / "log.json", "w"), indent=1)
