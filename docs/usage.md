# Command line

```text
storeready check APP... [options]
storeready checks
storeready explain CHECK
storeready rules [--as-of YYYY-MM-DD]
storeready --version
```

## `storeready check`

Checks a built app and prints a report.

### Inputs

| Platform | What to pass |
|---|---|
| Android | One `.aab`; or one universal `.apk`; or a base `.apk` with its split `.apk` files, in any order |
| iOS | One `.ipa`, or one `.app` folder (from an archive or a simulator build) |

Android and iOS files can't be mixed in one run.

### Options

| Option | Default | Effect |
|---|---|---|
| `--format text\|json\|sarif` | `text` | Output format. See [Output formats](output-formats.md). |
| `--json` | | Same as `--format json`. |
| `--fail-on LEVEL` | `blocker` | Exit `1` when a finding is at least this level: `blocker`, `due`, `breaks` or `note`. |
| `--as-of YYYY-MM-DD` | today | Judge deadlines as of this day. |
| `--only CHECK[,CHECK]` | all | Run only these checks. Repeatable. |
| `--skip CHECK[,CHECK]` | none | Skip these checks. Repeatable. |
| `--write-baseline FILE` | | Save this run's finding ids as a baseline. |
| `--baseline FILE` | | Hide the findings saved in this baseline. |
| `--show-suppressed` | | List the findings the baseline hides. |
| `-v`, `--verbose` | | Show the evidence, rule source and id of each finding. |

### Baselines

A baseline is a JSON file of finding ids for one app. A finding's id is made from its check
and its subject (an activity, a library, a bundle and API category), so it stays the same
from build to build until what it is about changes. A baseline written for one app is
refused for another.

## `storeready checks`

Lists every check: platform, id and title.

## `storeready explain CHECK`

Prints what a check looks at, why it matters, how to fix what it finds, its limitations and
its official source.

## `storeready rules`

Lists each section of the rule data with its source and the date it was last checked.
Sections older than 90 days are marked `STALE`.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | No finding at or above `--fail-on`. |
| `1` | At least one finding at or above `--fail-on`. |
| `2` | Usage error: a file that can't be read, a wrong mix of files, an unknown option or check. |
| `3` | A check failed. The report is incomplete and lists the failure. |
| `4` | Internal error in storeready. Please [report it](https://github.com/msr2604/mobile-storeready/issues). |

Codes `2`, `3` and `4` never mean "passed": a CI job that treats non-zero as failure is
always safe.

## Files and network

storeready reads only the files you pass. It writes only the report (to standard output) and,
with `--write-baseline`, the baseline file. It never connects to the network and keeps no
history or settings.
