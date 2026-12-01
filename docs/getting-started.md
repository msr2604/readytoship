# Getting started

This guide checks one app, explains the report, and shows how to act on it. It takes about
five minutes. You need storeready [installed](installation.md) and a built app.

## 1. Check an app

Give storeready the file you would upload to the store:

```bash
# An Android App Bundle
storeready check app/build/outputs/bundle/release/app-release.aab

# An iOS app, as an .ipa or a .app folder
storeready check build/MyApp.ipa
```

For an app already installed on a device or emulator, pass the base APK together with its
split APKs, because native code lives in the splits:

```bash
storeready check base.apk split_config.arm64_v8a.apk
```

## 2. Read the report

```text
org.openfoodfacts.scanner 4.24.0 (base.apk, split_config.arm64_v8a.apk)  — rules as of 2026-11-30
Built with: Flutter
Result: 1 breaks.

[BREAKS] large-screens: Screens work when large screens ignore orientation and size limits
  - (breaks) MainActivity (launcher) sets screenOrientation="portrait", resizeableActivity="false".
      Kept only by the opt-out, which stops working at API 37.
      Fix: Test this screen on a tablet or foldable emulator, in landscape and in resized windows. Keep state across resizes; don't assume portrait.

[OK] target-api: Targets API 36; meets Google Play's API 36 rule.
[OK] 16kb-pages: All 11 64-bit native libraries support 16 KB pages.
[OK] edge-to-edge: No theme opts out of edge-to-edge.
```

The first lines name the app, the date the rules were judged on, and the framework it was
built with. Then each check appears once, worst first, with its findings.

Every finding has a level:

| Level | Meaning |
|---|---|
| **blocker** | The store refuses the app or update now. |
| **due** | The store will refuse it from a known date. |
| **breaks** | The app will behave differently under a new platform rule. Test it. |
| **note** | Worth knowing; nothing is refused or broken. |
| **ok** | The rule is met. |

Under each finding, `Fix:` says what to change. When storeready recognises the SDK or
library involved, it says who has to act, for example `Fix [sdk:React Native]:`.

To see the evidence behind each finding, the rule's source and the finding's id, add
`--verbose`:

```bash
storeready check app-release.aab --verbose
```

## 3. Learn more about a check

```bash
storeready explain large-screens
```

This prints what the check looks at, why it matters, how to fix it, its limitations and its
official source. The same text is in the [checks reference](checks/index.md).

## 4. See what will be wrong later

Rules come with dates. To see what will be refused after a future deadline, judge the app
as of that day:

```bash
storeready check app-release.aab --as-of 2027-09-01
```

## 5. Fail a build on problems

storeready exits with `1` when a finding is a blocker, so a CI job fails. To also fail on
findings that will be refused later, lower the threshold:

```bash
storeready check app-release.aab --fail-on due
```

An existing app may already have findings you can't fix at once. Save them as a baseline,
and later runs hide them and fail only on new problems:

```bash
storeready check app-release.aab --write-baseline storeready-baseline.json
storeready check app-release.aab --baseline storeready-baseline.json
```

## Next steps

- [Continuous integration](ci.md): run storeready on every build and show findings in GitHub.
- [Command line](usage.md): every option and exit code.
- [Checks](checks/index.md): what each check catches.
