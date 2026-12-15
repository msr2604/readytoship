"""Builds the Android test apps: each is a clean app with one change. Uses only Google's tools
(aapt2, d8, zipalign, bundletool, the NDK's clang), none of readytoship's code.

    python build_android.py OUT   (ANDROID_HOME set)
"""

import glob
import os
import pathlib
import shutil
import subprocess
import sys
import zipfile

OUT = pathlib.Path(sys.argv[1]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
SDK = pathlib.Path(os.environ["ANDROID_HOME"])
BT = SDK / "build-tools/36.0.0"
JAR = SDK / "platforms/android-36/android.jar"
CLANG = SDK / "ndk/28.2.13676358/toolchains/llvm/prebuilt/darwin-x86_64/bin/clang"
GC = pathlib.Path.home() / ".gradle/caches/modules-2/files-2.1"

BASE = dict(
    target=36,
    app="",
    launcher="",
    extra="",
    root="",
    theme="",
    style="",
    so="16k",
    abis=("arm64-v8a",),
    align=16,
    uses="",
    meta="",
)
P = '<uses-permission android:name="android.permission.{}"/>'
CASES = {
    # --- nothing wrong: a blocker here is a false alarm
    "ok-phone": {},
    "ok-tv-34": dict(
        target=34,
        root='<uses-feature android:name="android.software.leanback" android:required="true"/><uses-feature android:name="android.hardware.touchscreen" android:required="false"/>',
    ),
    "ok-no-relro": dict(so="norelro"),
    # --- one problem each
    "target-35": dict(target=35),
    "so-4k": dict(so="4k"),
    "zip-4k": dict(align=4),
    "relro-end": dict(so="relro"),
    "only-32bit": dict(abis=("armeabi-v7a",)),
    "portrait-optout": dict(
        launcher='android:screenOrientation="portrait" android:resizeableActivity="false"',
        app='<property android:name="android.window.PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY" android:value="true"/>',
    ),
    "edge-optout": dict(style='<item name="android:windowOptOutEdgeToEdgeEnforcement">true</item>'),
    "fgs-no-permission": dict(
        root=P.format("FOREGROUND_SERVICE"),
        app='<service android:name=".Sync" android:exported="false" android:foregroundServiceType="dataSync"/>',
    ),
    "read-sms": dict(root=P.format("READ_SMS")),
    "debuggable": dict(meta='android:debuggable="true"'),
    # --- problems readytoship doesn't claim to find
    "exported-missing": dict(
        app='<activity android:name=".Link"><intent-filter><action android:name="android.intent.action.VIEW"/><category android:name="android.intent.category.DEFAULT"/><data android:scheme="bench"/></intent-filter></activity>'
    ),
    "billing-v6": dict(
        root='<uses-permission android:name="com.android.vending.BILLING"/>',
        app='<meta-data android:name="com.google.android.play.billingclient.version" android:value="6.0.1"/>',
    ),
}
LINK = {
    "16k": ["-Wl,-z,max-page-size=16384"],
    "4k": ["-Wl,-z,max-page-size=4096"],
    "norelro": ["-Wl,-z,max-page-size=16384", "-Wl,-z,norelro"],
}


def run(*a, **k):
    subprocess.run([str(x) for x in a], check=True, **k)


def relro_lib(dest):
    """A real library an older linker built: its RELRO region ends mid-page with data after it."""
    import hashlib
    import urllib.request

    apk = OUT / "work/trigger.apk"
    urllib.request.urlretrieve("https://f-droid.org/repo/com.example.trigger_408.apk", apk)
    assert (
        hashlib.sha256(apk.read_bytes()).hexdigest()
        == "9c336bd133db0743ac065b20a358a5df42a9591c39a15a7977e657c0326b35e2"
    )
    dest.write_bytes(zipfile.ZipFile(apk).read("lib/arm64-v8a/libsodiumjni.so"))
    apk.unlink()


def so(kind, abi, dest):
    if kind == "relro":
        return relro_lib(dest)
    src = OUT / "work/lib.c"
    src.write_text(
        'static const char *const t[]={"a","b"};int d[900]={1};int z[9000];\n'
        "const char *f(int i){d[i]++;z[i]++;return t[i&1];}\n"
    )
    triple = {"arm64-v8a": "aarch64-linux-android24", "armeabi-v7a": "armv7a-linux-androideabi24"}[
        abi
    ]
    run(CLANG, f"--target={triple}", "-shared", "-fPIC", "-O1", "-g0", *LINK[kind], src, "-o", dest)


def manifest(name, c):
    return f'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.example.bench.{name.replace("-", "_").replace("16kb", "k")}" android:versionCode="1" android:versionName="1.0">
<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="{c["target"]}"/>{c["root"]}
<application android:label="Bench" android:icon="@drawable/ic" android:theme="@style/App" android:extractNativeLibs="false" {c["meta"]}>
<activity android:name=".Main" android:exported="true" {c["launcher"]}><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/>{'<category android:name="android.intent.category.LEANBACK_LAUNCHER"/>' if "leanback" in c["root"] else ""}</intent-filter></activity>
{c["app"]}</application></manifest>'''


def cp():
    want = [
        "com.android.tools.build/bundletool/1.17.1",
        "com.google.guava/guava",
        "com.google.guava/failureaccess",
        "com.google.protobuf/protobuf-java",
        "com.google.protobuf/protobuf-java-util",
        "com.google.dagger/dagger",
        "javax.inject",
        "org.bitbucket.b_c/jose4j",
        "org.slf4j/slf4j-api",
        "com.google.auto.value",
        "com.android.tools.build/aapt2-proto",
        "com.google.code.gson/gson",
    ]
    return ":".join(
        j
        for w in want
        for j in sorted(glob.glob(f"{GC}/{w}/**/*.jar", recursive=True), reverse=True)
        if "sources" not in j
    )


work = OUT / "work"
shutil.rmtree(work, ignore_errors=True)
work.mkdir()
(work / "j/org/example").mkdir(parents=True)
(work / "j/org/example/Main.java").write_text(
    "package org.example; public class Main extends android.app.Activity {}"
)
run("javac", "--release", "11", "-cp", JAR, "-d", work / "cls", work / "j/org/example/Main.java")
run(
    BT / "d8",
    "--lib",
    JAR,
    "--min-api",
    "26",
    "--output",
    work,
    work / "cls/org/example/Main.class",
)
for name, change in CASES.items():
    c = {**BASE, **change}
    d = work / name
    (d / "res/values").mkdir(parents=True)
    (d / "res/drawable").mkdir()
    (d / "res/values/v.xml").write_text(
        f'<resources><style name="App" parent="@android:style/Theme.Material.Light">{c["style"]}</style></resources>'
    )
    (d / "res/drawable/ic.xml").write_text(
        '<shape xmlns:android="http://schemas.android.com/apk/res/android"><solid android:color="#f00"/></shape>'
    )
    (d / "AndroidManifest.xml").write_text(manifest(name, c))
    run(BT / "aapt2", "compile", "--dir", d / "res", "-o", d / "res.zip")
    link = [
        BT / "aapt2",
        "link",
        "-I",
        JAR,
        "--manifest",
        d / "AndroidManifest.xml",
        d / "res.zip",
        "--target-sdk-version",
        c["target"],
        "--min-sdk-version",
        26,
    ]
    run(*link, "-o", d / "a.apk")
    run(*link, "--proto-format", "-o", d / "p.apk")
    libs = {}
    for abi in c["abis"]:
        libs[abi] = d / f"{abi}.so"
        so(c["so"], abi, libs[abi])
    with zipfile.ZipFile(d / "a.apk", "a") as z:
        z.write(work / "classes.dex", "classes.dex", zipfile.ZIP_DEFLATED)
        for abi, p in libs.items():
            z.write(p, f"lib/{abi}/libbench.so", zipfile.ZIP_STORED)
    apk = OUT / f"{name}.apk"
    apk.unlink(missing_ok=True)
    if c["align"] == 16:
        run(BT / "zipalign", "-P", "16", "4", d / "a.apk", apk)
    else:
        run(BT / "zipalign", "-P", "4", "4", d / "a.apk", apk)
    with (
        zipfile.ZipFile(d / "p.apk") as src,
        zipfile.ZipFile(d / "base.zip", "w", zipfile.ZIP_DEFLATED) as z,
    ):
        for i in src.infolist():
            to = (
                "manifest/AndroidManifest.xml"
                if i.filename == "AndroidManifest.xml"
                else i.filename
            )
            z.writestr(to, src.read(i))
        z.write(work / "classes.dex", "dex/classes.dex")
        for abi, p in libs.items():
            z.write(p, f"lib/{abi}/libbench.so")
    aab = OUT / f"{name}.aab"
    aab.unlink(missing_ok=True)
    (d / "cfg.json").write_text(
        '{"optimizations":{"uncompressNativeLibraries":{"enabled":true,"alignment":"%s"}}}'
        % ("PAGE_ALIGNMENT_16K" if c["align"] == 16 else "PAGE_ALIGNMENT_4K")
    )
    run(
        "java",
        "-cp",
        cp(),
        "com.android.tools.build.bundletool.BundleToolMain",
        "build-bundle",
        f"--modules={d / 'base.zip'}",
        f"--output={aab}",
        f"--config={d / 'cfg.json'}",
    )
    print("built", name)
