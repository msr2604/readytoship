# storeready

Every year Google Play and the App Store add rules that refuse apps or change how they behave.
`storeready` reads your built app and tells you, before the deadline, what in it breaks.

Android first. It reads the APK itself, so it needs no Android SDK and no device.

```
$ storeready check base.apk split_config.arm64_v8a.apk
org.openfoodfacts.scanner (base.apk, split_config.arm64_v8a.apk)  (rules as of 2026-11-30)

[OK] target-api: Targets API 36; meets Google Play's API 36 rule.
    Next: API 37, expected by 2027-08-31 (announced as anticipated).

[OK] 16kb-pages: All 11 64-bit native libraries support 16 KB pages.

[BREAKS] large-screens: 1 activity sets limits that large screens will ignore at API 37.
    The PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out stops working when you target API 37.
    - org.openfoodfacts.app.MainActivity (launcher): screenOrientation="portrait", resizeableActivity="false" — kept by the opt-out until API 37
    Fix: Test these screens on a tablet or foldable emulator, in landscape and in resized windows. ...
```

## Checks

| Check | Rule | Reads |
|---|---|---|
| `target-api` | Play needs API 36 for new apps and updates from 2026-08-31; API 37 expected 2027-08-31 | manifest |
| `16kb-pages` | Apps targeting API 35+ must support 16 KB pages on 64-bit devices; updates refused from 2027-02-01 | each `arm64-v8a` / `x86_64` `.so`: ELF LOAD alignment, and zip offset when stored uncompressed |
| `large-screens` | At API 36+, screens of sw600dp+ ignore orientation, resizability and aspect-ratio limits; the opt-out ends at API 37; games are exempt | each activity's limits, the opt-out property, `appCategory` |

Levels: **BLOCKER** (the store refuses it now), **DUE** (refused after a known date),
**BREAKS** (behaves differently; test it), **NOTE**, **OK**. The exit code is 1 when there is a
blocker, so it can gate CI.

Dates and levels live in [`src/storeready/rules.toml`](src/storeready/rules.toml), each with its
source page and the day it was checked. When a rule changes, change that file.

## Use

```
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/storeready check app.apk                  # a universal APK
.venv/bin/storeready check base.apk split_*.apk     # base + splits, any order
.venv/bin/storeready check app.apk --json           # for tools
.venv/bin/storeready check app.apk --as-of 2027-09-01   # what will be wrong then
```

From an app bundle: `bundletool build-apks --bundle=app.aab --output=app.apks --mode=universal`,
then unzip `app.apks` and check `universal.apk`. From a device: `adb shell pm path <package>`
and `adb pull` each path.

## Not yet

- Reading `.aab` files directly.
- The 16 KB GNU_RELRO end-alignment rule (only LOAD alignment and zip offset are checked).
- Edge-to-edge (needs the app's themes from `resources.arsc`).
- iOS (Xcode/SDK minimums, Liquid Glass compatibility key, privacy manifests).

## Develop

```
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check src tests && .venv/bin/mypy src tests
```

Test manifests are compiled by the real `aapt2` (`tests/fixtures/make.sh`). Platform code
lives in its own package (`storeready/android`); `tests/test_architecture.py` keeps shared
code free of it so iOS can sit beside it.

License: Apache-2.0.
