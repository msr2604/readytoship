from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import Lib, apk, elf, manifest
from storeready import advice
from storeready.android import SUPPORT as ANDROID
from storeready.core import (
    Context,
    Evidence,
    Facts,
    Finding,
    Level,
    Platform,
    Report,
    UsageError,
    run,
)
from storeready.report import baseline, data, policy, sarif, text

Ctx = Callable[..., Context]


def _report(tmp_path: Path, ctx: Ctx, enrichers: tuple[object, ...] = ()) -> Report:
    app = ANDROID.load(
        [
            apk(
                tmp_path / "a.apk",
                manifest("limits"),
                (Lib("lib/arm64-v8a/libc++_shared.so", elf([4096])),),
            )
        ]
    )
    return run(app, ANDROID.checks, ctx(), list(enrichers))  # type: ignore[arg-type]


# --- Advice ---------------------------------------------------------------------------


def test_recognises_frameworks() -> None:
    facts = Facts(native_libraries=frozenset({"libflutter.so", "libapp.so"}))
    assert advice.frameworks(Platform.ANDROID, facts) == ["Flutter"]
    ios = Facts(frameworks=frozenset({"hermes", "Flutter"}))
    assert advice.frameworks(Platform.IOS, ios) == ["Flutter", "React Native"]


def test_attaches_known_fix_and_owner() -> None:
    enrich = advice.advisor(["React Native"])
    lib = Finding("16kb-pages", Level.DUE, "lib/arm64-v8a/libreactnative.so", "t")
    fixed = enrich(lib)
    assert fixed.owner == "sdk:React Native" and "0.77" in fixed.fix
    other = enrich(Finding("16kb-pages", Level.DUE, "lib/arm64-v8a/libsqlcipher.so", "t"))
    assert other.owner == "app"
    expo = enrich(
        Finding(
            "large-screens",
            Level.BREAKS,
            "com.x.MainActivity",
            "t",
            evidence=(Evidence("manifest", 'screenOrientation="portrait"'),),
        )
    )
    assert "app.json" in expo.fix
    assert "app.json" not in advice.advisor([])(expo.with_(fix="")).fix  # only for RN apps


def test_every_known_fix_cites_a_source() -> None:
    for fix in advice.load_fixes():
        assert fix.source.startswith("https://"), fix


# --- Reports --------------------------------------------------------------------------


def test_text_report_groups_by_check(tmp_path: Path, ctx: Ctx) -> None:
    out = text.render(_report(tmp_path, ctx, (advice.advisor([]),)), ["Flutter"], verbose=True)
    assert out.splitlines()[1] == "Built with: Flutter"
    assert "[BLOCKER] target-api" in out and "Fix [ndk]" in out and "id: 16kb-pages:" in out


def test_json_and_sarif(tmp_path: Path, ctx: Ctx) -> None:
    report = _report(tmp_path, ctx)
    doc = json.loads(data.render(report, ["Flutter"]))
    assert doc["app"]["id"] == "com.example.limits" and doc["app"]["frameworks"] == ["Flutter"]
    assert {f["check"] for f in doc["findings"]} >= {"target-api", "16kb-pages"}
    log = json.loads(sarif.render(report))
    run_ = log["runs"][0]
    assert log["version"] == "2.1.0"
    assert {r["id"] for r in run_["tool"]["driver"]["rules"]} == {c.info.id for c in ANDROID.checks}
    assert all(r["partialFingerprints"]["storeready/v1"] for r in run_["results"])
    assert {r["level"] for r in run_["results"]} <= {"error", "warning", "note"}


def test_baseline_round_trip(tmp_path: Path, ctx: Ctx) -> None:
    first = _report(tmp_path, ctx)
    path = tmp_path / "baseline.json"
    assert baseline.write(first, path) == sum(1 for f in first.findings if f.level > 0)
    app_id, ids = baseline.load(path)
    assert app_id == "com.example.limits"
    again = _report(tmp_path, ctx, (baseline.suppressor(ids),))
    assert not [f for f in again.findings if f.level > 0]
    assert len(again.suppressed) == len([f for f in first.findings if f.level > 0])
    with pytest.raises(UsageError):
        baseline.load(tmp_path / "missing.json")


def test_exit_codes(tmp_path: Path, ctx: Ctx) -> None:
    report = _report(tmp_path, ctx)
    assert policy.exit_code(report) == policy.FAILED
    clean = _report(tmp_path, ctx, (lambda f: f.with_(level=Level.NOTE),))
    assert policy.exit_code(clean) == policy.OK
    assert policy.exit_code(clean, Level.NOTE) == policy.FAILED


class _Boom:
    from storeready.core import CheckInfo, Platform

    info = CheckInfo("boom", Platform.ANDROID, "Always fails", ())

    def run(self, app: object, ctx: Context) -> list[Finding]:
        raise RuntimeError("kaput")


def test_failed_check_is_an_error_everywhere(tmp_path: Path, ctx: Ctx) -> None:
    app = ANDROID.load([apk(tmp_path / "a.apk", manifest("optout"))])
    report = run(app, [*ANDROID.checks, _Boom()], ctx())
    rendered = text.render(report)
    assert "[ERROR] boom" in rendered and "[OK] boom" not in rendered
    assert policy.exit_code(report) == policy.CHECK_ERROR
    log = json.loads(sarif.render(report))
    assert log["runs"][0]["invocations"][0]["executionSuccessful"] is False


def test_sarif_keeps_suppressed_findings_as_suppressed(tmp_path: Path, ctx: Ctx) -> None:
    first = _report(tmp_path, ctx)
    path = tmp_path / "b.json"
    baseline.write(first, path)
    again = _report(tmp_path, ctx, (baseline.suppressor(baseline.load(path)[1]),))
    results = json.loads(sarif.render(again))["runs"][0]["results"]
    assert results and all(r["suppressions"][0]["justification"] == "baseline" for r in results)
