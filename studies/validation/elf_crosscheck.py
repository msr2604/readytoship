"""Cross-checks readytoship's ELF reader against pyelftools on real F-Droid libraries.

    python -I studies/validation/elf_crosscheck.py DATA_DIR [--passing N]

Takes every app the F-Droid scan flagged for 16 KB, plus N apps it passed, re-reads the
first bytes of each 64-bit library and compares the smallest LOAD alignment both readers see.
Needs pyelftools (pip install pyelftools); readytoship itself does not.
"""

from __future__ import annotations

import argparse
import io
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile  # type: ignore[import-untyped]

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fdroid"))
from scan import ABIS_64, ELF_PREFIX, REPO, RemoteZip  # noqa: E402

from readytoship.android.formats import elf  # noqa: E402


def theirs(data: bytes) -> int | None:
    f = ELFFile(io.BytesIO(data))
    aligns = [s["p_align"] for s in f.iter_segments() if s["p_type"] == "PT_LOAD"]
    return min(aligns) if aligns else None


def ours(data: bytes) -> int | None:
    aligns = [s.align for s in elf.parse(data).load_segments]
    return min(aligns) if aligns else None


def check_app(row: dict[str, Any]) -> list[dict[str, Any]]:
    z = RemoteZip(REPO + row["file"], row["size"])
    names = [
        n
        for n in z.entries
        if n.startswith("lib/")
        and n.endswith(".so")
        and n.count("/") == 2
        and n.split("/")[1] in ABIS_64
    ]
    if len(names) > 40:
        names = random.Random(row["package"]).sample(names, 40)
    out = []
    for name in names:
        data, _, _ = z.read(name, limit=ELF_PREFIX)
        if not data.startswith(b"\x7fELF"):
            continue
        record: dict[str, Any] = {"package": row["package"], "lib": name}
        try:
            record["ours"] = ours(data)
        except elf.ElfError as e:
            record["ours"] = f"error: {e}"
        try:
            record["theirs"] = theirs(data)
        except Exception as e:  # pyelftools raises many kinds
            record["theirs"] = f"error: {type(e).__name__}"
        out.append(record)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--passing", type=int, default=100)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.data_dir / "scan.jsonl").read_text().splitlines()]

    def fails(r: dict[str, Any]) -> bool:
        return any(
            lib.get("min_load_align") is not None and lib["min_load_align"] < 16384
            for lib in r.get("libs_64", [])
        )

    flagged = [r for r in rows if r["ok"] and fails(r)]
    passed = [r for r in rows if r["ok"] and r["libs_64"] and not fails(r)]
    sample = flagged + random.Random(0).sample(passed, min(args.passing, len(passed)))
    with ThreadPoolExecutor(6) as pool:
        records = [rec for recs in pool.map(check_app, sample) for rec in recs]

    agree = [r for r in records if r["ours"] == r["theirs"]]
    disagree = [r for r in records if r["ours"] != r["theirs"]]
    print(f"apps: {len(flagged)} flagged + {len(sample) - len(flagged)} passed")
    print(f"libraries compared: {len(records)}; agree: {len(agree)}; disagree: {len(disagree)}")
    for r in disagree[:20]:
        print("  DISAGREE", r)
    (args.data_dir / "elf_crosscheck.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
