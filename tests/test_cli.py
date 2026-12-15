"""End to end through the command line."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from helpers import apk, manifest
from readytoship.cli import PLATFORMS, main
from readytoship.core import STORES, ChecklistError, load_checklist

DAY = ("--as-of", "2026-12-01")  # results must not depend on the day the tests run


def _out(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out


def test_android_check_exit_codes_and_formats(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    old = apk(tmp_path / "old.apk", manifest("limits"))
    assert main(["check", str(good), "--as-of", "2026-12-01"]) == 0
    assert main(["check", str(old), "--as-of", "2026-12-01"]) == 1  # target 35 is refused
    assert main(["check", str(old), *DAY, "--only", "large-screens", "--fail-on", "breaks"]) == 1
    assert main(["check", *DAY, "--only", "large-screens,target-api", str(old)]) == 1
    assert main(["check", str(old), *DAY, "--only", "large-screens"]) == 0
    _out(capsys)
    assert main(["check", str(good), *DAY, "--format", "sarif"]) == 0
    assert json.loads(_out(capsys))["version"] == "2.1.0"
    assert main(["check", str(good), "--only", "nope"]) == 2
    assert main(["check", str(tmp_path / "missing.apk")]) == 2
    assert main(["check", str(good), str(tmp_path / "x.ipa")]) == 2
    assert main(["check", str(good), "--only", "large-screens", "--skip", "large-screens"]) == 2
    with pytest.raises(SystemExit, match="2"):  # argparse rejects it
        main(["check", str(good), "--fail-on", "ok"])
    assert main(["check", str(good), "--write-baseline", str(tmp_path / "no" / "b.json")]) == 2
    corrupt = tmp_path / "corrupt.apk"
    corrupt.write_bytes(good.read_bytes()[:-40])  # central directory cut short
    assert main(["check", str(corrupt)]) == 2


def test_baseline_makes_ci_fail_only_on_new_findings(tmp_path: Path) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    base = tmp_path / "baseline.json"
    assert main(["check", str(old), *DAY, "--write-baseline", str(base)]) == 0  # written: accepted
    assert main(["check", str(old), *DAY, "--baseline", str(base)]) == 0


def test_baseline_for_another_app_is_refused(tmp_path: Path) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    other = apk(tmp_path / "other.apk", manifest("optout"))
    base = tmp_path / "baseline.json"
    main(["check", str(old), "--write-baseline", str(base)])
    assert main(["check", str(other), "--baseline", str(base)]) == 2


def test_readytoship_writes_nothing_it_was_not_asked_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No history, no settings, no network: checking an app leaves the home folder, the
    working folder and the app's own folder as they were."""
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(work)
    good = apk(tmp_path / "good.apk", manifest("optout"))
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    assert main(["check", str(good), *DAY, "--format", "sarif"]) == 0
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def test_a_fully_baselined_check_is_not_shown_as_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    base = tmp_path / "baseline.json"
    main(["check", str(old), *DAY, "--write-baseline", str(base)])
    _out(capsys)
    main(["check", str(old), *DAY, "--baseline", str(base)])
    out = _out(capsys)
    passed = out.split("PASSED:")[1].split("\n\n")[0]
    assert "target-api" not in passed and "target-api 1" in out.split("Hidden by the baseline")[1]
    verdict = " ".join(out.split("\n")[:2])
    assert verdict.startswith(
        "NO NEW BLOCKERS: Nothing new to fix. Part of the app wasn't checked."
    )
    assert "The baseline hides 1 blocker and 5 other findings." in verdict


def test_explain(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["explain", "16kb-pages"]) == 0
    out = _out(capsys)
    assert "16 KB" in out and "https://developer.android.com" in out
    assert main(["explain", "nope"]) == 2


def test_listings(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checks"]) == 0 and "privacy-reasons" in _out(capsys)
    assert main(["rules", "--as-of", "2027-06-01"]) == 0 and "STALE" in _out(capsys)


def test_runs_as_module(tmp_path: Path) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    result = subprocess.run(
        [sys.executable, "-m", "readytoship", "check", str(good), *DAY],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "com.example.optout" in result.stdout


# --- checklist -------------------------------------------------------------------------


def test_checklist_text_groups_items_by_store(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checklist"]) == 0
    out = _out(capsys)
    assert out.index("App Store (") < out.index("Google Play (")
    assert "[ ] Account deletion in the app" in out
    assert "Source: App Review Guideline 4.8" in out
    assert "https://support.google.com/googleplay/android-developer/answer/10787469" in out
    assert "readytoship helps: play-permissions lists" in out


def test_checklist_store_filter(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checklist", "--store", "play"]) == 0
    out = _out(capsys)
    assert "Google Play (" in out and "App Store" not in out
    assert main(["checklist", "--store", "appstore", "--format", "json"]) == 0
    items = json.loads(_out(capsys))["items"]
    assert items and {i["store"] for i in items} == {"appstore"}
    with pytest.raises(SystemExit, match="2"):
        main(["checklist", "--store", "amazon"])


def test_checklist_markdown_is_a_task_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checklist", "--format", "markdown"]) == 0
    out = _out(capsys)
    tasks = [line for line in out.splitlines() if line.startswith("- [ ] ")]
    assert len(tasks) == len(load_checklist())
    assert "### App Store" in out and "### Google Play" in out
    assert all("](https://" in line for line in tasks)  # each item links its source


def test_checklist_json_shape(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checklist", "--format", "json"]) == 0
    doc = json.loads(_out(capsys))
    assert doc["tool"]["name"] == "readytoship"
    keys = {"id", "store", "title", "when", "check", "ref", "source", "checked", "checks", "hint"}
    for item in doc["items"]:
        assert set(item) == keys
        assert item["store"] in STORES
        date.fromisoformat(item["checked"])
        assert isinstance(item["checks"], list)
    assert len({i["id"] for i in doc["items"]}) == len(doc["items"])


def test_every_checklist_item_is_sourced_and_actionable() -> None:
    items = load_checklist()
    assert {i.store for i in items} == set(STORES)
    known = {c.info.id for support in PLATFORMS for c in support.checks}
    hosts = {
        "appstore": ("https://developer.apple.com/",),
        # Google announces some Play rules on its Android site before Play Console Help has them.
        "play": ("https://support.google.com/googleplay/", "https://developer.android.com/"),
    }
    for item in items:
        assert item.source.startswith(hosts[item.store]), item.id  # primary sources only
        assert item.title.strip() and item.ref.strip(), item.id
        assert item.check.strip().endswith("."), item.id
        assert set(item.checks) <= known, item.id
        assert bool(item.checks) == bool(item.hint), item.id  # a hint says what they cover


def test_checklist_rejects_an_item_without_a_source() -> None:
    bad = '[[item]]\nid = "x"\nstore = "play"\ntitle = "t"\ncheck = "c."\nref = "r"\n'
    with pytest.raises(ChecklistError, match="source"):
        load_checklist(bad + "checked = 2026-11-30\n")
    with pytest.raises(ChecklistError, match="store"):
        load_checklist(bad.replace('"play"', '"amazon"') + 'source = "https://x"\n')
