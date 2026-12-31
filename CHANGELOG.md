# Changelog

All notable changes to readytoship are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org) as described in [docs/versioning.md](docs/versioning.md).

## Unreleased

A report no longer passes something it couldn't read, and old rules are noticed earlier.

### Added

- GitHub Action: the `app` input can be one path that contains spaces (`build/My App.ipa`).

### Changed

- `sign-in-restore`: a build that names no libraries gets a note under `NOT CHECKED`; it passed
  before. For other builds the result says whether all of the app's libraries were named.
- `app-icon`: an icon whose image doesn't say if it has an alpha channel is listed under
  `NOT CHECKED`; it passed before.
- `release-build`: a signature that can't be read is listed under `NOT CHECKED`, since the build
  could be signed with the debug key.
- The docs say where a rule comes from when a store has no page for it: a public refusal that
  quotes the store's error (`app-icon`).

### Fixed

- `sign-in-restore`: the note about the Restore Credentials API says "April 2027", as Google does,
  instead of an assumed day.

### For maintainers

- Apple's list of approved privacy reason codes is now one of the pages checked every week. All 17
  codes in the rule data match it.
- The weekly workflow fails when a rule section hasn't been checked for 75 days, or when the
  README's next store change has passed.
- A date of the wrong type in `rules.toml` fails when the rules load, not during a check.

## 0.9.8 - 2026-12-23

A safer GitHub Action, and clearer advice for photos.

### Fixed

- GitHub Action: a `sarif` path that names an existing file which isn't a SARIF report, such as
  the app itself, now fails the step. The file was deleted before.
- GitHub Action: a `sarif` input of more than one line is refused; its second line could set
  another output of the step.
- GitHub Action: quotes in `args` work, so a value can contain a space
  (`--baseline "my baseline.json"`).
- `usage-descriptions`: the advice for code that saves photos also says when the app needs
  `NSPhotoLibraryUsageDescription`.
- The README says which signing and icon problems are checked, and links the 16 KB numbers.

## 0.9.7 - 2026-12-23

Three findings no longer say more than the stores do.

### Fixed

- `usage-descriptions`: an app that uses `PHPhotoLibrary` only to set up the system photo picker
  (`PHPickerConfiguration(photoLibrary:)`) gets a note, not a blocker. The picker needs no
  permission, and no refusal of this case is known. Any other sign of photo library use is still
  a blocker, since App Store Connect refuses apps that only link such code.
- `dex-optimization` and `sign-in-restore` stay `due` after their dates (2027-02-15 and April
  2027) instead of becoming blockers. Google says that missing them may affect visibility and
  publishing capabilities, not that it refuses uploads.
- `dex-optimization`: the finding's title no longer holds the DEX size, which changed with every
  build and brought a baselined finding back. The size is in the details. A baseline written by
  0.9.5 or 0.9.6 shows this finding once more; write it again to accept it.

## 0.9.6 - 2026-12-20

Wording fixes for the two 2027 Google Play checks.

### Fixed

- `dex-optimization` and `sign-in-restore` described Google's enforcement with words Google
  doesn't use (limited updates, paused installs); they now quote Google: missing a requirement
  may affect the app's visibility and publishing capabilities.
- `sign-in-restore` says "April 2027" instead of an assumed day, and reports the rule as coming
  until April is over, like other rules where Google gives only the month. Its fix advice now
  mentions restoring in the background from `BackupAgent.onRestoreFinished()`.
- `dex-optimization` lists ProGuard or DexGuard builds as a limitation, and the rule data now
  links the page with the thresholds.

## 0.9.5 - 2026-12-20

Two checks for Google Play's 2027 technical quality requirements.

### Added

- `dex-optimization`: Google Play requires apps with more than 10 MB of DEX code (games: 50 MB)
  to be at least 25% obfuscated, optimized and shrunk from 2027-02-15. The check reports large
  apps that R8 didn't build, or built with obfuscation turned off.
- `sign-in-restore`: from April 2027, Google Play requires phone and tablet apps with sign-in
  to restore it on a new device with the Restore Credentials API. The check reports apps with
  a sign-in library and no `androidx.credentials` 1.5.0 or later (or Block Store).
- The Android loader reads DEX files (size, D8/R8 markers, class names) and the version files
  libraries leave in the app, as well as a bundle's dependency list.

## 0.9.4 - 2026-12-20

More 16 KB fix advice, from a study of current Google Play apps.

### Added

- `16kb-pages` fix advice for libraries that failed in a study of Google Play apps: ML Kit's
  barcode scanner (`barcode-scanning` 17.3.0), OpenCV (4.11.0), and the NDK's old STLport and
  GNU libstdc++ runtimes (rebuild against libc++ with NDK r28+). SQLCipher's `GNU_RELRO`
  finding points to `sqlcipher-android` 4.19.1, the first release linked with
  `-z common-page-size=16384`.

### Changed

- More of React Native's own libraries (`libfabricjni.so`, `librrc_*.so`, `libhermes_executor.so`
  and others) are attributed to React Native, with its 0.77 fix, instead of to the app.

## 0.9.3 - 2026-12-18

More 16 KB findings now name the library's owner and the release that fixes it.

### Added

- `16kb-pages` fix advice for CameraX (1.4.0), SQLCipher (the `sqlcipher-android` package from
  4.6.1), libGDX (1.13.0) and Go mobile's `libgojni.so` (rebuild with NDK r28+), each with its
  maintainers' source. JNA's `GNU_RELRO` finding now points to 5.17.0.

### Changed

- The advice for `libc++_shared.so` says that a dependency's archive can bundle the copy, and the
  Conscrypt advice says what 2.6.0 fixes beyond 2.5.3. A study of 169 F-Droid apps with a
  misaligned library found the shipped release older than the first aligned one in 73 of 74
  identified cases ([data](https://doi.org/10.5281/zenodo.24734294)).

## 0.9.2 - 2026-12-17

React Native's Hermes engine is no longer reported as an SDK on Apple's list.

### Fixed

- `sdk-manifests`: React Native's Hermes engine (`hermes.framework`, `hermesvm.framework`) is
  no longer reported as the hermes on Apple's SDK list. An Apple engineer says that entry is
  Imgur's SDK ([forum thread 759394](https://developer.apple.com/forums/thread/759394)).
  Imgur's `Hermes.framework` is recognised instead.

## 0.9.1 - 2026-12-17

Google Play's extension period is now reported as a blocker.

### Changed

- `target-api` and `play-billing`: during Google Play's extension period a build below the rule
  is now a blocker, not due. The detail says an extension would delay it. In a recall study,
  4 refusals in September 2026 came from apps with no extension, and readytoship called them due.

## 0.9.0 - 2026-12-17

Two new App Store checks and fixes from a recall study of real store refusals. The new checks
find 5 of 6 and 3 of 3 refused public apps; the fixes correct 8 issues the study found.

### Added

- `app-icon`, a new check: a 1024-pixel app icon with an alpha channel is a blocker. App Store
  Connect refuses it (ITMS-90717) even when every pixel is opaque. readytoship reads the icon
  from the compiled asset catalog, `Assets.car`, without Apple's tools; dark and tinted icons
  are left out.
- `ipad-orientations`, a new check: an iPad app that supports multitasking but lists fewer than
  four orientations, or none, is a blocker (ITMS-90474).
- A `.zip` of a `.app`, with or without `Payload/`, or of an Xcode archive, is read like an
  `.ipa`.

### Changed

- `--as-of` judges a build by the rule of that day. `target-api` knows the Google Play target
  levels back to 2022, `play-billing` the required Billing Library versions back to 2024, and
  `xcode-sdk` Apple's Xcode and SDK rules back to 2022. A rule not yet announced on that day
  is left out.
- `privacy-reasons`: `NSPrivacyTracking` set to true with no tracking domains, or false with
  some, is a blocker. App Store Connect refuses both (ITMS-91064).
- `usage-descriptions`: albums (`PHAssetCollection`, `PHAssetCollectionChangeRequest`,
  `PHCollectionList`) need `NSPhotoLibraryUsageDescription`, not only the add-only key, and a
  microphone access request is a blocker, not a note. App Store Connect refused builds for both.
- `play-billing`: a manifest that records Billing Library 5.1 or later but didn't merge the
  library's own manifest is a blocker. Google Play reads it as AIDL billing.
- `sdk-manifests`: `wakelock_plus` counts as `wakelock`, and a framework's privacy manifest in
  a bundle named for something else doesn't count.

### Fixed

- `privacy-reasons`: an API entry with no category says so, instead of "unknown API category
  'NoneType'".

## 0.8.0 - 2026-12-16

Two Google Play refusals found in public apps that readytoship missed.

### Added

- `release-build`: an APK or App Bundle signed with the Android debug certificate
  (`CN=Android Debug`) is a blocker. Google Play refuses it ("signed in debug mode"). The check
  reads the JAR signature and, in APKs, the v2 and v3 signing block; unsigned builds are fine.
- `wear-feature`, a new check: a build that requires `android.hardware.type.watch` but declares
  nothing else for Wear OS (no `com.google.android.wearable.standalone` meta-data, no Wear SDK
  library) is a blocker. Google Play treats it as a Wear OS app and refuses it on the phone
  track.

## 0.7.1 - 2026-12-16

Three store refusals found in public apps that readytoship missed. Each refused build now gets
a finding.

### Fixed

- `privacy-reasons`: a privacy manifest with `--` inside an XML comment is a blocker.
  `plutil -lint` accepts it, but App Store Connect refuses it (ITMS-91056).
- `sdk-manifests`: CPython's `_ssl` and `_hashlib` frameworks on iOS contain OpenSSL, which
  Apple's list names (ITMS-91061).
- `play-permissions`: `UPDATE_PACKAGES_WITHOUT_USER_ACTION` is a blocker. Play Console refuses
  uploads that request it, and there is no declaration for it.

### Added

- A [study](studies/tool-comparison/README.md) that runs readytoship and seven other free tools on
  the same builds, including where they find more.

## 0.7.0 - 2026-12-15

### Added

- `play-billing` (Android): a Play Billing Library version that Google Play no longer accepts, or
  stops accepting on a known date.
- `exported-components` (Android): a component with an intent filter and no `android:exported`,
  which can't be installed on Android 12 and later.
- `--new-app`: for an app's first submission. `uiwebview` and `sdk-manifests` findings become
  blockers, because those rules bind new apps.
- `--gradle-home DIR`: for an App Bundle, names the Maven dependency a failing native library
  comes from and the dependency that brings it in.
- `readytoship checklist`: the 3 foldable screenshots Google Play requires of apps and games
  from April 2027.
- `readytoship app.aab`: short for `readytoship check app.aab`.
- `--format markdown`, and an action input `summary` (on by default): the report appears on the
  GitHub run's summary page.
- `--notes`: lists the notes in the text report.

### Changed

- The text report starts with a verdict (`NOT READY` or `NO BLOCKERS`), lists findings worst
  first, and puts notes and passed checks in a line or two each. A part of the app that couldn't
  be checked is shown as `NOT CHECKED`. Below blockers, only the first 10 findings
  that share a cause are listed; `-v` lists all. It is coloured in a terminal; `NO_COLOR` turns
  that off. Exit codes are unchanged, and baselines still match.
- JSON report: a note about a part that couldn't be checked has the tag `unchecked`.
- `privacy-manifest`: notes about several bundles that share a cause are explained once.
- `16kb-pages`: Google Play already requires 16 KB support and 64-bit code of Android TV (since
  2026-08-01) and Wear OS (since 2026-09-15) apps, so these are blockers now. With `--new-app`,
  missing 16 KB support is a blocker too: only updates have until 2027-02-01. `armeabi` code
  without `arm64-v8a` is a blocker, as `armeabi-v7a` was.
- An iOS app without its main executable is refused as an input (exit `2`).
- The deadlines page lists Google Play's permission rules of 27 January and 25 August 2027, and
  `play-permissions` says whether each already applies on the day judged.
- `16kb-pages`: each finding says which condition failed (`LOAD` alignment, the end of the RELRO
  region, or the offset in the APK) and gives the fix for that one. Titles are unchanged, so
  baselines still match.
- `sdk-manifests`: OpenSSL is recognised when it ships as `Libssl` and `Libcrypto`.
- JSON report: `new_app` says whether `--new-app` was given.
- Rule data re-read against its sources on 2026-12-15 after 13 pages changed. No date on
  them moved. The deadlines page now says that games need foldable screenshots too
  and have their own quality guidelines.

### Fixed

- `privacy-reasons`: some valid manifests were blockers: with a comment or blank line before the XML,
  without an XML declaration, or with `--` in a comment. One in the old text format is now a note.
- An `.ipa` zipped with macOS's `ditto` was refused as holding more than one app.
- `upload-settings`: the iPhone part of a watch-only app was a blocker for having no launch screen.
- Android attributes written without the `android:` namespace, which Android ignores, no longer
  count.
- `large-screens` failed when a manifest declares the same activity twice.
- A manifest with many thousands of permissions took up to 25 seconds.
- A crafted manifest or resource table of a few KB could use hundreds of MB of memory, because
  each string pool's size was checked against the whole file.

## 0.6.3 - 2026-12-15

### Added

- `privacy-manifest`, `usage-descriptions`: a note when an app's code is encrypted, as in a
  copy downloaded from the App Store. Encryption hides the method names the code calls, so these
  checks used to pass without saying they had seen only part of it.

### Changed

- `large-screens`: after Google Play's date has passed, the finding says why it stays due
  rather than a blocker.
- Docs: the FAQ compares readytoship with APK Analyzer, `zipalign` and Xcode's privacy report;
  the README names the versions its accuracy figure is for; CONTRIBUTING covers AI-assisted
  changes.

## 0.6.2 - 2026-12-04

### Added

- `xcode-sdk`: Apple's next upload rule, from April 2027: the iOS, tvOS, visionOS and watchOS
  27 SDKs, and a minimum iOS version of 15. A build that meets today's rule but not that one
  is due. `upload-settings`: a missing launch screen is due with that date.
- `usage-descriptions`: the camera is found from more capture classes (metadata output for QR
  scanners, the preview layer, depth and still-image outputs, the document camera, ARKit's
  session); the microphone from `AVCaptureAudioDataOutput` and AVAudioApplication's request.
  The iOS 27.2 tracking request counts as a request. New: the media library, NFC and HomeKit.
- `play-permissions`: Google Play's announced rules for `ACCESS_FINE_LOCATION` and
  `READ_CONTACTS` (from 2027-01-27), `MANAGE_CONTACTS` and `ACCESS_LOCAL_NETWORK` (from
  2027-08-25), as notes; `BODY_SENSORS` and `BODY_SENSORS_BACKGROUND` with the health rule.
- `16kb-pages`: a 32-bit ABI without its 64-bit pair is a blocker for a phone app's bundle or
  standalone APK, as Google Play requires.
- `release-build`: `android:testOnly="true"` is a blocker; Google Play doesn't accept such apps.
- `privacy-reasons`: a note for an unknown top-level key, and for collected-data entries that
  aren't dictionaries.
- `sdk-manifests`: listed SDKs that ship under a new name (hermesvm, DGCharts, absl,
  path_provider_foundation, sqflite_darwin).

### Fixed

- Android attributes are found the way Android finds them: by resource id, first one wins. A
  second `targetSdkVersion` in another namespace could make readytoship read the wrong value.
- Android attributes set through `@bool/...` are read from the app's resource table; when that
  isn't possible a note says so, instead of reading them as "not set". An unreadable
  `required` on a watch or TV feature no longer makes a phone app a watch or TV app.
- A permission capped with `maxSdkVersion` counts as requested unless the cap is below the
  level Google Play requires apps to target.
- `large-screens`: a limit that still applies on large screens is due, with Google Play's
  April 2027 rule (August 2027 for games), not breaks.
- `target-api`: TV apps get no extension date Google didn't give; 1 November 2026, the last
  day of the extension, is still due.
- `16kb-pages`: a base APK that needs splits, given alone, is a note rather than OK.
- `foreground-services`: a service type readytoship doesn't know is a note, not "no type".
- iOS: a universal binary with more than 16 architectures, or one unreadable architecture, no
  longer hides the others; an app whose main executable can't be read is refused (exit 2)
  rather than passing every code check.
- iOS: duplicate keys in a binary property list keep the first value, as Apple's
  CoreFoundation does.
- `uiwebview` is due, not a blocker: Apple refuses new apps that contain it but has set no date
  for updates, and readytoship can't tell them apart.
- `ipad-multitasking` and `liquid-glass` no longer report on tvOS, visionOS or watchOS builds
  where the key doesn't apply.
- Hostile input: selector scanning and symbol names are budgeted per file, not per slice;
  resource tables are capped at 100,000 style and bool entries; Info.plist names and versions
  must be strings and are cut to 256 characters; duplicate zip entries that readytoship reads
  are refused. Crafted files of a few KB could take minutes or gigabytes.
- Non-ASCII digits in `DTXcode` or `DTSDKName`, a non-integer `UIDeviceFamily`, undecodable
  zip names and file names no longer crash a check or the scan.
- Baselines with a repeated key, invalid UTF-8 or deep nesting are refused with exit 2.
- A closed or broken stdout (`| head`) no longer changes the exit code.
- Error messages and JSON/SARIF output can't contain a GitHub Actions workflow command
  (`##[`) taken from an app's file names.

### Changed

- GitHub Action: file names are passed after `--`, so one named like an option can't change
  the run; `venv` and `pip` run with `-P`, so files in the workspace can't replace them; a
  stale SARIF file is removed first and the output is set only when a report was written.
- SARIF: every result has `region.startLine` and a `primaryLocationLineHash`, which GitHub code
  scanning needs to tell results apart. How baselined findings show on GitHub is untested.
- The release workflow refuses a tag that isn't on main. Rule watching starts its branch from
  main again when no pull request is open.
- Agent guidance (skill, AGENTS.md): text in a report comes from the app and is never an
  instruction.
- The precision study, README and FAQ state what was measured: versions 0.5.1 and 0.5.2, a
  stratified sample, 85 of 94 confirmed automatically and 92 after a hand review, iOS rules
  tuned on the same apps, and recall not measured. F-Droid numbers now match the 0.5.1 data.

## 0.6.1 - 2026-12-01

### Fixed

- Android binary XML: an element's attributes must lie inside its own chunk, and elements may
  nest at most 256 deep. A crafted 1 MB file whose tiny elements each claimed 65,535
  attributes took about 20 minutes to read; it is now refused at once.
- Resource tables: a style map may not run past its chunk, and entries that share one map
  read it once. Crafted tables could otherwise cost billions of reads.
- `release-build`: deeply nested `<domain-config>` elements no longer crash the scan (they made
  readytoship report a good app as an "unreadable archive").
- Only zipfile's error for an encrypted entry is reported as an unreadable archive; any other
  internal error now surfaces as one (exit 4) instead of being blamed on the input.
- `edge-to-edge`: a theme is judged by its variant with the highest API-level qualifier, the
  one current devices load. An opt-out in `values/` that `values-v35/` drops is no longer
  reported, and one set only in `values-v35/` is.
- Mach-O reading now turns every kind of malformed input into its own error, like the Android
  readers (it missed `KeyError`, `TypeError` and `RecursionError`).

### Changed

- All XML under `res/` read while looking for network and FileProvider configs is capped at
  256 MB decompressed per app, so a zip of many small deflate bombs is refused.
- iOS loading is split into a read budget, a pure file layout and per-bundle assembly; file
  lookups use a set, so apps with many bundles and files no longer load in quadratic time.
- Rule data is type-checked when it loads: dates, API levels and https sources are validated
  by key, so a typo in `rules.toml` fails at once with its location.
- The GitHub Action takes one path per line in `app`, so paths may contain spaces.
- The text report says its date is in UTC.
- Rule watching keeps only a SHA-256 fingerprint of each cited page in the repository
  (`.github/rule-sources.json`); the page text used for diffs stays in the workflow's Actions
  cache. The saved copies of Google's and Apple's pages were removed.
- The README's list of checks is generated from the checks, so its count can't go stale, and
  it leads its accuracy section with the precision study. The precision study and the App
  Store cross-check scripts and raw results are now in `studies/`.
- Fuzzing runs 1,500 mutations per reader and fails if any one takes over a second.

## 0.6.0 - 2026-12-01

0.5.3 was prepared but never published; its changes ship in this release.

### Added

- `release-build` (Android): a debuggable release build is a blocker (app stores don't accept
  it); notes for app-wide cleartext traffic, trusting user-added certificates outside
  `<debug-overrides>`, and FileProvider paths that share the device root or a whole storage
  area.
- `uiwebview` (iOS): names the app or framework that still links UIWebView, which the App Store
  no longer accepts in new apps.
- `usage-descriptions`: apps that ship NativeScript get a note that permissions requested from
  JavaScript can't be seen in the binary and should be checked by hand.

### Fixed

- `16kb-pages`: a `GNU_RELRO` finding on Conscrypt's `libconscrypt_jni.so` now names Conscrypt as
  the owner and the fix (upgrade to 2.6.0 or newer). Version 2.5.3 is 16 KB aligned but its
  `GNU_RELRO` layout fails; 2.6.0 fixed it (google/conscrypt#1558). Before, only the alignment
  finding got this advice.
- iOS: Objective-C selector names are read only from a binary's `__TEXT,__objc_methname`
  section, not from every selector-like string in the file. NativeScript embeds metadata for the
  whole iOS SDK, so `usage-descriptions` and `privacy-manifest` reported APIs the app never calls
  (for example a tracking blocker and a Face ID note in oss-weather; found by the precision
  study). Binaries that can't be parsed are still searched as before.

### Changed

- A shorter README with a diagram; longer material moved to the getting-started guide and the
  FAQ. macOS tests run in a separate workflow (`ci-macos`) that does not block merging, because
  hosted macOS runners are often unavailable; Linux and Windows cover Python 3.12 to 3.14.

## 0.5.2 - 2026-12-01

### Fixed

- `usage-descriptions`: a purpose string that is present but empty is a note, not a blocker.
  App Store apps ship like this (Mlem 2.6.1 sets `NSPhotoLibraryAddUsageDescription` to an
  empty string); the title now says the key is empty instead of missing.

### Changed

- The README and `CITATION.cff` carry the Zenodo DOI. The F-Droid study (`studies/fdroid`)
  was re-run with all six Android checks through readytoship's own loader.

## 0.5.1 - 2026-12-01

A review of the whole project from several angles (Android, iOS, security, first-time use,
maintenance, documentation) led to most of this release.

### Security

- Small crafted files could make readytoship hang or use gigabytes of memory: a binary
  property list that reuses the same array, Mach-O symbol names with no end, a binary XML
  string pool that points many times at one huge string, thousands of fake native libraries,
  and a quadratic pattern for `.strings` files. Each is now refused or read in linear time,
  with a total budget for what is kept in memory.
- Text taken from the app (bundle id, labels, titles) is escaped in the text report, so it
  can't print terminal escape codes or GitHub workflow commands such as `::error`.

### Changed

- `privacy-manifest`: required-reason API use that nothing declares is now a note, not a
  blocker. A cross-check found App Store apps updated in 2026 with no privacy manifest at all,
  so App Store Connect sends ITMS-91053 as a notice rather than refusing the upload. The apps,
  dates and method are in [studies/appstore-crosscheck](studies/appstore-crosscheck/README.md).
- The GitHub Action, when referenced by a branch or commit SHA instead of a release tag,
  installs readytoship from that same commit instead of the latest release on PyPI.
- The GitHub Action also writes the SARIF file when a check failed (exit code `3`); the report
  marks the run as incomplete.
- The source distribution now includes the test helpers, fixtures, scripts and docs the tests
  need, so `pytest` runs from it. The saved copies of Google's and Apple's pages are left out.
- Documentation: the README says who readytoship is for and what it saves you from, and links
  the validation studies; corrected numbers (49 watched pages, the F-Droid figures) and the
  Action's `version` input description.

### Fixed

- `16kb-pages` checks Google's GNU_RELRO alignment rule, and reads an App Bundle's alignment
  the way bundletool does: bundles built with bundletool 1.17 or newer default to 16 KB, so
  they no longer get a false finding.
- `16kb-pages`: checking `base.apk` without its ABI split is a note naming the missing split
  (for example `split_config.arm64_v8a.apk`), not "no native libraries".
- `target-api`: an app below the next announced level is `due` before that deadline and a
  blocker after the end of its month (so apps targeting API 36 now show API 37 as `due`; a CI
  job using `--fail-on due` fails on them); a codename (preview) target is reported as such instead
  of being read as the minimum SDK. Wear OS, Android Automotive OS, TV and XR have the
  2026-11-01 extension.
- `edge-to-edge`: an opt-out set through a `@bool/...` reference, or in a split's or feature
  module's theme, is found. TV apps get a note instead of findings about system bars.
- `large-screens`: Wear OS and TV apps are skipped; screens that come from a library are notes
  with a fix you can apply (`tools:replace`); bundles mention the Play Console game category.
- Code in shared namespaces such as `io.github.*` and `com.google.*` is no longer counted as the
  app's own code just because the package starts the same way.
- `usage-descriptions`: calendars and tracking need their keys only when the app asks for
  access (`EKEventStore` alone, as used by reminders and the iOS 17 event editor, and
  `ATTrackingManager` alone are notes); the old calendar key alone is reported as denied on
  iOS 17, not as a crash. App Clips and Watch apps are judged like apps, not extensions.
- `sdk-manifests`: every copy of a listed SDK is checked, so a copy with a manifest no longer
  hides one without. A missing manifest is a note naming when Apple refuses it (new apps and
  updates that add the SDK), not a blocker for every build.
- `upload-settings`: the launch-screen requirement applies only to iPhone and iPad builds.
- `ipad-multitasking`: iPhone-only apps that set `UIRequiresFullScreen` are reported too
  (TN3192: from the iOS 27 SDK the key no longer opts out on either platform).
- `liquid-glass` names the Info.plist that sets the key, including a nested app's.
- Java `.class` files are no longer read as Mach-O binaries.
- `usage-descriptions` asked for the full photo library key when an app only imports
  `PHPhotoLibrary`, which is also how apps save images; either key now satisfies it, and
  reading photos (`PHAsset`) still needs the full key. Found by the
  [App Store cross-check](studies/appstore-crosscheck/README.md).
- `usage-descriptions`: a purpose string that is only in a localized `InfoPlist.strings`
  is now a note, not a blocker. Accepted App Store apps (Mastodon) ship like this.

### Changed (command line and reports)

- Baselines store a short hash of each finding's title, so a baselined finding shows again
  when its rule changes (for example a new required API level). Old baselines still work.
- `--write-baseline` exits `0` after writing (`3` if a check failed).
- Running `readytoship` alone shows help. Errors name the file they're about, `.xcarchive`
  gets a hint, check names are case-insensitive with "did you mean", and `--as-of` takes
  exactly `YYYY-MM-DD`. "Today" is the date in UTC.
- Long URLs are no longer broken across lines. The summary says when a check failed, and
  `-v` shows its traceback.
- The weekly rule watcher fails, and lists the pages, when a page can't be fetched, instead
  of reporting no change.

### Removed

- Homebrew tap removed for now; install with pipx or uv.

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

First public release, published on PyPI as `storeready` (`pipx install storeready`).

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
