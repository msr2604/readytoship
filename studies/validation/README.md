# Validation (2026-11-30)

How far storeready's results can be trusted, checked against independent tools and real apps.

## Android

| What | Checked against | Result |
|---|---|---|
| Manifest reading (`targetSdkVersion`) | F-Droid's own index, 3,264 apps | 3,264 / 3,264 equal |
| Manifest reading (all attributes) | `aapt2 dump xmltree` on Open Food Facts and test manifests | equal |
| Zip offset of stored `.so` (16 KB) | `zipalign -c -P 16` on a passing and a failing APK, and Open Food Facts | equal both ways |
| ELF LOAD alignment (16 KB) | pyelftools, 2,252 libraries from 267 F-Droid apps (all 167 flagged apps plus 100 passing) | 527 / 527 equal where pyelftools could read the first 16 KB; it needs whole files, so 100 of the other 1,725 were downloaded whole: 100 / 100 equal. storeready never failed to read one. |

Scripts: `elf_crosscheck.py`, `elf_fullfile.py` (need pyelftools).

Found and fixed: scripts and zip archives that apps ship as `lib*.so` (so Android unpacks
them) were reported as unreadable libraries. They are never loaded, so they are now ignored.

Not checked: that a screen storeready lists for large screens actually looks wrong on a
tablet. storeready reports the declared limits; whether the layout copes is a runtime question.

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
  release binary. On a debug build, storeready's symbol list equals `nm -u` (1,303 / 1,303).
- **Detected API use against SDKs' own manifests.** In the 17 embedded frameworks that ship a
  privacy manifest, every category the SDK's authors declared was also found by storeready
  (7 / 7 from imported symbols; 2 more only from selector names). storeready found one
  category an SDK didn't declare (SideStore's OpenSSL build uses `stat`/`fstat`).
- **Calibrated on an App Store app.** At first every app was a blocker, including Mattermost,
  which the App Store accepted. Two causes:
  - Apple documents that each framework declares its own use, but Mattermost's
    `hermesvm.framework` has no manifest and the app's manifest covers it. storeready now
    blocks only when a category is used and declared *nowhere* in the app; per-framework
    gaps are notes.
  - A selector name in a binary (`activeInputModes` in Intune) is weak evidence. Alone, it is
    now a note.
  After this, Mattermost has no blocker; its real finding is the Liquid Glass key, which
  stops working when built for iOS 27.
- **Found and fixed:** Flutter plugin bundles with underscores in their names
  (`url_launcher_ios_url_launcher_ios.bundle`) were not matched to Apple's SDK list; Kazumi
  went from 8 to 13 listed SDKs found. `.ipa` files without a `Payload` folder now open.

Not checked: agreement with Apple's own upload scan (ITMS-91053) beyond one accepted app.
Apple does not publish how it detects use, so the privacy check is a careful estimate.
