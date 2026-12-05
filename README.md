# readytoship

[![PyPI](https://img.shields.io/pypi/v/readytoship?color=blue)](https://pypi.org/project/readytoship/) [![CI](https://github.com/msr2604/readytoship/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/msr2604/readytoship/actions/workflows/ci.yml) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24726798.svg)](https://doi.org/10.5281/zenodo.24726798)

**[Docs](docs/index.md) | [Checks](docs/checks/index.md) | [Deadlines](docs/deadlines.md) | [GitHub Action](https://github.com/marketplace/actions/readytoship-check)**

Find out what Google Play or the App Store will refuse in your Android or iOS build, before
you upload it.

Both stores add required changes every year: a new target API level, 16 KB memory pages,
privacy manifests, purpose strings. A build can break one of them, often through an SDK, and
nobody notices until the upload is refused. readytoship reads the built `.aab`, `.apk`, `.ipa`
or `.app`, so it works for native and cross-platform apps alike. It runs offline, needs no
Android SDK, Xcode or device, and never runs your app.

![readytoship checking Element 1.6.62 in a terminal](docs/images/demo.svg)

<sup>Element 1.6.62 from F-Droid, checked on 2026-11-30: it targets API 35, below the API 36
Google Play requires. [More real reports](docs/getting-started.md#more-real-reports).</sup>

## Try it

```bash
pipx install readytoship          # Python 3.12 or newer, no other dependencies
readytoship check app-release.aab
readytoship check MyApp.ipa
readytoship explain 16kb-pages
```

[Other ways to install](docs/installation.md) · [Getting started](docs/getting-started.md) walks through a report.

## What it checks

<!-- checks:start -->
16 checks: 7 for Android, 9 for iOS.

| Android | iOS |
|---|---|
| [Targets the API level Google Play requires](docs/checks/target-api.md) | [Built with the Xcode, SDK and minimum iOS that uploads need](docs/checks/xcode-sdk.md) |
| [Native code supports 16 KB memory pages](docs/checks/16kb-pages.md) | [Info.plist has the keys App Store Connect asks about](docs/checks/upload-settings.md) |
| [Screens work when large screens ignore orientation and size limits](docs/checks/large-screens.md) | [Protected resources the code uses have purpose strings](docs/checks/usage-descriptions.md) |
| [Screens handle being drawn edge to edge](docs/checks/edge-to-edge.md) | [Required-reason API use is declared](docs/checks/privacy-manifest.md) |
| [Foreground services have the permissions their types need](docs/checks/foreground-services.md) | [Privacy manifests are valid and use approved reasons](docs/checks/privacy-reasons.md) |
| [Restricted permissions have a Play Console declaration](docs/checks/play-permissions.md) | [Listed third-party SDKs ship privacy manifests](docs/checks/sdk-manifests.md) |
| [Release build is not debuggable and keeps safe defaults](docs/checks/release-build.md) | [Works without UIDesignRequiresCompatibility](docs/checks/liquid-glass.md) |
|  | [Works when iPhone and iPad windows are resized](docs/checks/ipad-multitasking.md) |
|  | [No code uses UIWebView](docs/checks/uiwebview.md) |
<!-- checks:end -->

Each check links to the Google or Apple page its rule comes from. When a problem comes from
Flutter, React Native, Unity or another framework it recognises, the fix names the version
that solves it.

| Level | Meaning |
|---|---|
| 🛑 `blocker` | The store refuses it now |
| ⏳ `due` | The store refuses it later: from a known date, or one it has yet to set |
| ⚠️ `breaks` | Behaves differently under a new rule; test it |
| 📝 `note` | Can't be judged from the build alone, or minor; review it once |

```mermaid
flowchart LR
    A["Your build<br/>.aab .apk .ipa .app"] --> B["readytoship<br/>offline checks"]
    B --> C["Findings<br/>blocker · due · breaks · note"]
    C --> D["Text, JSON or SARIF"]
    C --> E["CI: exit 1 on a blocker,<br/>GitHub code scanning"]
```

A clean report isn't an approval; `readytoship checklist` lists what review checks that no
build shows ([review checklist](docs/checklist.md)).

## In CI

```yaml
- uses: msr2604/readytoship@v0.6.1
  with:
    app: app-release.aab
```

[CI guide](docs/ci.md): code scanning, baselines, other CI systems. For coding agents there
is an [Agent Skill](docs/agents.md).

## Next store changes

Run `readytoship check --as-of <date>` to see your build's report on one of these dates.

<!-- deadlines:start -->
| When | Store | Change | Check |
|---|---|---|---|
| 2027-02-01 | Google Play | Updates without 16 KB page support are refused | [`16kb-pages`](docs/checks/16kb-pages.md) |
| April 2027 | App Store | Uploads need the iOS 27 SDK (and the tvOS, visionOS and watchOS 27 SDKs) and a minimum iOS version of 15.0 or later | [`xcode-sdk`](docs/checks/xcode-sdk.md) |
| April 2027 | Google Play | New apps and updates must meet adaptive quality Tier 3 on foldables (no letterboxing), with 3 foldable screenshots | [`large-screens`](docs/checks/large-screens.md) |
| August 2027 | Google Play | New apps and updates must target API 37 | [`target-api`](docs/checks/target-api.md) |
| August 2027 | Google Play | Games must meet the same quality bar on foldables | [`large-screens`](docs/checks/large-screens.md) |
| Built with the iOS 27 SDK | App Store | `UIDesignRequiresCompatibility` is ignored; the app gets the new design | [`liquid-glass`](docs/checks/liquid-glass.md) |
| Built with the iOS 27 SDK | App Store | `UIRequiresFullScreen` no longer opts the app out of resizing, on iPhone and iPad | [`ipad-multitasking`](docs/checks/ipad-multitasking.md) |
| Built with the iOS 27 SDK | App Store | A launch screen is required for submission | [`upload-settings`](docs/checks/upload-settings.md) |
<!-- deadlines:end -->

Every date and its source: [deadlines](docs/deadlines.md). The rules ship inside the package;
upgrade to get new ones ([how rules stay current](docs/faq.md#how-current-are-the-rules)).

## How far to trust it

A [precision study](studies/precision/README.md) of versions 0.5.1 and 0.5.2 took a stratified
sample of 94 findings from scans of 3,264 F-Droid apps and 45 recent iOS apps, and re-checked
each with tools that share no code with readytoship (Android build-tools, Xcode's LLVM tools,
`plutil`). The question was whether the fact stated in the finding is true of the file. The
tools' automatic verdicts confirmed 85 (Android 49/50, iOS 36/44). A hand review, done with
readytoship's answer in view, raised that to 92 (Android 50/50, iOS 42/44). Both
wrong findings came from NativeScript metadata in one app. 0.6.0 changed how selector names
are read; a synthetic test covers that, and the app was not scanned again.

These counts describe the sample, not all findings. Sampling rates differ a lot between kinds
of finding, some kinds were never sampled, the iOS rules had been adjusted using some of the
same 45 apps, and misses were not measured. The study also does not show that a store refuses
a build: a `blocker` is readytoship's reading of a published rule. See
[Limits](studies/precision/README.md#limits).

Findings are also compared with other tools, App Store Connect emails and accepted apps in
[studies/validation](studies/validation/README.md), the
[App Store cross-check](studies/appstore-crosscheck/README.md) and an
[F-Droid study](studies/fdroid/README.md). See also the
[FAQ](docs/faq.md#how-far-can-i-trust-the-findings) and
[how it compares](docs/faq.md#how-does-it-compare-with-other-tools) with lint, Xcode and the
store consoles.

## Contributing

Reports of wrong findings and rule changes help most: [CONTRIBUTING.md](CONTRIBUTING.md) ·
[SECURITY.md](SECURITY.md) · Apache License 2.0 ([NOTICE](NOTICE)).

<sub>Android and Google Play are trademarks of Google LLC; Apple, App Store, iOS and Xcode are
trademarks of Apple Inc. readytoship is not affiliated with either.</sub>
