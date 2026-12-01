"""Scans every F-Droid app updated in the last year with readytoship's Android checks.

It downloads only what the checks read: each APK's zip directory, its manifest and the first
bytes of each 64-bit native library (HTTP range requests), not whole APKs.

    python -I studies/fdroid/scan.py DATA_DIR [--limit N] [--workers 4]

DATA_DIR must hold F-Droid's index-v2.json (https://f-droid.org/repo/index-v2.json).
Writes DATA_DIR/scan.jsonl, one line per app; re-running skips apps already written.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import struct
import sys
import threading
import time
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from readytoship.android.checks import CHECKS
from readytoship.android.formats import axml, elf
from readytoship.android.manifest import from_tree
from readytoship.android.model import AndroidApp, NativeLib
from readytoship.core import Context, RuleBook, run

REPO = "https://f-droid.org/repo"
AS_OF = date(2026, 11, 30)
SINCE = datetime(2025, 11, 30, tzinfo=UTC)
ABIS_64 = ("arm64-v8a", "x86_64")
ELF_PREFIX = 16384  # program headers sit at the start of the file
MANY_LIBS = 100  # above this, download the whole APK once
EXTRA_MAX = 16384 + 64  # zipalign pads the local extra field up to a page
USER_AGENT = "readytoship-scan/0.1"
# python.org builds on macOS ship without CA certificates; fall back to the system's.
_CAFILE = os.environ.get("SSL_CERT_FILE") or (
    "/etc/ssl/cert.pem" if Path("/etc/ssl/cert.pem").exists() else None
)
TLS = ssl.create_default_context(cafile=_CAFILE)


def pick_apps(index: dict[str, Any]) -> list[dict[str, Any]]:
    """Latest version of each app added since SINCE; for per-ABI builds, the arm64 APK."""
    since_ms = SINCE.timestamp() * 1000
    picked = []
    for package, entry in sorted(index["packages"].items()):
        versions = list(entry.get("versions", {}).values())
        if not versions:
            continue
        newest = max(versions, key=lambda v: v["added"])
        if newest["added"] < since_ms:
            continue
        same = [
            v
            for v in versions
            if v["manifest"].get("versionName") == newest["manifest"].get("versionName")
        ]
        arm64 = [v for v in same if "arm64-v8a" in v["manifest"].get("nativecode", [])]
        universal = [v for v in same if not v["manifest"].get("nativecode")]
        chosen = max(arm64 or universal or same, key=lambda v: v["manifest"]["versionCode"])
        meta = entry.get("metadata", {})
        picked.append(
            {
                "package": package,
                "version": chosen["manifest"].get("versionName"),
                "file": chosen["file"]["name"],
                "size": chosen["file"]["size"],
                "added": datetime.fromtimestamp(chosen["added"] / 1000, UTC).date().isoformat(),
                "index_target_sdk": chosen["manifest"].get("usesSdk", {}).get("targetSdkVersion"),
                "index_nativecode": chosen["manifest"].get("nativecode", []),
                "categories": meta.get("categories", []),
            }
        )
    return picked


class RemoteZip:
    """Reads parts of a zip over HTTP range requests."""

    def __init__(self, url: str, size: int) -> None:
        self.url, self.size, self.bytes_read = url, size, 0
        self.whole: bytes | None = None
        tail = self._get(max(0, size - 65557), size - 1)
        at = tail.rfind(b"PK\x05\x06")
        if at < 0:
            raise ValueError("no end of central directory")
        cd_size, cd_offset = struct.unpack_from("<II", tail, at + 12)
        if cd_offset == 0xFFFFFFFF:
            raise ValueError("zip64 not supported")
        tail_start = max(0, size - 65557)
        if cd_offset >= tail_start:
            cd = tail[cd_offset - tail_start : cd_offset - tail_start + cd_size]
        else:
            cd = self._get(cd_offset, cd_offset + cd_size - 1)
        self.entries = self._entries(cd)

    def load_all(self) -> None:
        """Fetch the whole file once; later reads come from memory."""
        self.whole = self._get(0, self.size - 1)

    def _get(self, start: int, end: int) -> bytes:
        if self.whole is not None:
            return self.whole[start : end + 1]
        req = urllib.request.Request(
            self.url, headers={"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=60, context=TLS) as resp:
                    if resp.status != 206:
                        raise ValueError(f"server ignored the range ({resp.status})")
                    data: bytes = resp.read()
                    self.bytes_read += len(data)
                    return data
            except (OSError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
        raise AssertionError("unreachable")

    @staticmethod
    def _entries(cd: bytes) -> dict[str, tuple[int, int, int]]:
        entries, at = {}, 0
        while at + 46 <= len(cd) and cd[at : at + 4] == b"PK\x01\x02":
            method = struct.unpack_from("<H", cd, at + 10)[0]
            comp_size = struct.unpack_from("<I", cd, at + 20)[0]
            name_len, extra_len, comment_len = struct.unpack_from("<HHH", cd, at + 28)
            offset = struct.unpack_from("<I", cd, at + 42)[0]
            name = cd[at + 46 : at + 46 + name_len].decode("utf-8", "replace")
            entries[name] = (method, comp_size, offset)
            at += 46 + name_len + extra_len + comment_len
        return entries

    def read(self, name: str, limit: int | None = None) -> tuple[bytes, int, bool]:
        """The entry's (uncompressed) bytes, up to `limit`; its data offset; compressed?"""
        method, comp_size, offset = self.entries[name]
        want = comp_size if limit is None else min(comp_size, limit)
        raw = self._get(
            offset, min(self.size - 1, offset + 30 + len(name.encode()) + EXTRA_MAX + want)
        )
        if raw[:4] != b"PK\x03\x04":
            raise ValueError(f"bad local header for {name}")
        name_len, extra_len = struct.unpack_from("<HH", raw, 26)
        start = 30 + name_len + extra_len
        if start + want > len(raw):  # an unusually large extra field
            raw = raw + self._get(offset + len(raw), offset + start + want - 1)
        body = raw[start : start + want]
        if method == 0:
            return body, offset + start, False
        if method == 8:
            data = zlib.decompressobj(-15).decompress(body)
            return (data if limit is None else data[:limit]), offset + start, True
        raise ValueError(f"compression method {method}")


CTX = Context(today=AS_OF, rules=RuleBook.load())


def scan_one(app: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = dict(app)
    try:
        z = RemoteZip(REPO + app["file"], app["size"])
        manifest_bytes, _, _ = z.read("AndroidManifest.xml")
        m = from_tree(axml.parse(manifest_bytes))
        libs = []
        lib_names = [
            n for n in z.entries if n.startswith("lib/") and n.endswith(".so") and n.count("/") == 2
        ]
        wanted = [n for n in lib_names if n.split("/")[1] in ABIS_64]
        if len(wanted) > MANY_LIBS:  # one download beats thousands of small ones
            z.load_all()
        for name in lib_names:
            abi = name.split("/")[1]
            if abi not in ABIS_64:
                continue
            data, data_offset, compressed = z.read(name, limit=ELF_PREFIX)
            libs.append(NativeLib(name, abi, compressed, data_offset, data))
        android_app = AndroidApp((Path(app["file"]),), m, tuple(libs))
        findings = run(android_app, CHECKS, CTX).findings
        result.update(
            ok=True,
            bytes_read=z.bytes_read,
            target_sdk=m.target_sdk,
            min_sdk=m.min_sdk,
            is_game=m.is_game,
            app_opt_out=m.app_opts_out_of_resize,
            activities=len(m.activities),
            limited=[
                {
                    "name": a.name,
                    "launcher": a.is_launcher,
                    "limits": a.restrictions,
                    "opt_out": a.opts_out_of_resize,
                }
                for a in m.activities
                if a.restrictions
            ],
            libs_32_only=bool(lib_names) and not libs,
            libs_64=[_lib_facts(lib) for lib in libs],
            findings=[
                {"check": f.check, "level": f.level.label, "subject": f.subject} for f in findings
            ],
        )
    except (OSError, ValueError, KeyError, axml.AxmlError, zlib.error, struct.error) as e:
        result.update(ok=False, error=f"{type(e).__name__}: {e}")
    return result


def _lib_facts(lib: NativeLib) -> dict[str, Any]:
    try:
        aligns = [s.align for s in elf.parse(lib.data).load_segments]
    except elf.ElfError as e:
        return {"path": lib.path, "error": str(e)}
    return {
        "path": lib.path,
        "min_load_align": min(aligns) if aligns else None,
        "compressed": lib.compressed,
        "zip_offset_ok": lib.compressed or lib.data_offset % 16384 == 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    index = json.loads((args.data_dir / "index-v2.json").read_text())
    apps = pick_apps(index)[: args.limit]
    out_path = args.data_dir / "scan.jsonl"
    done = set()
    if out_path.exists():
        done = {json.loads(line)["package"] for line in out_path.read_text().splitlines() if line}
    todo = [a for a in apps if a["package"] not in done]
    print(f"{len(apps)} apps picked, {len(done)} already scanned, {len(todo)} to go", flush=True)

    lock = threading.Lock()
    started, finished = time.monotonic(), 0
    with out_path.open("a") as out, ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(scan_one, a) for a in todo]
        for future in as_completed(futures):
            row = future.result()
            with lock:
                out.write(json.dumps(row) + "\n")
                out.flush()
                finished += 1
                if finished % 100 == 0 or finished == len(todo):
                    rate = finished / (time.monotonic() - started)
                    print(f"{finished}/{len(todo)} ({rate:.1f}/s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
