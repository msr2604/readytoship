"""Malformed and hostile input: every reader fails with its own error, never anything else, and
loading an app turns that into LoadError (exit 2), never a crash."""

from __future__ import annotations

import contextlib
import plistlib
import random
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from helpers import PAGE, aab, apk, bundle_config, elf, fixture, manifest
from ios_helpers import app_files, fat, info, macho, write_app, write_ipa
from storeready.android.formats import arsc, axml, bundle
from storeready.android.formats import elf as elf_mod
from storeready.android.load import load as load_android
from storeready.core import LoadError
from storeready.ios.formats import macho as macho_mod
from storeready.ios.load import load as load_ios

SEEDS = range(40)


def _mutations(data: bytes, seed: int) -> Iterator[bytes]:
    """Truncations, bit flips and overwritten length fields of real data."""
    rng = random.Random(seed)
    yield data[: rng.randrange(len(data))]
    flipped = bytearray(data)
    for _ in range(rng.randint(1, 8)):
        flipped[rng.randrange(len(flipped))] ^= 1 << rng.randrange(8)
    yield bytes(flipped)
    smashed = bytearray(data)
    at = rng.randrange(max(1, len(data) - 4))
    smashed[at : at + 4] = rng.choice([b"\xff\xff\xff\x7f", b"\x00\x00\x00\x00", b"\xff" * 4])
    yield bytes(smashed)


READERS: list[tuple[str, bytes, Callable[[bytes], object], type[Exception]]] = [
    ("axml", manifest("limits"), axml.parse, axml.AxmlError),
    ("arsc", fixture("themed.arsc"), lambda d: arsc.styles_with_flag(d, 1), arsc.ArscError),
    ("proto-xml", fixture("limits.pb"), bundle.read_xml, bundle.ProtoError),
    (
        "proto-table",
        fixture("themed-resources.pb"),
        lambda d: bundle.styles_with_flag(d, 1),
        bundle.ProtoError,
    ),
    ("bundle-config", bundle_config(True, 2), bundle.page_alignment, bundle.ProtoError),
    ("elf", elf([PAGE, 4096]), elf_mod.parse, elf_mod.ElfError),
    (
        "macho",
        fat(macho(["_stat"]), macho(["_mach_absolute_time"])),
        macho_mod.imported_symbols,
        macho_mod.MachOError,
    ),
]


@pytest.mark.parametrize(("name", "data", "read", "error"), READERS, ids=[r[0] for r in READERS])
def test_readers_fail_only_with_their_own_error(
    name: str, data: bytes, read: Callable[[bytes], object], error: type[Exception]
) -> None:
    for seed in SEEDS:
        for mutated in _mutations(data, seed):
            with contextlib.suppress(error):
                read(mutated)


def test_string_pool_claiming_too_many_strings() -> None:
    data = bytearray(manifest("limits"))
    pool = data.index(b"\x01\x00\x1c\x00")  # RES_STRING_POOL_TYPE, header size 28
    data[pool + 8 : pool + 12] = (1_000_000).to_bytes(4, "little")
    with pytest.raises(axml.AxmlError, match="string pool"):
        axml.parse(bytes(data))


def test_malformed_manifest_in_an_apk_is_a_load_error(tmp_path: Path) -> None:
    broken = manifest("limits")[:300]
    with pytest.raises(LoadError, match="unreadable manifest"):
        load_android([apk(tmp_path / "a.apk", broken)])


@pytest.mark.parametrize("ipa", [False, True])
def test_corrupt_compressed_entry_is_a_load_error(tmp_path: Path, ipa: bool) -> None:
    load: Callable[[list[Path]], object]
    if ipa:
        path = write_ipa(tmp_path / "x.ipa", app_files(info(), {}))
        name, load = "Payload/Example.app/Info.plist", load_ios
    else:
        path = apk(tmp_path / "a.apk", manifest("limits"))
        name, load = "AndroidManifest.xml", load_android
    with zipfile.ZipFile(path) as zf:
        entry = zf.getinfo(name)
    data = bytearray(path.read_bytes())
    start = entry.header_offset + 30 + len(name.encode())
    data[start : start + 8] = b"\xff" * 8
    path.write_bytes(bytes(data))
    with pytest.raises(LoadError):
        load([path])


def test_corrupt_resource_table_is_a_note_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "a.apk"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", fixture("themed.axml"))
        zf.writestr("resources.arsc", fixture("themed.arsc")[:100])
    assert load_android([path]).edge_to_edge_opt_outs is None


def test_truncated_info_plist_is_a_load_error(tmp_path: Path) -> None:
    files = app_files(info(), {})
    files["Info.plist"] = plistlib.dumps(dict(info()))[:60]  # truncated XML
    with pytest.raises(LoadError, match="Info.plist"):
        load_ios([write_app(tmp_path / "X.app", files)])


@pytest.mark.parametrize(
    "value",
    [True, "string", [True], [{"NSPrivacyAccessedAPIType": ["not", "a", "string"]}]],
)
def test_odd_privacy_manifest_types_do_not_crash(tmp_path: Path, value: object) -> None:
    from datetime import date

    from storeready.core import Context, RuleBook
    from storeready.ios.checks import PrivacyManifest, PrivacyReasons

    files = {"PrivacyInfo.xcprivacy": plistlib.dumps({"NSPrivacyAccessedAPITypes": value})}
    app = load_ios([write_app(tmp_path / "X.app", app_files(info(), files))])
    ctx = Context(date(2026, 11, 30), RuleBook.load())
    PrivacyManifest().run(app, ctx)
    assert PrivacyReasons().run(app, ctx)[0].level > 0


def test_tiny_macho_with_many_load_commands(tmp_path: Path) -> None:
    lie = bytearray(macho([]))
    lie[16:20] = (50).to_bytes(4, "little")  # ncmds
    app = load_ios([write_ipa(tmp_path / "x.ipa", app_files(info(), {"Example": bytes(lie[:32])}))])
    assert app.bundles[0].binaries[0].symbols == frozenset()


def test_bundle_feature_module_libraries_are_checked(tmp_path: Path) -> None:
    path = aab(tmp_path / "a.aab", fixture("limits.pb"), libs={"arm64-v8a/ok.so": elf([PAGE])})
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("camera/lib/arm64-v8a/libold.so", elf([4096]))
    paths = sorted(lib.path for lib in load_android([path]).native_libs)
    assert paths == ["camera/lib/arm64-v8a/libold.so", "lib/arm64-v8a/ok.so"]
