"""Hostile inputs that once cost exponential or quadratic time, or memory far beyond the input's
size. Each test fails (or runs for minutes) without its guard, and runs in well under a second
with it."""

from __future__ import annotations

import importlib
import plistlib
import struct
import time
from pathlib import Path

import pytest

from ios_helpers import app_files, fat, info, macho, write_app, write_ipa
from readytoship.core import LoadError, freeze
from readytoship.ios.formats import macho as macho_mod
from readytoship.ios.load import _plist, _strings_keys, load

ios_load = importlib.import_module("readytoship.ios.load")  # the package exports load()


def _shared_arrays(depth: int) -> bytes:
    """A binary plist {"k": A0} where A_i = [A_i+1, A_i+1]: about 3 bytes per level, but a tree
    of 2**depth values when each reference is copied."""
    objs = [bytes([0xD1, 1, 2]), b"\x51k"]
    objs += [bytes([0xA2, 3 + i, 3 + i]) for i in range(depth)]
    objs.append(b"\x10\x01")
    body, offsets = b"bplist00", []
    for o in objs:
        offsets.append(len(body))
        body += o
    table = len(body)
    body += b"".join(struct.pack(">H", o) for o in offsets)
    return body + struct.pack(">6xBBQQQ", 2, 1, len(objs), 0, table)


def test_freeze_keeps_shared_values_shared() -> None:
    inner = [1, {"a": 2}]
    frozen = freeze({"x": [inner, inner]})
    assert frozen["x"][0] is frozen["x"][1]
    assert frozen["x"][0] == (1, {"a": 2})


def test_freeze_refuses_cycles_and_huge_trees() -> None:
    loop: list[object] = []
    loop.append(loop)
    with pytest.raises(ValueError, match="holds itself"):
        freeze(loop)
    with pytest.raises(ValueError, match="more than 10 values"):
        freeze([[1, 2, 3], [4, 5, 6], [7, 8, 9]], max_nodes=10)


def test_shared_array_plist_is_refused_fast(tmp_path: Path) -> None:
    data = _shared_arrays(40)
    assert len(data) < 300
    start = time.monotonic()
    with pytest.raises(ValueError, match="more than"):
        _plist(data)
    with pytest.raises(LoadError, match="unreadable Info.plist"):
        load([write_app(tmp_path / "X.app", {"Info.plist": data})])
    assert time.monotonic() - start < 2
    small = _plist(_shared_arrays(10))  # 2**10 values as a tree: read, and still shared
    assert small["k"][0] is small["k"][1]


def _symtab(nsyms: int, strings: bytes, strx: list[int]) -> bytes:
    """A 64-bit Mach-O whose undefined symbols point at the given string-table offsets."""
    symoff = 32 + 24
    stroff = symoff + nsyms * 16
    out = struct.pack("<IiiIIIII", 0xFEEDFACF, 0, 0, 6, 1, 24, 0, 0)
    out += struct.pack("<IIIIII", 2, 24, symoff, nsyms, stroff, len(strings))
    out += b"".join(struct.pack("<IBBHQ", strx[i], 0x01, 0, 0, 0) for i in range(nsyms))
    return out + strings


def test_symbol_names_without_an_end_are_skipped() -> None:
    """3000 symbols into a 1 MiB string table with no NUL once kept 3000 near-1 MiB names."""
    data = _symtab(3000, b"A" * (1 << 20), list(range(3000)))
    start = time.monotonic()
    assert macho_mod.imported_symbols(data) == set()
    assert time.monotonic() - start < 2
    ok = _symtab(1, b"_short\0" + b"A" * (1 << 20), [0])
    assert macho_mod.imported_symbols(ok) == {"_short"}


def test_overlapping_long_symbol_names_are_capped() -> None:
    """Names up to the length limit, overlapping, would still be 256 bytes kept per input byte."""
    data = _symtab(2000, b"A" * 4000 + b"\0", list(range(2000)))
    with pytest.raises(macho_mod.MachOError, match="symbol names"):
        macho_mod.imported_symbols(data)


def test_strings_scan_is_linear() -> None:
    data = ('"' + '\\"' * 50_000).encode()  # quadratic for a whole-entry regex: minutes
    start = time.monotonic()
    assert _strings_keys(data) == frozenset()
    assert _strings_keys(b"/*" * 50_000) == frozenset()
    assert _strings_keys(b'"a" = ' * 20_000) == frozenset()
    assert time.monotonic() - start < 1


def test_strings_keys_old_style_syntax() -> None:
    text = b"""/* "Commented" = "out"; */
// "AlsoCommented" = "out";
NSCameraUsageDescription = "Scan codes";
"NSMicrophoneUsageDescription"="Record \\"voice\\" notes" ;
"Key\\"Quoted" = "yes";
"NSPhotoLibraryUsageDescription" = "";
"NSContactsUsageDescription" = "   ";
"NSLocationWhenInUseUsageDescription" = "Unterminated
"""
    assert _strings_keys(text) == {
        "NSCameraUsageDescription",
        "NSMicrophoneUsageDescription",
        'Key"Quoted',
    }
    compiled = plistlib.dumps({"NSCameraUsageDescription": "x", "Empty": ""})
    assert _strings_keys(compiled) == {"NSCameraUsageDescription"}


def test_large_data_file_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ios_load, "MAX_DATA_FILE", 1000)
    big = app_files(info(Padding="x" * 2000), {"Example": macho([])})
    with pytest.raises(LoadError, match="Info.plist is larger than"):
        load([write_app(tmp_path / "big.app", big)])
    strings = {f"{i}.lproj/InfoPlist.strings": b'"A" = "b";' * 200 for i in range(2)}
    files = app_files(info(), {"Example": macho([]), **strings})
    with pytest.raises(LoadError, match="InfoPlist.strings is larger than"):
        load([write_ipa(tmp_path / "s.ipa", files)])


def test_data_total_is_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ios_load, "MAX_DATA", 5000)
    strings = {f"l{i}.lproj/InfoPlist.strings": b'"A" = "b";' * 90 for i in range(10)}
    files = app_files(info(), {"Example": macho([]), **strings})
    with pytest.raises(LoadError, match="more than 0 MiB of property lists"):
        load([write_ipa(tmp_path / "s.ipa", files)])
    few = {k: v for k, v in list(strings.items())[:3]}
    app = load([write_ipa(tmp_path / "ok.ipa", app_files(info(), {"Example": macho([]), **few}))])
    assert app.bundles[0].localized_keys == {"A"}


def test_java_class_is_not_a_fat_binary(tmp_path: Path) -> None:
    java = bytes.fromhex("cafebabe00000034") + b"\0" * 64  # class file version 52 (Java 8)
    assert not macho_mod.is_macho(java)
    assert not macho_mod.is_macho(java[:4])
    assert macho_mod.is_macho(fat(macho(["_a"]), macho(["_b"]))[:8])
    files = app_files(info(), {"Example": macho(["_a"]), "Foo.class": java})
    app = load([write_app(tmp_path / "j.app", files)])
    assert [(b.path, b.error) for b in app.bundles[0].binaries] == [("Example", "")]
