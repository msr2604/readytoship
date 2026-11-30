from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from helpers import PAGE, Lib, apk, elf, manifest
from storeready import rules
from storeready.android import apk as apk_mod
from storeready.android import checks
from storeready.android import elf as elf_mod
from storeready.android import manifest as manifest_mod
from storeready.cli import main
from storeready.finding import Finding, Level

RULES = rules.load()
ANDROID = RULES["android"]
BEFORE_16KB = date(2026, 12, 1)
AFTER_16KB = date(2027, 2, 1)


# --- reading the manifest (compiled by the real aapt2) -----------------------------


def test_reads_sdk_levels_and_activities() -> None:
    m = manifest_mod.read(manifest("limits"))
    assert (m.package, m.min_sdk, m.target_sdk, m.split) == ("com.example.limits", 24, 35, None)
    by_name = {a.name: a for a in m.activities}
    assert set(by_name) == {
        f"com.example.limits.{n}" for n in ("Main", "Fixed", "Ratio", "Sensor", "Free")
    }
    main_activity = by_name["com.example.limits.Main"]
    assert main_activity.is_launcher and main_activity.orientation == "portrait"
    assert by_name["com.example.limits.Fixed"].resizeable is False
    ratio = by_name["com.example.limits.Ratio"]
    assert (ratio.min_aspect, ratio.max_aspect) == pytest.approx((1.5, 2.4))
    assert by_name["com.example.limits.Sensor"].orientation == "sensorLandscape"
    assert by_name["com.example.limits.Free"].restrictions == []


def test_reads_opt_out_game_and_split() -> None:
    optout = {a.name.rsplit(".", 1)[1]: a for a in manifest_mod.read(manifest("optout")).activities}
    assert optout["Kept"].opts_out_of_resize and not optout["Lost"].opts_out_of_resize
    assert manifest_mod.read(manifest("game")).is_game
    assert manifest_mod.read(manifest("split")).split == "config.arm64_v8a"


# --- ELF ------------------------------------------------------------------------------


@pytest.mark.parametrize("is_64", [True, False])
def test_reads_load_alignment(is_64: bool) -> None:
    parsed = elf_mod.parse(elf([PAGE, 4096], is_64=is_64))
    assert parsed.is_64 is is_64
    assert [s.align for s in parsed.load_segments] == [PAGE, 4096]


def test_rejects_non_elf() -> None:
    with pytest.raises(elf_mod.ElfError):
        elf_mod.parse(b"not an elf file at all, just some bytes padding it out to length")


# --- target API -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "level"),
    [
        (date(2026, 8, 1), Level.DUE),  # before the deadline
        (date(2026, 9, 15), Level.DUE),  # extension window
        (date(2026, 11, 1), Level.BLOCKER),  # extensions over
    ],
)
def test_target_api_below_required(tmp_path: Path, today: date, level: Level) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("limits")))
    assert checks.target_api(app, ANDROID["target_api"], today).level is level


def test_target_api_warns_after_next_expected_date(tmp_path: Path) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("optout")))
    finding = checks.target_api(app, ANDROID["target_api"], date(2027, 9, 1))
    assert finding.level is Level.DUE and "API 37" in finding.title


def test_target_api_ok_names_next_level(tmp_path: Path) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("optout")))
    finding = checks.target_api(app, ANDROID["target_api"], BEFORE_16KB)
    assert finding.level is Level.OK and "API 37" in finding.detail


# --- 16 KB pages ------------------------------------------------------------------------


def _page_finding(tmp_path: Path, *libs: Lib, today: date = BEFORE_16KB) -> Finding:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("optout"), libs))
    return checks.page_size(app, ANDROID["page_size"], today)


def test_aligned_libraries_pass(tmp_path: Path) -> None:
    finding = _page_finding(
        tmp_path,
        Lib("lib/arm64-v8a/libok.so", elf([PAGE, PAGE])),
        Lib("lib/x86_64/libok.so", elf([PAGE]), stored=False),
    )
    assert finding.level is Level.OK


def test_4kb_load_segment_is_due_then_blocks(tmp_path: Path) -> None:
    bad = Lib("lib/arm64-v8a/libold.so", elf([4096, PAGE]))
    due = _page_finding(tmp_path, bad)
    assert due.level is Level.DUE and "aligned to 4096" in due.where[0]
    assert _page_finding(tmp_path, bad, today=AFTER_16KB).level is Level.BLOCKER


def test_stored_library_off_16kb_boundary(tmp_path: Path) -> None:
    finding = _page_finding(tmp_path, Lib("lib/arm64-v8a/libz.so", elf([PAGE]), aligned=False))
    assert finding.level is Level.DUE and "zip offset" in finding.where[0]


def test_compressed_library_needs_no_zip_alignment(tmp_path: Path) -> None:
    lib = Lib("lib/arm64-v8a/libz.so", elf([PAGE]), stored=False)
    assert _page_finding(tmp_path, lib).level is Level.OK


def test_32bit_only_is_a_note(tmp_path: Path) -> None:
    lib = Lib("lib/armeabi-v7a/libold.so", elf([4096], is_64=False))
    assert _page_finding(tmp_path, lib).level is Level.NOTE


def test_broken_elf_is_reported(tmp_path: Path) -> None:
    broken = b"\x7fELF\x02\x01" + b"\xff" * 94  # ELF magic, nonsense headers
    finding = _page_finding(tmp_path, Lib("lib/arm64-v8a/libbad.so", broken))
    assert finding.level is Level.DUE and "can't read" in finding.where[0]


def test_non_elf_files_named_so_are_ignored(tmp_path: Path) -> None:
    # Apps ship scripts and zips as lib*.so so Android unpacks them; they are never loaded.
    script = Lib("lib/arm64-v8a/libpython.zip.so", b"PK\x03\x04" + b"\0" * 100)
    assert _page_finding(tmp_path, script).level is Level.OK


# --- large screens ----------------------------------------------------------------------


def test_limits_before_target_36(tmp_path: Path) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("limits")))
    finding = checks.large_screen(app, ANDROID["large_screen"])
    assert finding.level is Level.BREAKS
    assert len(finding.where) == 4  # Free uses fullSensor, which is allowed
    assert any("(launcher)" in w and 'screenOrientation="portrait"' in w for w in finding.where)


def test_opt_out_kept_until_37(tmp_path: Path) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("optout")))
    finding = checks.large_screen(app, ANDROID["large_screen"])
    kept = next(w for w in finding.where if ".Kept" in w)
    lost = next(w for w in finding.where if ".Lost" in w)
    assert "until API 37" in kept and "ignored now" in lost


def test_games_are_exempt(tmp_path: Path) -> None:
    app = apk_mod.open_apk(apk(tmp_path / "a.apk", manifest("game")))
    assert checks.large_screen(app, ANDROID["large_screen"]).level is Level.NOTE


# --- base + split APKs ------------------------------------------------------------------


def test_native_code_in_a_split_is_checked(tmp_path: Path) -> None:
    base = apk(tmp_path / "base.apk", manifest("optout"))
    split = apk(
        tmp_path / "split.apk", manifest("split"), (Lib("lib/arm64-v8a/libold.so", elf([4096])),)
    )
    app = apk_mod.open_apk(split, base)  # any order
    assert app.manifest.package == "com.example.optout"
    assert checks.page_size(app, ANDROID["page_size"], BEFORE_16KB).level is Level.DUE


def test_needs_exactly_one_base(tmp_path: Path) -> None:
    split = apk(tmp_path / "split.apk", manifest("split"))
    with pytest.raises(apk_mod.ApkError, match="base APK too"):
        apk_mod.open_apk(split)
    a = apk(tmp_path / "a.apk", manifest("limits"))
    b = apk(tmp_path / "b.apk", manifest("optout"))
    with pytest.raises(apk_mod.ApkError, match="more than one base"):
        apk_mod.open_apk(a, b)


def test_aab_is_explained(tmp_path: Path) -> None:
    bundle = tmp_path / "app.aab"
    bundle.write_bytes(b"")
    with pytest.raises(apk_mod.ApkError, match="bundletool"):
        apk_mod.open_apk(bundle)


# --- command line -----------------------------------------------------------------------


def test_cli_exit_codes_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    old = apk(tmp_path / "old.apk", manifest("limits"))
    assert main(["check", str(good), "--as-of", "2026-12-01"]) == 0
    assert main(["check", str(old), "--as-of", "2026-12-01"]) == 1  # target 35 is refused
    capsys.readouterr()
    assert main(["check", str(good), "--json", "--as-of", "2026-12-01"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [f["check"] for f in data["findings"]] == ["target-api", "16kb-pages", "large-screens"]
    assert main(["check", str(tmp_path / "missing.apk")]) == 2


def test_runs_as_module(tmp_path: Path) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    result = subprocess.run(
        [sys.executable, "-m", "storeready", "check", str(good)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "com.example.optout" in result.stdout
