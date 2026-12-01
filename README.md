# storeready

[![PyPI][pypi-badge]][pypi] [![CI][ci-badge]][ci] [![Python][python-badge]][python] [![License][license-badge]](LICENSE)

storeready checks a built Android or iOS app (`.apk`, `.aab`, `.ipa` or `.app`) against the
current rules of Google Play and the App Store. It reports what the store will refuse and what
will behave differently under new rules, with the official source for each rule and how to fix
the problem.

It reads the build itself, so native, Flutter, React Native and Kotlin Multiplatform apps are
checked the same way. It needs no SDK, Xcode or device, never runs the app and never connects to
the network.

## Found in real apps

These are public builds of well-known open-source apps, checked on 2026-11-30. The Android
builds come from F-Droid and the iOS build from the project's GitHub releases; store builds of
the same apps can differ.

Element 1.6.62 targets an API level that Google Play no longer accepts for updates, and one
screen is locked to portrait:

![storeready report for Element 1.6.62](docs/images/element.svg)

DuckDuckGo 5.303.0 has 23 screens locked to portrait. They rely on an opt-out property that
stops working when the app targets API 37:

![storeready report for DuckDuckGo 5.303.0, trimmed](docs/images/duckduckgo.svg)

Mattermost 2.46.2 keeps the pre-Liquid Glass design with a key that Apple ignores once the app
is built with the iOS 27 SDK:

![storeready report for Mattermost 2.46.2](docs/images/mattermost.svg)

## How it works

```mermaid
flowchart LR
    build["Your build<br/>.apk, .aab, .ipa, .app"] --> read["Read manifest, binaries,<br/>resources, Info.plist"]
    read --> checks["Checks, one per rule"]
    rules[("Store rules<br/>with sources and dates")] --> checks
    checks --> report["Findings with fixes:<br/>text, JSON or SARIF"]
```

The [checks](docs/checks/index.md) cover:

- Android: target API levels, 16 KB memory pages, large screens, edge-to-edge, foreground
  service types, and permissions Google Play restricts.
- iOS: Xcode and SDK versions, privacy manifests, purpose strings, Apple's list of SDKs that
  need manifests, and the design and multitasking changes in iOS 26 and 27.

Each rule records its source and the date it was last checked; the
[deadlines](docs/deadlines.md) page lists them by date.

## Installation

```bash
pipx install storeready
```

storeready needs Python 3.12 or newer and has no other dependencies. For uv, pip and other
options, see [Installation](docs/installation.md).

## Quick start

```bash
storeready check app-release.aab
storeready check MyApp.ipa
storeready explain 16kb-pages
```

Each finding has a level: `blocker` (refused now), `due` (refused from a known date), `breaks`
(behaves differently; test it) or `note`. [Getting started](docs/getting-started.md) walks
through a full report.

## Continuous integration

storeready exits with `1` when a finding is a blocker, so the CI job fails. On GitHub, the
[storeready action](https://github.com/msr2604/storeready-action) runs it in one step and
writes a SARIF report for code scanning:

```yaml
- uses: msr2604/storeready-action@v1
  with:
    app: app-release.aab
- name: Upload findings
  if: always() && hashFiles('storeready.sarif') != ''
  uses: github/codeql-action/upload-sarif@v4
  with:
    sarif_file: storeready.sarif
```

[Continuous integration](docs/ci.md) has a complete workflow, other CI systems, and baselines
for adopting storeready on an existing app.

## Documentation

- [Getting started](docs/getting-started.md)
- [Checks](docs/checks/index.md) and [deadlines](docs/deadlines.md)
- [Command line](docs/usage.md) and [exit codes](docs/usage.md#exit-codes)
- [Output formats](docs/output-formats.md)
- [Continuous integration](docs/ci.md)
- [Versioning](docs/versioning.md)
- [FAQ](docs/faq.md)
- [Architecture](docs/architecture.md) and [Python API](docs/python-api.md)

## Limitations

- A clean report doesn't mean the app will be approved. App review also covers behaviour,
  content and metadata.
- storeready finds API use from the symbols in the binaries. Code that reaches an API another
  way can be missed. Each check's page lists its limitations.
- Apple doesn't publish how its upload checks work. When accepted App Store apps break a rule
  Apple documents, storeready reports that rule as a note.

## Contributing

Reports of wrong findings and of rule changes are especially welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md) to set up, add a check or update a rule. To report a
security problem, see [SECURITY.md](SECURITY.md).

## License

storeready is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for
attribution. "Android" and "Google Play" are trademarks of Google LLC; "Apple", "App Store",
"iOS" and "Xcode" are trademarks of Apple Inc. storeready is not affiliated with either.

[pypi-badge]: https://img.shields.io/pypi/v/storeready
[pypi]: https://pypi.org/project/storeready/
[ci-badge]: https://github.com/msr2604/storeready/actions/workflows/ci.yml/badge.svg?branch=main
[ci]: https://github.com/msr2604/storeready/actions/workflows/ci.yml
[python-badge]: https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue
[python]: https://www.python.org
[license-badge]: https://img.shields.io/badge/license-Apache--2.0-blue
