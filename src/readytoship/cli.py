"""The command line, and the only module that wires the others together.

    readytoship check APP... [--format text|json|sarif] [--fail-on LEVEL] [--baseline FILE]
    readytoship checks
    readytoship explain CHECK
    readytoship rules
    readytoship checklist [--store play|appstore] [--format text|markdown|json]

readytoship works offline: it reads the files it is given, writes only what it is asked to
(a report on stdout, a baseline when --write-baseline is given) and sends nothing anywhere.
"""

from __future__ import annotations

import argparse
import sys
import textwrap
import traceback
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from readytoship import __version__, advice, android, ios
from readytoship.core import (
    Context,
    Enricher,
    Level,
    LoadError,
    PlatformSupport,
    RuleBook,
    UsageError,
    load_checklist,
    run,
)
from readytoship.report import baseline, checklist, data, policy, sarif, text

PLATFORMS: tuple[PlatformSupport, ...] = (android.SUPPORT, ios.SUPPORT)


def main(argv: Sequence[str] | None = None) -> int:
    # Names in an app can be any Unicode; never let a console encoding stop the report.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (LoadError, UsageError) as e:
        print(f"readytoship: {e}", file=sys.stderr)
        return policy.USAGE
    except Exception:  # a bug in readytoship, not in the user's input: say so plainly
        print("readytoship: internal error; please report it with this trace:", file=sys.stderr)
        traceback.print_exc()
        return policy.INTERNAL


# --- check -----------------------------------------------------------------------------


def _check(args: argparse.Namespace) -> int:
    paths: list[Path] = args.apps
    support = _platform(paths)
    only, skip = _check_ids(args.only), _check_ids(args.skip)
    unknown = (only | skip) - {c.info.id for c in support.checks}
    if unknown:
        raise UsageError(
            f"unknown check(s) for {support.platform.value}: {', '.join(sorted(unknown))} "
            "(see `readytoship checks`)"
        )
    accepted = baseline.load(args.baseline) if args.baseline else None
    app = support.load(paths)
    checks = [
        c for c in support.checks if (not only or c.info.id in only) and c.info.id not in skip
    ]
    if not checks:
        raise UsageError("--only and --skip leave no checks to run")

    built_with = advice.frameworks(support.platform, app.facts())
    enrichers: list[Enricher] = [advice.advisor(built_with)]
    if accepted is not None:
        baseline_app, ids = accepted
        this_app = f"{app.identity.platform.value}:{app.identity.app_id}"
        if baseline_app != this_app:
            raise UsageError(f"{args.baseline} is a baseline for {baseline_app}, not {this_app}")
        enrichers.append(baseline.suppressor(ids))

    ctx = Context(today=args.as_of or date.today(), rules=RuleBook.load())
    report = run(app, checks, ctx, enrichers)

    if args.format == "json":
        out = data.render(report, built_with)
    elif args.format == "sarif":
        out = sarif.render(report)
    else:
        out = text.render(
            report, built_with, verbose=args.verbose, show_suppressed=args.show_suppressed
        )
    sys.stdout.write(out)
    if args.write_baseline:
        try:
            n = baseline.write(report, args.write_baseline)
        except OSError as e:
            raise UsageError(f"cannot write {args.write_baseline}: {e}") from e
        print(f"readytoship: wrote {n} finding ids to {args.write_baseline}", file=sys.stderr)
    return policy.exit_code(report, args.fail_on)


def _platform(paths: list[Path]) -> PlatformSupport:
    matches = {s.platform for s in PLATFORMS for p in paths if s.accepts(p)}
    if len(matches) != 1 or any(not any(s.accepts(p) for s in PLATFORMS) for p in paths):
        raise UsageError("give Android .apk/.aab files, or one iOS .ipa or .app")
    return next(s for s in PLATFORMS if s.platform in matches)


def _check_ids(values: list[str] | None) -> set[str]:
    return {v.strip() for value in values or [] for v in value.split(",") if v.strip()}


# --- listings --------------------------------------------------------------------------


def _checks(args: argparse.Namespace) -> int:
    for support in PLATFORMS:
        for check in support.checks:
            info = check.info
            print(f"{info.platform.value:8} {info.id:20} {info.title}")
    return policy.OK


def _explain(args: argparse.Namespace) -> int:
    book = RuleBook.load()
    for support in PLATFORMS:
        for check in support.checks:
            info = check.info
            if info.id != args.check:
                continue
            print(f"{info.id} ({info.platform.value}): {info.title}\n")
            if info.doc is not None:
                for heading, body in (
                    ("What it does", info.doc.what),
                    ("Why it matters", info.doc.why),
                    ("How to fix", info.doc.fix),
                ):
                    print(f"{heading}\n{textwrap.fill(book.fill(body), 88)}\n")
                for item in info.doc.limitations:
                    print(
                        textwrap.fill(
                            book.fill(item),
                            88,
                            initial_indent="Limitation: ",
                            subsequent_indent="            ",
                        )
                        + "\n"
                    )
            for key in info.rules:
                rule = book.rule(key)
                print(f"Source: {rule.source} (checked {rule.checked})")
            return policy.OK
    raise UsageError(f"no check called {args.check!r} (see `readytoship checks`)")


def _rules(args: argparse.Namespace) -> int:
    book = RuleBook.load()
    today = args.as_of or date.today()
    for key in book.sections():
        rule = book.rule(key)
        stale = "  STALE" if rule.stale(today) else ""
        print(f"{key:22} checked {rule.checked}{stale}  {rule.source}")
    return policy.OK


def _checklist(args: argparse.Namespace) -> int:
    items = [i for i in load_checklist() if args.store is None or i.store == args.store]
    if args.format == "json":
        out = checklist.json_text(items)
    elif args.format == "markdown":
        out = checklist.markdown(items)
    else:
        out = checklist.text(items)
    sys.stdout.write(out)
    return policy.OK


# --- argument parsing ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="readytoship",
        description="Find what in your Android or iOS build the app stores will refuse, or "
        "what will break under their new rules.",
    )
    p.add_argument("--version", action="version", version=f"readytoship {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    c = sub.add_parser("check", help="check a built app")
    c.add_argument(
        "apps",
        type=Path,
        nargs="+",
        metavar="APP",
        help="an .apk (plus its split .apks) or an .aab; or an .ipa or a .app folder",
    )
    c.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    c.add_argument(
        "--json", dest="format", action="store_const", const="json", help="same as --format json"
    )
    c.add_argument(
        "--fail-on",
        type=_level,
        default=Level.BLOCKER,
        metavar="LEVEL",
        help="exit 1 when a finding is at least this level: blocker (default), due, breaks or note",
    )
    c.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="judge deadlines as of this day (default: today)",
    )
    c.add_argument("--only", action="append", metavar="CHECK[,CHECK]", help="run only these checks")
    c.add_argument("--skip", action="append", metavar="CHECK[,CHECK]", help="skip these checks")
    c.add_argument("--baseline", type=Path, metavar="FILE", help="hide findings in this baseline")
    c.add_argument(
        "--write-baseline", type=Path, metavar="FILE", help="save this run's findings as a baseline"
    )
    c.add_argument(
        "-v", "--verbose", action="store_true", help="show evidence, rule sources and finding ids"
    )
    c.add_argument(
        "--show-suppressed", action="store_true", help="list findings hidden by the baseline"
    )
    c.set_defaults(handler=_check)

    sub.add_parser("checks", help="list every check").set_defaults(handler=_checks)

    e = sub.add_parser("explain", help="explain one check: what it looks for and why")
    e.add_argument("check", metavar="CHECK")
    e.set_defaults(handler=_explain)

    r = sub.add_parser("rules", help="list the rule data, its sources and when it was checked")
    r.add_argument("--as-of", type=date.fromisoformat, metavar="YYYY-MM-DD")
    r.set_defaults(handler=_rules)

    k = sub.add_parser(
        "checklist",
        help="list the store-review items no build can show, to verify by hand before submitting",
    )
    k.add_argument("--store", choices=("play", "appstore"), help="only this store's items")
    k.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    k.set_defaults(handler=_checklist)
    return p


def _level(value: str) -> Level:
    try:
        level = Level.parse(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e
    if level is Level.OK:
        raise argparse.ArgumentTypeError("use blocker, due, breaks or note")
    return level
