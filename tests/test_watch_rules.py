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
    latest_path,
    load_fingerprints,
    save_fingerprints,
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


def test_apple_json_keeps_the_names_of_possible_values() -> None:
    """The approved privacy reason codes are only in the names."""
    doc = b"""{"primaryContentSections": [{"kind": "possibleValues", "values": [
      {"name": "CA92.1", "content": [{"type": "text", "text": "Declare this reason."}]}]}]}"""
    assert text_of("https://x", doc, "application/json") == "CA92.1\nDeclare this reason.\n"


def test_the_page_with_the_privacy_reason_codes_is_watched() -> None:
    [url] = [u for u in sources() if u.endswith("/nsprivacyaccessedapitypereasons")]
    assert sources()[url] == ["rules: ios.privacy"]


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
    assert snapshot_path(url).read_text(encoding="utf-8") == "Target API 36.\n"
    assert latest_path(url).read_text(encoding="utf-8") == "Target API 37.\n"
    assert load_fingerprints()[url] == watch_rules.fingerprint("Target API 37.\n")
    report = watch_rules.report(result, {url: ["rules: android.target_api"]})
    assert "rules: android.target_api" in report and "+Target API 37." in report


def test_an_open_pull_request_keeps_its_comparisons(local: Path) -> None:
    """Each weekly run starts from main, whose fingerprints are the old ones until the pull
    request is merged. The second run used to find only last week's text, not main's."""
    url = "https://example.com/rules"
    compare(url, "Due in August.\n", Result())
    main = load_fingerprints()
    for now in ("Due in May.\n", "Due in May.\n", "Due in April.\n"):  # three weeks, still open
        save_fingerprints(main)
        result = Result()
        compare(url, now, result)
        ((_, diff),) = result.changed
        assert "-Due in August." in diff and f"+{now.strip()}" in diff

    result = Result()  # merged: main now has the fingerprint of the third week
    compare(url, "Due in April.\n", result)
    assert not result.changed and not latest_path(url).exists()
    compare(url, "Due in March.\n", result)
    ((_, diff),) = result.changed
    assert "-Due in April." in diff and "+Due in March." in diff


def test_a_merged_change_is_the_text_to_compare_with_next(local: Path) -> None:
    url = "https://example.com/rules"
    compare(url, "Due in August.\n", Result())
    compare(url, "Due in May.\n", Result())  # merged before the next run
    result = Result()
    compare(url, "Due in April.\n", result)
    ((_, diff),) = result.changed
    assert "-Due in May." in diff and "August" not in diff


def test_a_new_page_date_alone_is_not_a_change(local: Path) -> None:
    url = "https://example.com/rules"
    page = "<main><p>Target API 36.</p><p>Last updated {} UTC.</p></main>"
    result = Result()
    for day in ("2026-11-19", "2026-12-04"):
        compare(url, text_of(url, page.format(day).encode(), "text/html"), result)
    assert not result.changed
    kept = text_of(url, b"<main><p>Last updated 2026-12-04 UTC, with new dates.</p></main>", "")
    assert "with new dates" in kept  # only the line that is nothing but the date is dropped


def test_copies_saved_with_a_page_date_still_compare(local: Path) -> None:
    """The weekly job's cache holds copies saved before page dates were dropped."""
    url = "https://example.com/rules"
    compare(url, "Target API 36.\n", Result())
    snapshot_path(url).write_text(
        "Target API 36.\nLast updated 2026-11-19 UTC.\n", encoding="utf-8"
    )
    result = Result()
    compare(url, "Target API 37.\n", result)
    ((_, diff),) = result.changed
    assert "-Target API 36." in diff and "Last updated" not in diff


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
