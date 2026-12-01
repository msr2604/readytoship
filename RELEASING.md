# Releasing

Releases are published to [PyPI](https://pypi.org/project/readytoship/) by the
[`release`](.github/workflows/release.yml) workflow when a GitHub release is published. No
password or token is stored anywhere: PyPI trusts that workflow in this repository.

## One-time setup on PyPI

On PyPI, under **Your account → Publishing**, add a trusted publisher (a "pending publisher"
until the first release creates the project):

| Field | Value |
|---|---|
| PyPI project name | `readytoship` |
| Owner | `msr2604` |
| Repository name | `readytoship` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

## Making a release

1. Update `__version__` in `src/readytoship/__init__.py` and `version` in `CITATION.cff`, and
   the action examples (`msr2604/readytoship@vX.Y.Z`) in `README.md` and `docs/`;
   `tests/test_docs.py` fails until they match.
2. Move the `Unreleased` entries in `CHANGELOG.md` under a heading for the new version and
   date.
3. Commit, push to `main`, and wait for CI to pass.
4. On GitHub, create a release with a new tag `vX.Y.Z` that matches the version, paste the
   changelog entries as its notes, and tick **Publish this Action to the GitHub Marketplace**
   (categories: Mobile CI, Code Scanning Ready) so the Marketplace listing shows the new
   version.

The workflow checks the commit again, confirms the tag matches the version, builds the
package, checks that the built package runs, and publishes it. When it finishes, the
[`action-test`](.github/workflows/action-test.yml) workflow runs the GitHub Action
(`action.yml`, which installs the readytoship version it is referenced at) against the new
version. A published version can't be
replaced on PyPI, so a mistake is fixed with a new version.

## Homebrew

Once the new version is on PyPI, point the Homebrew formula at it and copy it to the tap
([msr2604/homebrew-tap](https://github.com/msr2604/homebrew-tap), which serves
`brew install msr2604/tap/readytoship`):

```bash
python scripts/update_homebrew_formula.py X.Y.Z   # rewrites packaging/homebrew/readytoship.rb
cp packaging/homebrew/readytoship.rb ../homebrew-tap/Formula/readytoship.rb
```

Commit both, then check it with `brew update && brew upgrade readytoship && brew test readytoship`.
[`packaging/homebrew/tap-update-workflow.yml`](packaging/homebrew/tap-update-workflow.yml) is a
workflow that would do this after each release.
