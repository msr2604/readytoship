"""Builds the iOS test apps with Apple's clang and actool: each is a clean app with one change.
None of readytoship's code is used.   python build_ios.py OUT"""

import json
import pathlib
import plistlib
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib

OUT = pathlib.Path(sys.argv[1]).resolve()
W = OUT / "work"
shutil.rmtree(W, ignore_errors=True)
W.mkdir(parents=True)


def run(*a):
    subprocess.run([str(x) for x in a], check=True, capture_output=True)


DEF, CAM = "NSPrivacyAccessedAPICategoryUserDefaults", "NSCameraUsageDescription"


def privacy(reason="CA92.1", cats=(DEF,)):
    return plistlib.dumps(
        {
            "NSPrivacyTracking": False,
            "NSPrivacyTrackingDomains": [],
            "NSPrivacyCollectedDataTypes": [],
            "NSPrivacyAccessedAPITypes": [
                {"NSPrivacyAccessedAPIType": c, "NSPrivacyAccessedAPITypeReasons": [reason]}
                for c in cats
            ],
        }
    )


INFO = {
    "CFBundleExecutable": "Bench",
    "CFBundleName": "Bench",
    "CFBundleDisplayName": "Bench",
    "CFBundlePackageType": "APPL",
    "CFBundleShortVersionString": "1.0",
    "CFBundleVersion": "1",
    "CFBundleInfoDictionaryVersion": "6.0",
    "CFBundleDevelopmentRegion": "en",
    "CFBundleSupportedPlatforms": ["iPhoneOS"],
    "MinimumOSVersion": "16.0",
    "UIDeviceFamily": [1, 2],
    "LSRequiresIPhoneOS": True,
    "DTPlatformName": "iphoneos",
    "DTPlatformVersion": "27.3",
    "DTSDKName": "iphoneos27.3",
    "DTXcode": "2730",
    "DTSDKBuild": "24D1",
    "DTXcodeBuild": "27D1",
    "DTCompiler": "com.apple.compilers.llvm.clang.1_0",
    "UIRequiredDeviceCapabilities": ["arm64"],
    "UILaunchScreen": {},
    "ITSAppUsesNonExemptEncryption": False,
    "UISupportedInterfaceOrientations": [
        "UIInterfaceOrientationPortrait",
        "UIInterfaceOrientationLandscapeLeft",
        "UIInterfaceOrientationLandscapeRight",
    ],
    "UISupportedInterfaceOrientations~ipad": [
        "UIInterfaceOrientationPortrait",
        "UIInterfaceOrientationPortraitUpsideDown",
        "UIInterfaceOrientationLandscapeLeft",
        "UIInterfaceOrientationLandscapeRight",
    ],
    CAM: "Bench uses the camera to scan the code printed on your train ticket.",
}
MAIN = """#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
@interface D : UIResponder <UIApplicationDelegate> @property UIWindow *window; @end
@implementation D
- (BOOL)application:(UIApplication*)a didFinishLaunchingWithOptions:(NSDictionary*)o {
  [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"ran"]; [self scan]; EXTRA return YES; }
- (void)scan { [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL ok) { if (!ok) return;
  AVCaptureSession *s=[AVCaptureSession new]; AVCaptureDevice *d=[AVCaptureDevice defaultDeviceWithMediaType:AVMediaTypeVideo];
  AVCaptureDeviceInput *i=[AVCaptureDeviceInput deviceInputWithDevice:d error:nil]; if (i) [s addInput:i]; AVCapturePhotoOutput *p=[AVCapturePhotoOutput new]; [s addOutput:p]; [s startRunning]; }]; }

@end
int main(int c,char**v){@autoreleasepool{return UIApplicationMain(c,v,nil,@"D");}}"""
KIT = "#import <UIKit/UIKit.h>\n@interface K : NSObject @end\n@implementation K\n- (id)v { return BODY; }\n@end"
CASES = {  # change to Info.plist (None removes a key), privacy manifest, framework (name, body, manifest), extra code
    "ok-app": {},
    "ok-unlisted-sdk": dict(fw=("BenchKit", "@1", None)),
    "ok-declared-in-sdk": dict(fw=("BenchKit", "NSUserDefaults.standardUserDefaults", privacy())),
    "sdk-18": dict(
        info={"DTSDKName": "iphoneos18.4", "DTXcode": "1640", "DTPlatformVersion": "18.4"}
    ),
    "no-launch-screen": dict(info={"UILaunchScreen": None}),
    "no-camera-text": dict(info={CAM: None}),
    "defaults-undeclared": dict(privacy=privacy(cats=())),
    "bad-reason": dict(privacy=privacy("ZZ99.1")),
    "listed-sdk-no-manifest": dict(fw=("Alamofire", "@1", None)),
    "uiwebview-in-sdk": dict(fw=("BenchKit", "[UIWebView new]", None)),
    "old-design-key": dict(info={"UIDesignRequiresCompatibility": True}),
    "full-screen-key": dict(
        info={
            "UIRequiresFullScreen": True,
            "UISupportedInterfaceOrientations~ipad": ["UIInterfaceOrientationPortrait"],
        }
    ),
    # problems readytoship doesn't claim to find
    "no-icon": dict(icon=False),
    "private-api": dict(
        extra='[[NSClassFromString(@"LSApplicationWorkspace") performSelector:NSSelectorFromString(@"defaultWorkspace")] performSelector:NSSelectorFromString(@"allInstalledApplications")];'
    ),
}


def png(path, n=1024):
    raw = b"".join(b"\0" + b"\x20\x60\xa0" * n for _ in range(n))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + ch(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
        + ch(b"IDAT", zlib.compress(raw))
        + ch(b"IEND", b"")
    )


icons = W / "A.xcassets/AppIcon.appiconset"
icons.mkdir(parents=True)
png(icons / "i.png")
(W / "A.xcassets/Contents.json").write_text('{"info":{"author":"xcode","version":1}}')
(icons / "Contents.json").write_text(
    json.dumps(
        {
            "images": [
                {"filename": "i.png", "idiom": "universal", "platform": "ios", "size": "1024x1024"}
            ],
            "info": {"author": "xcode", "version": 1},
        }
    )
)
(W / "ic").mkdir()
run(
    "xcrun",
    "actool",
    W / "A.xcassets",
    "--compile",
    W / "ic",
    "--platform",
    "iphoneos",
    "--minimum-deployment-target",
    "16.0",
    "--app-icon",
    "AppIcon",
    "--target-device",
    "iphone",
    "--target-device",
    "ipad",
    "--output-partial-info-plist",
    W / "ic.plist",
)
CC = [
    "xcrun",
    "--sdk",
    "iphoneos",
    "clang",
    "-target",
    "arm64-apple-ios16.0",
    "-fobjc-arc",
    "-Os",
    "-w",
]
for name, c in CASES.items():
    app = W / name / "Payload/Bench.app"
    app.mkdir(parents=True)
    info = {**INFO, "CFBundleIdentifier": "org.example.bench." + name}
    if c.get("icon", True):
        for f in (W / "ic").iterdir():
            shutil.copy(f, app)
        info.update(plistlib.loads((W / "ic.plist").read_bytes()))
    for k, v in c.get("info", {}).items():
        info.pop(k, None) if v is None else info.__setitem__(k, v)
    (app / "Info.plist").write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
    (app / "PkgInfo").write_text("APPL????")
    (app / "PrivacyInfo.xcprivacy").write_bytes(c.get("privacy") or privacy())
    src = W / name / "m.m"
    src.write_text(MAIN.replace("EXTRA", c.get("extra", "")))
    flags = []
    if "fw" in c:
        fw, body, man = c["fw"]
        d = app / f"Frameworks/{fw}.framework"
        d.mkdir(parents=True)
        (W / name / "k.m").write_text(KIT.replace("BODY", body))
        run(
            *CC,
            "-dynamiclib",
            "-install_name",
            f"@rpath/{fw}.framework/{fw}",
            "-framework",
            "UIKit",
            "-framework",
            "Foundation",
            W / name / "k.m",
            "-o",
            d / fw,
        )
        (d / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleExecutable": fw,
                    "CFBundleIdentifier": "org.example." + fw,
                    "CFBundlePackageType": "FMWK",
                    "CFBundleShortVersionString": "1.0",
                    "CFBundleVersion": "1",
                    "MinimumOSVersion": "16.0",
                    "CFBundleName": fw,
                    "CFBundleSupportedPlatforms": ["iPhoneOS"],
                }
            )
        )
        if man:
            (d / "PrivacyInfo.xcprivacy").write_bytes(man)
        flags = ["-Wl,-rpath,@executable_path/Frameworks", "-Wl,-needed_library," + str(d / fw)]
    run(
        *CC,
        src,
        "-framework",
        "UIKit",
        "-framework",
        "Foundation",
        "-framework",
        "AVFoundation",
        *flags,
        "-o",
        app / "Bench",
    )
    run("xcrun", "strip", "-x", app / "Bench")
    with zipfile.ZipFile(OUT / f"{name}.ipa", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((W / name / "Payload").rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(W / name))
    print("built", name)
