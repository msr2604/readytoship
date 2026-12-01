# Changelog

All notable changes to readytoship are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org) as described in [docs/versioning.md](docs/versioning.md).

## Unreleased

### Removed

- Homebrew tap removed for now; install with pipx or uv.

## 0.5.1 - 2026-12-01

### Changed

- `privacy-manifest`: required-reason API use that nothing declares is now a note, not a
  blocker. A cross-check found App Store apps updated in 2026 with no privacy manifest at all,
  so App Store Connect sends ITMS-91053 as a notice rather than refusing the upload.

### Fixed

- `usage-descriptions` asked for the full photo library key when an app only imports
  `PHPhotoLibrary`, which is also how apps save images; either key now satisfies it, and
  reading photos (`PHAsset`) still needs the full key.
- `usage-descriptions`: a purpose string that is only in a localized `InfoPlist.strings`
  is now a note, not a blocker. Accepted App Store apps (Mastodon) ship like this.

## 0.5.0 - 2026-12-01

### Added

- `readytoship checklist [--store play|appstore] [--format text|markdown|json]`: the
  store-review items no build can show (demo account, account deletion, billing, privacy
  answers and more), 13 for each store, each with its official source.
- An Agent Skill (`skills/readytoship`) and a Claude Code plugin marketplace, so coding agents
  check builds before submission; see [Coding agents](docs/agents.md).
- Install with Homebrew: `brew install msr2604/tap/readytoship`.

## 0.4.1 - 2026-12-01

### Changed

- The GitHub Action is listed on the GitHub Marketplace as "readytoship check" (the name
  "readytoship" belongs to another GitHub account). Use it as before:
  `uses: msr2604/readytoship@v0.4.1`.
- The README leads with both stores and the frameworks readytoship recognises, and lists the
  next store changes, generated from the rule data.

## 0.4.0 - 2026-12-01

### Changed

- Renamed from storeready to readytoship: the package, the `readytoship` command, the Python
  module, the GitHub repository (`msr2604/readytoship`; old links redirect) and the Action
  (`uses: msr2604/readytoship@v0.4.0`). Another tool already uses the StoreReady name. The
  `storeready` package on PyPI now only installs readytoship.
- SARIF fingerprints are now `readytoship/v1`, so GitHub code scanning treats existing findings
  as new once.

## 0.3.2 - 2026-12-01 (as storeready)

### Changed

- The GitHub Action moved into this repository: use `msr2604/readytoship@v0.3.2` (or a later
  release) instead of `msr2604/storeready-action@v1`. The action installs the readytoship
  version it is referenced at.

## 0.3.1 - 2026-12-01 (as storeready)

### Fixed

- foreground-services judged "the app's own code" by the application id, so an app with a
  `.debug` suffix or a flavor id got notes instead of breaks; it now uses the code namespace.
- Permissions declared only in a split APK no longer count; Android ignores them.
- A target API set through a resource reference was read as API 0 by several checks; they now
  judge the app as current.
- Baselines could hide a newly added permission, service type or upload problem that shared an
  id with an accepted one; each now has its own finding.
- Android XR apps are held to Play's XR level (API 34), not the phone level.
- Health foreground services no longer accept `BODY_SENSORS` for apps that target API 36+.
- A framework inside an app extension or App Clip is checked against that bundle's Info.plist.
- A purpose string set only for iPad (`~ipad`) no longer counts for iPhone.
- `xcode-sdk` names watchOS, tvOS and visionOS SDKs correctly and reports each problem with its
  own date.
- Encrypted or unsupported zip entries, deeply nested plists and unreadable files are reported
  as unreadable input (exit 2), not an internal error. Memory stays bounded on crafted files.
- iOS binaries readytoship can't parse are reported as a note instead of passing silently.

### Added

- `play-permissions` covers `VpnService`.
- `ipad-multitasking` honours `UIRequiresFullScreenIgnoredStartingWithVersion`.
- The text report marks a check whose findings are all baselined as `[BASELINED]`.
- The deadlines page lists the Android XR level and Google Play's April and August 2027
  adaptive quality requirements.

### Changed

- `play-permissions` no longer lists `SCHEDULE_EXACT_ALARM`, which Google Play doesn't restrict.
- API 37 is described as required from August 2027, as Google announced.

## 0.3.0 - 2026-12-01 (as storeready)

### Added

- `foreground-services`: services whose foreground service type is missing its permission, or
  the permission it depends on, which makes `startForeground()` throw on API 34+; the 6-hour
  limit on `dataSync` and `mediaProcessing` services; the Play Console declaration.
- `play-permissions`: permissions Google Play restricts or allows only with a Play Console
  declaration, such as `QUERY_ALL_PACKAGES`, `USE_EXACT_ALARM`, photo and video access, All
  files access, background location, SMS and Call Log.
- Activities, services and permissions declared in feature modules are included.
- A GitHub Action (since 0.3.2 in this repository, as `msr2604/readytoship`).

### Changed

- The text report lists findings that share an explanation together and explains them once.

## 0.2.0 - 2026-11-30 (as storeready)

First public release, published on PyPI (`pipx install readytoship`).

### Added

- Checks built Android apps: an `.aab`, a universal `.apk`, or a base `.apk` with its split
  APKs. Feature modules in an `.aab` and feature split APKs are included.
- Checks built iOS apps: an `.ipa` or a `.app` folder, including the frameworks, app
  extensions and nested apps inside it.
- Android checks: `target-api`, `16kb-pages`, `large-screens` and `edge-to-edge`.
- iOS checks: `xcode-sdk`, `upload-settings`, `usage-descriptions`, `privacy-manifest`,
  `privacy-reasons`, `sdk-manifests`, `liquid-glass` and `ipad-multitasking`.
- Each finding has a level (`blocker`, `due`, `breaks` or `note`), links to the Google or
  Apple page its rule comes from, and says how to fix it. When readytoship recognises the SDK
  involved, the fix names who has to act and, where known, the version that fixes it.
- Text, JSON and SARIF 2.1.0 output, with a JSON Schema for the JSON report.
- Baselines (`--write-baseline`, `--baseline`) so CI fails only on new findings or on
  findings that got worse.
- Exit codes for CI, and `--fail-on`, `--only`, `--skip` and `--as-of`.
- `readytoship checks`, `readytoship explain CHECK` and `readytoship rules` commands.
- Rule data records the date each section was last checked against its source; reports warn
  when a section hasn't been checked for more than 90 days.
