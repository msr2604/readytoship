# readytoship

[![PyPI](https://img.shields.io/pypi/v/readytoship?color=blue)](https://pypi.org/project/readytoship/)
[![CI](https://github.com/msr2604/readytoship/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/msr2604/readytoship/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**[Docs](docs/index.md) | [Checks](docs/checks/index.md) | [Deadlines](docs/deadlines.md)**

Tells you which Google Play and App Store rules your built app breaks, and from when.

![readytoship report for Element 1.6.62](docs/images/element.svg)

<sup>Checking Element 1.6.62, the F-Droid build, on 2026-11-30.</sup>

- Reads the `.aab`, `.apk`, `.ipa` or `.app` you upload, so it sees what SDKs add and works the
  same for native, Flutter, React Native and Kotlin Multiplatform apps.
- [14 checks](docs/checks/index.md), each rule linked to the Google or Apple page it comes from.
  A [weekly job](CONTRIBUTING.md#how-rule-changes-are-noticed) watches those 35 pages for
  changes.
- Knows the dates: a rule that starts next year is reported as `due`, not ignored.
- In a census of 3,264 maintained F-Droid apps, [35.8% had a target-API, 16 KB or
  large-screen problem](studies/fdroid/RESULTS-2026-11-30.md).
- Offline: no SDK, Xcode or device, never runs the app, never connects to the network.
- Text, JSON or SARIF, baselines for existing apps, and a GitHub Action.

## Next store deadlines

<!-- deadlines:start -->
| When | Store | Change | Check |
|---|---|---|---|
| 2027-02-01 | Google Play | Updates without 16 KB page support are refused | [`16kb-pages`](docs/checks/16kb-pages.md) |
| April 2027 | Google Play | New apps and updates must meet adaptive quality Tier 3 on foldables (no letterboxing), with 3 foldable screenshots | [`large-screens`](docs/checks/large-screens.md) |
| August 2027 | Google Play | The same for games | [`large-screens`](docs/checks/large-screens.md) |
| August 2027 | Google Play | New apps and updates must target API 37 | [`target-api`](docs/checks/target-api.md) |
<!-- deadlines:end -->

Every date and its source: [deadlines](docs/deadlines.md).

## Install

```bash
pipx install readytoship
```

Python 3.12 or newer, no other dependencies. [Other ways to install](docs/installation.md).

## Use

```bash
readytoship check app-release.aab
readytoship check MyApp.ipa
readytoship explain 16kb-pages
```

| Level | Meaning |
|---|---|
| `blocker` | The store refuses it now |
| `due` | The store refuses it from a known date |
| `breaks` | Behaves differently under a new rule; test it |
| `note` | Can't be judged from the build alone, or minor; review it once |

[Getting started](docs/getting-started.md) walks through a full report.

In CI, the exit code is `1` when there is a blocker. On GitHub:

```yaml
- uses: msr2604/readytoship@v0.4.0
  with:
    app: app-release.aab
```

[Continuous integration](docs/ci.md) covers code scanning, baselines and other CI systems.

## More real findings

These are public builds of open-source apps, checked on 2026-11-30. The Android builds come from
F-Droid and the iOS build from the project's GitHub releases; store builds can differ.

<details>
<summary>DuckDuckGo 5.303.0: 23 screens locked to portrait</summary>

They rely on an opt-out property that stops working when the app targets API 37.

![readytoship report for DuckDuckGo 5.303.0, trimmed](docs/images/duckduckgo.svg)

</details>

<details>
<summary>Mattermost 2.46.2: the old iOS design, kept by a key Apple ignores from the iOS 27 SDK</summary>

![readytoship report for Mattermost 2.46.2](docs/images/mattermost.svg)

</details>

## How it compares

- **Android lint and Xcode** check your source as you build, one platform each. readytoship
  checks the finished build for both stores, including code that SDKs bring in.
- **Play Console and App Store Connect** tell you after you upload. readytoship tells you before,
  and also about rules that haven't started yet.
- **Source-code scanners** look for patterns in your code. readytoship reads the compiled
  manifest, binaries and Info.plist, so it reports what the store will actually see.
- **It doesn't replace app review.** Review also covers behaviour, content and metadata; a clean
  report doesn't mean approval. Each check's page lists its
  [limitations](docs/checks/index.md).

## Contributing

Reports of wrong findings and of rule changes help most. See [CONTRIBUTING.md](CONTRIBUTING.md);
for security problems, [SECURITY.md](SECURITY.md).

Apache License 2.0; see [NOTICE](NOTICE). "Android" and "Google Play" are trademarks of Google
LLC; "Apple", "App Store", "iOS" and "Xcode" are trademarks of Apple Inc. readytoship is not
affiliated with either.
