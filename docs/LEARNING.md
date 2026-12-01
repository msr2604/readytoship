# How storeready learns

Static checks guess from evidence. Some evidence is strong (an imported symbol), some weak (a
selector name that may never be called), and the stores do not publish exactly what they
enforce. So storeready keeps score: every time the truth becomes known, it records whether the
evidence was right, and it uses that record to raise or lower future findings. It does this
in the open: every change is written into the report with the history behind it.

## Two levels

1. **On each machine:** a local ledger (`~/.storeready/ledger.sqlite3`, or `$STOREREADY_HOME`)
   records each run's findings and every outcome. It is never sent anywhere.
2. **Across everyone:** the package ships a community prior,
   `knowledge/calibration.toml`, merged from anonymous exports that users choose to share.
   Each release carries what all users have learned so far.

Calibration adds the two: community counts plus local counts.

## Where outcomes come from

| Command | What it records |
|---|---|
| `storeready feedback ID right\|wrong` | The user's verdict on one finding. `wrong` also hides that finding for that app from then on. |
| `storeready learn email FILE --app ID` | An App Store Connect email. Findings it confirms (ITMS-91053, 90683, 91056, 91061) are *right*; issues it raises that storeready did not predict are *misses*. |
| `storeready learn accepted --app ID` | The store accepted the last checked build: findings of the checks its upload scan also runs were *wrong*. |

## What changes a finding

A finding's *signal* is its check plus its kinds of evidence, e.g.
`privacy-manifest/selector`. For each signal the estimated precision is
`(right + 1) / (right + wrong + 2)`, the mean of a uniform Beta prior. With at least 5
outcomes:

- a **note** that has a `strong_level` is **raised** to it when precision ≥ 0.9;
- a **breaks / due / blocker** finding is **lowered to a note** when precision < 0.5.

With fewer outcomes, the finding is only annotated ("evidence like this was right 3 of 3
times"). These thresholds live in `learn/calibration.py` as named constants.

## Sharing, safely

`storeready learn export` writes only counts per signal and per kind of miss: no app ids,
versions, file paths, symbols or text from anyone's app. Read it before sharing; it is a
few lines of JSON.

Maintainers combine exports with `storeready learn merge FILE... > calibration.toml` and ship
the result in the next release. Two guards keep one bad export from steering everyone:

- each export contributes at most 25 outcomes per signal;
- a signal from the community prior is used only once at least 3 distinct contributors back
  it.

Duplicate exports (same content id) count once. Every change to `calibration.toml` is a
reviewed pull request, so the history of what was learned lives in git.

## From misses to new rules

Misses are not tuned away; they are work. `storeready learn status` lists what the stores
flagged that storeready did not. A miss reported by several users becomes a candidate rule,
which a person adds as code with a source, like every other rule.

## Collecting at scale (later)

The design leaves room for an opt-in collector: a small service that accepts the same
anonymous export, deduplicates it, and opens a weekly pull request that updates
`calibration.toml`. Nothing about the local tool changes; it only replaces "attach the file to
an issue" with "send it".
