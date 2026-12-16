# Tool comparison (2026-12-15)

Eight free tools that look for app-store refusals, run on the same builds. The results are
discussed in [this article](https://mayureshraut.com/writing/preflight-tools-compared/).

**readytoship's author designed and ran this.** 19 of the 23 planted problems come from
readytoship's own rules, so its result on them was expected and isn't evidence that it is better.
The comparison shows where tools disagree; it doesn't rank them.

## Builds

- **29 small apps** (15 Android, each as an APK and an App Bundle; 14 iOS), built with Google's and
  Apple's own compilers by `build_android.py` and `build_ios.py`, without any readytoship code. 23
  have one planted problem; 6 are valid. The library with the RELRO problem is a prebuilt one from a
  published app, and the iOS 18 case changes only Info.plist, not the binary. The Android facts
  were checked with `aapt2`, `zipalign` and `llvm-readelf`, the iOS ones with `nm`.
- **10 real apps**, drawn by `pick_apps.py` with a fixed seed: 6 from F-Droid (3 of them from the
  apps known to have 16 KB problems, which were first found with readytoship) and 4 from GitHub
  releases. `real_apps.json` has the addresses and SHA-256 sums.

## Tools

| Tool | Version | Run on |
|---|---|---|
| readytoship | 0.6.3 | APK, AAB, IPA |
| [Greenlight](https://github.com/RevylAI/greenlight) | 0.2.0 | APK, AAB, IPA |
| [devsemih/appstore-review-skill](https://github.com/devsemih/appstore-review-skill) scripts | `c470b35` | APK, AAB, IPA |
| [play-preflight](https://www.npmjs.com/package/play-preflight) | 1.1.1 | APK |
| [gpc](https://github.com/yasserstudio/gpc) | 1.3.0 | AAB; APK for the real apps, where it reads only native code |
| [apk-alignment-checker](https://github.com/rokoucha/apk-alignment-checker) | 0.0.2 | APK |
| [preflight-ios](https://github.com/uday7981/preflight-ios) | 0.1.0 | IPA |
| [rejectproof](https://www.npmjs.com/package/rejectproof) | 0.2.1 | IPA |

Android lint 32.3.1 (Android Gradle Plugin 9.3.1) was run on a minimal project at four target
levels. The other tools ran without a network, an account or source code, inside a macOS sandbox
(`sandbox.sb`, `box`). That switches off the checks that need them.

readytoship 0.7.0 came out after these runs. It checks Play Billing and `android:exported`, which
0.6.3 missed here; the results below are 0.6.3's.

## Files

- `matrix.json`: what each tool found, missed or doesn't claim to check. "Found" means it reported
  the affected file or setting, at any severity. Whether a tool claims a check was read from its
  code and documentation.
- `raw.zip`: the unedited output of every run, apart from local paths, with exit codes and times.
- `run_*` and `extract_*`: the scripts that ran the tools and pulled out the findings.

## Limits

- One person chose the rules, built the apps and read the results. Nobody labelled them
  independently.
- Ten real apps show kinds of disagreement, not error rates.
- No build was uploaded, so the stores' own answers are unknown.
- Three mistakes were found and fixed before these results were recorded: the camera app used one
  class that only readytoship looked for; the billing app lacked the permission gpc expects; and
  tools ran in a folder holding another app's files, which preflight-ios scanned as source. The
  affected runs were repeated, except preflight-ios on Plozz, whose two blockers are in the app's
  own compiled file. Others may remain.
- devsemih's iOS script was stopped after 517 seconds on one app. The cause wasn't investigated; the
  sandbox, which blocks macOS security services, may have contributed.

The scripts were only reformatted after the run. They expect macOS, the Android SDK, Xcode and the
tools under `tools/`; a wrong finding about another project is worth an
[issue](https://github.com/msr2604/readytoship/issues/new/choose).
