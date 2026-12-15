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
org.openfoodfacts.scanner 4.24.0 (base.apk, split_config.arm64_v8a.apk)  — rules as of 2026-11-30 (UTC)
Frameworks found: Flutter
Result: due 1, breaks 1, note 2.

[DUE] target-api: Targets the API level Google Play requires
  - (due) Targets API 36; Google Play requires API 37 from August 2027.
      Meets today's API 36 rule. Google gave the month, not the day.
      Fix: Set targetSdk = 37.

[BREAKS] large-screens: Screens work when large screens ignore orientation and size limits
  - (breaks) MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".
      The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which stops working
      when it targets API 37. Google's pages disagree on whether it keeps orientation locks before
      then. Google Play also requires apps to fill foldable displays without letterboxing from April
      2027.
      Fix: Make this screen work in landscape and in resized windows and keep its state across
      configuration changes, then remove the limit. Test on a tablet or foldable emulator.

[NOTE] release-build: Release build is not debuggable and keeps safe defaults
  - (note) FileProvider paths share a whole directory tree: <cache-path path=".">.
  - (note) FileProvider paths share a whole directory tree: <external-path path=".">, <cache-path path=".">, <files-path path=".">.
      For both above: An app that receives a content URI from this FileProvider can be granted any
      file under these directories.
      Fix: Share named subdirectories (for example path="images/") and don't use <root-path>.

[OK] 16kb-pages: All 11 64-bit native libraries support 16 KB pages.
[OK] edge-to-edge: No theme opts out of edge-to-edge.
[OK] foreground-services: No service declares a foreground service type.
[OK] play-permissions: Requests no permission that Google Play restricts.
```

The header names the app and version, the files read, and the date the rules were applied.
`Frameworks found` appears when readytoship recognises a framework, and `Result` counts the
findings by level. Below that, each check appears once, worst first. A check that passes is a
single `[OK]` line. A check whose findings are all hidden by a baseline shows as one
`[BASELINED]` line. When several findings share an explanation and fix, the report lists them
and explains them once.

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

<details>
<summary>DuckDuckGo 5.303.0 (Android, native, from F-Droid): 23 screens locked to portrait</summary>

They rely on an opt-out property that stops working when the app targets API 37. This report was
made with an earlier version; since 0.6.2 these findings are `due`, with Google Play's April 2027
rule.

![readytoship report for DuckDuckGo 5.303.0, trimmed](images/duckduckgo.svg)

</details>

## Next steps

- [Continuous integration](ci.md): run readytoship on every build and show findings in GitHub.
- [Command line](usage.md): every option and exit code.
- [Checks](checks/index.md): what each check looks for.
