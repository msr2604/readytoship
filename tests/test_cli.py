"""End to end through the command line."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import apk, manifest
from readytoship.cli import main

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
    assert main(["check", str(old), *DAY, "--write-baseline", str(base)]) == 1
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
    assert "[BASELINED] target-api:" in out and "[OK] target-api" not in out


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
