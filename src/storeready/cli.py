"""Command line:

storeready check BASE.apk [SPLIT.apk ...]   Android
storeready check App.ipa | App.app          iOS
options: --json, --as-of YYYY-MM-DD
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from storeready import report, rules
from storeready.android import apk as android_apk
from storeready.android import axml
from storeready.android import checks as android_checks
from storeready.finding import Finding
from storeready.ios import app as ios_app
from storeready.ios import checks as ios_checks


class UsageError(ValueError):
    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="storeready",
        description="Lists what in your app breaks under the app stores' current rules.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check an Android or iOS app")
    check.add_argument(
        "apps",
        type=Path,
        nargs="+",
        metavar="APP",
        help="an .apk (then any split .apks), or an .ipa or .app",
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
        name, findings = _check(args.apps, today)
    except (UsageError, android_apk.ApkError, axml.AxmlError, ios_app.AppError) as e:
        print(f"storeready: {e}", file=sys.stderr)
        return 2

    out = report.as_json(name, findings, today) if args.json else report.text(name, findings, today)
    sys.stdout.write(out if out.endswith("\n") else out + "\n")
    return report.exit_code(findings)


def _check(paths: list[Path], today: date) -> tuple[str, list[Finding]]:
    files = ", ".join(p.name for p in paths)
    kinds = {_platform(p) for p in paths}
    if kinds == {"android"}:
        apk = android_apk.open_apk(*paths)
        return f"{apk.manifest.package} ({files})", android_checks.run_all(apk, rules.load(), today)
    if kinds == {"ios"}:
        if len(paths) != 1:
            raise UsageError("check one iOS app at a time")
        app = ios_app.open_app(paths[0])
        return f"{app.bundle_id} ({files})", ios_checks.run_all(app, rules.load(), today)
    raise UsageError("give Android .apk files, or one iOS .ipa or .app")


def _platform(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".apk", ".aab"):
        return "android"
    if suffix in (".ipa", ".app"):
        return "ios"
    raise UsageError(f"{path}: not an .apk, .ipa or .app")
