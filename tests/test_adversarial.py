"""Crafted input built to cost time or memory, not just to be malformed: each reader must refuse
or finish it quickly, and a bug in readytoship must not pass for a bad archive."""

from __future__ import annotations

import importlib
import struct
import time
from datetime import date
from pathlib import Path

import pytest

from helpers import apk, fixture
from readytoship.android.formats import arsc, axml
from readytoship.core import LoadError, RuleBook, RuleError
from readytoship.ios.load import _Layout

_START, _END, _XML, _POOL = 0x0102, 0x0103, 0x0003, 0x0001
STYLE_ATTR = 0x0101069A
# The module, not the load() function the android package re-exports under the same name.
android_load = importlib.import_module("readytoship.android.load")


def _pool8(strings: list[bytes]) -> bytes:
    """A UTF-8 string pool chunk."""
    body, offsets = b"", []
    for s in strings:
        offsets.append(len(body))
        body += bytes([len(s), len(s)]) + s + b"\0"
    body += b"\0" * (-len(body) % 4)
    start = 28 + 4 * len(strings)
    head = struct.pack("<HHIIIIII", _POOL, 28, start + len(body), len(strings), 0, 0x100, start, 0)
    return head + b"".join(struct.pack("<I", o) for o in offsets) + body


def _element(name: int, attr_count: int = 0, chunk: int | None = None) -> bytes:
    """A start-element chunk with `attr_count` empty attributes, or one that only claims them
    when `chunk` (its stated size) is too small to hold them."""
    ext = struct.pack("<IIHHHHHH", 0xFFFFFFFF, name, 20, 20, attr_count, 0, 0, 0)
    attrs = b"\xff" * 4 * 3 + struct.pack("<HBBI", 8, 0, 0x03, 0xFFFFFFFF)
    body = ext + (attrs * attr_count if chunk is None else b"")
    size = 16 + len(body) if chunk is None else chunk
    return struct.pack("<HHIII", _START, 16, size, 1, 0xFFFFFFFF) + body.ljust(size - 16, b"\0")


def _document(strings: list[bytes], chunks: bytes) -> bytes:
    body = _pool8(strings) + chunks
    return struct.pack("<HHI", _XML, 8, 8 + len(body)) + body


def test_elements_claiming_attributes_beyond_their_chunk_are_refused_fast() -> None:
    # Thousands of 36-byte elements that each claim 65535 attributes from the bytes after them
    # once took about 28 ms each (a 1 MB file: 20 minutes).
    pad = struct.pack("<HHI", 0x0104, 8, 8 + 65535 * 20) + b"\0" * (65535 * 20)
    data = _document([b"manifest"], _element(0, 65535, chunk=36) * 2000 + pad)
    start = time.monotonic()
    with pytest.raises(axml.AxmlError, match="outside its chunk"):
        axml.parse(data)
    assert time.monotonic() - start < 1


def test_attributes_inside_their_chunk_are_read() -> None:
    root = axml.parse(_document([b"manifest"], _element(0, 3)))
    assert root.tag == "manifest" and len(root.attrs) == 1  # three unnamed attributes, one key


def test_nesting_is_capped() -> None:
    deep = _element(0) * (axml.MAX_DEPTH + 1)
    with pytest.raises(axml.AxmlError, match="nested more than"):
        axml.parse(_document([b"a"], deep))
    assert axml.parse(_document([b"a"], _element(0) * axml.MAX_DEPTH)).tag == "a"


def test_deeply_nested_network_config_is_not_a_crash(tmp_path: Path) -> None:
    strings = [b"network-security-config", b"domain-config"]
    nested = _element(0) + _element(1) * 5000
    path = apk(
        tmp_path / "a.apk",
        fixture("release.axml"),
        files={"res/xml/n.xml": _document(strings, nested)},
    )
    app = android_load.load([path])  # the file is malformed (too deep) and skipped
    assert all(c.path != "res/xml/n.xml" for c in app.network_configs)


def _table(entries: int, map_count: int, stated_count: int | None = None) -> bytes:
    """A resource table whose style type has `entries` entries that all share one map of
    `map_count` items (stating `stated_count` items, when given)."""
    pool = _pool8([b"style"])
    keys = _pool8([b"S"])
    count = map_count if stated_count is None else stated_count
    entry = struct.pack("<HHIII", 16, 1, 0, 0, count)
    entry += struct.pack("<IHBBI", STYLE_ATTR, 8, 0, 0x12, 1) * map_count
    config = struct.pack("<I", 64) + b"\0" * 60
    header = 20 + len(config)
    start = header + 4 * entries
    type_chunk = struct.pack(
        "<HHIBBHII", 0x0201, header, start + len(entry), 1, 0, 0, entries, start
    )
    type_chunk += config + struct.pack(f"<{entries}I", *([0] * entries)) + entry
    head_size = 288
    size = head_size + len(pool) + len(keys) + len(type_chunk)
    package = struct.pack("<HHII", 0x0200, head_size, size, 0x7F) + b"\0" * 256
    package += struct.pack("<IIIII", head_size, 0, head_size + len(pool), 0, 0)
    package += pool + keys + type_chunk
    strings = _pool8([])
    return struct.pack("<HHII", 0x0002, 12, 12 + len(strings) + len(package), 1) + strings + package


def test_entries_sharing_one_long_style_map_are_read_once() -> None:
    # 20,000 entries x a 20,000-item map: 4 * 10^8 item reads if each entry re-read the map.
    data = _table(entries=20_000, map_count=20_000)
    start = time.monotonic()
    found = arsc.styles_with_flag(data, STYLE_ATTR)
    assert time.monotonic() - start < 2
    assert len(found) == 20_000


def test_style_map_longer_than_its_chunk_is_refused() -> None:
    with pytest.raises(arsc.ArscError, match="runs past its chunk"):
        arsc.styles_with_flag(_table(entries=1, map_count=1, stated_count=10_000_000), 1)


def test_internal_errors_are_not_reported_as_bad_archives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(paths: object) -> None:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(android_load, "load_apks", broken)
    with pytest.raises(RecursionError):
        android_load.load([tmp_path / "a.apk"])


def test_res_xml_decompression_is_budgeted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(android_load, "XML_CONFIGS_BUDGET", 10_000)
    files = {f"res/layout/l{i}.xml": b"\0" * 4000 for i in range(5)}
    with pytest.raises(LoadError, match="decompress to more than"):
        android_load.load([apk(tmp_path / "a.apk", fixture("release.axml"), files=files)])


def test_files_that_look_like_configs_have_a_smaller_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parsing is slow: 120 such files in a 194 KB bundle took 47 seconds."""
    files = {f"res/xml/p{i}.xml": b"-path" + bytes(4000) for i in range(3)}
    path = apk(tmp_path / "a.apk", fixture("release.axml"), files=files)
    android_load.load([path])
    monkeypatch.setattr(android_load, "XML_PARSED_BUDGET", 10_000)
    with pytest.raises(LoadError, match="file-sharing configs add up"):
        android_load.load([path])


def test_rule_values_are_type_checked_when_rules_load() -> None:
    good = {"source": "https://example.com", "checked": date(2026, 1, 1), "deadline": date.max}
    RuleBook({"a": {"b": good}})
    with pytest.raises(RuleError, match=r"\[a.b\] deadline should be date"):
        RuleBook({"a": {"b": {**good, "deadline": "2026-08-31"}}})
    with pytest.raises(RuleError, match="applies_from_target should be int"):
        RuleBook({"a": {**good, "applies_from_target": True}})
    with pytest.raises(RuleError, match="should be an https link"):
        RuleBook({"a": {**good, "play_source": "example.com"}})
    with pytest.raises(RuleError, match="no checked date"):
        RuleBook({"a": {"source": "https://example.com"}})


def test_shipped_rules_pass_validation() -> None:
    RuleBook.load()


def test_ios_layout_is_linear_in_files() -> None:
    # 2,000 frameworks with 50 files each: a list lookup per bundle was quadratic.
    names = ["Info.plist"] + [
        f"Frameworks/F{i}.framework/{'Info.plist' if j == 0 else f'r{j}.png'}"
        for i in range(2000)
        for j in range(50)
    ]
    start = time.monotonic()
    layout = _Layout(names)
    assert len(layout.owned) == 2001
    assert all(layout.host_of(p) == "" for p in layout.owned)
    assert time.monotonic() - start < 2
