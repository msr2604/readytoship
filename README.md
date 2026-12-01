# storeready

Repository: [msr2604/mobile-storeready](https://github.com/msr2604/mobile-storeready). The tool, package and command are all `storeready`.

Every year Google Play and the App Store add rules that refuse apps or change how they behave.
`storeready` reads your built app and tells you, before the deadline, what in it breaks.

It reads the built app, not the source, so it works the same for native, Flutter and React
Native apps. It needs no SDK, no Xcode and no device.

```
$ storeready check base.apk split_config.arm64_v8a.apk
org.openfoodfacts.scanner (base.apk, split_config.arm64_v8a.apk)  (rules as of 2026-11-30)

[OK] target-api: Targets API 36; meets Google Play's API 36 rule.
[OK] 16kb-pages: All 11 64-bit native libraries support 16 KB pages.
[BREAKS] large-screens: 1 activity sets limits that large screens will ignore at API 37.
    - org.openfoodfacts.app.MainActivity (launcher): screenOrientation="portrait", resizeableActivity="false" — kept by the opt-out until API 37
```

```
$ storeready check MyApp.ipa
[BLOCKER] privacy-manifest: 1 required-reason API use is not declared.
    - the app: uses file timestamps (_NSFileCreationDate, ...) but has no privacy manifest — NSPrivacyAccessedAPICategoryFileTimestamp
[BLOCKER] sdk-manifests: 1 of 1 SDKs on Apple's list ship without a privacy manifest.
    - Kingfisher_Kingfisher.bundle
```

## Checks

### Android (`.apk`, base plus splits)

| Check | Rule | Reads |
|---|---|---|
| `target-api` | Play needs API 36 for new apps and updates from 2026-08-31; API 37 expected 2027-08-31 | manifest |
| `16kb-pages` | Apps targeting API 35+ must support 16 KB pages on 64-bit devices; updates refused from 2027-02-01 | each `arm64-v8a` / `x86_64` `.so`: ELF LOAD alignment, and zip offset when stored uncompressed |
| `large-screens` | At API 36+, screens of sw600dp+ ignore orientation, resizability and aspect-ratio limits; the opt-out ends at API 37; games are exempt | each activity's limits, the opt-out property, `appCategory` |

### iOS (`.ipa` or `.app`)

| Check | Rule | Reads |
|---|---|---|
| `xcode-sdk` | Uploads need Xcode 26 and an iOS 26 SDK (since 2026-04-28) and iOS 13+ minimum (since 2026-09-09) | `DTXcode`, `DTSDKName`, `MinimumOSVersion` |
| `liquid-glass` | `UIDesignRequiresCompatibility` is ignored in apps built for iOS 27+ | Info.plist, built SDK |
| `ipad-multitasking` | `UIRequiresFullScreen` is deprecated since iOS 26 | Info.plist, `UIDeviceFamily` |
| `privacy-manifest` | Code that uses a required-reason API must declare it (since 2024-05-01). Blocker when a category is used and declared nowhere in the app; per-framework gaps and selector-name-only hits are notes | imported symbols and selector names of every binary in the app, each framework and extension, against all `PrivacyInfo.xcprivacy` files (and static SDKs' resource bundles) |
| `sdk-manifests` | SDKs on Apple's list must ship a privacy manifest | embedded frameworks and SDK resource bundles |

Levels: **BLOCKER** (the store refuses it now), **DUE** (refused after a known date),
**BREAKS** (behaves differently; test it), **NOTE**, **OK**. The exit code is 1 when there is a
blocker, so it can gate CI.

Dates, levels and Apple's SDK list live in [`src/storeready/rules.toml`](src/storeready/rules.toml),
each with its source page and the day it was checked. When a rule changes, change that file.

## Use

```
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/storeready check app.apk                  # a universal APK
.venv/bin/storeready check base.apk split_*.apk     # base + splits, any order
.venv/bin/storeready check MyApp.ipa                # or MyApp.app
.venv/bin/storeready check app.apk --json           # for tools
.venv/bin/storeready check app.apk --as-of 2027-09-01   # what will be wrong then
```

Android app bundles: `bundletool build-apks --bundle=app.aab --output=app.apks --mode=universal`,
then unzip `app.apks` and check `universal.apk`. From a device: `adb shell pm path <package>`
and `adb pull` each path. iOS: check the `.ipa` you export for upload, or the `.app` from
an archive (a simulator build works, and is flagged as one).

## How well it is checked

See [`studies/validation`](studies/validation/README.md): the Android readers agree with F-Droid's
index, `aapt2`, `zipalign` and pyelftools on every app and library compared; the iOS checks were
calibrated on six real release apps (native, Flutter, React Native, Compose Multiplatform).

## Limits

- Required-reason API use is found from imported symbols and selector names, so code that
  reaches an API another way (for example through `dlsym`) is missed.
- A static SDK on Apple's list is only seen if it ships a resource bundle named after it.
- Apple does not publish how its upload scan detects API use; the privacy check was calibrated
  on one App Store app, so treat its blockers as strong warnings, not Apple's verdict.
- Not yet: reading `.aab` directly; the 16 KB GNU_RELRO rule; Android edge-to-edge; iOS
  SDK signatures and reason codes.

## Develop

```
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check src tests && .venv/bin/mypy src tests
```

Android test manifests are compiled by the real `aapt2` (`tests/fixtures/make.sh`). Each
platform lives in its own package (`storeready/android`, `storeready/ios`);
`tests/test_architecture.py` keeps them apart and keeps shared code free of both.

License: Apache-2.0.
