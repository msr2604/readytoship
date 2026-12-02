"""Fetch an APK/IPA for the precision study.

full mode:  download the whole file with curl, verify SHA-256 against the census row.
range mode: (large files only) read just the named zip entries over HTTP Range requests with
            Python's stdlib zipfile (not readytoship's reader) and repack them into a small
            local zip; the remote Content-Length is checked against the census size. The census
            SHA-256 cannot be checked in this mode; results.jsonl records the mode.

Usage (as a module): fetch_full(url, sha256, dest) / fetch_range(url, size, members, dest)
"""

import hashlib
import io
import subprocess
import urllib.request
import zipfile

UA = "precision-study/1.0 (research; polite sequential downloads)"
BYTES = {"full": 0, "range": 0}


def fetch_full(url: str, sha256: str, dest: str) -> dict:
    subprocess.run(["curl", "-sSfL", "--retry", "3", "-A", UA, "-o", dest, url], check=True)
    h = hashlib.sha256()
    n = 0
    with open(dest, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
            n += len(block)
    BYTES["full"] += n
    got = h.hexdigest()
    return {"mode": "full", "bytes": n, "sha256_ok": got == sha256, "sha256": got}


class HTTPRangeFile(io.RawIOBase):
    def __init__(self, url: str):
        self.url = url
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req) as r:
            self.url = r.geturl()
            self.size = int(r.headers["Content-Length"])
        self.pos = 0
        self.read_bytes = 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        if n == 0 or self.pos >= self.size:
            return b""
        end = min(self.pos + n, self.size) - 1
        req = urllib.request.Request(
            self.url, headers={"User-Agent": UA, "Range": f"bytes={self.pos}-{end}"}
        )
        with urllib.request.urlopen(req) as r:
            data = r.read()
        self.pos += len(data)
        self.read_bytes += len(data)
        return data

    def readinto(self, b):
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


def fetch_range(url: str, size: int, want, dest: str) -> dict:
    """want: callable(name) -> bool selecting the entries to copy."""
    f = HTTPRangeFile(url)
    z = zipfile.ZipFile(io.BufferedReader(f, buffer_size=1 << 16))
    names = [i.filename for i in z.infolist() if want(i.filename)]
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as out:
        for name in names:
            out.writestr(name, z.read(name))
    BYTES["range"] += f.read_bytes
    return {
        "mode": "range",
        "bytes": f.read_bytes,
        "remote_size": f.size,
        "size_ok": f.size == size,
        "members": names,
        "all_names": [i.filename for i in z.infolist()],
    }
