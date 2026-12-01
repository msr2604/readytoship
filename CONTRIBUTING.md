# Contributing

## Set up

```
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check src tests studies && .venv/bin/mypy src tests
```

All three must pass. `tests/test_architecture.py` enforces the module boundaries described in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## A rule changed (a date, a level, Apple's SDK list)

Edit `src/storeready/knowledge/rules.toml`, not code. Update the section's `source` if the page
moved, and set `checked` to today. `storeready rules` lists every section and flags those not
re-checked for 90 days.

## Adding a check

1. Write the facts first: the official page, a short quote, the date. A check without a
   primary source is not merged.
2. Add the rule data to `rules.toml` (with `source` and `checked`).
3. Add one module under `src/storeready/<platform>/checks/`: a class with `info = CheckInfo(...)`
   and `run(app, ctx) -> list[Finding]`. Read only the platform model and `ctx`. Give each
   finding a stable `subject` and the `Evidence` it rests on, with a stable evidence `kind`.
   If the evidence is weak, report a `NOTE` with `strong_level` set, and let calibration raise
   it once it proves reliable.
4. Register it in `<platform>/checks/__init__.py`.
5. Test it with apps built in the test (see `tests/helpers.py`, `tests/ios_helpers.py`); for
   Android formats, compile fixtures with the real `aapt2` (`tests/fixtures/make.sh`).
6. If the model needs new facts, add them to `<platform>/model.py` and fill them in
   `<platform>/load.py`. Checks never read files.

## Adding a known fix

Add an entry to `knowledge/fixes.toml` with its `source`. Mark `inferred = true` when the
source implies the fix but does not state it.

## Sharing what storeready learned

Run `storeready learn export -o learnings.json`, read the file (it holds only counts), and
attach it to an issue titled "learnings". See [docs/LEARNING.md](docs/LEARNING.md).
