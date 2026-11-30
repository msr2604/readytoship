"""Command line: storeready check BASE.apk [SPLIT.apk ...] [--json] [--as-of YYYY-MM-DD]."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from storeready import report, rules
from storeready.android import apk as android_apk
from storeready.android import axml, checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="storeready",
        description="Lists what in your app breaks under the stores' current platform rules.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check an Android app")
    check.add_argument(
        "apks", type=Path, nargs="+", metavar="APK", help="the base .apk, then any split .apks"
    )
    check.add_argument("--json", action="store_true", help="print JSON")
    check.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="judge deadlines as of this day (default: today)",
    )
    args = parser.parse_args(argv)

    today = args.as_of or date.today()
    try:
        apk = android_apk.open_apk(*args.apks)
    except (android_apk.ApkError, axml.AxmlError) as e:
        print(f"storeready: {e}", file=sys.stderr)
        return 2

    findings = checks.run_all(apk, rules.load(), today)
    name = f"{apk.manifest.package} ({', '.join(p.name for p in args.apks)})"
    out = report.as_json(name, findings, today) if args.json else report.text(name, findings, today)
    sys.stdout.write(out if out.endswith("\n") else out + "\n")
    return report.exit_code(findings)
