"""Watches the official pages readytoship's rules come from, and reports the ones that changed.

    python scripts/watch_rules.py [--report report.md]

Every link in the rule data (knowledge/rules.toml, fixes.toml and checklist.toml) is fetched,
reduced to its readable text, and compared with the fingerprint (SHA-256) recorded in
.github/rule-sources.json the last time. Changed pages are listed in the report, with a diff
when the text from the last run is in the local copy folder (.rule-sources/, or
$RULE_SOURCES_CACHE). The repository keeps only fingerprints, never the pages themselves; the
weekly workflow .github/workflows/rule-watch.yml keeps the copies in its Actions cache, runs
this, and opens a pull request with the new fingerprints and the report.

This is maintainer tooling: readytoship itself never connects to the network.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import http.client
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "src" / "readytoship" / "knowledge"
FINGERPRINTS = ROOT / ".github" / "rule-sources.json"
# The page text from the last run, for diffs. Not committed: the pages belong to their publishers.
SNAPSHOTS = Path(os.environ.get("RULE_SOURCES_CACHE") or ROOT / ".rule-sources")
USER_AGENT = "readytoship-rule-watch (+https://github.com/msr2604/readytoship)"
DIFF_LINES = 80  # per page in the report; the saved snapshot has the rest


# --- Which pages, and what uses them -----------------------------------------------------


def sources() -> dict[str, list[str]]:
    """Every https link in the rule data, with the places that cite it
    ("rules: ios.sdk", "fixes: 16kb-pages */libflutter.so")."""
    found: dict[str, list[str]] = {}
    rules = tomllib.loads((KNOWLEDGE / "rules.toml").read_text(encoding="utf-8"))
    for path, url in _links(rules):
        found.setdefault(url, []).append(f"rules: {path}")
    fixes = tomllib.loads((KNOWLEDGE / "fixes.toml").read_text(encoding="utf-8"))
    for fix in fixes.get("fix", []):
        url = fix.get("source", "")
        if url.startswith("https://"):
            what = fix.get("subject_glob") or fix.get("framework") or ""
            found.setdefault(url, []).append(f"fixes: {fix['check']} {what}".rstrip())
    checklist = tomllib.loads((KNOWLEDGE / "checklist.toml").read_text(encoding="utf-8"))
    for item in checklist.get("item", []):
        for _, url in _links(item):
            found.setdefault(url, []).append(f"checklist: {item['id']}")
    return dict(sorted(found.items()))


def _links(table: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, str]]:
    for key, value in table.items():
        if isinstance(value, Mapping):
            yield from _links(value, f"{prefix}{key}.")
        elif isinstance(value, list):  # arrays of tables, such as play_permissions.restricted
            for item in value:
                if isinstance(item, Mapping):
                    yield from _links(item, f"{prefix}{key}.")
        elif isinstance(value, str) and value.startswith("https://"):
            yield prefix.rstrip("."), value


# --- Fetching a page as stable text ------------------------------------------------------


def fetch_url(url: str) -> str:
    """Where to fetch a page's content. Apple's documentation pages are built in the browser
    from JSON, so read the JSON; GitHub file pages are read raw."""
    parts = urlsplit(url)
    if parts.netloc == "developer.apple.com" and parts.path.startswith("/documentation/"):
        return f"https://developer.apple.com/tutorials/data{parts.path.rstrip('/')}.json"
    if parts.netloc == "github.com" and "/blob/" in parts.path:
        return "https://raw.githubusercontent.com" + parts.path.replace("/blob/", "/", 1)
    return url.split("#", 1)[0]


def text_of(url: str, body: bytes, content_type: str) -> str:
    """The readable text of a page, one paragraph per line, without markup, scripts or
    navigation, so a new stylesheet or session token isn't reported as a change."""
    raw = body.decode("utf-8", errors="replace")
    if "json" in content_type:
        return _normal("\n".join(_json_text(json.loads(raw))))
    if "html" not in content_type:
        return _normal(raw)
    fragment = urlsplit(url).fragment
    parser = _Text(fragment)
    parser.feed(raw)
    parser.close()
    if fragment and not parser.found_fragment:
        raise ValueError(f"the page has no element with id {fragment!r}")
    return _normal("".join(parser.chunks))


def _json_text(data: Any) -> Iterator[str]:
    """Apple's documentation JSON: the title, abstract and content, without the sidebar
    references and metadata (which change whenever any linked page changes)."""
    if isinstance(data, dict):
        for key in ("metadata", "abstract", "primaryContentSections", "sections"):
            if key in data:
                yield from _strings(data[key])


def _strings(data: Any) -> Iterator[str]:
    if isinstance(data, dict):
        if isinstance(data.get("text"), str):
            yield data["text"]
        if isinstance(data.get("title"), str):
            yield data["title"]
        code = data.get("code")
        if isinstance(code, str):  # inline code, such as an Info.plist key name
            yield code
        elif isinstance(code, list):  # a code listing
            yield from (c for c in code if isinstance(c, str))
        if data.get("kind") == "possibleValues":  # their names, such as privacy reason codes
            yield from (v["name"] for v in data.get("values", []) if "name" in v)
        for key, value in data.items():
            if key not in ("text", "title", "code", "identifier", "url", "type"):
                yield from _strings(value)
    elif isinstance(data, list):
        for item in data:
            yield from _strings(item)


_SKIP = {"script", "style", "noscript", "nav", "header", "footer", "svg", "template", "aside"}
_BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "pre", "dt", "dd", "br", "div"}
_VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "area", "col", "embed"}


class _Text(HTMLParser):
    """Text of <main> (or <article>, or the whole body). With a fragment, only the element
    with that id; when it is a heading, the section it starts, up to the next heading of the
    same or a higher rank."""

    def __init__(self, fragment: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.fragment = fragment
        self.chunks: list[str] = []
        self._skip = 0
        self._open: list[str] = []
        self._main: int | None = None  # depth of <main>/<article>, once inside
        self._in_section = not fragment
        self._section_depth: int | None = None  # nesting depth of the element with the id
        self._section_rank = 0  # 1-6 when that element is a heading
        self.found_fragment = False
        self._seen_main = False
        self._before_main: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.fragment:
            rank = int(tag[1]) if re.fullmatch(r"h[1-6]", tag) else 0
            if not self.found_fragment and dict(attrs).get("id") == self.fragment:
                self._in_section = self.found_fragment = True
                self._section_rank = rank
                self._section_depth = None if rank else len(self._open)
            elif self._in_section and self._section_rank and rank and rank <= self._section_rank:
                self._in_section = False  # the next heading of the same or a higher rank
        if tag in _VOID:
            if tag == "br":
                self._add("\n")
            return
        self._open.append(tag)
        if tag in _SKIP:
            self._skip += 1
        if tag in ("main", "article") and self._main is None:
            self._main, self._seen_main = len(self._open), True
        if tag in _BLOCK:
            self._add("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or tag not in self._open:
            return
        while self._open:
            top = self._open.pop()
            if top in _SKIP:
                self._skip -= 1
            if self._main is not None and len(self._open) < self._main:
                self._main = None
            if self._section_depth is not None and len(self._open) <= self._section_depth:
                self._in_section, self._section_depth = False, None  # the element closed
            if top == tag:
                break
        if tag in _BLOCK:
            self._add("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and self._in_section:
            # Source line breaks are spaces, except in preformatted text.
            self._add(data if "pre" in self._open else data.replace("\n", " "))

    def _add(self, text: str) -> None:
        (self.chunks if self._main is not None else self._before_main).append(text)

    def close(self) -> None:
        super().close()
        if not self._seen_main:  # no <main> or <article>: use everything
            self.chunks = self._before_main


# The last line of Google's developer pages. It moves when nothing else does.
_PAGE_DATE = re.compile(r"Last updated \d{4}-\d{2}-\d{2} UTC\.")


def _normal(text: str) -> str:
    """One paragraph per line, spaces collapsed, no blank lines and no page date."""
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    text = "\n".join(line for line in lines if line and not _PAGE_DATE.fullmatch(line))
    if not text:
        raise ValueError("no text found on the page")
    return text + "\n"


# --- Comparing with the last run ---------------------------------------------------------


@dataclass
class Result:
    changed: list[tuple[str, str]] = field(default_factory=list)  # (url, diff)
    new: list[str] = field(default_factory=list)
    gone: list[tuple[str, str]] = field(default_factory=list)  # (url, error): 404 or 410
    failed: list[tuple[str, str]] = field(default_factory=list)  # (url, error): try again later

    @property
    def needs_attention(self) -> bool:
        return bool(self.changed or self.gone or self.failed)


def snapshot_path(url: str) -> Path:
    """The copy of a page as last reviewed: the text the recorded fingerprint is of."""
    name = re.sub(r"[^A-Za-z0-9]+", "-", url.removeprefix("https://")).strip("-").lower()
    return SNAPSHOTS / f"{name[:150]}.txt"


def latest_path(url: str) -> Path:
    """The copy of a page that changed, until its new fingerprint is merged."""
    return snapshot_path(url).with_suffix(".latest.txt")


def fetch(url: str, attempts: int = 3) -> str:
    target = fetch_url(url)
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                content_type = response.headers.get("Content-Type", "")
                return text_of(url, response.read(), content_type)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410) or attempt == attempts - 1:
                raise
        except (urllib.error.URLError, OSError, http.client.HTTPException):
            # URLError and TimeoutError are OSErrors; a dropped connection while reading the
            # response is RemoteDisconnected, IncompleteRead or another HTTPException.
            if attempt == attempts - 1:
                raise
        time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_fingerprints() -> dict[str, str]:
    if not FINGERPRINTS.exists():
        return {}
    data: dict[str, str] = json.loads(FINGERPRINTS.read_text(encoding="utf-8"))
    return data


def save_fingerprints(prints: Mapping[str, str]) -> None:
    text = json.dumps(dict(sorted(prints.items())), indent=1) + "\n"
    FINGERPRINTS.write_text(text, encoding="utf-8")


def _copy_of(url: str, recorded: str) -> str | None:
    """The saved text with the recorded fingerprint. It is the reviewed copy while a pull
    request is open, however many weekly runs that takes, and the latest one once merged."""
    for path in (snapshot_path(url), latest_path(url)):
        if path.exists():
            text = _normal(path.read_text(encoding="utf-8"))
            if fingerprint(text) == recorded:
                return text
    return None


def compare(url: str, text: str, result: Result) -> None:
    if not text.strip():  # never replace a recorded page with nothing
        result.failed.append((url, "no text found on the page"))
        return
    prints = load_fingerprints()
    new = fingerprint(text)
    old = prints.get(url)
    before = None
    if old is None:
        result.new.append(url)
    elif old != new:
        before = _copy_of(url, old)
        if before is not None:
            diff = "\n".join(
                difflib.unified_diff(
                    before.splitlines(), text.splitlines(), "before", "now", n=1, lineterm=""
                )
            )
        else:
            diff = "(No copy of the earlier text to compare with; read the page.)"
        result.changed.append((url, diff))
    reviewed, latest = snapshot_path(url), latest_path(url)
    reviewed.parent.mkdir(parents=True, exist_ok=True)
    if before is None:
        reviewed.write_text(text, encoding="utf-8")
        latest.unlink(missing_ok=True)
    else:  # next week's run still has to compare with the reviewed text
        reviewed.write_text(before, encoding="utf-8")
        latest.write_text(text, encoding="utf-8")
    if old != new:
        prints[url] = new
        save_fingerprints(prints)


def report(result: Result, cited: Mapping[str, list[str]]) -> str:
    if result.changed or result.gone:
        lead = "Pages that readytoship's rule data cites have changed since the last check."
    else:
        lead = "No cited page changed, but some could not be fetched; see below."
    out = [lead, ""]
    if result.gone:
        out += ["## Pages that no longer exist", ""]
        out += [f"- {url} ({error}), used by {', '.join(cited[url])}" for url, error in result.gone]
        out.append("")
    for url, diff in result.changed:
        lines = diff.splitlines()
        shown = "\n".join(lines[:DIFF_LINES])
        more = f"\n... {len(lines) - DIFF_LINES} more lines" if len(lines) > DIFF_LINES else ""
        out += [f"## {url}", "", f"Used by: {', '.join(cited[url])}", "", "```diff"]
        out += [shown.replace("```", "'''") + more, "```", ""]
    if result.failed:
        out += ["## Pages that could not be fetched", ""]
        out += ["Their fingerprints were kept; they will be tried again next week.", ""]
        out += [
            f"- {url}: {error}, used by {', '.join(cited.get(url, ['?']))}"
            for url, error in result.failed
        ]
        out.append("")
    out += [
        "Before merging: read each change, update the rule data and checks on this branch if a",
        "rule moved, and set `checked` to today in every rules.toml section whose source you",
        "re-read. If nothing in the rules changed, merging just records the new fingerprints.",
        "GitHub holds CI on pull requests opened by Actions until a maintainer clicks",
        '"Approve and run workflows" on this pull request; the checks must pass to merge. See',
        "[CONTRIBUTING.md](https://github.com/msr2604/readytoship/blob/main/CONTRIBUTING.md).",
    ]
    return "\n".join(out) + "\n"


def fit(text: str, limit: int = 60_000) -> str:
    """Keep the report under GitHub's 65,536-character limit for a pull request body."""
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit("\n", 1)[0]
    if cut.count("```") % 2:  # don't leave a code block open
        cut += "\n```"
    return cut + "\n\n(Report shortened; read the pages themselves for the rest.)\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, help="write a Markdown report here on changes")
    args = parser.parse_args(argv)

    cited = sources()
    result = Result()
    for url in cited:
        try:
            compare(url, fetch(url), result)
        except urllib.error.HTTPError as e:
            (result.gone if e.code in (404, 410) else result.failed).append((url, f"HTTP {e.code}"))
        except (OSError, http.client.HTTPException, ValueError) as e:
            result.failed.append((url, f"{type(e).__name__}: {e}"))
    # Pages no longer cited: drop their fingerprints and copies.
    prints = load_fingerprints()
    if set(prints) - set(cited):
        save_fingerprints({url: h for url, h in prints.items() if url in cited})
    keep = {path(url) for url in cited for path in (snapshot_path, latest_path)}
    for path in SNAPSHOTS.glob("*.txt"):
        if path not in keep:
            path.unlink()

    print(
        f"{len(cited)} pages: {len(result.changed)} changed, {len(result.new)} new, "
        f"{len(result.gone)} gone, {len(result.failed)} failed"
    )
    for url, error in result.failed:
        print(f"  failed: {url}: {error}", file=sys.stderr)
    # Only a changed or gone page needs a pull request; failures fail the job (exit 1).
    if (result.changed or result.gone) and args.report:
        args.report.write_text(fit(report(result, cited)), encoding="utf-8")
    # A page that couldn't be read wasn't compared: don't let the run look clean.
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
