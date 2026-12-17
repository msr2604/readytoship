# Command line

```text
readytoship APP... [options]            # short for: readytoship check APP...
readytoship checks
readytoship explain CHECK
readytoship rules [--as-of YYYY-MM-DD]
readytoship checklist [--store play|appstore] [--format text|markdown|json]
readytoship --version
```

`readytoship COMMAND --help` lists a command's options; `readytoship` on its own prints the
list of commands. Check names (`--only`, `--skip`, `explain`) are not case-sensitive, and a
misspelt one gets a "did you mean" suggestion.

## `readytoship check`

Checks a built app and prints a report.

### Inputs

| Platform | What to pass |
|---|---|
| Android | One `.aab`, one universal `.apk`, or a base `.apk` plus its split `.apk` files (any order) |
| iOS | One `.ipa`, one `.app` folder (from an archive or a simulator build), or one `.zip` holding a `.app` (in `Payload/` or not) or an Xcode archive |

Android and iOS files can't be mixed in one run.

### Options

| Option | Default | Effect |
|---|---|---|
| `--format text\|json\|sarif\|markdown` | `text` | Output format. See [Output formats](output-formats.md). |
| `--json` | | Same as `--format json`. |
| `--fail-on LEVEL` | `blocker` | Exit `1` when a finding is at least this level: `blocker`, `due`, `breaks` or `note`. |
| `--as-of YYYY-MM-DD` | today (UTC) | Judge deadlines as of this day. For a past day, `target-api` and `xcode-sdk` use the rule in force then and the next one announced by then; other checks use today's rules. The date must be written exactly as `YYYY-MM-DD`. |
| `--new-app` | | This is the app's first submission: rules that bind new apps only (`uiwebview`, `sdk-manifests`, 16 KB support in `16kb-pages`) become blockers. A build can't show whether the app is new. |
| `--gradle-home DIR` | | Name the dependency each failing native library comes from, and the one that brings it in. Needs an `.aab` and the Gradle cache that built it, usually `~/.gradle`. |
| `--only CHECK[,CHECK]` | all | Run only these checks. Repeatable. |
| `--skip CHECK[,CHECK]` | none | Skip these checks. Repeatable. |
| `--write-baseline FILE` | | Save this run's findings, with their levels, as a baseline. The run then exits `0` (or `3` if a check failed), since the findings are now accepted. |
| `--baseline FILE` | | Hide the findings saved in this baseline, unless they got worse. |
| `--notes` | | List the notes, which the text report otherwise only counts. `--fail-on note`, `--only` and `--verbose` list them too. |
| `--show-suppressed` | | List the findings the baseline hides. |
| `-v`, `--verbose` | | Show the evidence, rule source and id of each finding. |

### Colour

The text report is coloured in a terminal. Set [`NO_COLOR`](https://no-color.org) to turn colour
off, or `FORCE_COLOR=1` to turn it on where readytoship doesn't see a terminal, such as a CI log.

### Baselines

A baseline is a JSON file that records, for one app, the id of each finding, the level it
had, and a short hash of its title (in a `titles` table). A finding id is made from its check and its subject (an activity, a library, or a bundle
plus an API category), so it stays the same from build to build until what it is about
changes.

With `--baseline`, a recorded finding is hidden while its level stays the same or drops and
its title is unchanged. It is reported again if it gets worse, for example from `due` to
`blocker` once a deadline passes, or if its title changes, for example when the API level
Google Play requires moves on. Baselines written before titles were recorded still work; their
findings are matched by id and level only.
The baseline also records the platform and app id, and readytoship refuses a baseline written
for another app.

## `readytoship checks`

Lists every check: platform, id and title.

## `readytoship explain CHECK`

Prints what a check looks at, why it matters, how to fix what it finds, its limitations and
its official source.

## `readytoship rules`

Lists each section of the rule data with its source and the date it was last checked.
Sections not checked for more than 90 days are marked `STALE`.

## `readytoship checklist`

Prints the store-review items no build can show, to verify by hand before you submit: answers
in App Store Connect and Play Console (privacy labels, the Data safety form, content ratings,
demo accounts), the store listing, and behaviour such as account deletion and in-app purchase.
Each item names the guideline or policy it comes from and its official page. Where a check
covers part of an item, the item says which. The full list is on the
[review checklist](checklist.md) page.

| Option | Default | Effect |
|---|---|---|
| `--store play\|appstore` | both | Only this store's items. |
| `--format text\|markdown\|json` | `text` | `markdown` gives a `- [ ]` list to paste into a pull request or release; `json` gives each item's fields. |

It reads no app and always exits `0`.

```bash
readytoship checklist --store appstore --format markdown >> release-checklist.md
```

## Exit codes

| Code | Meaning |
|---|---|
| `0` | No finding at or above `--fail-on`. Also: a baseline was written with `--write-baseline`, `readytoship` ran with no command, or `checklist` ran. |
| `1` | At least one finding at or above `--fail-on`. |
| `2` | Usage error. For example, a file that is missing or corrupt, a wrong mix of files, an unknown option or check, `--only` and `--skip` that leave no check to run, a baseline for another app, or a baseline that can't be read or written. |
| `3` | A check failed. The report is incomplete and lists the failure. |
| `4` | Internal error in readytoship. Please [report it](https://github.com/msr2604/readytoship/issues). |

Codes `2`, `3` and `4` are failures, so a CI step that fails on any non-zero exit is correct.
The code is the same when nothing reads the report to its end, as in
`readytoship check app.aab | head`.

## Files and network

readytoship reads only the files you pass and, with `--gradle-home`, the names of the files
inside the libraries in that Gradle cache. It writes only the report (to standard output) and,
with `--write-baseline`, the baseline file. It never connects to the network and keeps no
history or settings.
