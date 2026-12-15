# Architecture

This page is for contributors. It describes the packages, what each may import (enforced by
`tests/test_architecture.py`), and the contracts between them.

## The pipeline

```mermaid
flowchart LR
    files[".apk / .aab / .ipa / .app"] --> load["Loader<br/>(per platform)"]
    load --> model["App model<br/>(immutable)"]
    model --> checks["Checks<br/>(one module per rule)"]
    rules[("rules.toml")] --> checks
    checks --> findings["Findings"]
    findings --> enrich["Enrichers<br/>advice, baseline"]
    fixes[("fixes.toml<br/>frameworks.toml")] --> enrich
    enrich --> report["Report"]
    report --> out["Text, Markdown, JSON or SARIF<br/>and an exit code"]
```

1. A platform's loader reads the files into an immutable model (`AndroidApp`, `IosApp`), using
   the byte-level readers in `formats/`.
2. Each check reads the model and the rule data and returns findings.
3. The engine (`core.run`) passes every finding through the enrichers in order. `advice` names
   the owner and the known fix; the baseline enricher hides accepted findings.
4. `report` renders the result and decides the exit code.

## Packages and what each may import

`tests/test_architecture.py` enforces this table; a change that crosses it fails CI. Every
package may also import itself.

| Package | Job | May import |
|---|---|---|
| `core` | The contracts: `Finding`, `Evidence`, `Level`, `Check`, `CheckInfo`, `CheckDoc`, `Context`, `RuleBook`, `Artifact`, `PlatformSupport`, and the `run` engine | nothing else in readytoship |
| `knowledge` | Data only: rules with sources and check dates, known fixes, framework markers | nothing |
| `android.model`, `ios.model` | The platform's app model | `core` |
| `ios.privacy` | Apple's required-reason API categories and how their use shows in a binary, shared by the privacy checks | `ios.model`, `core` |
| `ios.unread` | The notes about code the binary checks couldn't read (malformed or encrypted), shared by those checks | `ios.model`, `core` |
| `android.formats` | Byte-level readers: binary XML, protobuf, resource tables, ELF | `android.model`, `core` |
| `ios.formats` | Byte-level reader for Mach-O | `core` (only its shared malformed-input guard) |
| `android` | The loader, the tracer behind `--gradle-home` (`origins`) and the platform's `SUPPORT` | `android.formats`, `android.model`, `android.checks`, `core` |
| `ios` | The loader and the platform's `SUPPORT` | `ios.formats`, `ios.model`, `ios.privacy`, `ios.checks`, `core` |
| `android.checks` | One module per store rule | `android.model`, `android.formats`, `core` |
| `ios.checks` | One module per store rule | `ios.model`, `ios.privacy`, `ios.unread`, `core` |
| `advice` | Recognises frameworks and attaches known, sourced fixes | `core` |
| `report` | Text, JSON, SARIF, baselines and exit codes | `core`, and the `readytoship` root for `__version__` |
| `cli` | The composition root: the only module that wires the others | everything |
| `readytoship` (root) | `__init__` and `__main__` | `cli` |

The same test also requires absolute imports (no relative `from . import`), keeps checks
from importing one another or the loader, and fails if a check module calls `print`, `open`
or `input`.

`advice` and `report` see an app only through `core.Artifact` (its identity and
platform-neutral facts), so they serve every platform without importing any.

## One run, step by step

```mermaid
sequenceDiagram
    participant CLI as cli
    participant P as PlatformSupport
    participant E as core.run
    participant C as Check
    participant X as Enrichers
    participant R as report
    CLI->>P: load(paths)
    P-->>CLI: app model
    CLI->>E: run(app, checks, context, enrichers)
    loop each check
        E->>C: run(app, context)
        C-->>E: findings
        E->>X: each finding, in order
        X-->>E: finding with owner, fix, or suppressed
    end
    E-->>CLI: Report
    CLI->>R: render and exit code
```

## Contracts

### Check

`core.Check` is a protocol, generic over the platform's app model (`App`). It declares two
members:

```python
info: CheckInfo

def run(self, app: App, ctx: Context) -> Sequence[Finding]: ...
```

A check reads only its inputs and returns findings; an empty result means the rule is met. It
never prints, opens files or imports another check. `info.rules` names the rule sections it
reads, and `info.doc` is its documentation, the single source for `readytoship explain` and
for the generated pages in [`docs/checks/`](checks/index.md).

### Finding

One result about one subject: an activity, a library, or a bundle plus an API category. The
check and the subject make the finding id, used by baselines and SARIF, so subjects never
contain run-specific text. Each finding carries the `Evidence` it rests on.

### Enricher

A function `Finding -> Finding`, applied in order by the engine. Tagging a finding
`suppressed` moves it from the results into `Report.suppressed`.

### PlatformSupport

The file suffixes a platform accepts, its loader, and its checks. The CLI finds platforms only
through the `PLATFORMS` tuple in `cli.py`, so adding a platform means adding its `SUPPORT`
there.

### RuleBook

Typed, read-only access to `rules.toml`. Dates, levels and sources change every year; the code
that applies them does not. Each section records the day it was last checked, and sections not
checked for more than 90 days are reported as stale.

## Error handling

- Each reader turns any failure on malformed input (bad offsets, truncation, bad encodings)
  into its own error type. Fuzz tests that mutate real files hold the readers to this
  (`tests/test_robustness.py`).
- A missing, unreadable or corrupt input file, or a wrong option, raises `LoadError` or
  `UsageError`, and the CLI exits `2`.
- The engine catches everything a check or enricher can do wrong: raising, returning a
  finding for another check, returning two findings with one id. The other checks still run,
  the report shows the failure as `[ERROR]`, and the exit code is `3`.
- A malformed privacy manifest or an unreadable resource table does not stop loading. The
  check that needs it reports a finding instead.
- Anything else is a bug in readytoship: exit `4`, with a trace to report.

## Immutability and limits

Models, rule data and parsed property lists are frozen all the way down (`core.freeze`), so no
check can change what a later check sees.

Reads from an app are bounded, which limits memory use on zip bombs and corrupt size fields:

- Android: a manifest or `BundleConfig.pb` over 16 MiB is refused. A resource table over
  64 MiB is skipped, and the `edge-to-edge` check says it couldn't look. Native libraries are
  read only as far as their ELF headers: the first 64 KiB, or further when the program headers
  sit further in, but never past 1 MiB. Protobuf messages are read without copying, and
  manifest elements nested more than 256 deep are refused.
- iOS: `Info.plist` files, privacy manifests and Mach-O binaries are read whole; other files
  only far enough to tell whether they are code. Any single file over 1 GiB is refused, and
  loading stops when the code across all bundles passes 1.5 GiB. A binary is kept only as its imported
  symbols and its selector-like names, so memory holds one binary at a time.
