"""Points the Homebrew formula at a release on PyPI.

Reads the release's source distribution (its URL and SHA-256) from PyPI's JSON API and writes
them into the formula, so a release only needs this one command to update Homebrew:

    python scripts/update_homebrew_formula.py 0.4.2
    python scripts/update_homebrew_formula.py 0.4.2 --formula path/to/Formula/readytoship.rb

The formula defaults to packaging/homebrew/readytoship.rb, the copy kept in this repository;
the tap (msr2604/homebrew-tap) serves it from Formula/readytoship.rb.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

PROJECT = "readytoship"
FORMULA = Path(__file__).resolve().parent.parent / "packaging" / "homebrew" / "readytoship.rb"
URL_LINE = re.compile(r'^(?P<indent>[ \t]*)url "[^"]*"$', re.MULTILINE)
SHA_LINE = re.compile(r'^(?P<indent>[ \t]*)sha256 "[0-9a-f]*"$', re.MULTILINE)
SHA256 = re.compile(r"[0-9a-f]{64}")


def sdist(release: dict[str, Any]) -> tuple[str, str]:
    """The source distribution's URL and SHA-256 in a PyPI release's JSON."""
    for file in release.get("urls", []):
        if file.get("packagetype") == "sdist":
            return str(file["url"]), str(file["digests"]["sha256"])
    raise ValueError("the release has no source distribution on PyPI")


def fetch_sdist(version: str, project: str = PROJECT) -> tuple[str, str]:
    url = f"https://pypi.org/pypi/{project}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as response:
        release: dict[str, Any] = json.load(response)
    return sdist(release)


def rewrite(formula: str, url: str, sha256: str) -> str:
    """The formula with its top-level url and sha256 replaced.

    Only the first url and the first sha256 change, so resource and bottle blocks further down
    keep theirs.
    """
    if not url.startswith("https://"):
        raise ValueError(f"not an https URL: {url}")
    if not SHA256.fullmatch(sha256):
        raise ValueError(f"not a SHA-256 hex digest: {sha256}")
    formula, urls = URL_LINE.subn(lambda m: f'{m["indent"]}url "{url}"', formula, count=1)
    formula, shas = SHA_LINE.subn(lambda m: f'{m["indent"]}sha256 "{sha256}"', formula, count=1)
    if not (urls and shas):
        raise ValueError("the formula has no url or sha256 line")
    return formula


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="the version on PyPI, such as 0.4.2")
    parser.add_argument("--formula", type=Path, default=FORMULA, help="the formula to rewrite")
    args = parser.parse_args(argv)

    url, sha256 = fetch_sdist(args.version)
    formula: Path = args.formula
    before = formula.read_text(encoding="utf-8")
    after = rewrite(before, url, sha256)
    formula.write_text(after, encoding="utf-8")
    print(f"{formula}: {'updated to' if after != before else 'already at'} {args.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
