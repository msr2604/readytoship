# readytoship

[![PyPI](https://img.shields.io/pypi/v/readytoship?color=blue)](https://pypi.org/project/readytoship/)
[![CI](https://github.com/msr2604/readytoship/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/msr2604/readytoship/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24726798.svg)](https://doi.org/10.5281/zenodo.24726798)

**[Docs](docs/index.md) | [Checks](docs/checks/index.md) | [Deadlines](docs/deadlines.md) | [GitHub Action](https://github.com/marketplace/actions/readytoship-check)**

Find out what Google Play or the App Store will refuse in your Android or iOS build, before
you upload it.

Both stores add required changes every year: a new target API level, 16 KB memory pages,
privacy manifests, purpose strings, a new SDK minimum. A build can break one of them, often
through an SDK, and nobody notices until the upload is refused or App Store Connect sends an
email. Apple's [2025 App Store Transparency Report](https://www.apple.com/legal/app-store/transparency/2025/)
counts 2,093,244 rejected submissions.

readytoship reads the file you are about to upload and lists the store rules it breaks today,
and the ones it will break on a known date. It is for anyone shipping to Google Play or the
App Store, whatever the app is written in.

```bash
pipx install readytoship        # needs Python 3.12 or newer
readytoship check app-release.aab
readytoship check MyApp.ipa
```

It works on any app, native or cross-platform, because it reads the built `.aab`, `.apk`,
`.ipa` or `.app`, not your source. It runs offline, needs no Android SDK, Xcode or device, and
never runs your app.

**Android:** the F-Droid build of Element 1.6.62. It targets API 35, below the API 36 Google
Play has required since 2026-08-31. React Native is listed because the Jitsi Meet SDK inside
the app is built with it. Element's Play build may differ.

![readytoship report for Element 1.6.62](docs/images/element.svg)

**iOS:** Mattermost 2.46.2 (React Native), from its GitHub releases. It sets
`UIDesignRequiresCompatibility`, which Apple ignores once the app is built with the iOS 27 SDK.

![readytoship report for Mattermost 2.46.2](docs/images/mattermost.svg)

<sup>Both checked on 2026-11-30.</sup>

What it does:

- Runs [14 checks](docs/checks/index.md), 6 for Android and 8 for iOS. Each one links to the
  Google or Apple page its rule comes from.
- Reports a rule that starts later as `due`, with its date. `--as-of 2027-02-01` shows the
  report as it will look on that day.
- Recognises Flutter, React Native, Unity, .NET MAUI, Capacitor and a few others. When a
  problem comes from one of them, it names the version that fixes it, for example "Upgrade
  to React Native 0.77 or newer".
- Prints text, JSON or SARIF, exits with `1` on a blocker, and has baselines for apps with old
  findings and a [GitHub Action](docs/ci.md).

The rules ship inside the package. A [weekly job](CONTRIBUTING.md#how-rule-changes-are-noticed)
fetches all 49 source pages and opens a pull request when one changes; you get the new rules
by upgrading.

How far to trust it: [studies/validation](studies/validation/README.md) compares its results
with pyelftools, `aapt2`, `zipalign` and `nm`, with 17 App Store Connect issue emails quoted in
public GitHub issues (many are ITMS-91053 notices, not rejections), and with apps the App Store
accepted. Where a rule turned out stricter
than the stores, it became a note; the latest example is the
[App Store cross-check](studies/appstore-crosscheck/README.md) behind 0.5.1. Of 3,264 F-Droid
apps updated in the year to 2026-11-30, 791 (24.2%) target an API level below 36, which Google Play has
refused for updates since 2026-11-01 ([study](studies/fdroid/RESULTS-2026-11-30.md); many
F-Droid apps aren't on Play).

## Next store changes

Rules that start after today, from the rule data. Run `readytoship check` with `--as-of` set
to one of these dates to see what your build will look like then.

<!-- deadlines:start -->
| When | Store | Change | Check |
|---|---|---|---|
| 2027-02-01 | Google Play | Updates without 16 KB page support are refused | [`16kb-pages`](docs/checks/16kb-pages.md) |
| April 2027 | Google Play | New apps and updates must meet adaptive quality Tier 3 on foldables (no letterboxing), with 3 foldable screenshots | [`large-screens`](docs/checks/large-screens.md) |
| August 2027 | Google Play | Games must meet the same quality bar on foldables | [`large-screens`](docs/checks/large-screens.md) |
| August 2027 | Google Play | New apps and updates must target API 37 | [`target-api`](docs/checks/target-api.md) |
| Built with the iOS 27 SDK | App Store | `UIDesignRequiresCompatibility` is ignored; the app gets the new design | [`liquid-glass`](docs/checks/liquid-glass.md) |
| Built with the iOS 27 SDK | App Store | `UIRequiresFullScreen` no longer opts the app out of resizing, on iPhone and iPad | [`ipad-multitasking`](docs/checks/ipad-multitasking.md) |
| Built with the iOS 27 SDK | App Store | A launch screen is required for submission | [`upload-settings`](docs/checks/upload-settings.md) |
<!-- deadlines:end -->

Every date and its source: [deadlines](docs/deadlines.md).

## Install

```bash
pipx install readytoship   # Python 3.12 or newer, no other dependencies
```

[Other ways to install](docs/installation.md).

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

A clean report isn't an approval: app review also checks things no build shows, such as a demo
account, account deletion, billing and privacy answers. `readytoship checklist` lists them for
both stores, each with its official source; `--format markdown` gives a `- [ ]` list for a
release pull request. See [Review checklist](docs/checklist.md).

In CI, the exit code is `1` when there is a blocker. On GitHub:

```yaml
- uses: msr2604/readytoship@v0.5.1
  with:
    app: app-release.aab
```

[Continuous integration](docs/ci.md) covers code scanning, baselines and other CI systems.

## Use it from a coding agent

readytoship ships an [Agent Skill](skills/readytoship/SKILL.md) that tells Claude Code, Codex and
other coding agents when to run it before a submission, where to find the build, and how to act
on the findings. In Claude Code:

```bash
claude plugin marketplace add msr2604/readytoship
claude plugin install readytoship@readytoship
```

For Codex and other agents, see [Coding agents](docs/agents.md).

## More real findings

Public builds of open-source apps, checked on 2026-11-30, from F-Droid; store builds can differ.

<details>
<summary>Open Food Facts 4.24.0 (Android, Flutter): the launcher screen is locked to portrait</summary>

![readytoship report for Open Food Facts 4.24.0](docs/images/openfoodfacts.svg)

</details>

<details>
<summary>DuckDuckGo 5.303.0 (Android, native): 23 screens locked to portrait</summary>

They rely on an opt-out property that stops working when the app targets API 37.

![readytoship report for DuckDuckGo 5.303.0, trimmed](docs/images/duckduckgo.svg)

</details>


## How it compares

Android lint and Xcode check your source while you build, one platform each. Play Console and
App Store Connect check after you upload. readytoship checks the finished build for both
stores before you upload, including code that SDKs add, and it also reports rules that haven't
started yet. Source-code scanners look for patterns in your code; readytoship reads the
compiled manifest, binaries and `Info.plist`, which is what the store sees. Each check's page
lists what it can't see ([limitations](docs/checks/index.md)).

## Contributing

Reports of wrong findings and of rule changes help most. See [CONTRIBUTING.md](CONTRIBUTING.md);
for security problems, [SECURITY.md](SECURITY.md).

Apache License 2.0; see [NOTICE](NOTICE). "Android" and "Google Play" are trademarks of Google
LLC; "Apple", "App Store", "iOS" and "Xcode" are trademarks of Apple Inc. readytoship is not
affiliated with either.
