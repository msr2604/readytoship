# storeready

Repository: [msr2604/mobile-storeready](https://github.com/msr2604/mobile-storeready). The tool,
package and command are all `storeready`.

Every year Google Play and the App Store add rules that refuse apps or change how they behave.
`storeready` reads your **built** app and tells you, before the deadline, what in it will be
refused or will break, who has to fix it, and how. It reads the build, not the source, so it
works the same for native, Flutter, React Native, Kotlin Multiplatform and other apps. It needs
no SDK, no Xcode and no device.

```
$ storeready check Kazumi.ipa
com.example.kazumi 2.4.7 (Kazumi.ipa)  — rules as of 2026-11-30
Built with: Flutter
Result: 8 blocker, 11 note.

[BLOCKER] usage-descriptions: Protected resources the code uses have purpose strings
  - (blocker) Code uses the camera (Runner: AVCapturePhotoOutput) but Info.plist has no NSCameraUsageDescription.
      Without a purpose string, access can crash the app and App Review rejects it.
...
[BLOCKER] privacy-manifest: Required-reason API use is declared
  - (blocker) Frameworks/Mpv.framework uses disk space (_fstatfs); nothing in the app declares it.
...
```

```
$ storeready check base.apk split_config.arm64_v8a.apk
org.openfoodfacts.scanner 4.24.0 (base.apk, split_config.arm64_v8a.apk)  — rules as of 2026-11-30
Built with: Flutter
Result: 1 breaks.

[BREAKS] large-screens: Screens work when large screens ignore orientation and size limits
  - (breaks) MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".
      Kept only by the opt-out, which stops working at API 37.
...
```

## What it checks

| | Check | Catches |
|---|---|---|
| Android | `target-api` | Target below Google Play's level for the app's form factor (phone, Wear OS, TV, Automotive) |
| | `16kb-pages` | 64-bit native libraries not aligned for 16 KB pages (ELF and zip), and App Bundles that ask for 4 KB alignment |
| | `large-screens` | Activities whose orientation, size or aspect-ratio limits tablets and foldables now ignore |
| | `edge-to-edge` | Themes that opt out of edge-to-edge, which apps targeting API 36 can no longer do |
| iOS | `xcode-sdk` | Builds from an Xcode, SDK or minimum iOS that uploads no longer accept |
| | `usage-descriptions` | Camera, location, photos, contacts... used without a purpose string |
| | `privacy-manifest` | Required-reason APIs used but not declared in any privacy manifest |
| | `privacy-reasons` | Privacy manifests that are invalid or use unapproved reason codes |
| | `sdk-manifests` | SDKs on Apple's list shipped without their own privacy manifest |
| | `upload-settings` | Missing launch screen, export compliance key, blanket ATS exception |
| | `liquid-glass` | The design-compatibility key that stops working when built for iOS 27 |
| | `ipad-multitasking` | `UIRequiresFullScreen`, which stops keeping iPad apps full screen with the iOS 27 SDK |

Each finding has a level: **blocker** (refused now), **due** (refused after a known date),
**breaks** (behaves differently; test it), **note**, **ok**. Known fixes name who has to act:
"Upgrade to React Native 0.77", "Rebuild with NDK r28+", "Expo: set app.json orientation to
default". Every rule and fix cites its source in
[`knowledge/`](src/storeready/knowledge/), with the date it was last checked; the tool warns
when that is more than 90 days ago.

## Use

```
pip install -e .
storeready check app.apk                       # a universal APK
storeready check base.apk split_*.apk          # base + splits, any order
storeready check app.aab                       # an Android App Bundle
storeready check MyApp.ipa                     # or MyApp.app
storeready check MyApp.ipa --format sarif      # for GitHub code scanning
storeready check app.apk --as-of 2027-09-01    # what will be wrong then
storeready check app.apk --only 16kb-pages     # one check
storeready checks                              # every check
storeready rules                               # every rule, its source and check date
```

### In CI

```yaml
- run: pip install storeready
- run: storeready check app/build/outputs/bundle/release/app-release.aab --format sarif > storeready.sarif
- uses: github/codeql-action/upload-sarif@v3
  with: { sarif_file: storeready.sarif }
```

Exit codes: `0` clean, `1` a finding at or above `--fail-on` (default `blocker`), `2` bad
input, `3` a check failed, `4` storeready itself failed. In CI (when `CI` is set) results
never depend on the machine: local history is neither used nor recorded. To adopt it on an existing app, record today's findings with
`--write-baseline baseline.json` and run with `--baseline baseline.json`: CI then fails only
on new problems.

## It learns

Some evidence is strong, some weak, and the stores do not publish exactly what they enforce.
storeready keeps score. Tell it when it was right or wrong, or give it the store's email, and
it raises or lowers the same kind of evidence next time, showing the history behind each change:

```
storeready feedback large-screens:59c2d1867d wrong     # ids are in --verbose and JSON output
storeready learn email rejection.txt --app com.example # App Store Connect ITMS emails
storeready learn accepted --app com.example            # the upload went through
storeready learn status                                # per-signal track record
storeready learn export -o learnings.json              # anonymous counts to share
```

The ledger stays on your machine. Shared exports hold only counts; merged, they ship in each
release so every install starts from what all users have learned. See
[docs/LEARNING.md](docs/LEARNING.md).

## How well it is checked

See [`studies/validation`](studies/validation/README.md). Android: the readers agree with
F-Droid's index (3,264 / 3,264 apps), `aapt2`, `zipalign` and pyelftools (627 / 627
libraries), and App Bundle (protobuf) manifests read identically to their APK form. iOS:
calibrated on six real release apps (native Swift, Flutter, React Native, Compose
Multiplatform), one of them on the App Store, and checked against 17 real App Store Connect
rejection emails. Readers are fuzz-tested with mutated real files. [`studies/fdroid`](studies/fdroid/README.md)
scanned every F-Droid app updated in the past year: 35.8% hit at least one Android rule.

## Limits

- Use of an API is found from imported symbols and selector names; code that reaches an API
  another way (`dlsym`) is missed, and a selector name alone is only a note.
- A static iOS SDK is only recognised if it ships a resource bundle named after it.
- Apple does not publish how its upload scan detects API use. iOS privacy blockers are strong
  warnings, not Apple's verdict.
- Large-screen and edge-to-edge findings report declared limits; whether a layout copes is a
  runtime question.
- Not yet checked: iOS SDK signatures, the 16 KB RELRO rule, iPad orientation requirements.

## Learn more

[Architecture](docs/ARCHITECTURE.md) · [Using each module](docs/MODULES.md) ·
[Learning](docs/LEARNING.md) · [Contributing](CONTRIBUTING.md)

License: Apache-2.0.
