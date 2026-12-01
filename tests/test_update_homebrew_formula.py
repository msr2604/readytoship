"""The Homebrew formula updater (scripts/update_homebrew_formula.py), without the network."""

from __future__ import annotations

import re

import pytest

from update_homebrew_formula import FORMULA, rewrite, sdist

NEW_URL = "https://files.pythonhosted.org/packages/aa/bb/cc/readytoship-9.9.9.tar.gz"
NEW_SHA = "ab" * 32


def test_rewrites_the_formula_url_and_sha256() -> None:
    before = FORMULA.read_text(encoding="utf-8")
    after = rewrite(before, NEW_URL, NEW_SHA)
    assert f'  url "{NEW_URL}"\n  sha256 "{NEW_SHA}"\n' in after
    assert re.sub(r'(url|sha256) "[^"]*"', "", after) == re.sub(r'(url|sha256) "[^"]*"', "", before)
    assert rewrite(after, NEW_URL, NEW_SHA) == after


def test_leaves_resources_alone() -> None:
    formula = (
        '  url "https://example.org/old.tar.gz"\n'
        '  sha256 "' + "0" * 64 + '"\n'
        '  resource "x" do\n'
        '    url "https://example.org/x.tar.gz"\n'
        '    sha256 "' + "1" * 64 + '"\n'
        "  end\n"
    )
    after = rewrite(formula, NEW_URL, NEW_SHA)
    assert after.count(NEW_URL) == 1
    assert after.count(NEW_SHA) == 1
    assert '    url "https://example.org/x.tar.gz"' in after
    assert "1" * 64 in after


@pytest.mark.parametrize(
    ("url", "sha256"), [("http://example.org/a.tar.gz", NEW_SHA), (NEW_URL, "not-a-digest")]
)
def test_rejects_bad_values(url: str, sha256: str) -> None:
    with pytest.raises(ValueError):
        rewrite(FORMULA.read_text(encoding="utf-8"), url, sha256)


def test_picks_the_sdist_from_pypi_json() -> None:
    release = {
        "urls": [
            {"packagetype": "bdist_wheel", "url": "https://x/a.whl", "digests": {"sha256": "1"}},
            {"packagetype": "sdist", "url": NEW_URL, "digests": {"sha256": NEW_SHA}},
        ]
    }
    assert sdist(release) == (NEW_URL, NEW_SHA)
    with pytest.raises(ValueError):
        sdist({"urls": []})
