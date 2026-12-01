"""Second pass of the ELF cross-check: for libraries pyelftools could not read from the
first 16 KB, download the whole library and compare again.

    python -I studies/validation/elf_fullfile.py DATA_DIR [--flagged 60] [--passed 40]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fdroid"))
from elf_crosscheck import ours, theirs  # noqa: E402
from scan import REPO, RemoteZip  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--flagged", type=int, default=60)
    parser.add_argument("--passed", type=int, default=40)
    args = parser.parse_args()
    scan = {
        json.loads(x)["package"]: json.loads(x)
        for x in (args.data_dir / "scan.jsonl").read_text().splitlines()
    }
    first = [
        json.loads(x) for x in (args.data_dir / "elf_crosscheck.jsonl").read_text().splitlines()
    ]
    errored = [r for r in first if isinstance(r["theirs"], str)]
    rng = random.Random(1)
    low = [r for r in errored if r["ours"] < 16384]
    high = [r for r in errored if r["ours"] >= 16384]
    picked = rng.sample(low, min(args.flagged, len(low))) + rng.sample(
        high, min(args.passed, len(high))
    )

    def one(r: dict[str, Any]) -> dict[str, Any]:
        row = scan[r["package"]]
        data, _, _ = RemoteZip(REPO + row["file"], row["size"]).read(r["lib"])
        return {**r, "full_ours": ours(data), "full_theirs": theirs(data), "bytes": len(data)}

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(one, picked))
    agree = sum(1 for r in results if r["full_ours"] == r["full_theirs"] == r["ours"])
    megabytes = sum(r["bytes"] for r in results) / 1e6
    print(f"whole libraries compared: {len(results)} ({megabytes:.0f} MB)")
    print(f"agree (and the 16 KB prefix gave the same answer): {agree}")
    for r in results:
        if not r["full_ours"] == r["full_theirs"] == r["ours"]:
            print("  DIFF", r["package"], r["lib"], r["ours"], r["full_ours"], r["full_theirs"])
    (args.data_dir / "elf_fullfile.jsonl").write_text(
        "\n".join(json.dumps(r) for r in results) + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
