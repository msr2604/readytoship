# Changelog

All notable changes to storeready are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org) as described in [docs/versioning.md](docs/versioning.md).

## Unreleased

## 0.2.0 - 2026-11-30

### Added

- **Android App Bundles:** `.aab` files are read directly, including feature modules and the
  native-library alignment in `BundleConfig.pb`.
- **Checks:** `edge-to-edge` (Android), `usage-descriptions`, `privacy-reasons` and
  `upload-settings` (iOS).
- `target-api` applies Google Play's level for the app's form factor: phone and tablet,
  Wear OS, Android TV or Android Automotive OS.
- `ipad-multitasking` and `liquid-glass` report the behaviour of builds made with the iOS 27
  SDK.
- **Known fixes:** findings name who has to act and, when storeready recognises the SDK, the
  version that fixes the problem, with a source.
- **Framework detection:** the report names the framework an app was built with.
- **Output:** SARIF 2.1.0 (`--format sarif`) for GitHub code scanning, and a JSON Schema for
  the JSON report.
- **Baselines:** `--write-baseline` and `--baseline` let CI fail only on new findings.
- **Commands:** `storeready explain CHECK` and `storeready rules`; `--fail-on`, `--only`,
  `--skip` and `--as-of`.
- Reports warn when rule data hasn't been checked against its source for 90 days.
- Documentation: getting started, CI, command line, output formats, versioning, FAQ,
  architecture, and a page per check generated from the code.

### Changed

- Rebuilt as independent modules with written contracts between them; see
  [docs/architecture.md](docs/architecture.md).
- iOS privacy findings: a category used by the code and declared nowhere in the app is a
  blocker; use covered only by another bundle's manifest, or seen only as a selector name, is
  a note.
- Rules Apple documents but App Store apps evidently don't follow (an empty
  `NSPrivacyAccessedAPITypes` array) are notes, not blockers.

### Fixed

- Malformed files no longer crash storeready; each reader fails with a clear error (fuzz
  tested).
- Files named `lib*.so` that aren't libraries are no longer reported for 16 KB alignment.
- Flutter plugin bundles with underscores in their names are matched to Apple's SDK list.
- `.ipa` files without a `Payload` folder, `~ipad` and `~iphone` Info.plist keys, and nested
  apps (App Clips, Watch apps) are handled.
- Rule data is now included in the built package.

## 0.1.0 - 2026-11-30

First version, created by Mayuresh Raut.

- Android checks: `target-api`, `16kb-pages`, `large-screens`, for APKs and their splits.
- iOS checks: `xcode-sdk`, `liquid-glass`, `ipad-multitasking`, `privacy-manifest`,
  `sdk-manifests`, for `.ipa` files and `.app` folders.
- Text and JSON output; `--as-of` to judge deadlines on a future date.
