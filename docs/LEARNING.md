# How storeready learns

Static checks guess from evidence. Some evidence is strong (an imported symbol), some weak (a
selector name that may never be called), and the stores do not publish exactly what they
enforce. So storeready keeps score: every time the truth becomes known, it records whether the
evidence was right, and it uses that record to raise or lower future findings. It does this
in the open: every change is written into the report with the history behind it.

## Two levels

1. **On each machine:** a local ledger (`~/.storeready/`, or `$STOREREADY_HOME`) records each
   run's findings, at the level the check gave them before calibration, and every outcome. It
   is never sent anywhere.
2. **Across everyone:** the package ships a community prior,
   `knowledge/calibration.toml`, merged from anonymous exports that users choose to share.
   Each release carries what all users have learned so far.

Calibration adds the two: community counts plus local counts.

## Where outcomes come from

| Command | What it records |
|---|---|
| `storeready feedback ID right\|wrong [--app ID]` | The user's verdict on one finding (the latest verdict counts). `wrong` also hides that finding for that app until the user says `right`. Ids are shared across apps, so `--app` is required when one appears in several. |
| `storeready learn email FILE --app ID [--version V]` | An App Store Connect email, as text or a saved `.eml`. Findings it confirms (ITMS-91053, 90683, 91056, 91061) are *right*; issues it raises that storeready did not predict are *misses*. Apple names the executable while storeready names the framework it found the API in, so API categories match across the two. |
| `storeready learn accepted --app ID [--platform P] [--version V]` | The store accepted the build: findings that claimed (or, if trusted, would claim) a refusal from a check the upload scan also runs were *wrong*. Suppressed findings don't count. |

Every outcome is recorded once per run: repeating a command never double-counts.

## What changes a finding

A finding's *signal* is its check, its claim (when the check makes more than one kind of
statement) and its kinds of evidence, e.g. `privacy-manifest:undeclared/selector`. For each signal the estimated precision is
`(right + 1) / (right + wrong + 2)`, the mean of a uniform Beta prior. With at least 5
outcomes:

- a **note** that has a `strong_level` is **raised** to it when precision ≥ 0.9 (with this
  estimate, at least 8 right and none wrong, or 17 right and 1 wrong);
- a **breaks / due / blocker** finding is **lowered to a note** when precision < 0.5.

With fewer outcomes, the finding is only annotated ("evidence like this was right 3 of 3
times"). These thresholds live in `learn/calibration.py` as named constants.

## In CI

Local history changes results, and CI results must not depend on the machine. So when the
`CI` environment variable is set, storeready neither records runs nor applies local
calibration or dismissals (set `STOREREADY_LEARN=1` to opt in). The community prior shipped
with the package always applies: it is the same for everyone on a given version.

## Sharing, safely

`storeready learn export` writes only counts per signal and per kind of miss, a random install
id and a timestamp: no app ids, versions, file paths, symbols or text from anyone's app. Read
it before sharing; it is a few lines of JSON.

Maintainers combine exports with `storeready learn merge FILE... > calibration.toml` and ship
the result in the next release. The merge guards against bad or malicious data:

- every export is validated (format, signal names, whole non-negative counts) and invalid ones
  are skipped with a reason;
- an install counts once, by its latest export, however often it exports;
- each install contributes at most 25 outcomes per signal;
- a signal from the community prior is used only once at least 3 distinct installs back it.

Every change to `calibration.toml` is a reviewed pull request, so the history of what was
learned lives in git. There is no decay yet: if a store changes what it enforces, maintainers
reset the affected signals in `calibration.toml`.

## From misses to new rules

Misses are not tuned away; they are work. `storeready learn status` lists what the stores
flagged that storeready did not. A miss reported by several users becomes a candidate rule,
which a person adds as code with a source, like every other rule.

## Collecting at scale (later)

The design leaves room for an opt-in collector: a small service that accepts the same
anonymous export, deduplicates it, and opens a weekly pull request that updates
`calibration.toml`. Nothing about the local tool changes; it only replaces "attach the file to
an issue" with "send it".
