"""Reads image facts from a compiled asset catalog (Assets.car) without Apple's tools.

An Assets.car file is a BOM store: big-endian blocks, named trees and a table of block
addresses. The RENDITIONS tree maps rendition keys (16-bit attribute values in the order the
KEYFORMAT block gives) to CSI headers that describe each image: its size and flags, including
whether it has an alpha channel. FACETKEYS maps asset names ("AppIcon") to the attributes that
identify their renditions. Only those headers are read; image data is never decoded.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

_IDENTIFIER = 17  # the rendition-key attribute that ties renditions to a facet (asset name)
_IDIOM = 15
_APPEARANCE = 7  # 0 = the default look; dark and tinted icons have their own
_IDIOMS = {0: "universal", 1: "phone", 2: "pad", 3: "tv", 4: "car", 5: "watch", 6: "marketing"}
# After the CSI header and its TLVs, a bitmap rendition holds a CELM block ("MLEC" on disk):
# tag, flags, compression, length. actool sets this flag when the image has no alpha channel;
# it matched assetutil's "Opaque" on every rendition of 34 public apps.
_OPAQUE = 1 << 1
_MAX_ITEMS = 1 << 20  # entries read from one tree; a real catalog has far fewer


class CarError(ValueError):
    """The file isn't an asset catalog this reader understands."""


@dataclass(frozen=True)
class Rendition:
    name: str  # the asset ("AppIcon")
    file: str  # the source image's name ("Icon-1024.png")
    idiom: str  # "phone", "pad", "marketing", ...
    width: int
    height: int
    pixel_format: str  # "ARGB", "GA8 ", ...
    appearance: int  # 0 for the default look; dark and tinted variants are transparent by design
    opaque: bool | None  # None: not stored in this rendition (small images packed into one)


class _Bom:
    def __init__(self, data: bytes) -> None:
        if len(data) < 32 or data[:8] != b"BOMStore":
            raise CarError("not a BOM store")
        self.data = data
        index_at, _, vars_at, _ = struct.unpack_from(">IIII", data, 16)
        (count,) = struct.unpack_from(">I", data, index_at)
        if count > len(data) // 8:
            raise CarError("block table larger than the file")
        self.blocks = [struct.unpack_from(">II", data, index_at + 4 + 8 * i) for i in range(count)]
        self.vars: dict[str, int] = {}
        (n,) = struct.unpack_from(">I", data, vars_at)
        at = vars_at + 4
        for _ in range(min(n, 4096)):
            block, size = struct.unpack_from(">IB", data, at)
            self.vars[data[at + 5 : at + 5 + size].decode("latin-1")] = block
            at += 5 + size

    def block(self, i: int) -> bytes:
        if not 0 < i < len(self.blocks):
            raise CarError(f"block {i} is out of range")
        at, size = self.blocks[i]
        if at + size > len(self.data):
            raise CarError(f"block {i} runs past the end of the file")
        return self.data[at : at + size]

    def tree(self, name: str) -> list[tuple[bytes, bytes]]:
        """Every (key, value) in a named tree, in order."""
        if name not in self.vars:
            return []
        head = self.block(self.vars[name])
        if head[:4] != b"tree":
            raise CarError(f"{name} is not a tree")
        (page,) = struct.unpack_from(">I", head, 8)
        items: list[tuple[bytes, bytes]] = []
        seen: set[int] = set()
        while True:
            if page in seen or len(items) > _MAX_ITEMS:
                raise CarError(f"{name} loops or is too large")
            seen.add(page)
            paths = self.block(page)
            leaf, count, forward = struct.unpack_from(">HHI", paths, 0)
            pairs = [struct.unpack_from(">II", paths, 12 + 8 * i) for i in range(count)]
            if not leaf:  # descend to the leftmost leaf, then follow the leaf chain
                if not pairs:
                    return items
                page = pairs[0][0]
                continue
            items += [(self.block(k), self.block(v)) for v, k in pairs]
            if not forward:
                return items
            page = forward


def renditions(data: bytes, names: frozenset[str] | None = None) -> list[Rendition]:
    """The bitmap renditions of the named assets (all assets when names is None)."""
    try:
        return _renditions(data, names)
    except struct.error as e:
        raise CarError(f"truncated: {e}") from e


def _renditions(data: bytes, names: frozenset[str] | None) -> list[Rendition]:
    bom = _Bom(data)
    if "KEYFORMAT" not in bom.vars:
        raise CarError("no KEYFORMAT block")
    kfmt = bom.block(bom.vars["KEYFORMAT"])
    (count,) = struct.unpack_from("<I", kfmt, 8)
    order = list(struct.unpack_from(f"<{count}I", kfmt, 12))
    if _IDENTIFIER not in order:
        raise CarError("rendition keys have no identifier")
    facets: dict[int, str] = {}
    for key, value in bom.tree("FACETKEYS"):
        name = key.split(b"\0", 1)[0].decode("utf-8", "replace")
        if names is not None and name not in names:
            continue
        (n,) = struct.unpack_from("<H", value, 4)
        attrs = dict(struct.unpack_from("<HH", value, 6 + 4 * i) for i in range(n))
        if _IDENTIFIER in attrs:
            facets[attrs[_IDENTIFIER]] = name
    found: list[Rendition] = []
    for key, csi in bom.tree("RENDITIONS"):
        values = struct.unpack_from(f"<{len(order)}H", key)
        attrs = dict(zip(order, values, strict=True))
        asset = facets.get(attrs[_IDENTIFIER])
        if asset is None or csi[:4] != b"ISTC":
            continue
        width, height, _, pixel_format = struct.unpack_from("<IIII", csi, 12)
        (tlv,) = struct.unpack_from("<I", csi, 168)
        body = csi[184 + tlv : 192 + tlv]
        opaque = (
            bool(struct.unpack_from("<I", body, 4)[0] & _OPAQUE) if body[:4] == b"MLEC" else None
        )
        file = csi[40:168].split(b"\0", 1)[0].decode("utf-8", "replace")
        found.append(
            Rendition(
                name=asset,
                file=file,
                idiom=_IDIOMS.get(attrs.get(_IDIOM, 0), "other"),
                width=width,
                height=height,
                pixel_format=struct.pack(">I", pixel_format).decode("latin-1"),
                opaque=opaque,
                appearance=attrs.get(_APPEARANCE, 0),
            )
        )
    return found
