# Contributing to readytoship

## Ways to help

- If readytoship flags something the store accepted, or misses something it rejected,
  [open an issue](https://github.com/msr2604/readytoship/issues/new/choose). These reports are
  the most useful, because they show where the rules and the stores' behaviour differ.
- Stores change deadlines and requirements every year. To report a change, use the
  "Rule changed or missing" issue form and link the official page.
- To add a check, please open an issue first, so the rule and its source can be agreed before
  the code.

For security problems, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## Development setup

readytoship needs Python 3.12 or newer and has no runtime dependencies.

```bash
git clone https://github.com/msr2604/readytoship
cd readytoship
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Before opening a pull request, run:

```bash
.venv/bin/pytest
.venv/bin/ruff check src tests studies scripts
.venv/bin/ruff format --check src tests studies scripts
.venv/bin/mypy src tests scripts
```

All four must pass. CI runs them on Linux and Windows for every pull request; a separate macOS
run once a week reports but does not block. The tests include
`tests/test_architecture.py`, which enforces the module boundaries described in
[docs/architecture.md](docs/architecture.md), and `tests/test_docs.py`, which checks that the
generated documentation is current and that every link in the docs resolves.

## Updating a rule

Rules are data. When a deadline, level, reason code or SDK list changes:

1. Edit [`src/readytoship/knowledge/rules.toml`](src/readytoship/knowledge/rules.toml).
2. Update the section's `source` if the page moved, and set `checked` to today's date.
3. Add a line to the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md).

Every rule names its source: the official page from Google or Apple, or the public refusal where
the store has none. A refusal counts only if it quotes the store's own error, as in
`[ios.app_icon]`. A known fix cites the SDK's maintainers (release notes, the official blog).
Third-party blog posts and forum answers are not enough.

### How rule changes are noticed

Once a week the [rule-watch workflow](.github/workflows/rule-watch.yml) runs
[`scripts/watch_rules.py`](scripts/watch_rules.py). It fetches every page that `rules.toml`,
`fixes.toml` and `checklist.toml` link to, reduces each to its readable text, and compares its
SHA-256 with the fingerprint in [`.github/rule-sources.json`](.github/rule-sources.json). When
a page has changed or no longer exists, it opens a pull request labelled `rule-watch` from the
`rule-watch` branch. The pull request updates the fingerprints, and its description shows the
diff and the rule sections that cite each page. If the pull request is still open the next
week, the workflow updates it. Pages that fail to load for other reasons are listed under
"Pages that could not be fetched" in the pull request, and the workflow run fails so that
someone looks; they are tried again the next week. Nothing is merged automatically.

Each comparison is with the page as it was when its fingerprint was last merged, however long
the pull request stays open. A page whose "Last updated" date is all that moved doesn't count
as changed.

The repository keeps only fingerprints, never the pages, which belong to their publishers.
The text needed for the diff is kept between runs in the workflow's Actions cache (and, when
you run the script yourself, in the git-ignored `.rule-sources/` folder). If the cache has
expired, the pull request still says which pages changed, without a diff.

GitHub doesn't run CI on a pull request opened by Actions until a maintainer approves it:
click "Approve and run workflows" on the pull request. The CI checks must pass before it can
be merged.

To act on the pull request, read each change. If a rule moved, push the rule update to the
`rule-watch` branch as described above. Either way, set `checked` to today in every section
whose source you re-read, then merge.

When you add a link to the rule data, run the script once to record the new page's fingerprint;
`tests/test_watch_rules.py` fails until you do:

```bash
python scripts/watch_rules.py
```

The same workflow also runs [`scripts/check_rule_age.py`](scripts/check_rule_age.py). It fails
when a rule section hasn't been checked for 75 days, two weeks before reports start to warn
users, or when the README's next store change has passed. To clear it, read the section's
sources again, set `checked`, and run `python scripts/gen_docs.py`.

The watcher only tells maintainers that a page changed. readytoship itself never connects to the
network; users get updated rules by upgrading.

## Adding a check

1. Write down the rule first: its source (see [Updating a rule](#updating-a-rule)), the sentence
   that states the rule, and the date. A check without such a source is not merged.
2. Add the rule data to `rules.toml`, with `source` and `checked`.
3. Add a module under `src/readytoship/<platform>/checks/`. It defines a class that implements
   `core.Check`: an `info = CheckInfo(...)` attribute and a
   `run(self, app, ctx: Context) -> Sequence[Finding]` method. Give the `CheckInfo` a
   `CheckDoc` that documents the check (what it does, why it matters, an example, how to fix,
   limitations), and set its `since` to the next release's version (the default, `0.2.0`, is
   for the original checks). A check reads only the platform model and `ctx`, never prints or opens files,
   and never imports another check. Use absolute imports.
4. Give every finding a stable subject (an activity name, a library path, or a bundle plus an
   API category) and the `Evidence` it rests on. If the evidence is weak, report a `note`
   rather than a `blocker`, and say why in the finding.
5. Register the check in `<platform>/checks/__init__.py`.
6. If the model needs new facts, add them to `<platform>/model.py` and fill them in
   `<platform>/load.py`. Checks never read files.
7. Test it with synthetic apps built by `tests/helpers.py` (Android) and `tests/ios_helpers.py`
   (iOS). For Android formats, compile fixtures with the real `aapt2` by running
   `tests/fixtures/make.sh`. It needs the Android SDK (`ANDROID_HOME`, with
   `build-tools;36.0.0` and `platforms;android-36` installed). A new test manifest must also be
   added to the `for name in ...` loop in that script.
8. Generate its documentation page with `python scripts/gen_docs.py`, then run the checks
   above. The script also rewrites the README's list of checks; `tests/test_docs.py` fails if
   a generated page or that list is out of date.

## Adding a known fix

When the fix for a finding depends on a specific SDK or tool version, add an entry to
[`src/readytoship/knowledge/fixes.toml`](src/readytoship/knowledge/fixes.toml) with its source.
Mark it `inferred = true` when the source implies the fix without stating it.

## Pull requests

Every change to `main` goes through a pull request: direct pushes, force pushes and deleting
the branch are blocked. A pull request can be merged once the CI checks pass.

- Keep each pull request to one change, with tests.
- Describe what changed and why; link the issue.
- Add a line to the `Unreleased` section of the changelog for anything users will notice.

## AI-assisted changes

Much of readytoship was written with an AI coding assistant, and commits made that way carry a
`Co-Authored-By` line. The same bar applies however a change was written: a source for
every rule, a test that fails without the change, and an author who has read it and can explain
it. Please say in the pull request if you used an assistant.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By taking part, you agree
to uphold it.

## License

By contributing, you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE), the same license as the project.
