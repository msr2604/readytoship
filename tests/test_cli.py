"""End to end through the command line, including the learning loop."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import apk, manifest
from ios_helpers import app_files, info, macho, write_ipa
from storeready.cli import main


def _out(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out


def test_android_check_exit_codes_and_formats(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    old = apk(tmp_path / "old.apk", manifest("limits"))
    assert main(["check", str(good), "--as-of", "2026-12-01"]) == 0
    assert main(["check", str(old), "--as-of", "2026-12-01"]) == 1  # target 35 is refused
    assert main(["check", str(old), "--only", "large-screens", "--fail-on", "breaks"]) == 1
    assert main(["check", "--only", "large-screens,target-api", str(old)]) == 1
    assert main(["check", str(old), "--only", "large-screens"]) == 0
    _out(capsys)
    assert main(["check", str(good), "--format", "sarif"]) == 0
    assert json.loads(_out(capsys))["version"] == "2.1.0"
    assert main(["check", str(good), "--only", "nope"]) == 2
    assert main(["check", str(tmp_path / "missing.apk")]) == 2
    assert main(["check", str(good), str(tmp_path / "x.ipa")]) == 2


def test_baseline_makes_ci_fail_only_on_new_findings(tmp_path: Path) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    base = tmp_path / "baseline.json"
    assert main(["check", str(old), "--write-baseline", str(base)]) == 1
    assert main(["check", str(old), "--baseline", str(base)]) == 0


def _ipa(tmp_path: Path, name: str, bundle_id: str, *symbols: str) -> Path:
    plist = info(CFBundleIdentifier=bundle_id)
    return write_ipa(tmp_path / name, app_files(plist, {"Example": macho(list(symbols))}))


def test_learning_loop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Feedback hides a finding for that app; store emails confirm others; exports stay
    anonymous."""
    ipa = _ipa(
        tmp_path,
        "app.ipa",
        "com.example.app",
        "_OBJC_CLASS_$_AVCapturePhotoOutput",
        "_NSFileCreationDate",
    )
    assert main(["check", str(ipa), "--json"]) == 1
    findings = {f["check"]: f for f in json.loads(_out(capsys))["findings"]}
    privacy = findings["privacy-manifest"]

    assert main(["feedback", privacy["id"], "wrong"]) == 0
    assert "hidden for this app" in _out(capsys)
    assert main(["check", str(ipa), "--json"]) == 1  # the camera finding still blocks
    doc = json.loads(_out(capsys))
    assert privacy["id"] in {f["id"] for f in doc["suppressed"]}

    email = tmp_path / "email.txt"
    email.write_text(
        "ITMS-90683: Missing purpose string in Info.plist - ... should contain a "
        "NSCameraUsageDescription key ..."
    )
    assert main(["learn", "email", str(email), "--app", "com.example.app"]) == 0
    assert "Confirmed 1 finding(s) (1 new)" in _out(capsys)
    assert main(["learn", "email", str(email), "--app", "com.example.app"]) == 0
    assert "(0 new)" in _out(capsys)  # reading the same email twice counts once

    assert main(["learn", "status"]) == 0
    status = _out(capsys)
    assert "usage-descriptions/symbol" in status
    assert "privacy-manifest:undeclared/symbol" in status

    out = tmp_path / "share.json"
    assert main(["learn", "export", "-o", str(out)]) == 0
    text_ = out.read_text()
    assert "com.example" not in text_ and "Example" not in text_
    assert json.loads(text_)["signals"]["usage-descriptions/symbol"] == {"right": 1, "wrong": 0}


def test_feedback_needs_the_app_when_an_id_is_shared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _ipa(tmp_path, "one.ipa", "com.one", "_NSFileCreationDate")
    two = _ipa(tmp_path, "two.ipa", "com.two", "_NSFileCreationDate")
    assert main(["check", str(one), "--json"]) == 1
    finding_id = json.loads(_out(capsys))["findings"][0]["id"]
    assert main(["check", str(two)]) == 1
    _out(capsys)
    assert main(["feedback", finding_id, "wrong"]) == 2  # ambiguous: refused
    assert main(["feedback", finding_id, "wrong", "--app", "com.one"]) == 0
    assert "in com.one" in _out(capsys)


def test_accepted_counts_claimed_refusals_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ipa = _ipa(tmp_path, "app.ipa", "com.example.app", "_NSFileCreationDate")
    assert main(["check", str(ipa)]) == 1
    _out(capsys)
    assert main(["learn", "accepted", "--app", "com.example.app"]) == 0
    assert "Recorded 1 finding" in _out(capsys)
    assert main(["learn", "accepted", "--app", "com.example.app"]) == 0
    assert "Recorded 0 finding" in _out(capsys)
    assert main(["learn", "accepted", "--app", "com.example.app", "--platform", "android"]) == 2


def test_ci_results_do_not_depend_on_local_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ipa = _ipa(tmp_path, "app.ipa", "com.example.app", "_NSFileCreationDate")
    assert main(["check", str(ipa), "--json"]) == 1
    finding_id = json.loads(_out(capsys))["findings"][0]["id"]
    assert main(["feedback", finding_id, "wrong"]) == 0
    assert main(["check", str(ipa)]) == 0  # locally, the dismissed finding is hidden
    monkeypatch.setenv("CI", "true")
    assert main(["check", str(ipa)]) == 1  # in CI, it is not


def test_unwritable_ledger_only_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("a file where the ledger folder should be")
    monkeypatch.setenv("STOREREADY_HOME", str(blocker))
    good = apk(tmp_path / "good.apk", manifest("optout"))
    assert main(["check", str(good)]) == 0
    captured = capsys.readouterr()
    assert "com.example.optout" in captured.out and "warning" in captured.err


def test_baseline_for_another_app_is_refused(tmp_path: Path) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    other = apk(tmp_path / "other.apk", manifest("optout"))
    base = tmp_path / "baseline.json"
    main(["check", str(old), "--write-baseline", str(base)])
    assert main(["check", str(other), "--baseline", str(base)]) == 2


def test_no_learn_records_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    assert main(["check", str(good), "--no-learn"]) == 0
    _out(capsys)
    assert main(["learn", "status"]) == 0
    assert "0 runs" in _out(capsys)


def test_listings(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checks"]) == 0 and "privacy-reasons" in _out(capsys)
    assert main(["rules", "--as-of", "2027-06-01"]) == 0 and "STALE" in _out(capsys)


def test_runs_as_module(tmp_path: Path) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    result = subprocess.run(
        [sys.executable, "-m", "storeready", "check", str(good), "--no-learn"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "com.example.optout" in result.stdout
