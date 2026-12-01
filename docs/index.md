# readytoship documentation

readytoship checks a built Android or iOS app (`.apk`, `.aab`, `.ipa` or `.app`) against the
current rules of Google Play and the App Store. It reports what the store will refuse or what
will behave differently, with the source of each rule and how to fix it.

## Guides

- [Installation](installation.md)
- [Getting started](getting-started.md): check an app and read the report
- [Continuous integration](ci.md): fail builds on new problems and show findings in GitHub
- [Coding agents](agents.md): the skill for Claude Code, Codex and other agents

## Reference

- [Command line](usage.md), including exit codes
- [Checks](checks/index.md)
- [Deadlines](deadlines.md)
- [Review checklist](checklist.md): what to verify by hand, because no build shows it
- [Output formats](output-formats.md): text, JSON and SARIF
- [Versioning](versioning.md): what stays stable between releases
- [FAQ](faq.md)

## Contributors

- [Architecture](architecture.md): packages, contracts and the import rules between them
- [Python API](python-api.md)
- [Contributing](../CONTRIBUTING.md) and [releasing](../RELEASING.md)

## What readytoship doesn't do

A clean report doesn't mean an app will be approved. App review also covers behaviour, content
and metadata, which a build can't show; the [review checklist](checklist.md) lists them.

readytoship doesn't run the app. Findings about layout, such as large screens and edge-to-edge
display, report the limits an app declares; whether a screen copes without them can only be
seen on a device.

The rules are those in [`rules.toml`](../src/readytoship/knowledge/rules.toml), each with the date
it was last checked against its source. Stores change their rules, and readytoship reports any
rule not checked for more than 90 days.
