# Finding-level precision of readytoship: independent tools on a stratified sample

Question (from review): are individual findings correct? We drew a stratified sample of
findings from the two censuses, re-fetched each binary, and checked the fact each finding
states with tools that do not share code with readytoship (Android SDK build-tools, Xcode's
LLVM tools, `plutil`). readytoship's own readers were not used and its repo was not modified.

What this measures: whether the fact stated in a finding was confirmed by an independent tool
(another parser sees the same thing in the file). It does not show that a store refuses the
build, and it does not measure what readytoship misses. The study ran on readytoship 0.5.1
(Android) and 0.5.2 (iOS), not on the current release. Read [Limits](#limits) before quoting a
number from this page.

The census outputs it samples from are in the study dataset
([DOI 10.5281/zenodo.24734295](https://doi.org/10.5281/zenodo.24734295), under `data/`). Point
`READYTOSHIP_DATA` at that folder to redraw the sample.

## Method

- **Inputs.** Android: `fdroid/v0.5.1/scan.jsonl` (3,264 F-Droid apps, readytoship 0.5.1, as of
  2026-11-30). iOS: `ios-census/v0.5.2/scan.jsonl`, restricted to the 45 IPAs with
  `ipa_date >= 2024-12-01`. That scan ran at commit `55f864d`, whose iOS code is the same as
  release 0.5.2.
- **Sampling.** `scripts/sample.py`, seed **20261201** (`random.Random`). Each pool is sorted by
  (app, finding JSON) and then permuted. In the strata that are sampled we take at most one
  finding per app. Strata I3, I4 and I5 are taken whole, so they hold several findings per app
  (I3: 11 findings from 4 apps, 8 of them from one app; I4: 14 findings from 7 apps).
  The sample, with the seed, is in `sample.json` (109 items: 94 findings plus 15 `ok` verdicts
  checked for misses).

| Stratum | Population (findings) | Sampled |
|---|---|---|
| A1a 16kb-pages problem, RELRO-only evidence | 52 | 5 |
| A1b 16kb-pages problem, any other | 1,514 in all | 10 |
| A2 16kb-pages `ok`, app has 64-bit ELF libs (misses) | 2,187 apps | 10 |
| A3 large-screens breaks | 929 | 10 |
| A4 large-screens note on a library activity | 206 | 5 |
| A5a edge-to-edge breaks: targets below API 35 | 323 | 5 |
| A5b edge-to-edge breaks: theme opt-out used by an activity (targets 35-37) | 88 (65 apps; targets 35: 49, 36: 32, 37: 7) | 5 |
| A6 foreground-services breaks / note, play-permissions note | 14 / 2,439 / 2,335 | 2 / 1 / 2 |
| A7 target-api blocker (no non-phone blockers exist; all phone) | 785 | 5 |
| I1 privacy-manifest note | 161 | 10 |
| I2 privacy-reasons `NSPrivacyAccessedAPITypes` empty | 80 | 5 |
| I3 usage-descriptions blocker + note | 11 | all 11 |
| I4 xcode-sdk blocker | 14 | all 14 |
| I5 liquid-glass + ipad-multitasking breaks | 4 | all 4 |
| I6 usage-descriptions `ok` (misses) | 41 apps | 5 |

  The A5b findings answer "what are the edge-to-edge breaks on apps that target API 35-37":
  each says a theme sets `windowOptOutEdgeToEdgeEnforcement=true` and an activity uses that
  theme. At API 35 the opt-out still works, but Play now requires API 36. At API 36 and above,
  Android 16 ignores the opt-out.
- **Sampling frame.** The strata do not cover every finding, and the sampling rates are very
  uneven.
  - Android: the census has 10,534 findings (every level except `ok`). 8,633 are in a stratum.
    The other 1,901 could not be drawn: all 1,685 target-api `due` findings, 170 edge-to-edge
    notes, 45 large-screens notes on games, and one 16kb-pages note.
  - iOS: the 45 IPAs have 306 findings. 270 are in a stratum. The other 36 could not be
    drawn: 35 upload-settings notes and one sdk-manifests note.
  - Rates: I3, I4 and I5 are whole strata and make up 29 of the 44 iOS findings. The 2,439
    foreground-services notes contribute 1 finding and the 2,335 play-permissions notes
    contribute 2.
  - `release-build` and `uiwebview` were added in 0.6.0 and are not in the study.
- **Fetching.** Downloads ran one at a time, with at most one Android and one iOS stream running
  together. Files were deleted after use. Whole files were checked against the census SHA-256,
  and all matched. Files over 60 MB whose claims need only the manifest or plists were read by
  HTTP Range with Python's stdlib `zipfile`, and their Content-Length was checked against the
  census size. This covered 5 APKs (5 items) and 8 IPAs (10 items). `results.jsonl` records
  the mode and the bytes read for each item.
  All APKs for 16 KB items were downloaded whole, because `zipalign` needs the whole file.
  The fetch records in `results.jsonl` add up to about 1.02 GB for Android and 0.40 GB for
  iOS, counting each app's file once. Transfers for the re-runs described under "Oracle
  problems" and for the hand investigations are not recorded.
- **Oracles.**
  - **16 KB pages:** `llvm-objdump -p` (Xcode) on each extracted `lib/{arm64-v8a,x86_64}/*.so`,
    and `zipalign -c -P 16 -v 4` (build-tools 36.0.0).
    - LOAD alignment must be at least 2**14.
    - RELRO follows Google's rule on the page-sizes page ("Check the RELRO security flag"). A
      library is compliant if (1) it has no GNU_RELRO, (2) the RELRO end
      (`VirtAddr+MemSiz`) is a multiple of 0x4000, or (3) GNU_RELRO occupies the rest of its
      containing LOAD.
    - We record two readings of (3). The *literal* reading requires `LOAD end == RELRO end`.
      The *intent* reading requires that RELRO covers the rest of its LOAD and that no other
      writable LOAD starts before the next 16 KB boundary (the page's Example 4 and its
      SIGSEGV explanation).
    - The intent reading is primary. The literal reading is reported as a sensitivity check.
  - **Manifest:** `aapt2 dump xmltree --file AndroidManifest.xml` and `aapt2 dump badging`.
    This covers targetSdk, screenOrientation (enum values read from the android-37
    `android.jar`), resizeableActivity on the activity or `<application>`, min/maxAspectRatio,
    appCategory, LAUNCHER filters, required leanback/watch/automotive features,
    foregroundServiceType flags, and uses-permission with maxSdkVersion.
  - **Themes:** `aapt2 dump resources`. We checked styles for attr `0x0101069a`
    (`windowOptOutEdgeToEdgeEnforcement` in `android.jar`) set to `true`, in any config,
    directly or through the parent chain. We also checked that the named activity's theme, or
    the application theme it inherits, is that style.
  - **iOS:** `plutil` for Info.plist keys and `PrivacyInfo.xcprivacy`, and `llvm-nm -u -j` for
    imported symbols and classes.
    - Selectors were checked with `llvm-otool -v -s __DATA[_CONST] __objc_selrefs`; chained-fixup
      rebase targets are decoded to `__objc_methname` addresses. `objc_msgSend$<sel>` stubs
      (from `llvm-nm`) were also checked. Section placement of raw strings came from
      `llvm-otool -l`.
    - For the NativeScript app we also searched its shipped JS bundle (`app/vendor.js`).
- **Rules used for levels.** Each source was read on 2026-12-01:
  - developer.android.com target-sdk: API 36 for phones from 2026-08-31, with extensions to
    2026-11-01; TV/XR 34; Wear/Automotive 35.
  - page-sizes: apps targeting API 35+ must support 16 KB, and updates are blocked from
    2027-02-01.
  - Android 16 behavior changes: the edge-to-edge opt-out is disabled at target 36. Large
    screens ignore orientation (portrait/landscape variants), resizeableActivity and
    min/maxAspectRatio at target 36 on sw600dp, except for games.
  - Apple upcoming requirements: Xcode 26 / iOS 26 SDK since 2026-04-28, and minimum iOS 13
    since 2026-09-09.
  - The iOS 27 statements for UIRequiresFullScreen (TN3192) and UIDesignRequiresCompatibility
    come from the Apple pages readytoship cites. The TN3192 page renders by JavaScript, and we
    could not re-read it. For those 4 findings the facts are verified and the level is not.
- **Verdicts.**
  - *correct*: the oracle confirms the fact stated in the finding, and the reviewer judged
    that the level fits the rule as read above. For 14 findings the level could not be
    checked (see [Limits](#limits)).
  - *incorrect* (false positive): the claim is false.
  - *wrong level*: the fact is right but the level is wrong.
  - *unclear*: the oracle cannot decide.
  - For `ok` samples: *correct* means no miss, and *miss* means the oracle finds a problem the
    tool did not report.
  - `scripts/verify_*.py` writes an automatic verdict. Every item was then reviewed by hand,
    with readytoship's finding in view. `review.json` holds the 13 hand
    entries, each with its reason: 7 change the automatic verdict, all from incorrect to
    correct, and 6 keep it and add a reason or caveat.
  - Results are counts per stratum, with the automatic and the reviewed verdict side by side.
    `scripts/summarize.py` also prints pooled proportions with Wilson 95% intervals. Those
    assume a simple random sample, which this is not, so they are not given here.

## Results

### Per stratum

"Automatic" is the verdict the verify scripts wrote. "Reviewed" is the verdict after the hand
review. Both columns count findings whose stated fact was confirmed.

| Stratum | Population (findings) | Sampled | Confirmed, automatic | Confirmed, reviewed | False positive |
|---|---|---|---|---|---|
| A1a 16kb-pages problem, RELRO-only evidence | 52 | 5 | 5 | 5 | 0 |
| A1b 16kb-pages problem, any other | 1,514 in all | 10 | 10 | 10 | 0 |
| A3 large-screens breaks | 929 | 10 | 9 | 10 | 0 |
| A4 large-screens note on a library activity | 206 | 5 | 5 | 5 | 0 |
| A5a edge-to-edge breaks: targets below API 35 | 323 | 5 | 5 | 5 | 0 |
| A5b edge-to-edge breaks: theme opt-out | 88 | 5 | 5 | 5 | 0 |
| A6 foreground-services breaks | 14 | 2 | 2 | 2 | 0 |
| A6 foreground-services note | 2,439 | 1 | 1 | 1 | 0 |
| A6 play-permissions note | 2,335 | 2 | 2 | 2 | 0 |
| A7 target-api blocker | 785 | 5 | 5 | 5 | 0 |
| I1 privacy-manifest note | 161 | 10 | 10 | 10 | 0 |
| I2 privacy-reasons `NSPrivacyAccessedAPITypes` empty | 80 | 5 | 5 | 5 | 0 |
| I3 usage-descriptions blocker + note | 11 | 11 (all) | 5 | 9 | 2 |
| I4 xcode-sdk blocker | 14 | 14 (all) | 14 | 14 | 0 |
| I5 liquid-glass + ipad-multitasking breaks | 4 | 4 (all) | 2 | 4 | 0 |
| Android, all strata | | 50 | 49 | 50 | 0 |
| iOS, all strata | | 44 | 36 | 42 | 2 |
| Both | | 94 | 85 | 92 | 2 |

The three total rows count the sample. They are not estimates for all findings, because the
strata were sampled at very different rates and part of each census was outside the frame.

### Per check and level (reviewed verdicts)

| Platform | Check / level | Sampled | Correct | FP | Wrong level | Unclear |
|---|---|---|---|---|---|---|
| Android | 16kb-pages breaks | 6 | 6 | 0 | 0 | 0 |
| Android | 16kb-pages due | 9 | 9 | 0 | 0 | 0 |
| Android | large-screens breaks | 10 | 10 | 0 | 0 | 0 |
| Android | large-screens note (library activity) | 5 | 5 | 0 | 0 | 0 |
| Android | edge-to-edge breaks | 10 | 10 | 0 | 0 | 0 |
| Android | foreground-services breaks | 2 | 2 | 0 | 0 | 0 |
| Android | foreground-services note | 1 | 1 | 0 | 0 | 0 |
| Android | play-permissions note | 2 | 2 | 0 | 0 | 0 |
| Android | target-api blocker | 5 | 5 | 0 | 0 | 0 |
| iOS | privacy-manifest note | 10 | 10 | 0 | 0 | 0 |
| iOS | privacy-reasons note (empty types) | 5 | 5 | 0 | 0 | 0 |
| iOS | usage-descriptions blocker | 6 | 5 | 1 | 0 | 0 |
| iOS | usage-descriptions note | 5 | 4 | 1 | 0 | 0 |
| iOS | xcode-sdk blocker | 14 | 14 | 0 | 0 | 0 |
| iOS | liquid-glass breaks | 1 | 1 | 0 | 0 | 0 |
| iOS | ipad-multitasking breaks | 3 | 3 | 0 | 0 | 0 |

### Reading the counts

- **Levels.** No finding was marked wrong level. The level was compared with the rule pages
  listed under "Rules used for levels" by the same reviewer. For 14 findings it was not
  verified independently: the 4 iOS 27 findings in I5, and the 10 privacy-manifest notes in
  I1, whose level is a readytoship policy.
- **Strict sensitivity check.** Four iOS findings (I077, I082, I083, I084) are true claims, but
  they rest on strings in NativeScript's API-metadata section, not on code; see below. If we
  count them as false positives, the reviewed iOS count is 38 of 44 and the total is 88 of 94.
- **Where the errors are.** Both false positives are in I3 (usage-descriptions), which was
  checked in full, and both are in one app. Android has no false positive in any stratum, but
  its largest strata are barely sampled.

### Misses in the `ok` samples

- **16kb-pages ok (10 apps, 74 64-bit ELF libraries): 0 misses.** Under the intent reading,
  every library passes LOAD alignment, the RELRO rule and `zipalign -P 16`.
  - Under the literal reading of condition (3), 7 of the 10 apps would "fail". They fail
    through Jetpack's `libandroidx.graphics.path.so` and `libdatastore_shared_counter.so`.
  - In each of those libraries, GNU_RELRO extends *past* the end of its LOAD (for example,
    RELRO ends at 0x6000 and the LOAD ends at 0x5fd0), and the next writable LOAD starts on a
    later 16 KB page. No writable data shares the page, which is exactly what condition (3)
    is meant to ensure.
  - These are not misses, but the literal wording of Google's check would flag them.
- **usage-descriptions ok (5 IPAs): 0 misses.**
  - Every imported protected-resource class has a matching key.
  - Silverphase imports `PHPhotoLibrary`, not `PHAsset`, and has only
    `NSPhotoLibraryAddUsageDescription`. That is consistent with add-only use, so no miss can
    be shown statically.

## Limits

- **Version.** The study ran on readytoship 0.5.1 (Android) and 0.5.2 (iOS). Checks have
  changed since, for example how selectors are read (0.6.0) and how `edge-to-edge` picks a
  theme variant (0.6.1), and the sample was not re-run. What is known about the two false
  positives: 0.6.0 reads selector names only from `__TEXT,__objc_methname`, and a synthetic
  test (`tests/test_ios.py`) covers that. oss-weather was not re-scanned. By the same change
  the four findings counted correct on metadata-only evidence (I077, I082, I083, I084) should
  no longer be reported either, although the app's JavaScript does request those resources.
  Since 0.6.0 a NativeScript app gets a note that calls made from JavaScript were not checked.
- **Automatic and reviewed verdicts.** The scripts alone confirm 85 of 94 (Android 49/50, iOS
  36/44). The hand review changed 7 verdicts to correct and none to incorrect. It was done with
  readytoship's finding in view, so it was not blind, and it was not repeated by a second
  reviewer. The reasons are in
  `review.json` and under "Every non-correct case".
- **What "correct" means.** The fact stated in the finding is true of the file. For 14
  findings the level was not verified independently (see "Reading the counts"). Nothing here
  shows that a store refuses a build. All six sampled usage-descriptions blockers are on three
  apps (oss-weather, dart-pdf, OGAM) whose App Store versions were updated in November 2026
  ([App Store cross-check](../appstore-crosscheck/README.md)). For each of the three, the store
  version differs from the tag checked, so it is not known whether the store build has the same
  gap.
- **Sampling.** This is a stratified sample with very uneven rates, not a simple random
  sample, and part of each census was outside the frame (see "Sampling frame"). The 44 iOS
  findings come from 24 apps, and 8 of the findings from one app, so they are not independent. The
  totals describe the sample. They are not precision estimates for all findings, for the
  F-Droid catalogue or for the App Store.
- **Calibration.** The iOS rules were changed in 0.5.1 after the App Store cross-check, which
  used the 23 of these 45 IPAs that have an App Store link, and again in 0.5.2. The 45 IPAs
  were scanned before and after those changes. 9 of the 24 apps behind the iOS sample, with 21
  of the 44 findings, are apps that cross-check flagged. So the iOS counts are measured after
  tuning on the same apps, not on held-out apps. The F-Droid apps had also been scanned before
  0.5.1, and that run led to a fix ([validation](../validation/README.md)).
- **Recall.** Not measured. The check for misses covers two of readytoship's 16 checks
  (`16kb-pages` and `usage-descriptions`) on 15 apps. It says nothing about the other checks. One miss is known
  from outside the sample: permissions that oss-weather requests from JavaScript are not
  reported (see below).

## Every non-correct case

**I080, usage-descriptions blocker, false positive.** `ossappscollective/oss-weather`, a
NativeScript app.
- The finding says "Code uses tracking (AppTrackingTransparency) (Frameworks/NativeScript.framework/NativeScript:
  requestTrackingAuthorizationWithCompletionHandler:, ossweather: …) but Info.plist has no
  NSUserTrackingUsageDescription".
- The selector occurs only in the `__DATA,__TNSMetadata` section of both binaries. This is
  NativeScript's generated metadata for the whole iOS SDK.
- There is no `__objc_selrefs` reference, no `ATTrackingManager` import, and no reference in
  the JS bundle. Nothing in the app requests tracking.
- **Cause:** readytoship's selector test matches any NUL-separated string, so metadata strings
  count as selectors.

**I081, usage-descriptions note, false positive.** Same app and same cause.
- The finding says "Code uses Face ID (…evaluatePolicy:localizedReason:reply:)".
- The selector is only in `__TNSMetadata`. There is no `LAContext` import and no JS reference.

Two findings were set to correct only after an automatic error was found by hand:
- **I103 and I104:** the automatic check misread the future-tense title "...once it is built
  with the iOS 27 SDK". The facts are confirmed: `UIRequiresFullScreen=true` and
  `UIDeviceFamily=[1,2]`.

### Correct, with caveats a reviewer should see

- **I077, I082, I083, I084 (oss-weather): right conclusion, weak or wrong evidence.**
  - All four cite selectors that exist only in `__TNSMetadata`.
  - The app's `app/vendor.js` ships a permissions module that does request calendars
    (`EKEventStore…requestAccessToEntityTypeCompletion`), location always
    (`requestAlwaysAuthorization()`), the microphone
    (`AVCaptureDevice.requestAccessForMediaTypeCompletionHandler(AVMediaTypeAudio)`) and
    reminders (`requestAccessToEntityTypeCompletion(1)`). The matching keys are absent.
  - For I083 and I084 the cited selector (`requestRecordPermission:`,
    `requestFullAccessToRemindersWithCompletion:`) is not the API the JS calls.
  - The photo-library findings (I078, I079) rest on real class imports in
    `SDWebImagePhotosPlugin`.
  - **Outside the sample:** the same JS module also requests camera, Bluetooth
    (`CBPeripheralManager`), speech and contacts access with no keys present, and readytoship
    reports none of these. Its class-based detection does not see API use from JavaScript. So
    for NativeScript apps the check is both over- and under-inclusive.
- **A014, 16kb-pages due (typeassist, libggml.so).**
  - The library fails through LOAD alignment 4096, which settles the verdict.
  - The RELRO evidence holds under the intent reading: the next writable LOAD starts at
    0x1ff40, on the same 16 KB page. It does not hold under the literal reading, because RELRO
    ends exactly at its LOAD's end.
- **A027, large-screens breaks (transektcount).** The finding says "CountingActivity sets
  ... resizeableActivity=false". The attribute is on `<application>`, and the activity inherits
  it. The fact is true, but the attribution is loose.
- **A052, foreground-services breaks (Magisk).**
  - `core.Service` has type dataSync without `FOREGROUND_SERVICE_DATA_SYNC`. That much is
    true.
  - But `FOREGROUND_SERVICE` is capped at `maxSdkVersion=33` and the app requests
    `RUN_USER_INITIATED_JOBS`. It probably never runs the service in the foreground on API
    34+, so the runtime impact may be nil.
- **A036-A040, large-screens notes on library activities** (zxing-android-embedded's
  `CaptureActivity` ×4, and Proton core's `SecondFactorActivity`).
  - The facts are confirmed, and the classes are outside the app's namespace.
  - The `note` level is readytoship's documented policy for library code. On a sw600dp
    device these activities lose their lock the same way an app's own activity would.
- **I061-I070 (privacy-manifest notes).** All 10 cited symbols are imported (`llvm-nm -u`)
  or sent (Silverphase `systemUptime`: in `__objc_selrefs` and as an `objc_msgSend$systemUptime`
  stub), and all are on Apple's list for the category. No `PrivacyInfo.xcprivacy` in the app
  declares the category.
  - These are notes because the per-bundle rule is not enforced in practice. The level is a
    readytoship policy and was not checked against App Store behaviour.

## Oracle problems found and fixed during the study (for transparency)

1. **RELRO evaluation.** The first pass used only the literal reading of Google's condition
   (3). It "found" 7 misses in A2 and an unconfirmed evidence line in A014.
   - Inspection showed RELRO running past its LOAD's end with no writable data on that page.
   - We added the intent reading and made it primary.
   - A1 was re-evaluated from the stored program-header excerpts (`scripts/reeval_a1.py`),
     and A2 was re-run (`raw/` holds the final rows). Both readings are kept in the rows.
2. **Selector oracle.** On modern binaries `llvm-otool` prints `__objc_selrefs` entries as raw
   chained-fixup values, so the first pass saw no selectors. We now decode the rebase target,
   and we also use `objc_msgSend$` stubs. I1, I3, I6 and the Silverphase item were re-run.
3. **Mattermost IPA layout.** The `.app` sits at the zip root, with no `Payload/`. The verifier
   now accepts that layout, and I076 and I101 were re-run.

Running the final scripts from scratch should reproduce `raw/` directly, without the two-pass
history.

## Reproduce

```sh
cd studies/precision
READYTOSHIP_DATA=path/to/readytoship-study-data/data python3 -I scripts/sample.py > sample.json
python3 -I scripts/verify_android.py sample.json WORKDIR raw/android_raw.jsonl
python3 -I scripts/verify_ios.py     sample.json WORKDIR raw/ios_raw.jsonl
python3 -I scripts/summarize.py raw/android_raw.jsonl raw/ios_raw.jsonl review.json results.jsonl
```

Tools: Android SDK build-tools 36.0.0 (`aapt2` 2.20-13193326, `zipalign`), the android-37
`android.jar` (for attribute IDs and enum values), and Xcode's `llvm-objdump`, `llvm-nm` and
`llvm-otool` plus `/usr/bin/plutil`. The downloaded binaries were deleted.

## Files

- `sample.json`: the seed and the sampled items.
- `results.jsonl`: one line per item, with id, app, claim, evidence, fetch mode and hash check,
  oracle commands, an oracle output excerpt, the automatic and final verdict, and the reason.
- `raw/`: full verifier rows.
- `review.json`: the hand overrides.
- `scripts/`: sampling, fetching, verification and summary.
