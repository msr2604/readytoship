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
   the action examples (`msr2604/readytoship@vX.Y.Z`) in `README.md`, `docs/` and
   `.github/workflows/action-test.yml`; `tests/test_docs.py` fails until they match.
2. Move the `Unreleased` entries in `CHANGELOG.md` under a heading for the new version and
   date.
3. Open a pull request with these changes and merge it once CI passes.
   The macOS checks run weekly, not on each merge: start them by hand on the branch with
   `gh workflow run ci-macos.yml --ref <branch>`. If no macOS runner is free, run the tests on
   a Mac instead.
4. On GitHub, create a release with a new tag `vX.Y.Z` that matches the version, paste the
   changelog entries as its notes, and tick **Publish this Action to the GitHub Marketplace**
   (categories: Mobile CI, Code Scanning Ready) so the Marketplace listing shows the new
   version.
5. Approve the deployment: the `release` workflow waits on the `pypi` environment, which needs
   the maintainer's approval (Actions → the run → **Review deployments**). Only `v*` tags and
   `main` can deploy to it.

Release tags (`v*`) can't be moved or deleted (a tag ruleset), and published releases can't be
edited (immutable releases), so a mistake is fixed with a new version. Each published release
is also archived on [Zenodo](https://zenodo.org), which gives it a DOI.

The workflow checks the commit again, confirms the tag matches the version, builds the
package, checks that the built package runs, and publishes it. When it finishes, the
[`action-test`](.github/workflows/action-test.yml) workflow runs the GitHub Action
(`action.yml`, which installs the readytoship version it is referenced at) against the new
version. A published version can't be replaced on PyPI, so a mistake is fixed with a new
version.
