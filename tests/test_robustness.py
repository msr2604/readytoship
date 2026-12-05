"""Malformed and hostile input: every reader fails with its own error, never anything else, and
loading an app turns that into LoadError (exit 2), never a crash."""

from __future__ import annotations

import contextlib
import plistlib
import random
import time
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from helpers import PAGE, aab, apk, bundle_config, elf, fixture, manifest
from ios_helpers import app_files, fat, info, macho, write_app, write_ipa
from readytoship.android.formats import arsc, axml, bundle
from readytoship.android.formats import elf as elf_mod
from readytoship.android.load import load as load_android
from readytoship.core import LoadError
from readytoship.ios.formats import macho as macho_mod
from readytoship.ios.load import load as load_ios

SEEDS = range(500)  # 1,500 mutations per reader, about 2 s in all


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
            start = time.monotonic()
            with contextlib.suppress(error):
                read(mutated)
            # Not just no crash: no mutation of a small input may make a reader slow.
            assert time.monotonic() - start < 1, f"{name}: seed {seed} took too long"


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

    from readytoship.core import Context, RuleBook
    from readytoship.ios.checks import PrivacyManifest, PrivacyReasons

    files = {"PrivacyInfo.xcprivacy": plistlib.dumps({"NSPrivacyAccessedAPITypes": value})}
    app = load_ios([write_app(tmp_path / "X.app", app_files(info(), files))])
    ctx = Context(date(2026, 11, 30), RuleBook.load())
    PrivacyManifest().run(app, ctx)
    assert PrivacyReasons().run(app, ctx)[0].level > 0


def test_tiny_macho_with_many_load_commands(tmp_path: Path) -> None:
    lie = bytearray(macho([]))
    lie[16:20] = (50).to_bytes(4, "little")  # ncmds
    # In a framework: an app whose main executable can't be read is refused (review 5).
    files = app_files(info(), {"Frameworks/A.framework/A": bytes(lie[:32])})
    app = load_ios([write_ipa(tmp_path / "x.ipa", files)])
    assert app.bundles[1].binaries[0].symbols == frozenset()


def test_bundle_feature_module_libraries_are_checked(tmp_path: Path) -> None:
    path = aab(tmp_path / "a.aab", fixture("limits.pb"), libs={"arm64-v8a/ok.so": elf([PAGE])})
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("camera/lib/arm64-v8a/libold.so", elf([4096]))
    paths = sorted(lib.path for lib in load_android([path]).native_libs)
    assert paths == ["camera/lib/arm64-v8a/libold.so", "lib/arm64-v8a/ok.so"]


# --- review 3 ---------------------------------------------------------------------------


def _patch_entry(path: Path, name: str, method: int | None = None, encrypted: bool = False) -> None:
    """Rewrite one entry's local and central headers to an unsupported compression method or
    the encrypted flag, as a crafted archive would have them."""
    data = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as zf:
        local = zf.getinfo(name).header_offset
    central = data.find(b"PK\x01\x02")
    while data[central + 46 : central + 46 + len(name)] != name.encode():
        central = data.find(b"PK\x01\x02", central + 4)
    for at, flag_at, method_at in ((local, 6, 8), (central, 8, 10)):
        if method is not None:
            data[at + method_at : at + method_at + 2] = method.to_bytes(2, "little")
        if encrypted:
            data[at + flag_at] |= 1
    path.write_bytes(bytes(data))


@pytest.mark.parametrize("change", [{"method": 99}, {"encrypted": True}])
@pytest.mark.parametrize("ipa", [False, True])
def test_unsupported_or_encrypted_entries_are_load_errors(
    tmp_path: Path, ipa: bool, change: dict[str, object]
) -> None:
    load: Callable[[list[Path]], object]
    if ipa:
        path = write_ipa(tmp_path / "x.ipa", app_files(info(), {}))
        name, load = "Payload/Example.app/Info.plist", load_ios
    else:
        path = apk(tmp_path / "a.apk", manifest("limits"))
        name, load = "AndroidManifest.xml", load_android
    _patch_entry(path, name, **change)  # type: ignore[arg-type]
    with pytest.raises(LoadError):
        load([path])


def test_deeply_nested_plists_are_unreadable_not_a_crash(tmp_path: Path) -> None:
    arrays = "<array>" * 3000 + "</array>" * 3000

    def deep_plist(key: str) -> bytes:
        return (
            '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
            f"<key>CFBundleIdentifier</key><string>x</string><key>{key}</key>{arrays}"
            "</dict></plist>"
        ).encode()

    nested = deep_plist("NSPrivacyAccessedAPITypes")
    app = load_ios(
        [write_app(tmp_path / "A.app", app_files(info(), {"PrivacyInfo.xcprivacy": nested}))]
    )
    (m,) = app.bundles[0].manifests
    assert m.content is None and "deep" in m.error
    files = app_files(info(), {})
    files["Info.plist"] = deep_plist("k")
    with pytest.raises(LoadError):
        load_ios([write_app(tmp_path / "B.app", files)])


def test_deeply_nested_protobuf_manifest_is_a_load_error(tmp_path: Path) -> None:
    from readytoship.android.formats import protobuf

    def length(n: int) -> bytes:
        out = bytearray()
        while True:
            byte, n = n & 0x7F, n >> 7
            out.append(byte | (0x80 if n else 0))
            if not n:
                return bytes(out)

    element = b"\x1a\x08manifest"  # tag
    for _ in range(300):  # element { child { node { element } } }
        node = b"\x0a" + length(len(element)) + element
        element = b"\x1a\x08manifest" + b"\x2a" + length(len(node)) + node
    xml = b"\x0a" + length(len(element)) + element
    assert protobuf.first(xml, 1) is not None
    with pytest.raises(LoadError):
        load_android([aab(tmp_path / "a.aab", xml)])


def test_unreadable_file_in_an_app_folder_is_a_load_error(tmp_path: Path) -> None:
    import os

    root = write_app(tmp_path / "A.app", app_files(info(), {"Frameworks/F.framework/F": macho([])}))
    target = root / "Frameworks/F.framework/F"
    target.chmod(0)
    try:
        if os.access(target, os.R_OK):
            pytest.skip("running as a user that can read anything")
        with pytest.raises(LoadError):
            load_ios([root])
    finally:
        target.chmod(0o644)


def test_every_manifest_attribute_read_has_a_fallback_id() -> None:
    """Shrinkers can strip attribute names; the reader then falls back to resource ids."""
    import re

    source = (Path(__file__).parent.parent / "src/readytoship/android/manifest.py").read_text()
    read = set(re.findall(r'_(?:str|int|bool|float|ref|value)\([^,()]+, "(\w+)"\)', source))
    read |= set(re.findall(r'attrs\.get\("(\w+)"\)', source))
    read -= {"package", "split"}  # attributes of <manifest> itself, not android: ones
    assert read and read <= set(axml.ANDROID_ATTR_IDS.values()), read - set(
        axml.ANDROID_ATTR_IDS.values()
    )
