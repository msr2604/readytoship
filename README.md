# readytoship

[![PyPI](https://img.shields.io/pypi/v/readytoship?color=blue)](https://pypi.org/project/readytoship/) [![CI](https://github.com/msr2604/readytoship/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/msr2604/readytoship/actions/workflows/ci.yml) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24726798.svg)](https://doi.org/10.5281/zenodo.24726798)

**[Docs](docs/index.md) | [Checks](docs/checks/index.md) | [Deadlines](docs/deadlines.md) | [GitHub Action](https://github.com/marketplace/actions/readytoship-check)**

**Give readytoship your built app, and it tells you what Google Play or the App Store will refuse,
before you upload.** It reads the `.aab`, `.apk`, `.ipa` or `.app` itself, so native, Flutter and
React Native apps all work.

![readytoship checking Element 1.6.62 in a terminal: not ready, one blocker. The app targets API 35 and Google Play needs API 36. The fix is to set targetSdk to 36.](docs/images/demo.svg)

<sup>Element 1.6.62 from F-Droid, checked on 2026-12-15. [More real reports](docs/getting-started.md#more-real-reports).</sup>

## Try it

```bash
uvx readytoship app-release.aab    # or MyApp.ipa
```

This needs only [uv](https://docs.astral.sh/uv/), which fetches Python 3.12 if you don't have it. No
Android SDK, Xcode or device. It works offline and never runs your app.

[Other ways to install](docs/installation.md) · [Getting started](docs/getting-started.md) walks through a report.

## Why it matters

**Will Google Play refuse your next update on 1 February?** From that day Play refuses updates
whose native code doesn't support 16 KB memory pages. In December 2026, about 1 in 6 widely used
Play apps with native code still failed this ([31 of 189](https://mayureshraut.com/writing/play-16kb-december/)
in a random sample of current builds). Most of them passed the basic alignment test and failed a part
of Google's guidance that is easier to miss (`GNU_RELRO`).

Both stores add rules like this every year. A build can break one through an SDK you didn't write,
and nobody notices until the upload is refused. readytoship helps in three ways:

- **Shows its source.** Every rule names where it comes from: the official page, or the public
  refusal where the store has none (`readytoship rules`).
- **Names the library at fault**, not only the failing file (`--gradle-home`).
- **Has been checked.** 92 of 94 sampled findings were correct by hand review, in versions 0.5.1 and
  0.5.2 ([precision study](studies/precision/README.md)).

## What it checks

<!-- checks:start -->
23 checks: 12 for Android, 11 for iOS.

| Android | iOS |
|---|---|
| [Targets the API level Google Play requires](docs/checks/target-api.md) | [Built with the Xcode, SDK and minimum iOS that uploads need](docs/checks/xcode-sdk.md) |
| [Native code supports 16 KB memory pages](docs/checks/16kb-pages.md) | [Info.plist has the keys App Store Connect asks about](docs/checks/upload-settings.md) |
| [Screens work when large screens ignore orientation and size limits](docs/checks/large-screens.md) | [The large app icon has no alpha channel](docs/checks/app-icon.md) |
| [Screens handle being drawn edge to edge](docs/checks/edge-to-edge.md) | [iPad apps support all four orientations](docs/checks/ipad-orientations.md) |
| [Foreground services have the permissions their types need](docs/checks/foreground-services.md) | [Protected resources the code uses have purpose strings](docs/checks/usage-descriptions.md) |
| [Restricted permissions have a Play Console declaration](docs/checks/play-permissions.md) | [Required-reason API use is declared](docs/checks/privacy-manifest.md) |
| [Release build is not debuggable and keeps safe defaults](docs/checks/release-build.md) | [Privacy manifests are valid and use approved reasons](docs/checks/privacy-reasons.md) |
| [Components with intent filters set android:exported](docs/checks/exported-components.md) | [Listed third-party SDKs ship privacy manifests](docs/checks/sdk-manifests.md) |
| [Play Billing Library is a supported version](docs/checks/play-billing.md) | [Works without UIDesignRequiresCompatibility](docs/checks/liquid-glass.md) |
| [Only Wear OS apps declare the watch feature](docs/checks/wear-feature.md) | [Works when iPhone and iPad windows are resized](docs/checks/ipad-multitasking.md) |
| [Large DEX code is shrunk, optimized and obfuscated](docs/checks/dex-optimization.md) | [No code uses UIWebView](docs/checks/uiwebview.md) |
| [Sign-in is restored on a new device](docs/checks/sign-in-restore.md) |  |
<!-- checks:end -->

Each check links to the source of its rule. When a problem comes from
Flutter, React Native, Unity or another framework it recognises, the fix names the version
that solves it.

| Level | Meaning |
|---|---|
| 🛑 `blocker` | The store refuses it now |
| ⏳ `due` | The store can refuse it later: from a known date, or one it has yet to set |
| ⚠️ `breaks` | Behaves differently under a new rule; test it |
| 📝 `note` | Can't be judged from the build alone, or minor; review it once |

**A clean report isn't an approval.**

- Look at anything under `NOT CHECKED` yourself: readytoship couldn't read it.
- Of signing and app icons it checks one thing each: a debug certificate on Android, transparency
  on iOS.
- It doesn't check version and build numbers, private APIs or leftover simulator code.
- `readytoship checklist` lists what review looks at that no build shows
  ([review checklist](docs/checklist.md)).

## In CI

```yaml
- uses: msr2604/readytoship@v0.9.8
  with:
    app: app-release.aab
```

The report appears on the run's summary page. More in the [CI guide](docs/ci.md) and, for coding agents, the [Agent Skill](docs/agents.md).

## Next store changes

<!-- deadlines:start -->
**Next:** 27 January 2027, Google Play: New limits on `ACCESS_FINE_LOCATION` and `READ_CONTACTS`: use the system's picker or button where it works, or complete a Play Console declaration ([`play-permissions`](docs/checks/play-permissions.md)).
<!-- deadlines:end -->

[All upcoming changes and their sources](docs/deadlines.md). Upgrade to get new rules.

## How far to trust it

- **Are findings right?** Of 94 sampled findings from versions 0.5.1 and 0.5.2, independent tools
  confirmed 85, and a hand review 92.
- **What does it miss?** Version 0.7.1 reported a finding for 62% of the problems behind 59 real
  store refusals, 29% as a blocker.

Both studies are small. [Details and limits](docs/faq.md#how-far-can-i-trust-the-findings).

The precision study is written up in the preprint *Not Your Code, Still Your Problem: Inherited Store-Rule
Violations in Built Android and iOS Apps* (December 2026):
[PDF](https://mayureshraut.com/papers/ready-to-ship.pdf) ·
[data and scripts](https://doi.org/10.5281/zenodo.24734294).

## Contributing

Reports of wrong findings and rule changes help most: [CONTRIBUTING.md](CONTRIBUTING.md) ·
[SECURITY.md](SECURITY.md) · Apache License 2.0 ([NOTICE](NOTICE)).

<sub>Android and Google Play are trademarks of Google LLC; Apple, App Store, iOS and Xcode are
trademarks of Apple Inc. readytoship is not affiliated with either.</sub>
