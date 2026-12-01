"""Scans every F-Droid app updated in the last year with all of readytoship's Android checks.

The APK is never downloaded whole. It is opened as a seekable remote file (HTTP range
requests, cached per APK) and handed to readytoship's own loader, `load.load_apks`, so the
app model is built exactly as `readytoship check app.apk` builds it. The loader reads the zip
directory, AndroidManifest.xml, resources.arsc (edge-to-edge opt-outs) and the ELF headers of
every native library; only those byte ranges are fetched.

    python -I studies/fdroid/scan.py DATA_DIR [--out OUT_DIR] [--limit N] [--workers 4]
                                    [--retry-errors]

DATA_DIR must hold F-Droid's index-v2.json (https://f-droid.org/repo/index-v2.json).
Writes OUT_DIR/scan.jsonl (OUT_DIR defaults to DATA_DIR), one line per app; re-running skips
apps already written. --retry-errors scans again the apps whose row is an error other than
HTTP 404 and appends the new row; readers keep the last row per package.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import http.client
import json
import os
import ssl
import sys
import threading
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from readytoship import __version__
from readytoship import advice
from readytoship.android import SUPPORT
from readytoship.android.formats import axml, elf
from readytoship.android.model import AndroidApp, NativeLib
from readytoship.core import Context, LoadError, RuleBook, run

# The loader module itself (readytoship.android re-exports its `load` function under that name).
android_load = importlib.import_module("readytoship.android.load")

REPO = "https://f-droid.org/repo"
AS_OF = date(2026, 11, 30)
SINCE = datetime(2025, 11, 30, tzinfo=UTC)
ABIS_64 = ("arm64-v8a", "x86_64")
# The loader reads LIB_PREFIX bytes of a library and then, only if the ELF program headers
# reach further, up to their end. Program headers sit at byte 64 in real libraries, so a 16 KB
# first read gives the loader exactly the bytes it keeps with its 64 KB default (it keeps the
# bytes up to the end of the program headers either way) at a quarter of the traffic.
android_load.LIB_PREFIX = 16 * 1024
MANY_LIBS = 100  # above this many libraries, download the whole APK once
# One request per zip entry covers its local header, a zipalign-padded extra field (up to a
# page) and the first 16 KB of its data, which is all the loader reads of a library.
READ_AHEAD = 30 + 512 + 16384 + 64 + 16384
USER_AGENT = "readytoship-fdroid-census/" + __version__
# python.org builds on macOS ship without CA certificates; fall back to the system's.
_CAFILE = os.environ.get("SSL_CERT_FILE") or (
    "/etc/ssl/cert.pem" if Path("/etc/ssl/cert.pem").exists() else None
)
TLS = ssl.create_default_context(cafile=_CAFILE)
CTX = Context(today=AS_OF, rules=RuleBook.load())
CHECKS = SUPPORT.checks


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
                "version_code": chosen["manifest"].get("versionCode"),
                "file": chosen["file"]["name"],
                "size": chosen["file"]["size"],
                "sha256": chosen["file"].get("sha256"),
                "added": datetime.fromtimestamp(chosen["added"] / 1000, UTC).date().isoformat(),
                "index_target_sdk": chosen["manifest"].get("usesSdk", {}).get("targetSdkVersion"),
                "index_min_sdk": chosen["manifest"].get("usesSdk", {}).get("minSdkVersion"),
                "index_nativecode": chosen["manifest"].get("nativecode", []),
                "index_features": [
                    f.get("name") for f in chosen["manifest"].get("features", []) or []
                ],
                "categories": meta.get("categories", []),
            }
        )
    return picked


class HttpError(OSError):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


_local = threading.local()


def _connection(host: str) -> http.client.HTTPSConnection:
    conn: http.client.HTTPSConnection | None = getattr(_local, "conn", None)
    if conn is None:
        conn = http.client.HTTPSConnection(host, timeout=60, context=TLS)
        _local.conn = conn
    return conn


def _drop_connection() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
    _local.conn = None


class RemoteApk:
    """A read-only, seekable view of a remote file, fetched with HTTP range requests and cached
    by byte range. zipfile and readytoship's loader read it like a local file."""

    def __init__(self, url: str, size: int) -> None:
        parts = urlsplit(url)
        self.host, self.path = parts.netloc, parts.path
        self.url, self.size = url, size
        self.bytes_read = self.requests = 0
        self._starts: list[int] = []  # sorted, non-overlapping cached segments
        self._data: list[bytes] = []
        self._pos = 0
        # The zip's end records sit in the last 64 KB; zipfile reads them first.
        self._fetch(max(0, size - 65557), size - 1)

    # --- the loader treats a path as something it can open; this object is its own file ---
    suffix = ".apk"

    def open(self, mode: str = "rb") -> RemoteApk:
        return self

    def __enter__(self) -> RemoteApk:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def __str__(self) -> str:
        return self.url

    # --- file protocol ---
    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = 0) -> int:
        base = {0: 0, 1: self._pos, 2: self.size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def close(self) -> None:
        return None

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            n = self.size - self._pos
        n = min(n, self.size - self._pos)
        if n <= 0:
            return b""
        out = bytearray()
        pos, end = self._pos, self._pos + n
        while pos < end:
            seg = self._segment(pos)
            if seg is not None:
                start, data = seg
                chunk = data[pos - start : end - start]
                out += chunk
                pos += len(chunk)
                continue
            nxt = self._next_start(pos)
            fetch_end = min(self.size, max(end, pos + READ_AHEAD), nxt) - 1
            self._fetch(pos, fetch_end)
        self._pos = end
        return bytes(out)

    def load_all(self) -> None:
        """Fetch the whole file once; later reads come from memory."""
        self._starts, self._data = [], []
        self._fetch(0, self.size - 1)

    def _segment(self, pos: int) -> tuple[int, bytes] | None:
        i = bisect_right(self._starts, pos) - 1
        if i >= 0 and pos < self._starts[i] + len(self._data[i]):
            return self._starts[i], self._data[i]
        return None

    def _next_start(self, pos: int) -> int:
        i = bisect_right(self._starts, pos)
        return self._starts[i] if i < len(self._starts) else self.size

    def _fetch(self, start: int, end: int) -> None:
        data = self._get(start, end)
        i = bisect_right(self._starts, start)
        self._starts.insert(i, start)
        self._data.insert(i, data)

    def _get(self, start: int, end: int) -> bytes:
        headers = {"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
        for attempt in range(5):
            try:
                conn = _connection(self.host)
                conn.request("GET", self.path, headers=headers)
                resp = conn.getresponse()
                body = resp.read()
                if resp.status == 404:
                    raise HttpError(404, self.url)
                if resp.status in (429, 500, 502, 503, 504):
                    raise HttpError(resp.status, self.url)
                if resp.status != 206:
                    raise HttpError(resp.status, self.url)
                total = (resp.getheader("Content-Range") or "").rpartition("/")[2]
                if total.isdigit() and int(total) != self.size:
                    raise ValueError(f"file is {total} bytes, the index says {self.size}")
                if len(body) != end - start + 1:
                    raise OSError(f"short read: {len(body)} of {end - start + 1} bytes")
                self.bytes_read += len(body)
                self.requests += 1
                return body
            except HttpError as e:
                if e.status == 404 or e.status not in (429, 500, 502, 503, 504) or attempt == 4:
                    raise
                _drop_connection()
                time.sleep(5 * 2**attempt)
            except (OSError, http.client.HTTPException) as e:
                _drop_connection()
                if attempt == 4:
                    raise OSError(f"{type(e).__name__}: {e}") from e
                time.sleep(2**attempt)
        raise AssertionError("unreachable")


def scan_one(app: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = dict(app)
    started = time.monotonic()
    remote: RemoteApk | None = None
    try:
        remote = RemoteApk(REPO + app["file"], app["size"])
        zf = android_load._open_zip(remote)  # type: ignore[arg-type]
        names = zf.namelist()
        if sum(android_load._is_lib(i) for i in zf.infolist()) > MANY_LIBS:
            remote.load_all()  # one download beats thousands of small ones
            zf = android_load._open_zip(remote)  # type: ignore[arg-type]
        tree = axml.parse(android_load._read(zf, "AndroidManifest.xml", android_load.MANIFEST_MAX))
        android_app = android_load.load_apks([remote])  # type: ignore[list-item]
        result.update(ok=True, **_facts(android_app, tree, names))
    except HttpError as e:
        result.update(ok=False, http_status=e.status, error=f"HttpError: {e}")
    except (LoadError, OSError, ValueError, KeyError, EOFError, axml.AxmlError) as e:
        result.update(ok=False, error=f"{type(e).__name__}: {e}")
    except Exception as e:  # noqa: BLE001 - record it; one bad APK must not stop the census
        result.update(ok=False, error=f"unexpected {type(e).__name__}: {e}")
    result.update(
        bytes_read=remote.bytes_read if remote else 0,
        requests=remote.requests if remote else 0,
        seconds=round(time.monotonic() - started, 2),
    )
    return result


def _facts(app: AndroidApp, tree: axml.Element, names: list[str]) -> dict[str, Any]:
    m = app.manifest
    built_with = advice.frameworks(SUPPORT.platform, app.facts())
    report = run(app, CHECKS, CTX, [advice.advisor(built_with)])
    libs_64 = [lib for lib in app.native_libs if lib.abi in ABIS_64]
    return {
        "package_in_manifest": m.package,
        "target_sdk": m.target_sdk,
        "target_sdk_codename": m.target_sdk_codename,
        "target_sdk_is_reference": m.target_sdk_is_reference,
        "min_sdk": m.min_sdk,
        "form_factor": m.form_factor.value,
        "features": [
            {
                "name": axml_str(f, "name"),
                "required": (v.as_bool() if (v := f.attrs.get("required")) else None),
            }
            for f in tree.find_all("uses-feature")
            if axml_str(f, "name")
        ],
        "is_game": m.is_game,
        "frameworks": built_with,
        "app_opt_out": m.app_opts_out_of_resize,
        "activities": len(m.activities),
        "limited": [
            {
                "name": a.name,
                "launcher": a.is_launcher,
                "limits": a.restrictions,
                "opt_out": a.opts_out_of_resize,
            }
            for a in m.activities
            if a.restrictions
        ],
        "services": len(m.services),
        "foreground_services": [
            {"name": s.name, "types": s.foreground_types}
            for s in m.services
            if s.foreground_types is not None or s.types_by_reference
        ],
        "permissions": sorted({p.name for p in m.permissions if p.max_sdk is None}),
        "has_arsc": android_load._ARSC in names,
        "arsc_read": app.edge_to_edge_opt_outs is not None,
        "e2e_opt_out_themes": sorted((app.edge_to_edge_opt_outs or {}).values()),
        "e2e_maybe_themes": sorted(app.edge_to_edge_maybe.values()),
        "libs_all": len(app.native_libs),
        "lib_abis": sorted({lib.abi for lib in app.native_libs}),
        "libs_32_only": bool(app.native_libs) and not libs_64,
        "libs_64": [_lib_facts(lib) for lib in libs_64],
        "findings": [
            {
                "check": f.check,
                "level": f.level.label,
                "subject": f.subject,
                "title": f.title,
                "owner": f.owner,
                "evidence": [e.detail for e in f.evidence],
            }
            for f in report.findings
        ],
        "check_errors": [f"{e.check}: {e.message}" for e in report.errors],
        "stale_rules": list(report.stale_rules),
    }


def axml_str(el: axml.Element, name: str) -> str | None:
    value = el.attrs.get(name)
    return value.as_str() if value else None


def _lib_facts(lib: NativeLib) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "path": lib.path,
        "compressed": lib.compressed,
        "data_offset": lib.data_offset,
        "zip_offset_ok": lib.compressed or (lib.data_offset or 0) % 16384 == 0,
        "is_elf": lib.data.startswith(b"\x7fELF"),
    }
    if not facts["is_elf"]:
        return facts
    try:
        parsed = elf.parse(lib.data)
    except elf.ElfError as e:
        facts["error"] = str(e)
        return facts
    aligns = [s.align for s in parsed.load_segments]
    facts["min_load_align"] = min(aligns) if aligns else None
    facts["relro_ends"] = [hex(s.vaddr + s.memsz) for s in parsed.relro_segments]
    return facts


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args()

    index_path = args.data_dir / "index-v2.json"
    print(f"readytoship {__version__}; index {index_path} sha256 {_sha256(index_path)}", flush=True)
    index = json.loads(index_path.read_text())
    apps = pick_apps(index)[: args.limit]
    out_dir = args.out or args.data_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "scan.jsonl"
    last: dict[str, dict[str, Any]] = {}
    if out_path.exists():
        for line in out_path.read_text().splitlines():
            if line:
                row = json.loads(line)
                last[row["package"]] = row
    if args.retry_errors:
        done = {p for p, r in last.items() if r["ok"] or r.get("http_status") == 404}
    else:
        done = set(last)
    todo = [a for a in apps if a["package"] not in done]
    print(f"{len(apps)} apps picked, {len(done)} already scanned, {len(todo)} to go", flush=True)

    lock = threading.Lock()
    started, finished, failed = time.monotonic(), 0, 0
    with out_path.open("a") as out, ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(scan_one, a) for a in todo]
        for future in as_completed(futures):
            row = future.result()
            row["scanned_at"] = datetime.now(UTC).isoformat(timespec="seconds")
            with lock:
                out.write(json.dumps(row) + "\n")
                out.flush()
                finished += 1
                failed += not row["ok"]
                if finished % 50 == 0 or finished == len(todo):
                    rate = finished / (time.monotonic() - started)
                    print(f"{finished}/{len(todo)} ({rate:.2f}/s, {failed} errors)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
