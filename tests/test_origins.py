"""16 KB findings say what is wrong with a library and, with --gradle-home, which dependency it
comes from."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import PAGE, Lib, aab, apk, elf, fixture, manifest, pb
from readytoship.android.checks import PageSize
from readytoship.android.formats import bundle
from readytoship.android.load import load
from readytoship.android.origins import tracer
from readytoship.cli import main
from readytoship.core import Context, Finding, UsageError

Ctx = Callable[..., Context]
DEPENDENCIES = "BUNDLE-METADATA/com.android.tools.build.libraries/dependencies.pb"


def _library(coordinate: str) -> bytes:
    group, artifact, version = coordinate.split(":")
    names = pb(1, group.encode()) + pb(2, artifact.encode()) + pb(5, version.encode())
    return pb(1, pb(1, names))


def _listed(libraries: list[str], uses: dict[int, list[int]], direct: list[int]) -> bytes:
    """As the Android Gradle Plugin writes it: packed numbers, and index 0 left out."""
    out = b"".join(map(_library, libraries))
    for index, used in uses.items():
        out += pb(2, (pb(1, index) if index else b"") + pb(2, bytes(used)))
    return out + pb(3, pb(1, b"base") + pb(2, bytes(direct)))


ADS = _listed(["com.ads:sdk:1.0", "com.ads:core:1.2", "com.util:log:3.0"], {0: [2, 1], 1: [2]}, [0])


def _cache(home: Path, coordinate: str, *names: str, suffix: str = ".aar") -> None:
    group, artifact, version = coordinate.split(":")
    folder = home / "caches/modules-2/files-2.1" / group / artifact / version / "a1b2"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / f"{artifact}-{version}{suffix}", "w") as zf:
        for name in names:
            zf.writestr(name, b"")


def _bundle(tmp_path: Path, listed: bytes | None = ADS) -> Path:
    return aab(
        tmp_path / "a.aab",
        fixture("limits.pb"),
        {"arm64-v8a/libads.so": elf([4096])},
        files={} if listed is None else {DEPENDENCIES: listed},
    )


def _trace(tmp_path: Path, ctx: Ctx, listed: bytes = ADS) -> Finding:
    app = load([_bundle(tmp_path, listed)])
    (finding,) = PageSize().run(app, ctx())
    return tracer(app, tmp_path / "gradle")(finding)


def test_a_library_is_traced_to_the_dependency_that_brings_it_in(tmp_path: Path, ctx: Ctx) -> None:
    _cache(tmp_path / "gradle", "com.ads:core:1.2", "jni/arm64-v8a/libads.so", "classes.jar")
    _cache(tmp_path / "gradle", "com.util:log:3.0", "jni/x86/libads.so")  # another ABI
    f = _trace(tmp_path, ctx)
    assert "It comes from com.ads:core:1.2, which com.ads:sdk:1.0 brings in." in f.detail
    assert f.owner == "sdk:com.ads:core" and f.fix.startswith("Update com.ads:sdk to a release")
    assert f.evidence[-1].detail == "com.ads:sdk:1.0 > com.ads:core:1.2"


def test_a_direct_dependency_is_named_once(tmp_path: Path, ctx: Ctx) -> None:
    _cache(tmp_path / "gradle", "com.ads:sdk:1.0", "lib/arm64-v8a/libads.so", suffix=".jar")
    f = _trace(tmp_path, ctx)
    assert f.detail.endswith("It comes from com.ads:sdk:1.0.")


def test_a_file_in_two_dependencies_names_both(tmp_path: Path, ctx: Ctx) -> None:
    for coordinate in ("com.ads:core:1.2", "com.util:log:3.0"):
        _cache(tmp_path / "gradle", coordinate, "jni/arm64-v8a/libads.so")
    f = _trace(tmp_path, ctx)
    assert f.detail.endswith("contains this file: com.ads:core:1.2, com.util:log:3.0.")


def test_a_library_in_no_dependency_is_probably_the_apps_own(tmp_path: Path, ctx: Ctx) -> None:
    _cache(tmp_path / "gradle", "com.ads:core:1.2", "jni/arm64-v8a/libother.so")
    f = _trace(tmp_path, ctx)
    assert "None of the app's Maven dependencies" in f.detail and not f.owner


@pytest.mark.parametrize("group", ["..", "../../secret", "/etc", "a b", ""])
def test_coordinates_from_the_bundle_never_leave_the_cache(
    tmp_path: Path, ctx: Ctx, group: str
) -> None:
    _cache(tmp_path / "gradle", "com.ads:core:1.2", "jni/arm64-v8a/libother.so")
    outside = tmp_path / "gradle/caches/modules-2/x/1/a1b2"
    outside.mkdir(parents=True)
    with zipfile.ZipFile(outside / "x.aar", "w") as zf:
        zf.writestr("jni/arm64-v8a/libads.so", b"")
    f = _trace(tmp_path, ctx, _listed([f"{group}:x:1"], {}, [0]))
    assert "None of the app's Maven dependencies" in f.detail


def test_dependency_lists_survive_loops_and_bad_positions(tmp_path: Path, ctx: Ctx) -> None:
    _cache(tmp_path / "gradle", "c:c:1", "jni/arm64-v8a/libads.so")
    listed = _listed(["a:a:1", "b:b:1", "c:c:1"], {0: [1, 99], 1: [0, 2], 77: [2]}, [0, 88])
    found = bundle.dependencies(listed)
    assert found.uses == {0: (1,), 1: (0, 2)} and found.direct == {0}
    assert _trace(tmp_path, ctx, listed).evidence[-1].detail == "a:a:1 > b:b:1 > c:c:1"
    with pytest.raises(bundle.ProtoError):
        bundle.dependencies(listed[:-1])


def test_gradle_home_says_why_it_cannot_help(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "gradle/caches/modules-2/files-2.1").mkdir(parents=True)
    home = str(tmp_path / "gradle")
    one_apk = apk(tmp_path / "a.apk", manifest("optout"))
    assert main(["check", str(one_apk), "--gradle-home", home]) == 2
    assert "needs an App Bundle" in capsys.readouterr().err
    assert main(["check", str(_bundle(tmp_path, None)), "--gradle-home", home]) == 2
    assert "doesn't list its dependencies" in capsys.readouterr().err
    with pytest.raises(UsageError, match="no Gradle cache"):
        tracer(load([_bundle(tmp_path)]), tmp_path)


def test_each_16_kb_failure_names_its_own_cause_and_fix(tmp_path: Path, ctx: Ctx) -> None:
    libs = (
        Lib("lib/arm64-v8a/libload.so", elf([4096])),
        Lib("lib/arm64-v8a/libzip.so", elf([PAGE]), aligned=False),
    )
    found = {f.subject: f for f in PageSize().run(load([apk(tmp_path / "a.apk", manifest("optout"), libs)]), ctx())}  # fmt: skip # noqa: E501
    load_only, zip_only = found[libs[0].path], found[libs[1].path]
    assert load_only.detail.startswith("Its LOAD segments are aligned to less than 16 KB.")
    assert "NDK r28+" in load_only.fix and "zipalign" not in load_only.fix
    assert zip_only.detail.startswith("It is stored in the APK at an offset")
    assert "zipalign" in zip_only.fix and "NDK" not in zip_only.fix
    # Baselines written before 0.7.0 match these titles.
    assert load_only.title == "libload.so (arm64-v8a) doesn't support 16 KB pages."
