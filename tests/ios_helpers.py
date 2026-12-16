"""Builds small iOS apps (.app folders and .ipa files) for the tests."""

from __future__ import annotations

import plistlib
import struct
import zipfile
from pathlib import Path
from typing import Any

_MH_MAGIC_64 = 0xFEEDFACF
_CPU_ARM64 = 0x0100000C
_LC_SYMTAB = 0x2
_LC_SEGMENT_64 = 0x19
_N_UNDF_EXT = 0x01
_N_SECT_EXT = 0x0F


def macho(
    imports: list[str],
    defines: tuple[str, ...] = (),
    extra: bytes = b"",
    data: bytes = b"",
    cryptid: int | None = None,
) -> bytes:
    """A 64-bit Mach-O whose symbol table imports `imports` and defines `defines`.

    `extra` holds Objective-C selector names (NUL-separated) and is placed in a
    __TEXT,__objc_methname section, as a compiler does. `data` goes into a __DATA section
    (for example framework metadata that merely contains selector-like strings). `cryptid` adds
    the encryption command Xcode writes with 0 and the App Store sets to 1; the caller scrambles
    `extra` itself."""
    names = list(imports) + list(defines)
    strings = b"\0" + b"".join(n.encode() + b"\0" for n in names)
    sections = [(b"__objc_methname", b"__TEXT", extra), (b"__metadata", b"__DATA", data)]
    header_size, seg_size, sym_size = 32, 72 + 80, 24
    crypt = b"" if cryptid is None else struct.pack("<6I", 0x2C, 24, 0, 0, cryptid, 0)
    ncmds = len(sections) + 1 + bool(crypt)
    sizeofcmds = seg_size * len(sections) + sym_size + len(crypt)
    symoff = header_size + sizeofcmds
    stroff = symoff + 16 * len(names)
    at = stroff + len(strings)
    out = bytearray(
        struct.pack("<IiiIIIII", _MH_MAGIC_64, _CPU_ARM64, 0, 2, ncmds, sizeofcmds, 0, 0)
    )
    for sect, seg, body in sections:
        out += struct.pack("<II16sQQQQiiII", _LC_SEGMENT_64, seg_size, seg, 0, len(body), at,
                           len(body), 7, 7, 1, 0)  # fmt: skip
        out += struct.pack("<16s16sQQIIIIIIII", sect, seg, 0, len(body), at, 0, 0, 0, 0, 0, 0, 0)
        at += len(body)
    out += struct.pack("<IIIIII", _LC_SYMTAB, sym_size, symoff, len(names), stroff, len(strings))
    out += crypt
    strx = 1
    for i, name in enumerate(names):
        ntype = _N_UNDF_EXT if i < len(imports) else _N_SECT_EXT
        out += struct.pack("<IBBHQ", strx, ntype, 0 if ntype == _N_UNDF_EXT else 1, 0, 0)
        strx += len(name.encode()) + 1
    return bytes(out) + strings + extra + data


def fat(*slices: bytes) -> bytes:
    """A universal binary holding the given thin slices."""
    header = struct.pack(">II", 0xCAFEBABE, len(slices))
    offset = 4096
    entries, body = b"", b""
    for s in slices:
        entries += struct.pack(">iiIII", _CPU_ARM64, 0, offset + len(body), len(s), 12)
        body += s
    return (header + entries).ljust(offset, b"\0") + body


# A valid approved reason for each category, so manifests built here pass privacy-reasons.
REASON = {
    "NSPrivacyAccessedAPICategoryFileTimestamp": "C617.1",
    "NSPrivacyAccessedAPICategorySystemBootTime": "35F9.1",
    "NSPrivacyAccessedAPICategoryDiskSpace": "E174.1",
    "NSPrivacyAccessedAPICategoryActiveKeyboards": "3EC4.1",
    "NSPrivacyAccessedAPICategoryUserDefaults": "CA92.1",
}


def manifest(*categories: str, reasons: list[str] | None = None) -> bytes:
    return plistlib.dumps(
        {
            "NSPrivacyTracking": False,
            "NSPrivacyAccessedAPITypes": [
                {
                    "NSPrivacyAccessedAPIType": c,
                    "NSPrivacyAccessedAPITypeReasons": reasons or [REASON.get(c, "CA92.1")],
                }
                for c in categories
            ],
        }
    )


def info(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "CFBundleIdentifier": "com.example.app",
        "CFBundleName": "Example",
        "CFBundleExecutable": "Example",
        "DTXcode": "2600",
        "DTSDKName": "iphoneos26.0",
        "MinimumOSVersion": "15.0",
        "UIDeviceFamily": [1, 2],
        "UILaunchStoryboardName": "LaunchScreen",
        "ITSAppUsesNonExemptEncryption": False,
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def app_files(info_plist: dict[str, Any], files: dict[str, bytes]) -> dict[str, bytes]:
    out = {"Info.plist": plistlib.dumps(info_plist, fmt=plistlib.FMT_BINARY)}
    if isinstance(name := info_plist.get("CFBundleExecutable"), str):
        out[name] = macho([])  # every app has one; a test can replace it
    out.update(files)
    return out


def write_app(root: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    return root


def write_ipa(path: Path, files: dict[str, bytes], app_name: str = "Example.app") -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(f"Payload/{app_name}/{name}", data)
    return path
