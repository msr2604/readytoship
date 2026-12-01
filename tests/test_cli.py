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


def test_learning_loop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Feedback suppresses a finding for that app; store emails confirm others."""
    ipa = write_ipa(
        tmp_path / "app.ipa",
        app_files(
            info(),
            {"Example": macho(["_OBJC_CLASS_$_AVCapturePhotoOutput", "_NSFileCreationDate"])},
        ),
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
    assert "Confirmed 1" in _out(capsys)
    assert main(["learn", "status"]) == 0
    status = _out(capsys)
    assert "usage-descriptions/symbol" in status and "privacy-manifest/symbol" in status

    out = tmp_path / "share.json"
    assert main(["learn", "export", "-o", str(out)]) == 0
    shared = json.loads(out.read_text())
    assert "com.example" not in out.read_text()  # nothing that identifies the app
    assert shared["signals"]["usage-descriptions/symbol"] == {"right": 1, "wrong": 0}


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
