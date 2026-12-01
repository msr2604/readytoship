# storeready documentation

storeready is a static checker for built Android and iOS apps. It reads an `.apk`, `.aab`,
`.ipa` or `.app`, applies Google Play's and the App Store's current rules to it, and reports
what will be refused or what will behave differently, with the source of each rule and the
specific fix.

## Start here

- [Installation](installation.md): install the `storeready` command.
- [Getting started](getting-started.md): check your first app and read the report.
- [Continuous integration](ci.md): fail a build on new problems and show them in GitHub.

## Reference

- [Command line](usage.md): commands, options and exit codes.
- [Checks](checks/index.md): every check, what it looks at, why it matters and how to fix it.
- [Output formats](output-formats.md): text, JSON and SARIF.
- [Versioning](versioning.md): what stays stable between releases.
- [FAQ](faq.md): common questions and troubleshooting.

## For contributors

- [Architecture](architecture.md): how storeready is built, and the contracts between its parts.
- [Python API](python-api.md): using the readers, models and checks from Python.
- [Contributing](../CONTRIBUTING.md): setting up, adding a check, updating a rule.

## What storeready does

- **Reads the build, not the source.** It works the same for native, Flutter, React Native,
  Kotlin Multiplatform and other apps, and needs no Android SDK, Xcode or device.
- **Cites every rule.** Deadlines, API levels and reason codes live in
  [`rules.toml`](../src/storeready/knowledge/rules.toml), each with its official source and
  the date it was last checked. storeready warns when that date is more than 90 days old.
- **Names the fix.** When it recognises the library or SDK behind a problem, it names the
  version that fixes it, with a source.
- **Works offline.** It never runs the app, never connects to the network and writes nothing
  except the report and, when asked, a baseline file.

## What storeready does not do

- It doesn't guarantee approval. Stores also review behaviour, content and metadata, which a
  build can't show.
- It doesn't run the app. Findings about layouts (large screens, edge to edge) report the
  limits an app declares; whether a screen copes without them needs a device.
- It reflects the stores' rules as of the dates in `rules.toml`. Stores change their rules;
  storeready tells you when its data is due for a check.
