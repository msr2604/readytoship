# Validation (2026-11-30)

How far readytoship's results can be trusted, checked against independent tools and real apps.
These checks were made on 2026-11-30, before 0.5.1. Two parts rest on material that is not in
this repository and say so below.

## Android

| What | Checked against | Result |
|---|---|---|
| Manifest reading (`targetSdkVersion`) | F-Droid's own index, 3,264 apps | 3,264 / 3,264 equal |
| Manifest reading (all attributes) | `aapt2 dump xmltree` on Open Food Facts and test manifests | equal |
| Zip offset of stored `.so` (16 KB) | `zipalign -c -P 16` on a passing and a failing APK, and Open Food Facts | equal both ways |
| ELF LOAD alignment (16 KB) | pyelftools, 2,252 libraries from 267 F-Droid apps (all 167 flagged apps plus 100 passing) | 527 / 527 equal where pyelftools could read the first 16 KB; it needs whole files, so 100 of the other 1,725 were downloaded whole: 100 / 100 equal. readytoship never failed to read one. |

Scripts: `elf_crosscheck.py`, `elf_fullfile.py` (need pyelftools).

Found and fixed: scripts and zip archives that apps ship as `lib*.so` (so Android unpacks
them) were reported as unreadable libraries. They are never loaded, so they are now ignored.

Not checked: that a screen readytoship lists for large screens actually looks wrong on a
tablet. readytoship reports the declared limits; whether the layout copes is a runtime question.

## iOS

Six release `.ipa` files from GitHub releases, read only, never installed:

| App | Built with | On the App Store |
|---|---|---|
| Mattermost 2.46.2 | React Native | yes |
| Kazumi 2.4.7 | Flutter | no |
| Venera 1.6.3 | Flutter | no |
| Spotube 6.0.0 | Kotlin / Compose Multiplatform | no |
| UTM Remote 5.0.9 | Swift (native) | no |
| SideStore 0.7.0 | Swift (native) | no |

- **Release builds keep the symbols the check needs.** Imported symbols were found in every
  release binary. On a debug build, readytoship's symbol list equals `nm -u` (1,303 / 1,303).
- **Detected API use against SDKs' own manifests.** In the 17 embedded frameworks that ship a
  privacy manifest, every category the SDK's authors declared was also found by readytoship
  (7 / 7 from imported symbols; 2 more only from selector names). readytoship found one
  category an SDK didn't declare (SideStore's OpenSSL build uses `stat`/`fstat`).
- **Calibrated on an App Store app.** At first every app was a blocker, including Mattermost,
  which the App Store accepted. Two causes:
  - Apple documents that each framework declares its own use, but Mattermost's
    `hermesvm.framework` has no manifest and the app's manifest covers it. readytoship now
    blocks only when a category is used and declared *nowhere* in the app; per-framework
    gaps are notes.
  - A selector name in a binary (`activeInputModes` in Intune) is weak evidence. Alone, it is
    now a note.
  After this, Mattermost has no blocker; its real finding is the Liquid Glass key, which
  stops working when built for iOS 27.
- **Found and fixed:** Flutter plugin bundles with underscores in their names
  (`url_launcher_ios_url_launcher_ios.bundle`) were not matched to Apple's SDK list; Kazumi
  went from 8 to 13 listed SDKs found. `.ipa` files without a `Payload` folder now open.

Not checked here: agreement with Apple's own upload scan (ITMS-91053) beyond one accepted
app. The [App Store cross-check](../appstore-crosscheck/README.md) of 2026-12-01 later looked
at 23 apps with App Store links. Apple does not publish how it detects use, so the privacy check
is a careful estimate.

## Against real App Store Connect emails (2026-11-30)

17 App Store Connect issue emails quoted in public GitHub issues (ITMS-91053, 91061, 90683;
2020–2026). The emails, the parse results and the scripts are not in this repository, so this
part can't be reproduced from it. Not all are rejections: many are ITMS-91053 messages, which
in practice are notices (see the [App Store cross-check](../appstore-crosscheck/README.md)).
Also checked: the exact SDK binaries two of them named (OneSignal 5.0.5, NativeScript 8.6.4,
from their official releases; read, never run).

- **Reading the emails.** After fixes, all 17 parse correctly. The fixes came from the real
  wording: "-Your" with no space, an en dash, a no-break space before the dash, SDKs named
  inside another framework ("…Stipop.framework…, which includes OneSignalOutcomes, an SDK"),
  and bare codes in subject lines (now ignored instead of matching everything).
- **Detection.** On the two SDK binaries, everything readytoship flagged was in Apple's email
  (3 of 3 categories), but it found 3 of Apple's 6: the rest came from the apps' own
  executables, which can't be rebuilt from public sources. For 91061, 8 of 9 named SDKs were
  flagged; the miss is an SDK merged inside another framework.
- **Matching.** Apple names the executable (the app or an extension); readytoship names the
  framework where it found the API. Matching required the same bundle, so emails confirmed
  nothing. Matching is now by category, preferring the same bundle.

The cases, each with a link to its GitHub issue, and the scripts are in the study dataset
([DOI 10.5281/zenodo.24734295](https://doi.org/10.5281/zenodo.24734295), under
`data/itms-study/`). The dataset links to the issue texts and does not copy them.

## A separate code review pass (2026-11-30)

A separate review pass over the rebuilt code reported 24 issues, six reproduced with crafted
input. The review report is not in this repository, so that count can't be reproduced from
it. All were fixed, each with a test; the fixes and tests are in the repository. The main
ones: readers that let low-level errors escape on malformed input (now guarded and
fuzz-tested), a failed check shown as `[OK]`, `~ipad` and `~iphone` Info.plist keys ignored,
App Bundle feature modules skipped, nested apps (App Clips, Watch apps) not scanned, baselines
that could suppress another app's findings, and rule data missing from the built package.

## Calibrated on an App Store app again

The stricter manifest check first flagged Mattermost 2.46, which the App Store accepted, for
empty `NSPrivacyAccessedAPITypes` arrays in popular SDKs' manifests. Apple's TN3181 calls these
invalid, but the evidence shows they are accepted. Rules Apple documents but evidently doesn't
enforce are now reported as notes.
