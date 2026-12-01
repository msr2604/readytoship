# Continuous integration

Run storeready on every release build: the job fails on findings the store would refuse, and
GitHub shows each finding in the pull request.

## GitHub Actions

This workflow builds an Android App Bundle, checks it, and uploads the findings to GitHub
code scanning. The upload runs even when the check fails, so the findings are visible.

```yaml
name: storeready

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read
  security-events: write  # to upload SARIF

jobs:
  storeready:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "21"
      - name: Build
        run: ./gradlew bundleRelease
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Install storeready
        run: pipx install git+https://github.com/msr2604/mobile-storeready
      - name: Check
        run: >
          storeready check app/build/outputs/bundle/release/app-release.aab
          --format sarif > storeready.sarif
      - name: Upload findings
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: storeready.sarif
          category: storeready
```

For an iOS app, build on `macos-latest`, export the archive as an `.ipa`, and check that file
instead.

Pin actions to a commit SHA in production workflows; tags are shown here for readability.

## Other CI systems

storeready is a single command with [exit codes](usage.md#exit-codes) that any CI system
understands. Run it after the build step:

```bash
pipx install git+https://github.com/msr2604/mobile-storeready
storeready check path/to/app-release.aab
```

For a report other tools can read, write JSON or SARIF to a file and keep it as a build
artifact:

```bash
storeready check path/to/app-release.aab --format json > storeready.json
```

## Adopting storeready on an existing app

An existing app may have findings that can't all be fixed at once. Record them in a
baseline, commit it, and CI then fails only on new problems:

```bash
storeready check app-release.aab --write-baseline storeready-baseline.json
```

```bash
storeready check app-release.aab --baseline storeready-baseline.json
```

Remove entries from the baseline as you fix them, or write it again.

## Choosing when to fail

| Goal | Option |
|---|---|
| Fail on what the store refuses today (default) | `--fail-on blocker` |
| Also fail on what it will refuse after a known date | `--fail-on due` |
| Also fail on behaviour changes to test | `--fail-on breaks` |
| Never fail; report only | Ignore the exit code, or keep `--fail-on blocker` and mark the step as allowed to fail |

To prepare for a deadline before it arrives, add a second step that judges the app as of
that day:

```bash
storeready check app-release.aab --as-of 2027-02-01 --fail-on due
```

## Reproducible results

storeready reads only the files it is given and keeps no history, so the same build checked
with the same storeready version gives the same result on any machine. Results change when
you upgrade storeready, because the rule data ships with it; see [Versioning](versioning.md).
