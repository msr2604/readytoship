from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import Lib, apk, elf, manifest
from readytoship import advice
from readytoship.android import SUPPORT as ANDROID
from readytoship.core import (
    SUPPRESSED,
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
from readytoship.report import baseline, data, policy, sarif, text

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
    rn = "lib/arm64-v8a/libreactnative.so"
    load = (Evidence("elf", "LOAD segment aligned to 4096 bytes, need 16384", rn),)
    fixed = enrich(Finding("16kb-pages", Level.DUE, rn, "t", evidence=load))
    assert fixed.owner == "sdk:React Native" and "0.77" in fixed.fix
    # A library stored at an unaligned zip offset is a packaging problem, not the SDK's.
    zip_only = (Evidence("zip", "data offset 1234 is not 16384-aligned", rn),)
    assert enrich(Finding("16kb-pages", Level.DUE, rn, "t", evidence=zip_only)).owner == "app"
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


def test_conscrypt_relro_finding_gets_the_upgrade_fix() -> None:
    # Conscrypt 2.5.3 is aligned but its GNU_RELRO layout fails; 2.6.0 fixed it
    # (google/conscrypt#1558).
    lib = "lib/arm64-v8a/libconscrypt_jni.so"
    relro = (Evidence("elf", "GNU_RELRO ends at 0x203000, not a multiple of 0x4000"),)
    found = advice.advisor([])(Finding("16kb-pages", Level.DUE, lib, "t", evidence=relro))
    assert found.owner == "sdk:Conscrypt" and "2.6.0" in found.fix


def test_measured_16kb_fixes_name_the_owner_and_release() -> None:
    enrich = advice.advisor([])
    cases = {
        "libimage_processing_util_jni.so": ("sdk:CameraX", "1.4.0"),
        "libsqlcipher.so": ("sdk:SQLCipher", "sqlcipher-android 4.6.1"),
        "libgdx.so": ("sdk:libGDX", "1.13.0"),
        "libgojni.so": ("ndk", "NDK r28+"),
    }
    for name, (owner, version) in cases.items():
        lib = f"lib/arm64-v8a/{name}"
        load = (Evidence("elf", "LOAD segment aligned to 4096 bytes, need 16384", lib),)
        found = enrich(Finding("16kb-pages", Level.DUE, lib, "t", evidence=load))
        assert found.owner == owner and version in found.fix, name
        # The same file at an unaligned zip offset is the app's packaging, not the library's.
        offset = (Evidence("zip", "data offset 1234 is not 16384-aligned", lib),)
        assert enrich(Finding("16kb-pages", Level.DUE, lib, "t", evidence=offset)).owner == "app"
    jna = "lib/x86_64/libjnidispatch.so"
    relro = (Evidence("elf", "GNU_RELRO ends at 0x203000, not a multiple of 0x4000"),)
    assert "5.17.0" in enrich(Finding("16kb-pages", Level.DUE, jna, "t", evidence=relro)).fix


def test_play_study_16kb_fixes_name_the_owner_and_release() -> None:
    enrich = advice.advisor([])
    load = "LOAD segment aligned to 4096 bytes, need 16384"
    relro = "GNU_RELRO ends at 0x203000, not a multiple of 0x4000, and other data is mapped"
    cases = {
        ("libfabricjni.so", load): ("sdk:React Native", "0.77"),
        ("librrc_view.so", load): ("sdk:React Native", "0.77"),
        ("libhermes_executor.so", load): ("sdk:React Native", "0.77"),
        ("libsqlcipher.so", relro): ("sdk:SQLCipher", "sqlcipher-android 4.19.1"),
        ("libstlport_shared.so", relro): ("ndk", "NDK r28+"),
        ("libgnustl_shared.so", load): ("ndk", "NDK r28+"),
        ("libbarhopper_v3.so", load): ("sdk:ML Kit", "barcode-scanning to 17.3.0"),
        ("libopencv_java4.so", load): ("sdk:OpenCV", "4.11.0"),
    }
    for (name, detail), (owner, version) in cases.items():
        lib = f"lib/arm64-v8a/{name}"
        found = enrich(
            Finding("16kb-pages", Level.DUE, lib, "t", evidence=(Evidence("elf", detail, lib),))
        )
        assert found.owner == owner and version in found.fix, name
    # A library with both problems gets the LOAD advice, which names the first aligned release.
    both = (Evidence("elf", load), Evidence("elf", relro))
    sqlcipher = enrich(
        Finding("16kb-pages", Level.DUE, "lib/arm64-v8a/libsqlcipher.so", "t", evidence=both)
    )
    assert "4.6.1" in sqlcipher.fix


def test_every_known_fix_cites_a_source() -> None:
    for fix in advice.load_fixes():
        assert fix.source.startswith("https://"), fix


# --- Reports --------------------------------------------------------------------------


def test_text_report_starts_with_the_verdict_and_goes_worst_first(tmp_path: Path, ctx: Ctx) -> None:
    out = text.render(_report(tmp_path, ctx, (advice.advisor([]),)), ["Flutter"], verbose=True)
    lines = out.splitlines()
    assert lines[0].startswith("NOT READY: 1 blocker to fix before you upload. Also ")
    assert lines[2] == "Built with Flutter"
    headings = [line.split(":")[0] for line in lines if line and line[0] != " "][3:]
    order = ["BLOCKER", "NOT CHECKED", "DUE", "BREAKS", "NOTE", "PASSED"]
    assert headings == [h for h in order if h in headings]
    assert "  Targets API 35; Google Play needs API 36.  [target-api]" in lines
    assert "Fix [ndk]" in out and "id: 16kb-pages:" in out


def test_text_report_explains_shared_problems_once(tmp_path: Path, ctx: Ctx) -> None:
    out = text.render(_report(tmp_path, ctx))
    # limits.apk has four limited activities with the same explanation and fix
    assert out.count("Fix: Make this screen work") == 1
    assert "For all 4:" in out


def test_json_and_sarif(tmp_path: Path, ctx: Ctx) -> None:
    report = _report(tmp_path, ctx)
    doc = json.loads(data.render(report, ["Flutter"]))
    assert doc["app"]["id"] == "com.example.limits" and doc["app"]["frameworks"] == ["Flutter"]
    assert {f["check"] for f in doc["findings"]} >= {"target-api", "16kb-pages"}
    log = json.loads(sarif.render(report))
    run_ = log["runs"][0]
    assert log["version"] == "2.1.0"
    assert {r["id"] for r in run_["tool"]["driver"]["rules"]} == {c.info.id for c in ANDROID.checks}
    assert all(r["partialFingerprints"]["readytoship/v1"] for r in run_["results"])
    assert {r["level"] for r in run_["results"]} <= {"error", "warning", "note"}


def test_baseline_round_trip(tmp_path: Path, ctx: Ctx) -> None:
    first = _report(tmp_path, ctx)
    path = tmp_path / "baseline.json"
    assert baseline.write(first, path) == sum(1 for f in first.findings if f.level > 0)
    app_id, accepted = baseline.load(path)
    assert app_id == "android:com.example.limits"
    again = _report(tmp_path, ctx, (baseline.suppressor(accepted),))
    assert not [f for f in again.findings if f.level > 0]
    assert len(again.suppressed) == len([f for f in first.findings if f.level > 0])
    with pytest.raises(UsageError):
        baseline.load(tmp_path / "missing.json")


def test_baseline_shows_a_finding_again_once_it_gets_worse() -> None:
    due = Finding("16kb-pages", Level.DUE, "lib/arm64-v8a/libold.so", "t")
    hide = baseline.suppressor({due.id: Level.DUE})
    assert SUPPRESSED in hide(due).tags
    assert SUPPRESSED not in hide(due.with_(level=Level.BLOCKER)).tags


def test_sarif_levels_and_uris(tmp_path: Path, ctx: Ctx) -> None:
    assert sarif._LEVEL[Level.DUE] == "warning"  # not refused yet
    assert sarif._uri(Path("my app/a b.apk")) == "my%20app/a%20b.apk"


def test_exit_codes(tmp_path: Path, ctx: Ctx) -> None:
    report = _report(tmp_path, ctx)
    assert policy.exit_code(report) == policy.FAILED
    clean = _report(tmp_path, ctx, (lambda f: f.with_(level=Level.NOTE),))
    assert policy.exit_code(clean) == policy.OK
    assert policy.exit_code(clean, Level.NOTE) == policy.FAILED


class _Boom:
    from readytoship.core import CheckInfo, Platform

    info = CheckInfo("boom", Platform.ANDROID, "Always fails", ())

    def run(self, app: object, ctx: Context) -> list[Finding]:
        raise RuntimeError("kaput")


def test_failed_check_is_an_error_everywhere(tmp_path: Path, ctx: Ctx) -> None:
    app = ANDROID.load([apk(tmp_path / "a.apk", manifest("optout"))])
    report = run(app, [*ANDROID.checks, _Boom()], ctx())
    rendered = text.render(report)
    assert rendered.startswith("INCOMPLETE: 1 check failed") and "FAILED: boom: " in rendered
    assert "boom" not in rendered.split("PASSED:")[1]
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
