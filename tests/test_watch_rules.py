"""The weekly rule watcher (scripts/watch_rules.py), without the network."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import watch_rules
from watch_rules import (
    Result,
    compare,
    fetch_url,
    load_fingerprints,
    snapshot_path,
    sources,
    text_of,
)


def test_watches_every_link_in_the_rule_data() -> None:
    cited = sources()
    for name in ("rules.toml", "fixes.toml", "checklist.toml"):
        text = (watch_rules.KNOWLEDGE / name).read_text(encoding="utf-8")
        assert set(re.findall(r'"(https://[^"]+)"', text)) <= set(cited), name
    guidelines = cited["https://developer.apple.com/app-store/review/guidelines/"]
    assert "checklist: appstore-login-services" in guidelines
    assert "rules: ios.sdk" in cited["https://developer.apple.com/support/upcoming-requirements/"]


def test_every_watched_page_has_a_fingerprint() -> None:
    """When rule data cites a new page, run scripts/watch_rules.py once to record it."""
    prints = load_fingerprints()
    assert not [url for url in sources() if url not in prints]
    assert not [url for url in prints if url not in sources()]


def test_no_page_text_is_committed() -> None:
    """Only fingerprints are kept in the repository; the pages belong to their publishers."""
    assert not (watch_rules.ROOT / ".github" / "rule-sources").exists()
    assert all(len(h) == 64 for h in load_fingerprints().values())


def test_reads_pages_where_their_content_is() -> None:
    apple = "https://developer.apple.com/documentation/technotes/tn3181-x"
    assert (
        fetch_url(apple)
        == "https://developer.apple.com/tutorials/data/documentation/technotes/tn3181-x.json"
    )
    github = "https://github.com/o/r/blob/main/CHANGES.md"
    assert fetch_url(github) == "https://raw.githubusercontent.com/o/r/main/CHANGES.md"
    assert fetch_url("https://example.com/a#part") == "https://example.com/a"


def test_page_text_ignores_markup_scripts_and_navigation() -> None:
    page = b"""<html><head><script>var token = "abc123";</script></head><body>
    <nav>Home</nav><main><h1>Target API</h1><p>Apps must   target
    API 36.</p><footer>Last built 10:42</footer></main></body></html>"""
    assert text_of("https://x", page, "text/html") == "Target API\nApps must target API 36.\n"


def test_a_fragment_keeps_only_its_section() -> None:
    page = b"""<main><h3 id="a">a</h3><p>first</p><h3 id="b">b</h3><p>second</p>
    <h3 id="c">c</h3><p>third</p></main>"""
    assert text_of("https://x#b", page, "text/html") == "b\nsecond\n"


def test_apple_json_skips_references_and_keeps_content() -> None:
    doc = b"""{"metadata": {"title": "TN3181"}, "abstract": [{"type": "text", "text": "Fix it."}],
      "primaryContentSections": [{"content": [{"type": "paragraph",
        "inlineContent": [{"type": "text", "text": "Use a Boolean."}]}]}],
      "references": {"x": {"title": "Changes with every linked page"}}}"""
    assert text_of("https://x", doc, "application/json") == "TN3181\nFix it.\nUse a Boolean.\n"


@pytest.fixture
def local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(watch_rules, "SNAPSHOTS", tmp_path / "copies")
    monkeypatch.setattr(watch_rules, "FINGERPRINTS", tmp_path / "rule-sources.json")
    return tmp_path


def test_a_changed_page_is_recorded_and_reported_with_a_diff(local: Path) -> None:
    url = "https://example.com/rules"
    result = Result()
    compare(url, "Target API 36.\n", result)
    assert result.new == [url] and not result.needs_attention
    compare(url, "Target API 36.\n", Result())  # unchanged: nothing to report
    compare(url, "Target API 37.\n", result)
    ((changed, diff),) = result.changed
    assert changed == url and "-Target API 36." in diff and "+Target API 37." in diff
    assert snapshot_path(url).read_text(encoding="utf-8") == "Target API 37.\n"
    assert load_fingerprints()[url] == watch_rules.fingerprint("Target API 37.\n")
    report = watch_rules.report(result, {url: ["rules: android.target_api"]})
    assert "rules: android.target_api" in report and "+Target API 37." in report


def test_a_change_without_the_earlier_text_is_still_reported(local: Path) -> None:
    url = "https://example.com/rules"
    compare(url, "Target API 36.\n", Result())
    snapshot_path(url).unlink()  # the Actions cache expired
    result = Result()
    compare(url, "Target API 37.\n", result)
    ((changed, diff),) = result.changed
    assert changed == url and "No copy of the earlier text" in diff


def test_a_long_report_fits_a_pull_request() -> None:
    long = "```diff\n" + "+line\n" * 30_000 + "```\n"
    shortened = watch_rules.fit(long)
    assert len(shortened) < 65_536 and shortened.count("```") % 2 == 0
    assert watch_rules.fit("short") == "short"


def test_a_page_that_disappeared_needs_attention() -> None:
    result = Result(gone=[("https://example.com/rules", "HTTP 404")])
    assert result.needs_attention
    report = watch_rules.report(result, {"https://example.com/rules": ["rules: x"]})
    assert "no longer exist" in report and "HTTP 404" in report
