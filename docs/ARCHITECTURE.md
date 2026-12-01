# Architecture

storeready reads a built app, applies each store rule to it, and reports what will be refused
or will break, and why. It is built from small parts with one job each and written contracts
between them, so any part can be used, tested or replaced on its own.

```
             ┌──────────── knowledge/ (data only) ─────────────┐
             │ rules.toml   fixes.toml   frameworks.toml        │
             │ calibration.toml (community prior)               │
             └──────────────────────────────────────────────────┘
                 │ rules              │ fixes, frameworks       │ prior
                 ▼                    ▼                         ▼
 files ──► platform.load ──► App ──► checks ──► Findings ──► enrichers ──► Report ──► report/
           (android, ios)   model   (one module    (core)    advice →        (core)    text, json,
                                     per rule)               calibration →             sarif,
                                                             feedback →                baseline,
                                                             baseline                  exit code
                                                                 ▲                        │
                                                                 │ counts      record run │
                                                           learn/ledger ◄─────────────────┘
                                                           (local SQLite)
```

## Packages and what each may import

The import rules are enforced by `tests/test_architecture.py`; a pull request that crosses a
boundary fails CI.

| Package | Job | May import |
|---|---|---|
| `core` | The contracts: `Finding`, `Evidence`, `Level`, `Check`, `CheckInfo`, `Context`, `RuleBook`, `Artifact`, `PlatformSupport`, and the `run` engine | nothing else in storeready |
| `knowledge` | Data only: rules with sources and check dates, known fixes, framework markers, the community prior | — |
| `android.formats`, `ios.formats` | Byte-level readers: binary XML, protobuf, resource tables, ELF, Mach-O | standard library (bundle also the model's enums) |
| `android`, `ios` | `load` (files → model), the model every check reads, and the platform's `SUPPORT` | its own formats and model, `core` |
| `android.checks`, `ios.checks` | One module per store rule | its platform's model (and, on iOS, `ios.privacy`), `core` — never another check |
| `advice` | Recognises frameworks and attaches known, sourced fixes | `core` |
| `learn` | Ledger, calibration, store-email reading, sharing | `core` |
| `report` | Text, JSON, SARIF, baselines, exit codes | `core` |
| `cli` | The composition root: the only module that wires the others | everything |

Platform-free modules (`advice`, `learn`, `report`) see an app only through
`core.Artifact`: its `identity` and platform-neutral `facts`. That is why they serve every
platform without importing any.

## The contracts

**Check.** `info: CheckInfo` plus `run(app, ctx) -> Sequence[Finding]`. A check reads only its
inputs, returns findings (an empty result means the rule is met), and never prints, touches
the disk or imports another check. `info.rules` names the `rules.toml` sections it reads, so
the engine can warn when they are stale.

**Finding.** One result about one *subject* (an activity, a library, a bundle and API
category...). `check` + `subject` give a stable `id` used by baselines, feedback and SARIF, so
subjects never contain run-specific text. Every finding carries its `Evidence`; the evidence
kinds form its *signal* (`privacy-manifest/selector`), the unit the learning module keeps
statistics for. `strong_level` is the level a finding would carry if its evidence were
trusted; calibration may raise it there once that evidence has a track record.

**Enricher.** `Finding -> Finding`, applied in order by the engine: advice, calibration,
feedback suppression, baseline suppression. The engine knows nothing about what they do.
Tagging a finding `suppressed` moves it out of the results into `Report.suppressed`.

**PlatformSupport.** What files a platform accepts, how it loads them, and its checks. The
CLI finds platforms only through this, so adding a platform touches one line in `cli.py`.

**RuleBook.** Typed access to `rules.toml`. Rules are data: dates, levels and source pages
change every year, the code that applies them does not. Each section records the day it was
last checked against its source; sections older than 90 days are reported as stale.

## Error handling

- Bad input (unreadable file, wrong mix of files) raises `core.LoadError`; the CLI prints it and
  exits 2.
- A check that raises is isolated by the engine: the other checks still run, the report lists
  the failure, and the exit code is 3 so CI never mistakes an incomplete report for a pass.
- A malformed privacy manifest or resource table does not stop loading: it becomes a finding
  (`privacy-reasons`) or a note (`edge-to-edge`).

## Exit codes

`0` nothing at or above `--fail-on` (default `blocker`) · `1` something is · `2` bad input ·
`3` a check failed.

See [MODULES.md](MODULES.md) for using each part on its own, [LEARNING.md](LEARNING.md) for how
storeready learns, and [CONTRIBUTING.md](../CONTRIBUTING.md) for adding a check or a rule.
