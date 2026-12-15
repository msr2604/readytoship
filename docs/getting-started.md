# Getting started

This guide checks one app, explains the report, and shows how to act on it. You need
readytoship [installed](installation.md) and a built app.

## 1. Check an app

Give readytoship the file you would upload to the store:

```bash
# An Android App Bundle
readytoship check app/build/outputs/bundle/release/app-release.aab

# An iOS app
readytoship check build/MyApp.ipa
```

For iOS, export an `.ipa` from Xcode (Product > Archive, then Distribute App), or pass the
`.app` folder inside the archive, at `MyApp.xcarchive/Products/Applications/MyApp.app`.

An Android app installed from Google Play is split into several APKs, and its native code is
in the split ones. To check an installed app, pull every APK and pass them together, in any
order:

```bash
adb shell pm path com.example.app
adb pull /data/app/.../base.apk
adb pull /data/app/.../split_config.arm64_v8a.apk
readytoship check base.apk split_config.arm64_v8a.apk
```

## 2. Read the report

```text
NO BLOCKERS: 2 due later, 2 notes.
org.openfoodfacts.scanner 4.24.0 (base.apk, split_config.arm64_v8a.apk)  — rules as of 2026-12-15 (UTC)
Built with Flutter

DUE: the store will refuse it later

  MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".
  [large-screens]
    The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which stops working when
    it targets API 37. Google's pages disagree on whether it keeps orientation locks before then.
    From April 2027 (Google gave the month, not the day), Google Play requires new apps and updates
    to fill foldable displays without letterboxing or compatibility modes. A limit that still
    applies usually shows as one of them on a foldable; the manifest can't confirm it.
    Fix: Make this screen work in landscape and in resized windows and keep its state across
    configuration changes, then remove the limit. Test on a tablet or foldable emulator.

  Targets API 36; Google Play requires API 37 from August 2027.  [target-api]
    Meets today's API 36 rule. Google gave the month, not the day.
    Fix: Set targetSdk = 37.

NOTE: 2 to review once (release-build 2). Add --notes to show them.

PASSED: 16kb-pages, edge-to-edge, foreground-services, play-permissions, exported-components,
play-billing
```

The first line is the verdict:

| Verdict | Meaning |
|---|---|
| `NOT READY` | At least one finding is a blocker: the store refuses this build now. |
| `NO BLOCKERS` | Nothing found that the store refuses today. It isn't an approval: review also looks at what no build shows. |
| `NO NEW BLOCKERS` | The only blockers are ones your [baseline](#5-use-the-exit-code) hides. |
| `INCOMPLETE` | A check failed to run, so the build wasn't fully checked. |

The same line says when the answer is less than complete: part of the app wasn't checked, not
every check ran, or a baseline hides findings.

The next lines name the app and version, the files read, the date the rules were applied, and the
frameworks readytoship recognised. Findings follow, worst first. The name in brackets is the
check, for `readytoship explain`. Findings that share an explanation and a fix are listed
together and explained once.

Notes are only counted; `--notes` lists them. `NOT CHECKED` appears when readytoship couldn't look
at part of the app, for example when a split APK wasn't given or a value in the manifest is a
resource reference, and says what to do about it.
`PASSED` names the checks that found nothing.

Every finding has a level that says what happens if you upload the build as it is:

| Level | Meaning |
|---|---|
| **blocker** | The store refuses the app or update now. |
| **due** | The store will refuse it later: from a known date, or one it has yet to set. |
| **breaks** | It works today, but behaves differently under a new platform rule. Test it. |
| **note** | readytoship can't tell from the build whether this is a problem, or it is a smaller one; review it once. For example, a permission that needs a Play Console declaration (readytoship can't see Play Console), or a blanket ATS exception. |
| **ok** | The rule is met. |

The `Fix` line says what to change. When the change belongs to someone else, the owner is in
brackets, as in `Fix [sdk:React Native]:` or `Fix [ndk]:`. A plain `Fix:` means the change is
in your app.

Add `--verbose` to see the evidence behind each finding, the rule's source and the finding id:

```bash
readytoship check app-release.aab --verbose
```

## 3. Learn more about a check

```bash
readytoship explain large-screens
```

This prints what the check looks at, why it matters, how to fix what it finds, its limitations
and its source. The same text is in the [checks reference](checks/index.md).

## 4. Check against a future date

A finding can move from **due** to **blocker** when a deadline passes. To see the report as it
will be on a given day, set the date:

```bash
readytoship check app-release.aab --as-of 2027-09-01
```

The [deadlines](deadlines.md) page lists the dates in the rule data.

## 5. Use the exit code

readytoship exits with `1` when a finding is a blocker, so a CI job fails. To fail on findings
that will be refused later as well, lower the threshold:

```bash
readytoship check app-release.aab --fail-on due
```

An existing app may already have findings you can't fix at once. Save them as a baseline, and
later runs hide them and fail only on new ones:

```bash
readytoship check app-release.aab --write-baseline readytoship-baseline.json
readytoship check app-release.aab --baseline readytoship-baseline.json
```

A baseline belongs to one app; readytoship refuses it for another.

## More real reports

Public builds of open-source apps; store builds can differ. Each report shows the date it was
made.

**iOS:** Mattermost 2.46.2 (React Native), from its GitHub releases. It sets
`UIDesignRequiresCompatibility`, which Apple ignores once the app is built with the iOS 27 SDK.

![readytoship report for Mattermost 2.46.2](images/mattermost.svg)

**Android:** Element 1.6.62 from F-Droid. It targets API 35, below the API 36 Google Play has
required since 2026-08-31. React Native is listed because the Jitsi Meet SDK inside the app is
built with it. Element's Play build may differ.

![readytoship report for Element 1.6.62](images/element.svg)

<details>
<summary>Open Food Facts 4.24.0 (Android, Flutter, from F-Droid): the launcher screen is locked to portrait</summary>

![readytoship report for Open Food Facts 4.24.0](images/openfoodfacts.svg)

</details>

## Next steps

- [Continuous integration](ci.md): run readytoship on every build and show findings in GitHub.
- [Command line](usage.md): every option and exit code.
- [Checks](checks/index.md): what each check looks for.
