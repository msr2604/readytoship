# Output formats

Choose a format with `--format`. Every format describes the same findings.

## Text

The default, for reading in a terminal. It starts with a verdict, then lists the findings worst
first, each with its check, explanation and fix. Notes and passed checks take a line or two;
`--notes` lists the notes, and `--verbose` adds the evidence, the rule's source and the finding
id. See [Reading the report](getting-started.md#2-read-the-report).

The text format may change in any release. Programs should read JSON or SARIF.

## Markdown

```bash
readytoship check app.aab --format markdown >> "$GITHUB_STEP_SUMMARY"
```

The same report for a web page that shows Markdown, such as a GitHub run summary or a pull
request comment. Notes and passed checks are folded. Names read from the app are escaped, so an
app can't add links, images or mentions to the page. Like text, it may change in any release.

## JSON

```bash
readytoship check app.aab --format json > readytoship.json
```

```json
{
  "$schema": "https://raw.githubusercontent.com/msr2604/readytoship/main/docs/schemas/report-v1.schema.json",
  "tool": { "name": "readytoship", "version": "0.9.8" },
  "app": {
    "platform": "android",
    "id": "org.openfoodfacts.scanner",
    "version": "4.24.0",
    "files": ["base.apk", "split_config.arm64_v8a.apk"],
    "frameworks": ["Flutter"]
  },
  "as_of": "2026-12-15",
  "new_app": false,
  "checks": [{ "id": "large-screens", "title": "…", "rules": ["android.large_screen"] }],
  "findings": [
    {
      "id": "large-screens:59c2d1867d",
      "check": "large-screens",
      "level": "due",
      "subject": "org.openfoodfacts.app.MainActivity",
      "title": "MainActivity (launcher) sets screenOrientation=\"portrait\", resizeableActivity=\"false\".",
      "detail": "The app uses the PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY opt-out, which stops working when it targets API 37. …",
      "fix": "Make this screen work in landscape and in resized windows and keep its state across configuration changes, then remove the limit. …",
      "owner": "app",
      "source": "https://developer.android.com/blog/posts/google-play-adaptive-quality-standards",
      "evidence": [
        { "kind": "manifest", "detail": "screenOrientation=\"portrait\"", "location": "org.openfoodfacts.app.MainActivity" }
      ],
      "tags": ["launcher"]
    }
  ],
  "suppressed": [],
  "errors": [],
  "stale_rules": []
}
```

The example is shortened: real reports list every check and all of each finding's evidence.
The full structure is defined by a JSON Schema:
[`report-v1.schema.json`](schemas/report-v1.schema.json). Within version 1, fields are only
added; see [Versioning](versioning.md).

| Field | Meaning |
|---|---|
| `findings[].id` | The finding id, made from the check and the subject, so it stays the same across builds. Used by baselines and SARIF. |
| `findings[].level` | `ok`, `note`, `breaks`, `due` or `blocker`. |
| `findings[].owner` | Who has to act: `app`, `ndk`, or `sdk:<name>` when readytoship recognises the SDK. |
| `findings[].source` | Where the rule comes from: the official page, or the public refusal where the store has none. |
| `findings[].tags` | Extra facts about the finding. `unchecked` marks a note about a part of the app that readytoship couldn't look at. |
| `suppressed` | Findings hidden by `--baseline`, in the same form as `findings`. |
| `errors` | Checks that failed. When this isn't empty, the exit code is `3`. |
| `stale_rules` | Rule sections not checked against their source for over 90 days. |

Names read from an app can hold `##[`, which GitHub Actions reads in a log as a workflow
command. In JSON and SARIF output it is therefore written with a `\u` escape (`#\u0023[`).
JSON parsers read it back as the plain character; a text search of the raw output sees the
escape.

## SARIF

```bash
readytoship check app.aab --format sarif > readytoship.sarif
```

[SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html) is the format
GitHub code scanning and other CI viewers read. readytoship maps its report like this:

| readytoship | SARIF |
|---|---|
| Check | `rule`, with the check id and title |
| Finding | `result`, located at the app file, with the subject as a logical location. The line is always 1: a built app has no lines, and GitHub code scanning requires one. |
| `blocker` | `level: error` |
| `due`, `breaks` | `level: warning` |
| `note` | `level: note` |
| Finding id | `partialFingerprints["readytoship/v1"]`, and a hash of it as `primaryLocationLineHash`, the fingerprint GitHub code scanning uses to track a finding across runs |
| Baselined finding | A result with a `suppressions` entry (justification `baseline`) |
| Failed check | `invocations[0].executionSuccessful: false`, with the error as a notification |

Findings at level `ok` aren't included. A `suppressions` entry is how SARIF marks a result as
accepted, but GitHub's
[SARIF support page](https://docs.github.com/en/code-security/code-scanning/integrating-with-code-scanning/sarif-support-for-code-scanning)
doesn't list it, and readytoship's output has not been tested with a real upload: baselined
findings may show up on GitHub as open alerts. See [Continuous integration](ci.md) for
uploading the file to GitHub.
