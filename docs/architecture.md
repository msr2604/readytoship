# Architecture

storeready is built from small parts with one job each and written contracts between them,
so each part can be used, tested and replaced on its own. This page is for contributors.

## The pipeline

```text
                        knowledge/ (data only)
                 rules.toml   fixes.toml   frameworks.toml
                     │                │
                     │ rules          │ fixes, frameworks
                     ▼                ▼
files ──► load ──► app model ──► checks ──► findings ──► enrichers ──► report ──► text
          (one per    (one per     (one module         (advice,          JSON
          platform)   platform)    per rule)            baseline)        SARIF
                                                                         exit code
```

1. A platform's **loader** reads the files into an immutable **model** (`AndroidApp`,
   `IosApp`), using the byte-level **readers** in `formats/`.
2. Each **check** reads the model and the rule data and returns **findings**.
3. The **engine** passes every finding through **enrichers**: `advice` names the owner and the
   known fix; a baseline hides accepted findings.
4. **report** renders the result and decides the exit code.

## Packages and what each may import

`tests/test_architecture.py` enforces these boundaries; a change that crosses one fails CI.

| Package | Job | May import |
|---|---|---|
| `core` | The contracts: `Finding`, `Evidence`, `Level`, `Check`, `CheckInfo`, `CheckDoc`, `Context`, `RuleBook`, `Artifact`, `PlatformSupport`, and the `run` engine | nothing else in storeready |
| `knowledge` | Data only: rules with sources and check dates, known fixes, framework markers | — |
| `android.formats`, `ios.formats` | Byte-level readers: binary XML, protobuf, resource tables, ELF, Mach-O | the standard library |
| `android`, `ios` | The loader, the model, and the platform's `SUPPORT` | its own formats and model, `core` |
| `android.checks`, `ios.checks` | One module per store rule | its platform's model and formats, `core`; never another check, never the loader |
| `advice` | Recognises frameworks and attaches known, sourced fixes | `core` |
| `report` | Text, JSON, SARIF, baselines and exit codes | `core` |
| `cli` | The composition root: the only module that wires the others | everything |

`advice` and `report` see an app only through `core.Artifact` (its identity and
platform-neutral facts), so they serve every platform without importing any.

## Contracts

**Check.** `info: CheckInfo` plus `run(app, ctx) -> Sequence[Finding]`. A check reads only its
inputs and returns findings; an empty result means the rule is met. It never prints, touches
the disk or imports another check. `info.rules` names the rule sections it reads, and
`info.doc` is its documentation, the single source for `storeready explain` and for the
generated pages in [`docs/checks/`](checks/index.md).

**Finding.** One result about one *subject*: an activity, a library, a bundle and API
category. The check and the subject make a stable `id`, used by baselines and SARIF, so
subjects never contain run-specific text. Each finding carries the `Evidence` it rests on.

**Enricher.** A function `Finding -> Finding`, applied in order by the engine. Tagging a
finding `suppressed` moves it from the results into `Report.suppressed`.

**PlatformSupport.** The files a platform accepts, how it loads them, and its checks. The CLI
finds platforms only through this, so adding a platform touches one line in `cli.py`.

**RuleBook.** Typed, read-only access to `rules.toml`. Rules are data: dates, levels and
sources change every year, the code that applies them does not. Each section records the day
it was last checked; sections older than 90 days are reported as stale.

## Error handling

- Every reader guards its entry points: whatever malformed bytes make it trip over (bad
  offsets, truncation, bad encodings) becomes that format's own error. Fuzz tests that mutate
  real files hold the readers to this (`tests/test_robustness.py`).
- Unreadable input or a wrong option raises `LoadError` or `UsageError`; the CLI exits `2`.
- The engine isolates everything a check or enricher can do wrong: raising, returning a
  finding for another check, returning two findings with one id. The rest still runs, the
  report shows the failure as `[ERROR]`, and the exit code is `3`.
- A malformed privacy manifest or resource table does not stop loading: it becomes a finding.
- Anything else is a bug in storeready: exit `4`, with a trace to report.

## Immutability and limits

Models, rule data and parsed property lists are frozen all the way down (`core.freeze`), so no
check can change what a later check sees. Native libraries are read only up to their headers
(64 KB). iOS files are read whole only when they are code, and files over 1 GB are refused,
which also stops zip bombs.
