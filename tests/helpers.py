"""Builds small APKs and ELF files for the tests."""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
PAGE = 16384


def manifest(name: str) -> bytes:
    """A manifest compiled by aapt2 (see fixtures/make.sh)."""
    return (FIXTURES / f"{name}.axml").read_bytes()


def elf(aligns: list[int], is_64: bool = True) -> bytes:
    """A little-endian ELF with one PT_LOAD segment per alignment given."""
    if is_64:
        header = bytearray(64)
        header[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<QHH", header, 0x20, 64, 0, 0)
        struct.pack_into("<HH", header, 0x36, 56, len(aligns))
        phdrs = b"".join(
            struct.pack("<IIQQQQQQ", 1, 5, 0, i * PAGE, i * PAGE, 16, 16, a)
            for i, a in enumerate(aligns)
        )
    else:
        header = bytearray(52)
        header[:6] = b"\x7fELF\x01\x01"
        struct.pack_into("<I", header, 0x1C, 52)
        struct.pack_into("<HH", header, 0x2A, 32, len(aligns))
        phdrs = b"".join(
            struct.pack("<IIIIIIII", 1, 0, i * PAGE, i * PAGE, 16, 16, 5, a)
            for i, a in enumerate(aligns)
        )
    return bytes(header) + phdrs


@dataclass(frozen=True)
class Lib:
    path: str
    data: bytes
    stored: bool = True
    aligned: bool = True  # only matters when stored


def apk(
    path: Path,
    manifest_bytes: bytes,
    libs: tuple[Lib, ...] = (),
    files: dict[str, bytes] | None = None,
) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", manifest_bytes, zipfile.ZIP_DEFLATED)
        for name, data in (files or {}).items():
            zf.writestr(name, data, zipfile.ZIP_DEFLATED)
        for lib in libs:
            info = zipfile.ZipInfo(lib.path)
            info.compress_type = zipfile.ZIP_STORED if lib.stored else zipfile.ZIP_DEFLATED
            if lib.stored:
                info.extra = _padding(zf.fp.tell(), lib.path, lib.aligned)  # type: ignore[union-attr]
            zf.writestr(info, lib.data)
    return path


def _padding(header_at: int, name: str, aligned: bool) -> bytes:
    """An extra field (zipalign's 0xD935 id) that moves the data to a 16 KB boundary,
    or one byte past it when `aligned` is False."""
    start = header_at + 30 + len(name.encode()) + 4  # the extra's own 4-byte header
    pad = (-start) % PAGE
    if not aligned:
        pad = (pad + 1) % PAGE
    return struct.pack("<HH", 0xD935, pad) + b"\0" * pad


# --- App Bundles ---------------------------------------------------------------------------


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb(number: int, value: int | bytes) -> bytes:
    """One protobuf field: a varint for ints, length-delimited for bytes."""
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    return _varint(number << 3 | 2) + _varint(len(value)) + value


def bundle_config(enabled: bool | None = True, alignment: int | None = 2) -> bytes:
    """BundleConfig {optimizations {uncompress_native_libraries {enabled, alignment}}}."""
    if enabled is None:
        return b""
    inner = pb(1, int(enabled)) + (pb(2, alignment) if alignment is not None else b"")
    return pb(2, pb(2, inner))


def aab(
    path: Path,
    manifest_pb: bytes,
    libs: dict[str, bytes] | None = None,
    config: bytes | None = None,
    resources_pb: bytes | None = None,
    files: dict[str, bytes] | None = None,
) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("base/manifest/AndroidManifest.xml", manifest_pb)
        for name, data in (files or {}).items():
            zf.writestr(name, data)
        for name, data in (libs or {}).items():
            zf.writestr(f"base/lib/{name}", data)
        if config is not None:
            zf.writestr("BundleConfig.pb", config)
        if resources_pb is not None:
            zf.writestr("base/resources.pb", resources_pb)
    return path


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# --- Signatures ------------------------------------------------------------------------------

DEBUG_SUBJECT = (("C", "US"), ("O", "Android"), ("CN", "Android Debug"))
_OIDS = {"CN": b"\x55\x04\x03", "C": b"\x55\x04\x06", "O": b"\x55\x04\x0a"}


def der(tag: int, body: bytes) -> bytes:
    size = len(body)
    if size < 0x80:
        return bytes((tag, size)) + body
    raw = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes((tag, 0x80 | len(raw))) + raw + body


def certificate(subject: tuple[tuple[str, str], ...] = DEBUG_SUBJECT) -> bytes:
    """An X.509 certificate with this subject (and issuer); key and signature are filler."""
    name = der(
        0x30,
        b"".join(
            der(0x31, der(0x30, der(0x06, _OIDS[k]) + der(0x13, v.encode()))) for k, v in subject
        ),
    )
    algorithm = der(0x30, der(0x06, b"\x2a\x86\x48\x86\xf7\x0d\x01\x01\x0b") + b"\x05\x00")
    validity = der(0x30, der(0x17, b"260101000000Z") + der(0x17, b"560101000000Z"))
    key = der(0x30, algorithm + der(0x03, b"\x00" + b"\x01" * 140))  # long enough for 0x81
    tbs = der(
        0x30,
        der(0xA0, der(0x02, b"\x02"))
        + der(0x02, b"\x01")
        + algorithm
        + name
        + validity
        + name
        + key,
    )
    return der(0x30, tbs + algorithm + der(0x03, b"\x00" + b"\x02" * 64))


def pkcs7(*certs: bytes) -> bytes:
    """A JAR signature block (META-INF/CERT.RSA): PKCS #7 SignedData with these certificates."""
    data = der(0x30, der(0x06, b"\x2a\x86\x48\x86\xf7\x0d\x01\x07\x01"))
    signed = (
        der(0x02, b"\x01") + der(0x31, b"") + data + der(0xA0, b"".join(certs)) + der(0x31, b"")
    )
    return der(
        0x30, der(0x06, b"\x2a\x86\x48\x86\xf7\x0d\x01\x07\x02") + der(0xA0, der(0x30, signed))
    )


def _prefixed(data: bytes) -> bytes:
    return struct.pack("<I", len(data)) + data


def signing_block(cert: bytes, scheme: int = 0x7109871A) -> bytes:
    """An APK Signing Block with one signer of this scheme (v2 by default) and certificate."""
    signed_data = _prefixed(b"") + _prefixed(_prefixed(cert)) + _prefixed(b"")
    signer = _prefixed(signed_data) + _prefixed(b"") + _prefixed(b"")
    value = _prefixed(_prefixed(signer))
    pair = struct.pack("<QI", len(value) + 4, scheme) + value
    size = len(pair) + 24
    return struct.pack("<Q", size) + pair + struct.pack("<Q", size) + b"APK Sig Block 42"


def with_signing_block(path: Path, block: bytes) -> Path:
    """Inserts an APK Signing Block before the central directory, as apksigner does."""
    data = path.read_bytes()
    eocd = data.rindex(b"PK\x05\x06")
    (cd_offset,) = struct.unpack_from("<I", data, eocd + 16)
    tail = bytearray(data[cd_offset:])
    struct.pack_into("<I", tail, eocd - cd_offset + 16, cd_offset + len(block))
    path.write_bytes(data[:cd_offset] + block + bytes(tail))
    return path


# --- DEX files ------------------------------------------------------------------------------


def dex(classes: tuple[str, ...] = (), markers: tuple[str, ...] = (), pad: int = 0) -> bytes:
    """A DEX file that defines `classes` (dotted names) and holds the marker strings given
    (such as '~~R8{"backend":"dex","compilation-mode":"release"}'), padded with `pad` bytes."""
    strings = sorted({f"L{c.replace('.', '/')};" for c in classes} | set(markers))
    index = {s: i for i, s in enumerate(strings)}
    descriptors = sorted(f"L{c.replace('.', '/')};" for c in set(classes))
    header = 0x70
    string_ids_off = header
    type_ids_off = string_ids_off + 4 * len(strings)
    class_defs_off = type_ids_off + 4 * len(descriptors)
    data_off = class_defs_off + 32 * len(descriptors)
    data = bytearray()
    offsets = []
    for s in strings:
        offsets.append(data_off + len(data))
        raw = s.encode()
        data += _uleb(len(s)) + raw + b"\0"
    out = bytearray(header)
    out[:8] = b"dex\n035\0"
    struct.pack_into(
        "<IIII", out, 0x38, len(strings), string_ids_off, len(descriptors), type_ids_off
    )
    struct.pack_into("<II", out, 0x60, len(descriptors), class_defs_off)
    out += b"".join(struct.pack("<I", o) for o in offsets)
    out += b"".join(struct.pack("<I", index[d]) for d in descriptors)
    out += b"".join(struct.pack("<I", i) + b"\0" * 28 for i in range(len(descriptors)))
    out += data + b"\0" * pad
    return bytes(out)


def _uleb(n: int) -> bytes:
    return _varint(n)


R8 = '~~R8{"backend":"dex","compilation-mode":"release","min-api":24}'
D8 = '~~D8{"backend":"dex","compilation-mode":"release","min-api":24}'
