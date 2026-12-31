# Continuous integration

This page runs readytoship on every pull request, fails the job on blockers, and shows findings
in GitHub code scanning.

## GitHub Actions

This workflow builds an Android App Bundle, checks it with readytoship's GitHub Action, and
uploads the findings to GitHub code scanning. The upload runs even when the check fails, so
the findings are visible.

```yaml
name: readytoship

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read
  security-events: write  # to upload SARIF

jobs:
  readytoship:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-java@v6
        with:
          distribution: temurin
          java-version: "21"
      - name: Build
        run: ./gradlew bundleRelease
      - name: Check
        uses: msr2604/readytoship@v0.9.8
        with:
          app: app/build/outputs/bundle/release/app-release.aab
      - name: Upload findings
        if: always() && hashFiles('readytoship.sarif') != ''  # no file when the run failed
        uses: github/codeql-action/upload-sarif@v4
        with:
          sarif_file: readytoship.sarif
          category: readytoship
```

Code scanning is free for public repositories. Private repositories need GitHub Code Security;
without it, drop the upload step and keep the SARIF file as a build artifact.

### The action

The action is listed on the GitHub Marketplace as
[readytoship check](https://github.com/marketplace/actions/readytoship-check).

`msr2604/readytoship@v0.9.8` installs readytoship 0.9.8 from PyPI (the action and the tool
share their version) in its own environment, so the job's Python is not changed. Referenced
by a branch or a commit SHA instead, it installs readytoship from that same commit. It prints the report in
the step's log, shows it on the run's summary page, writes a SARIF file, and fails the step on
blockers.

| Input | Default | Meaning |
|---|---|---|
| `app` | (required) | The build: an `.aab`, an `.apk` with its split APKs, an `.ipa` or a `.app` folder. Separate several paths with spaces, or put one per line when one of them contains a space. Patterns such as `build/*.apk` are expanded. |
| `fail-on` | `blocker` | Fail when a finding is at least this level: `blocker`, `due`, `breaks` or `note`. |
| `sarif` | `readytoship.sarif` | Where to write the SARIF report. Empty to skip. A file already there is replaced only if it is a SARIF report; otherwise the step fails. |
| `summary` | `true` | Show the report on the run's summary page. `false` or empty to skip. |
| `args` | | More options, such as `--only target-api,16kb-pages` or `--baseline readytoship-baseline.json`. Set the level with `fail-on`: a `--fail-on` here is overridden by that input. Quote a value that contains a space: `--baseline "my baseline.json"`. |
| `version` | the action's version | A readytoship version to install from PyPI instead. |

| Output | Meaning |
|---|---|
| `sarif` | Path of the SARIF report, if one was written. |
| `exit-code` | readytoship's [exit code](usage.md#exit-codes): `0` to `4`. |

The SARIF file is written when the check produced a report: exit code `0` or `1`, or `3`
when a check failed, in which case the SARIF marks the run as incomplete. On a usage or
internal error (`2` or `4`) there is no file, which is why the upload step above checks that
it exists. The action first removes any file already at that path, so an old report, or one
committed to the repository, is never uploaded in its place.

Without the action, install and run readytoship yourself:

```yaml
      - run: pipx install readytoship
      - run: readytoship check app-release.aab --format sarif > readytoship.sarif
```

When a script passes file names it didn't choose, such as a pattern, put `--` before them, as
in `readytoship check --fail-on due -- build/*.apk`. A file named like an option is then read
as a file.

Pin actions to a commit SHA in production workflows; tags are shown here for readability.

### iOS

Build on `macos-latest`. To check the `.ipa` you would upload, archive and export it:

```bash
xcodebuild -scheme MyApp -archivePath build/MyApp.xcarchive archive
xcodebuild -exportArchive -archivePath build/MyApp.xcarchive \
  -exportOptionsPlist ExportOptions.plist -exportPath build
readytoship check build/MyApp.ipa
```

Exporting needs signing set up on the runner. Without it, check the `.app` inside the
archive instead:

```bash
readytoship check build/MyApp.xcarchive/Products/Applications/MyApp.app
```

## Other CI systems

readytoship is a single command with [exit codes](usage.md#exit-codes) that any CI system
understands. Run it after the build step:

```bash
pipx install readytoship
readytoship check path/to/app-release.aab
```

To keep a report other tools can read, write JSON or SARIF to a file and save it as a build
artifact:

```bash
readytoship check path/to/app-release.aab --format json > readytoship.json
```

## Existing apps: baselines

An existing app may have findings that can't all be fixed at once. Record them in a baseline
and commit it:

```bash
readytoship check app-release.aab --write-baseline readytoship-baseline.json
```

Writing the baseline exits `0`, since it accepts the findings. Later runs pass the baseline,
and fail only on new findings or on recorded ones that got worse, for example a `due` finding
that became a `blocker` when its deadline passed. A recorded finding also comes back when its
title changes, such as when the required API level moves on:

```bash
readytoship check app-release.aab --baseline readytoship-baseline.json
```

A baseline belongs to one app; readytoship refuses it for another. Write it again after you
fix findings, so it doesn't keep hiding problems that come back.

The baseline is a file in your repository, so a pull request can edit it to accept its own
blocker. Guard it as you guard the workflow: require a review for changes to it (a
`CODEOWNERS` entry for the file, with branch protection), or have the job take the baseline
from the base branch instead of the pull request. readytoship refuses a baseline in which a
key appears twice, so the file a reviewer reads is the one that applies.

## Choosing when to fail

| Goal | Option |
|---|---|
| Fail on what the store refuses today (default) | `--fail-on blocker` |
| Also fail on what it can refuse later, up to a year ahead | `--fail-on due` |
| Also fail on behaviour changes to test | `--fail-on breaks` |
| Report only | Mark the step `continue-on-error: true` (GitHub) or `allow_failure: true` (GitLab). Exit codes `2` to `4` still mean the run is broken. |

To see a deadline before it arrives, add a second step that judges the app as of that day.
For example, Google Play's 16 KB page deadline of 2027-02-01:

```bash
readytoship check app-release.aab --as-of 2027-02-01
```

From that day the 16 KB finding is a blocker, so the step fails. Leave out `--fail-on due` here:
`due` also covers rules a year away, such as next year's target API level, and nearly every app
has one of those.

## Which dependency ships a library

When a native library from an SDK fails the 16 KB check, `--gradle-home` names the dependency
it is in and the one that brings that in. Run it in the job that built the bundle, where the
Gradle cache is:

```bash
readytoship check app-release.aab --gradle-home ~/.gradle
```

```text
It comes from com.ads:core:1.2, which com.ads:sdk:1.0 brings in.
```

## First submission

Some rules bind new apps only, and a build can't show whether the app is new. Add `--new-app`
until the app's first version is on the store.

## Reproducible results

readytoship reads only the files it is given and keeps no history, so the same build checked
with the same readytoship version and the same `--as-of` date gives the same result on any
machine. Without `--as-of`, the date is today in UTC, so a finding can move from `due` to
`blocker` when a deadline passes. Results also change when you upgrade readytoship, because
the rule data ships with it; see [Versioning](versioning.md).
