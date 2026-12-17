"""Signing certificates: the subject names of the certificates in a JAR (v1) signature block
(META-INF/*.RSA, *.DSA, *.EC: PKCS #7 SignedData) and in an APK Signing Block (schemes v2
and v3). Only the DER needed to reach each certificate's subject is read; signatures are not
verified."""

from __future__ import annotations

import struct
from typing import BinaryIO

SUBJECT_MAX = 64  # attributes kept from one subject; real ones have under ten
CERTS_MAX = 16  # certificates read from one signature block
BLOCK_MAX = 16 * 1024 * 1024  # an APK Signing Block larger than this is not read
EOCD_SEARCH = 0xFFFF + 22  # the end of central directory record ends the file, plus a comment

# APK Signing Block pair ids for signature schemes v2, v3 and v3.1.
SCHEMES = {0x7109871A: "v2", 0xF05368C0: "v3", 0x1B93AD61: "v3.1"}
_MAGIC = b"APK Sig Block 42"

# X.520 attribute types, as they appear in a distinguished name (OIDs in DER).
_NAMES = {
    bytes((0x55, 0x04, 0x03)): "CN",
    bytes((0x55, 0x04, 0x06)): "C",
    bytes((0x55, 0x04, 0x07)): "L",
    bytes((0x55, 0x04, 0x08)): "ST",
    bytes((0x55, 0x04, 0x0A)): "O",
    bytes((0x55, 0x04, 0x0B)): "OU",
}
_SIGNED_DATA = bytes((0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x07, 0x02))  # 1.2.840.113549.1.7.2

Subject = tuple[tuple[str, str], ...]


class SigningError(ValueError):
    """The signature data is malformed."""


def _tlv(data: bytes, pos: int, end: int) -> tuple[int, int, int]:
    """(tag, start of contents, end of contents) of the DER element at pos."""
    if pos + 2 > end:
        raise SigningError("truncated DER element")
    tag, first = data[pos], data[pos + 1]
    pos += 2
    if first < 0x80:
        size = first
    else:
        count = first & 0x7F
        if count == 0 or count > 4 or pos + count > end:
            raise SigningError("bad DER length")
        size = int.from_bytes(data[pos : pos + count], "big")
        pos += count
    if pos + size > end:
        raise SigningError("DER element runs past its parent")
    return tag, pos, pos + size


Element = tuple[int, int, int, int]  # tag, start of contents, end, start of the element


def _children(data: bytes, start: int, end: int) -> list[Element]:
    found = []
    pos = start
    while pos < end:
        tag, inner, after = _tlv(data, pos, end)
        found.append((tag, inner, after, pos))
        pos = after
    return found


def _expect(element: tuple[int, ...], tag: int) -> tuple[int, int]:
    if element[0] != tag:
        raise SigningError(f"expected DER tag {tag:#x}, found {element[0]:#x}")
    return element[1], element[2]


def pkcs7_certificates(data: bytes) -> list[bytes]:
    """The DER certificates in a PKCS #7 SignedData block, as a JAR signature holds them."""
    outer = _expect(_tlv(data, 0, len(data)), 0x30)
    content = _children(data, *outer)
    if len(content) < 2 or data[slice(*_expect(content[0], 0x06))] != _SIGNED_DATA:
        raise SigningError("not PKCS #7 SignedData")
    explicit = _expect(content[1], 0xA0)
    signed = _children(data, *_expect(_tlv(data, explicit[0], explicit[1]), 0x30))
    # version, digestAlgorithms, encapContentInfo, then [0] IMPLICIT certificates (optional).
    certs = [el for el in signed[3:] if el[0] == 0xA0]
    if not certs:
        return []
    children = _children(data, certs[0][1], certs[0][2])[:CERTS_MAX]
    return [data[begin:after] for tag, _, after, begin in children if tag == 0x30]


def subject(cert: bytes) -> Subject:
    """The subject of an X.509 certificate, as (attribute, value) pairs in order."""
    data = cert
    certificate = _children(data, *_expect(_tlv(data, 0, len(data)), 0x30))
    if not certificate:
        raise SigningError("empty certificate")
    tbs = _children(data, *_expect(certificate[0], 0x30))
    if tbs and tbs[0][0] == 0xA0:  # [0] version
        tbs = tbs[1:]
    # serialNumber, signature, issuer, validity, subject
    if len(tbs) < 5:
        raise SigningError("short TBSCertificate")
    found: list[tuple[str, str]] = []
    for rdn in _children(data, *_expect(tbs[4], 0x30)):
        for pair in _children(data, *_expect(rdn, 0x31)):
            parts = _children(data, *_expect(pair, 0x30))
            if len(parts) != 2:
                continue
            oid = data[slice(*_expect(parts[0], 0x06))]
            name = _NAMES.get(oid)
            if name is not None:
                found.append((name, _string(data, parts[1])))
            if len(found) >= SUBJECT_MAX:
                return tuple(found)
    return tuple(found)


def _string(data: bytes, element: Element) -> str:
    tag, start, end, _ = element
    raw = data[start:end]
    if tag == 0x1E:  # BMPString
        return raw.decode("utf-16-be", "replace")
    if tag == 0x0C:  # UTF8String
        return raw.decode("utf-8", "replace")
    return raw.decode("latin-1")  # PrintableString, IA5String, T61String


def signing_block_certificates(raw: BinaryIO, size: int) -> list[tuple[str, bytes]]:
    """(scheme, DER certificate) for each signer's first certificate in the APK Signing Block,
    or [] when the APK has none."""
    tail_size = min(size, EOCD_SEARCH)
    raw.seek(size - tail_size)
    tail = raw.read(tail_size)
    at = tail.rfind(b"PK\x05\x06")
    if at < 0 or at + 22 > len(tail):
        return []
    (cd_offset,) = struct.unpack_from("<I", tail, at + 16)
    if cd_offset < 32 or cd_offset > size:
        return []
    raw.seek(cd_offset - 24)
    footer = raw.read(24)
    if len(footer) != 24 or footer[8:] != _MAGIC:
        return []
    (block_size,) = struct.unpack_from("<Q", footer, 0)
    if block_size > BLOCK_MAX or block_size + 8 > cd_offset or block_size < 24:
        raise SigningError("bad APK Signing Block size")
    raw.seek(cd_offset - block_size - 8)
    block = raw.read(block_size + 8)
    if len(block) != block_size + 8 or struct.unpack_from("<Q", block, 0)[0] != block_size:
        raise SigningError("APK Signing Block sizes differ")
    pairs = block[8:-24]
    found: list[tuple[str, bytes]] = []
    pos = 0
    while pos + 12 <= len(pairs):
        length, pair_id = struct.unpack_from("<QI", pairs, pos)
        if length < 4 or pos + 8 + length > len(pairs):
            raise SigningError("bad APK Signing Block pair")
        value = pairs[pos + 12 : pos + 8 + length]
        pos += 8 + length
        scheme = SCHEMES.get(pair_id)
        if scheme is None:
            continue
        for signer in _prefixed_items(_prefixed(value, 0)[0])[:CERTS_MAX]:
            signed_data, _ = _prefixed(signer, 0)
            _, after_digests = _prefixed(signed_data, 0)
            certs, _ = _prefixed(signed_data, after_digests)
            items = _prefixed_items(certs)
            if items:
                found.append((scheme, items[0]))
    return found


def _prefixed(data: bytes, pos: int) -> tuple[bytes, int]:
    """The uint32-length-prefixed bytes at pos, and where they end."""
    if pos + 4 > len(data):
        raise SigningError("truncated length prefix")
    (length,) = struct.unpack_from("<I", data, pos)
    if pos + 4 + length > len(data):
        raise SigningError("length prefix runs past its parent")
    return data[pos + 4 : pos + 4 + length], pos + 4 + length


def _prefixed_items(data: bytes) -> list[bytes]:
    items = []
    pos = 0
    while pos < len(data):
        item, pos = _prefixed(data, pos)
        items.append(item)
    return items
