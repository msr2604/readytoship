# storeready

[![CI][ci-badge]][ci] [![Python][python-badge]][python] [![License][license-badge]](LICENSE)

storeready is a static checker for built Android and iOS apps (`.apk`, `.aab`, `.ipa`). It
finds what Google Play and the App Store will refuse, or what will break under their new
rules, before you upload.

```text
$ storeready check Mattermost.ipa
com.mattermost.rnbeta 2.46.2 (Mattermost.ipa)  — rules as of 2026-11-30
Built with: React Native
Result: 1 breaks, 8 note.

[BREAKS] liquid-glass: Ready for the current system design
  - (breaks) UIDesignRequiresCompatibility keeps the old look only until you build for iOS 27.
      Apple ignores the key in apps built for iOS 27+.
      Fix: Update custom bars, tab bars, sheets and colours for the new design, test them, then remove UIDesignRequiresCompatibility from Info.plist.

[NOTE] upload-settings: Info.plist is set up for a smooth submission
  - (note) App Transport Security allows arbitrary loads.
      App Review asks for a justification when NSAllowsArbitraryLoads is YES.
...
[OK] xcode-sdk: Built with Xcode 26 and the iphoneos 26 SDK; minimum iOS 18.0.
[OK] usage-descriptions: Every protected resource the code uses has a purpose string.
[OK] sdk-manifests: 4 SDKs from Apple's list, each with a privacy manifest: Alamofire, SDWebImage, Starscream, SwiftyJSON.
```

## Highlights

- **Checks the build you upload.** It reads the `.aab` or `.ipa` itself, so it works the same
  for native, Flutter, React Native and Kotlin Multiplatform apps, with no SDK, Xcode or device.
- **Twelve checks for this year's rules:** target API levels, 16 KB memory pages, large
  screens, edge to edge, privacy manifests, purpose strings, required SDKs and more.
  [See all checks](docs/checks/index.md).
- **Cites every rule.** Each deadline and requirement links to Google's or Apple's page, with
  the date it was last checked.
- **Names the fix.** When it recognises the SDK behind a problem, it says which version fixes
  it, for example "Upgrade to React Native 0.77".
- **Made for CI.** SARIF for GitHub code scanning, JSON with a schema, clear exit codes, and
  baselines so a build fails only on new problems. [Set up CI](docs/ci.md).
- **Offline and private.** It never runs your app, never connects to the network, and keeps
  no history.

## Installation

```bash
pipx install git+https://github.com/msr2604/mobile-storeready
```

storeready needs Python 3.12 or newer and has no other dependencies. For uv, pip and other
options, see [Installation](docs/installation.md).

## Quick start

```bash
# Check an Android App Bundle or an iOS app
storeready check app-release.aab
storeready check MyApp.ipa

# Learn what a check looks for and how to fix what it finds
storeready explain 16kb-pages
```

Each finding has a level: **blocker** (refused now), **due** (refused from a known date),
**breaks** (behaves differently; test it) or **note**. [Getting started](docs/getting-started.md)
walks through a full report.

## Continuous integration

storeready exits with `1` when a finding is a blocker, so a CI job fails. Upload the SARIF
report to see findings in pull requests:

```yaml
- name: Check
  run: storeready check app-release.aab --format sarif > storeready.sarif
- name: Upload findings
  if: always()
  uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: storeready.sarif
```

[Continuous integration](docs/ci.md) has a complete workflow, other CI systems, baselines
for existing apps, and choosing when to fail.

## Documentation

- [Getting started](docs/getting-started.md)
- [Checks](docs/checks/index.md)
- [Command line](docs/usage.md) and [exit codes](docs/usage.md#exit-codes)
- [Output formats](docs/output-formats.md)
- [Continuous integration](docs/ci.md)
- [Versioning](docs/versioning.md)
- [FAQ](docs/faq.md)
- [Architecture](docs/architecture.md) and [Python API](docs/python-api.md)

## How storeready is tested

The Android readers agree with Google's `aapt2` and `zipalign`, with F-Droid's records for all
3,264 apps updated there in the past year, and with an independent ELF reader on 627 native
libraries. The iOS checks were calibrated on six real release apps (native Swift, Flutter,
React Native, Compose Multiplatform), one of them on the App Store, and on 17 real App Store
Connect rejection emails. Every reader is fuzz-tested with mutated real files. Details are in
[studies/validation](studies/validation/README.md).

## Limitations

- A clean report doesn't guarantee approval: app review also covers behaviour, content and
  metadata.
- storeready finds API use from symbols in the binaries. Code that reaches an API in other
  ways can be missed. Each check's page lists its limitations.
- Apple doesn't publish how its upload scan works, so iOS privacy findings are a careful
  estimate. Rules Apple documents but evidently doesn't enforce are reported as notes.

## Contributing

Reports of wrong findings and of rule changes are especially welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md) to set up, add a check or update a rule. To report a
security problem, see [SECURITY.md](SECURITY.md).

## License

storeready is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for
attribution. "Android" and "Google Play" are trademarks of Google LLC; "Apple", "App Store",
"iOS" and "Xcode" are trademarks of Apple Inc. storeready is not affiliated with either.

[ci-badge]: https://github.com/msr2604/mobile-storeready/actions/workflows/ci.yml/badge.svg?branch=main
[ci]: https://github.com/msr2604/mobile-storeready/actions/workflows/ci.yml
[python-badge]: https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue
[python]: https://www.python.org
[license-badge]: https://img.shields.io/badge/license-Apache--2.0-blue
