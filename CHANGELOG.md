# Changelog

All notable changes to storeready are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org) as described in [docs/versioning.md](docs/versioning.md).

## Unreleased

## 0.3.0 - 2026-12-01

### Added

- `foreground-services`: services whose foreground service type is missing its permission, or
  the permission it depends on, which makes `startForeground()` throw on API 34+; the 6-hour
  limit on `dataSync` and `mediaProcessing` services; the Play Console declaration.
- `play-permissions`: permissions Google Play restricts or allows only with a Play Console
  declaration, such as `QUERY_ALL_PACKAGES`, `USE_EXACT_ALARM`, photo and video access, All
  files access, background location, SMS and Call Log.
- Activities, services and permissions declared in feature modules are included.
- A GitHub Action, [`msr2604/storeready-action`](https://github.com/msr2604/storeready-action).

### Changed

- The text report lists findings that share an explanation together and explains them once.

## 0.2.0 - 2026-11-30

First public release, published on PyPI (`pipx install storeready`).

### Added

- Checks built Android apps: an `.aab`, a universal `.apk`, or a base `.apk` with its split
  APKs. Feature modules in an `.aab` and feature split APKs are included.
- Checks built iOS apps: an `.ipa` or a `.app` folder, including the frameworks, app
  extensions and nested apps inside it.
- Android checks: `target-api`, `16kb-pages`, `large-screens` and `edge-to-edge`.
- iOS checks: `xcode-sdk`, `upload-settings`, `usage-descriptions`, `privacy-manifest`,
  `privacy-reasons`, `sdk-manifests`, `liquid-glass` and `ipad-multitasking`.
- Each finding has a level (`blocker`, `due`, `breaks` or `note`), links to the Google or
  Apple page its rule comes from, and says how to fix it. When storeready recognises the SDK
  involved, the fix names who has to act and, where known, the version that fixes it.
- Text, JSON and SARIF 2.1.0 output, with a JSON Schema for the JSON report.
- Baselines (`--write-baseline`, `--baseline`) so CI fails only on new findings or on
  findings that got worse.
- Exit codes for CI, and `--fail-on`, `--only`, `--skip` and `--as-of`.
- `storeready checks`, `storeready explain CHECK` and `storeready rules` commands.
- Rule data records the date each section was last checked against its source; reports warn
  when a section hasn't been checked for more than 90 days.
