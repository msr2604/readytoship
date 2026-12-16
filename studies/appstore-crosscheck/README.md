# App Store cross-check (2026-12-01)

Do readytoship's iOS blockers match what App Store Connect and App Review actually do? An app
whose App Store version was updated recently has passed both, so every blocker readytoship
reports on such an app is worth a second look. The apps were scanned with readytoship 0.5.0.
The check led to changes in 0.5.1 (`privacy-manifest` and the photo library key). The
source-build study at the end of this page led to one more in 0.5.2 (empty purpose strings).

## Method

- Apps: the 23 open-source iOS apps in the iOS census (release `.ipa` published on GitHub on
  or after 2024-12-01, open licence) that have an App Store link in the
  [open-source-ios-apps](https://github.com/dkhamsing/open-source-ios-apps) list. The list of
  23 is not in this folder: `results.json` holds only the 12 apps flagged for
  `privacy-manifest` and `purpose.jsonl` the 6 flagged for `usage-descriptions`. The 23 are the
  rows with an `itunes` link among the 45 recent IPAs in the dataset's `data/ios-census/`
  scans, and the flagged counts match `scan-0.5.0-before-fix.jsonl` there.
- Each `.ipa` was checked with readytoship. For every `privacy-manifest` or
  `usage-descriptions` blocker, the app's source was read at the release tag and on its
  default branch, through the GitHub API: every `PrivacyInfo.xcprivacy` (the categories it
  declares), and every `Info.plist`, `.pbxproj`, `.xcconfig` and app config file (the
  purpose-string keys).
- The App Store version and its last update date come from Apple's public iTunes lookup API.

The scripts and raw results are in this folder: `check.py` (privacy manifests in the source
and App Store dates, written to `results.json`) and `purpose.py` (purpose-string keys, written
to `purpose.jsonl`). Both need the GitHub CLI (`gh`), signed in. They are also in the study
dataset ([DOI 10.5281/zenodo.24734294](https://doi.org/10.5281/zenodo.24734294)).

## Undeclared required-reason APIs (`privacy-manifest`)

12 apps were flagged.

| App (GitHub) | Tag checked | Categories flagged | App Store version, updated | Privacy manifest in source |
|---|---|---|---|---|
| weiran/Hackers | v5.6.3+173 | UserDefaults | 5.6.2, 2026-11-28 | none at the tag or on the default branch |
| saxobroko/SaxWeather | v1.1 | UserDefaults | 1.3.0, 2026-06-30 | none |
| saber-notes/saber | v1.38.0 | DiskSpace | 1.38.0, 2026-11-22 | none |
| guardianproject/orbot-apple | v1.14.2 | FileTimestamp, SystemBootTime, UserDefaults (app and two extensions) | 1.14.2, 2026-11-20 | none |
| FriesI23/mhabit | v1.27.25+214 | DiskSpace (app and sqlite3.framework) | 1.27.24, 2026-11-24 | none |
| Loriage/Beszel-Swift-App | v26.9.4 | UserDefaults (app and widget) | 26.9.4, 2026-09-28 | none |
| aeharding/voyager | 2.49.1 | FileTimestamp, UserDefaults | 2.49.1, 2026-09-14 | none |
| skar404/slowth | v2026.11.5 | UserDefaults (app and five extensions) | 2026.11.5, 2026-11-30 | none |
| akinal5765-byte/Silverphase | v1.1.1 | FileTimestamp, UserDefaults | 1.4.5, 2026-11-30 | none at the tag; added later on the default branch, declaring the flagged categories |
| yattee/yattee | 2.0.0-beta.278 | SystemBootTime | not found in the lookup | declares DiskSpace, FileTimestamp, UserDefaults, not SystemBootTime |
| status-im/status-mobile | 2.34.4 | DiskSpace, SystemBootTime | not found in the lookup | none |
| cranci1/Sora | 1.3.0 | UserDefaults | not found in the lookup | none |

The source agrees with the findings: for none of the 12 does the app's own source declare the
flagged category at the tag checked (`check.py` skips manifests under `Pods/` and
`node_modules`). Eight of the apps have no privacy manifest of their own at the tag or on the
default branch, and an App Store version updated in 2026. For five of the eight (saber,
orbot-apple, Beszel-Swift-App, voyager, slowth) the store version equals the tag checked. For
the other three (Hackers, SaxWeather, mhabit) it differs, so the build checked is not shown to
be the build on the store. This is the evidence that App Store Connect does not refuse
undeclared required-reason API use, and that its ITMS-91053 email is a notice in practice.
Since 0.5.1, readytoship reports it as a note, not a blocker.

### Apps that were new after the rule

Apple's rule began on 2024-05-01. The iTunes lookup API also gives the day an app was first
released (`first-released.json`, read on 2026-12-15). Four of the apps above were first released
after the rule and have no privacy manifest in their source, at the tag or on the default branch:

| App | First released | Store version is the tag checked |
|---|---|---|
| SaxWeather | 2025-02-18 | no |
| Beszel-Swift-App | 2025-07-01 | yes |
| mhabit | 2025-11-10 | no |
| slowth | 2026-04-28 | yes |

This suggests the store also accepts new apps that don't declare this use, which is why
`--new-app` (0.7.0) doesn't turn the finding into a blocker. It is little evidence: for two of the
four the build checked isn't the one on the store, and the first builds they submitted weren't
checked. Silverphase was also first released after the rule (2026-11-18), but declared its use
before that, so it isn't counted.

## Missing purpose strings (`usage-descriptions`)

6 apps were flagged.

| App (GitHub) | Tag checked | Key asked for | What triggered it | App Store version, updated | Keys in the built Info.plist |
|---|---|---|---|---|---|
| adrbn/aura | v1.10.0-build.642 | NSPhotoLibraryUsageDescription | PHPhotoLibrary | 1.10.0, 2026-11-30 | NSPhotoLibraryAddUsageDescription |
| aeharding/voyager | 2.49.1 | NSPhotoLibraryUsageDescription | PHPhotoLibrary | 2.49.1, 2026-09-14 | NSPhotoLibraryAddUsageDescription |
| akinal5765-byte/Silverphase | v1.1.1 | NSPhotoLibraryUsageDescription | PHPhotoLibrary | 1.4.5, 2026-11-30 | NSPhotoLibraryAddUsageDescription |
| ossappscollective/oss-weather | ios/alpha/3.02.0/170 | NSPhotoLibraryUsageDescription | PHAsset and PHPhotoLibrary in SDWebImagePhotosPlugin | 3.1.1, 2026-11-20 | no photo key |
| ben-milanko/dart-pdf | app-v9.0.0 | NSPhotoLibraryUsageDescription | PHPhotoLibrary | 16.2.0, 2026-11-24 | no photo key |
| off-grid-ai/OGAM | v0.0.127 | NSLocationWhenInUseUsageDescription | CLLocationManager | 0.0.125, 2026-11-18 | both photo keys, no location key |

Where the columns come from: `purpose.jsonl` records, for each of the six, the store version
and date, and that the key asked for is in none of the source files searched at the tag
(`key_in_source` is empty). It does not record which other keys the source has. The trigger
and the last column are from the census scan in the dataset (`data/ios-census/`): the finding's
title, and the `usage_keys` field, which lists the purpose-string keys in the built
`Info.plist`.

Three were counted as false positives: aura, voyager and Silverphase import `PHPhotoLibrary`
without `PHAsset`, and their builds have the add-only key. `PHPhotoLibrary` alone is also how
an app saves images, which needs only the add-only key. Since 0.5.1, readytoship asks for the
full photo library key only when photos are read (`PHAsset`), and accepts either key
otherwise. Whether each of the three apps only saves images was not checked beyond that.

The other three stay blockers, with what is known about them: oss-weather's trigger is photo
code in an SDK that the app may never call, and for all three the store version differs from
the tag checked (oss-weather 3.1.1 and 3.02.0, dart-pdf 16.2.0 and 9.0.0, OGAM 0.0.125 and
0.0.127), so the build checked is probably not the build on the store.

## Purpose strings only in `InfoPlist.strings` (from the source-build study)

A separate run built 58 open-source App Store apps from source and checked them. Its data is
not in this folder; the builds are under `data/ios-builds/` in the dataset and the store
versions in `data/enforcement/store.json`. What each app's source holds, as described below,
is not in that data. Mastodon
(mastodon/mastodon-ios at f3dc8d37) was flagged for a missing
`NSPhotoLibraryAddUsageDescription`. Its `Info.plist` has no such key; the string is only in
`Mastodon/Resources/*.lproj/infoPlist.strings` (Base, da and other languages). The App Store
version 2026.08 was released on 2026-11-12, so App Store Connect accepts a key that exists only
in localized strings. readytoship now reports that case as a note.

The same run flagged Mlem (mlemgroup/mlem) for the same key. Its project sets
`INFOPLIST_KEY_NSPhotoLibraryAddUsageDescription = ""` in both configurations, also at the
`release-2.6.1` tag, so the built Info.plist has the key with an empty value; App Store version
2.6.1 was released on 2026-10-19. App Store Connect therefore accepts an empty purpose string
too, and readytoship reports it as a note (since 0.5.2).

## Limits

- 23 apps, all open source. They are not a sample of the App Store.
- An update date shows the store accepted some build of the app, not necessarily the one
  checked; the version columns show where they differ. Even with the same version number, the
  `.ipa` on GitHub is not shown to be the file sent to the store.
- This folder holds only the two result files named above. The rest is in the dataset or is
  not in committed data, as marked.
- Apple does not publish how its upload scan detects required-reason APIs, so this shows what
  it does not refuse, not what it detects.

See also [validation](../validation/README.md), which covers the earlier calibration on
Mattermost and the App Store Connect emails.
