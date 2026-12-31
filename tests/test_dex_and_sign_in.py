"""dex-optimization and sign-in-restore: Google Play's 2027 technical quality requirements."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from helpers import D8, R8, aab, apk, dex, fixture, manifest, pb
from readytoship.android.checks import DexOptimization, SignInRestore
from readytoship.android.formats import dex as dex_format
from readytoship.android.load import load
from readytoship.core import SUPPRESSED, UNCHECKED, Context, Finding, Level
from readytoship.report.baseline import suppressor, title_hash

Ctx = Callable[..., Context]
BEFORE = date(2026, 12, 20)
AFTER_DEX = date(2027, 2, 15)
AFTER_RESTORE = date(2027, 5, 1)
OWN = tuple(f"org.example.app.Screen{i}" for i in range(40))
OBFUSCATED = tuple(f"a.{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(40))
BIG = 11_000_000


def _apk(tmp_path: Path, files: dict[str, bytes], name: str = "release") -> Path:
    return apk(tmp_path / "a.apk", manifest(name), files=files)


# --- the DEX reader -------------------------------------------------------------------------


def test_reads_classes_and_markers() -> None:
    parsed = dex_format.parse(dex(("com.x.Main", "a.b"), (R8, D8)))
    assert parsed.classes == ("a.b", "com.x.Main")
    assert [(m.tool, m.backend, m.mode) for m in parsed.markers] == [
        ("D8", "dex", "release"),
        ("R8", "dex", "release"),
    ]


def test_short_names() -> None:
    assert dex_format.is_short_name("a.b")
    assert dex_format.is_short_name("com.x.Outer$ab")
    assert not dex_format.is_short_name("com.x.Main")
    assert not dex_format.is_short_name("com.x.Main$1")  # an anonymous class


@pytest.mark.parametrize(
    "data",
    [b"", b"dex\n035\0", b"not a dex file" * 20, dex(("a.b",))[:0x80], dex(("a.b",))[:-8]],
)
def test_malformed_dex_raises_its_own_error(data: bytes) -> None:
    with pytest.raises(dex_format.DexError):
        dex_format.parse(data)


def test_a_malformed_marker_is_kept_without_fields() -> None:
    assert [(m.tool, m.backend) for m in dex_format.markers(b"\0~~R8{not json}\0")] == [("R8", "")]


# --- dex-optimization -----------------------------------------------------------------------


def test_small_code_is_out_of_scope(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, {"classes.dex": dex(OWN, (D8,))})])
    assert app.dex.files == 1 and not app.dex.built_by_r8
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert f.level is Level.OK and "over 10 MB" in f.title


def test_large_code_without_r8_stays_due_after_the_date(tmp_path: Path, ctx: Ctx) -> None:
    files = {"classes.dex": dex(OWN, (D8,), pad=BIG // 2), "classes2.dex": dex((), (D8,), BIG // 2)}
    app = load([_apk(tmp_path, files)])
    assert app.dex.files == 2 and app.dex.size > BIG
    [before] = DexOptimization().run(app, ctx(BEFORE))
    assert before.level is Level.DUE and "built without R8" in before.title
    assert "2027-02-15" in before.title
    [after] = DexOptimization().run(app, ctx(AFTER_DEX))
    # Google names a consequence (visibility, publishing capabilities), not refused uploads.
    assert after.level is Level.DUE and "since 2027-02-15" in after.title


@pytest.mark.parametrize("marker", [D8, R8])
def test_a_baseline_holds_when_only_the_dex_size_changes(
    tmp_path: Path, ctx: Ctx, marker: str
) -> None:
    def found(pad: int) -> Finding:
        app = load([_apk(tmp_path, {"classes.dex": dex(OWN, (marker,), pad=pad)})])
        [f] = DexOptimization().run(app, ctx(BEFORE))
        return f

    old, new = found(BIG), found(BIG + 3_000_000)
    assert old.detail != new.detail  # the size is still reported
    hide = suppressor({old.id: old.level}, {old.id: title_hash(old)})
    assert SUPPRESSED in hide(new).tags


def test_r8_with_obfuscation_off_is_due(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, {"classes.dex": dex(OWN, (R8,), pad=BIG)})])
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert f.level is Level.DUE and "obfuscation turned off" in f.title


def test_r8_with_obfuscation_is_ok(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, {"classes.dex": dex(OWN + OBFUSCATED, (R8,), pad=BIG)})])
    [f] = DexOptimization().run(app, ctx(AFTER_DEX))
    assert f.level is Level.OK and "obfuscation on" in f.title


def test_library_code_processed_by_r8_doesnt_count(tmp_path: Path, ctx: Ctx) -> None:
    library = '~~R8{"backend":"cf","compilation-mode":"release"}'
    app = load([_apk(tmp_path, {"classes.dex": dex(OBFUSCATED, (D8, library), pad=BIG)})])
    assert not app.dex.built_by_r8
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert "built without R8" in f.title


def test_games_have_a_higher_threshold(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, {"classes.dex": dex(OWN, (D8,), pad=BIG)}, name="game")])
    assert app.manifest.is_game
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert f.level is Level.OK and "games over 50 MB" in f.title


def test_unreadable_dex_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, {"classes.dex": b"dex\n035\0" + b"\xff" * BIG})])
    assert app.dex.unread == 1
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert f.level is Level.NOTE


def test_bundle_modules_and_mapping_are_read(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "base/dex/classes.dex": dex(OWN, (R8,), pad=BIG // 2),
        "feature/dex/classes.dex": dex(OBFUSCATED, (R8,), pad=BIG // 2),
        "BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map": b"x -> a:\n",
    }
    app = load([aab(tmp_path / "a.aab", manifest_pb(), files=files)])
    assert app.dex.files == 2 and app.dex.mapping and app.dex.built_by_r8
    assert app.dex.classes == len(OWN) + len(OBFUSCATED)
    [f] = DexOptimization().run(app, ctx(BEFORE))
    assert f.level is Level.OK


def test_no_dex_is_ok(tmp_path: Path, ctx: Ctx) -> None:
    [f] = DexOptimization().run(load([_apk(tmp_path, {})]), ctx(BEFORE))
    assert f.level is Level.OK


# --- sign-in-restore ------------------------------------------------------------------------


def _version_file(coordinate: str) -> dict[str, bytes]:
    group, artifact, version = coordinate.split(":")
    return {f"META-INF/{group}_{artifact}.version": version.encode() + b"\n"}


def _properties(artifact: str, version: str) -> dict[str, bytes]:
    return {f"{artifact}.properties": f"version={version}\nclient={artifact}\n".encode()}


def test_no_sign_in_library_is_ok(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, _version_file("androidx.core:core:1.13.0"))])
    assert [lib.coordinate for lib in app.libraries] == ["androidx.core:core:1.13.0"]
    [f] = SignInRestore().run(app, ctx(BEFORE))
    assert f.level is Level.OK and "only some" in f.title  # an APK never names all of them


def _dependencies(group: bytes, artifact: bytes) -> dict[str, bytes]:
    library = pb(1, pb(1, pb(1, group) + pb(2, artifact) + pb(5, b"1.0")))
    return {"BUNDLE-METADATA/com.android.tools.build.libraries/dependencies.pb": library}


def test_a_build_that_names_no_library_is_not_checked(tmp_path: Path, ctx: Ctx) -> None:
    """An empty list of libraries says nothing about sign-in, so it must not pass."""
    for path in (_apk(tmp_path, {}), aab(tmp_path / "a.aab", manifest_pb())):
        [f] = SignInRestore().run(load([path]), ctx(BEFORE))
        assert f.level is Level.NOTE and f.tags == (UNCHECKED,), path.name


def test_only_a_bundles_own_list_is_called_complete(tmp_path: Path, ctx: Ctx) -> None:
    listed = _dependencies(b"com.example", b"tables")
    app = load([aab(tmp_path / "a.aab", manifest_pb(), files=listed)])
    [f] = SignInRestore().run(app, ctx(BEFORE))
    assert f.level is Level.OK and "the bundle's list" in f.title
    broken = dict.fromkeys(listed, b"\xff\xff")
    broken["base/root/META-INF/androidx.core_core.version"] = b"1.13.0"
    app = load([aab(tmp_path / "b.aab", manifest_pb(), files=broken)])
    [f] = SignInRestore().run(app, ctx(BEFORE))
    assert f.level is Level.OK and "only some" in f.title


def test_sign_in_without_restore_stays_due_after_the_date(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, _properties("firebase-auth", "23.1.0"))])
    assert [lib.coordinate for lib in app.libraries] == ["com.google.firebase:firebase-auth:23.1.0"]
    [before] = SignInRestore().run(app, ctx(BEFORE))
    assert before.level is Level.DUE and "com.google.firebase:firebase-auth" in before.title
    [after] = SignInRestore().run(app, ctx(AFTER_RESTORE))
    assert after.level is Level.DUE and "since April 2027" in after.title


def test_sign_in_restore_is_due_all_of_april(tmp_path: Path, ctx: Ctx) -> None:
    """Google gave the month only, so it's coming until April is over, and says so."""
    app = load([_apk(tmp_path, _properties("firebase-auth", "23.1.0"))])
    [f] = SignInRestore().run(app, ctx(date(2027, 4, 30)))
    assert f.level is Level.DUE and "from April 2027" in f.title and "2027-04-30" not in f.title


def test_old_credential_manager_cant_restore(tmp_path: Path, ctx: Ctx) -> None:
    app = load([_apk(tmp_path, _version_file("androidx.credentials:credentials:1.3.0"))])
    [f] = SignInRestore().run(app, ctx(BEFORE))
    assert f.level is Level.DUE


@pytest.mark.parametrize("version", ["1.5.0", "1.6.0", "1.7.0-alpha03"])
def test_new_credential_manager_is_a_note(tmp_path: Path, ctx: Ctx, version: str) -> None:
    files = _version_file(f"androidx.credentials:credentials:{version}")
    files |= _properties("play-services-auth", "21.3.0")
    [f] = SignInRestore().run(load([_apk(tmp_path, files)]), ctx(AFTER_RESTORE))
    assert f.level is Level.NOTE and "restore credential" in f.title
    # Google gave the month only: never show the assumed day.
    assert f.detail.startswith("From April 2027,")


def test_block_store_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    files = _properties("play-services-auth", "21.3.0")
    files |= _properties("play-services-auth-blockstore", "16.4.0")
    [f] = SignInRestore().run(load([_apk(tmp_path, files)]), ctx(BEFORE))
    assert f.level is Level.NOTE and "2026-09-30" in f.title


def test_games_and_other_form_factors_are_out_of_scope(tmp_path: Path, ctx: Ctx) -> None:
    files = _properties("firebase-auth", "23.1.0")
    for name in ("game", "wear"):
        app = load([apk(tmp_path / f"{name}.apk", manifest(name), files=files)])
        [f] = SignInRestore().run(app, ctx(AFTER_RESTORE))
        assert f.level is Level.OK, name


def test_bundle_dependency_list_names_libraries_without_version_files(
    tmp_path: Path, ctx: Ctx
) -> None:
    library = pb(1, pb(1, pb(1, b"net.openid") + pb(2, b"appauth") + pb(5, b"0.11.1")))
    files = {
        "BUNDLE-METADATA/com.android.tools.build.libraries/dependencies.pb": library,
        "base/root/META-INF/androidx.core_core.version": b"1.13.0",
    }
    app = load([aab(tmp_path / "a.aab", manifest_pb(), files=files)])
    assert {lib.coordinate for lib in app.libraries} == {
        "net.openid:appauth:0.11.1",
        "androidx.core:core:1.13.0",
    }
    [f] = SignInRestore().run(app, ctx(BEFORE))
    assert f.level is Level.DUE and "net.openid:appauth" in f.title


def manifest_pb() -> bytes:
    return fixture("release-manifest.pb")
