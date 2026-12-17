"""The command line, and the only module that wires the others together.

    readytoship APP... [--format text|json|sarif|markdown] [--fail-on LEVEL] [--baseline FILE]
    readytoship checks
    readytoship explain CHECK
    readytoship rules
    readytoship checklist [--store play|appstore] [--format text|markdown|json]

readytoship works offline: it reads the files it is given, writes only what it is asked to
(a report on stdout, a baseline when --write-baseline is given) and sends nothing anywhere.
"""

from __future__ import annotations

import argparse
import difflib
import errno
import io
import os
import re
import sys
import textwrap
import traceback
from collections.abc import Sequence
from datetime import UTC, date, datetime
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
from readytoship.report import baseline, checklist, data, markdown, policy, sarif, text

PLATFORMS: tuple[PlatformSupport, ...] = (android.SUPPORT, ios.SUPPORT)


def main(argv: Sequence[str] | None = None) -> int:
    # Names in an app can be any Unicode; never let a console encoding stop the report.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = _parser()
    args = parser.parse_args(_with_command(sys.argv[1:] if argv is None else argv))
    if args.command is None:  # bare `readytoship`: show what it can do
        parser.print_help()
        return policy.OK
    try:
        return int(args.handler(args))
    except (LoadError, UsageError) as e:
        # The message can name a file inside the app, or its id: treat it as the report does.
        print(text.defuse(f"readytoship: {text.clean(str(e))}"), file=sys.stderr)
        return policy.USAGE
    except Exception:  # a bug in readytoship, not in the user's input: say so plainly
        print("readytoship: internal error; please report it with this trace:", file=sys.stderr)
        traceback.print_exc()
        return policy.INTERNAL


COMMANDS = ("check", "checks", "explain", "rules", "checklist")
_OWN_OPTIONS = ("--help", "--version")


def _with_command(argv: Sequence[str]) -> list[str]:
    """`readytoship app.aab` means `readytoship check app.aab`. A word that is neither a command
    nor like a file is left alone, so that a misspelt command is still called one."""
    first = argv[0] if argv else "-h"
    # argparse takes a long option by any start of its name.
    own = first == "-h" or len(first) > 2 and any(o.startswith(first) for o in _OWN_OPTIONS)
    if own or first in COMMANDS or (first == "--" and argv[1:2] and argv[1] in COMMANDS):
        return list(argv)
    is_app = first.startswith("-") or Path(first).suffix or "/" in first or os.path.exists(first)
    return ["check", *argv] if is_app else list(argv)


# --- check -----------------------------------------------------------------------------


def _check(args: argparse.Namespace) -> int:
    paths: list[Path] = args.apps
    support = _platform(paths)
    only = _check_ids(args.only, support, "--only")
    skip = _check_ids(args.skip, support, "--skip")
    accepted = baseline.load(args.baseline) if args.baseline else None
    try:
        app = support.load(paths)
    except LoadError as e:
        # With several files, say which were given when the message names none of them.
        if len(paths) > 1 and not any(p.name in str(e) for p in paths):
            given = ", ".join(str(p) for p in paths)
            raise LoadError(f"{e} (in one of: {given})") from e
        raise
    checks = [
        c for c in support.checks if (not only or c.info.id in only) and c.info.id not in skip
    ]
    if not checks:
        raise UsageError("--only and --skip leave no checks to run")

    built_with = advice.frameworks(support.platform, app.facts())
    enrichers: list[Enricher] = [advice.advisor(built_with)]
    if args.gradle_home is not None:
        if support.trace is None:
            raise UsageError("--gradle-home is for Android App Bundles")
        enrichers.append(support.trace(app, args.gradle_home))
    if accepted is not None:
        baseline_app, ids = accepted
        this_app = f"{app.identity.platform.value}:{app.identity.app_id}"
        if baseline_app != this_app:
            raise UsageError(f"{args.baseline} is a baseline for {baseline_app}, not {this_app}")
        enrichers.append(baseline.suppressor(ids))

    ctx = Context(today=args.as_of or _today(), rules=RuleBook.load(), new_app=args.new_app)
    report = run(app, checks, ctx, enrichers)

    partial = len(checks) < len(support.checks)
    if args.format == "json":
        out = data.for_log(data.render(report, built_with))
    elif args.format == "sarif":
        out = data.for_log(sarif.render(report))
    elif args.format == "markdown":
        out = markdown.render(report, built_with, partial=partial, fail_on=args.fail_on)
    else:
        out = text.render(
            report,
            built_with,
            verbose=args.verbose,
            show_suppressed=args.show_suppressed,
            # When notes are what the user asked about, don't make them ask again.
            notes=args.notes or args.fail_on is Level.NOTE or bool(only),
            colour=_colour(),
            partial=partial,
            fail_on=args.fail_on,
        )
    if args.format == "markdown" and isinstance(sys.stdout, io.TextIOWrapper):
        # It is for a web page, which expects UTF-8. Windows gives a file another encoding.
        sys.stdout.reconfigure(encoding="utf-8")
    _write(out)
    if args.write_baseline:
        try:
            n = baseline.write(report, args.write_baseline)
        except OSError as e:
            raise UsageError(f"cannot write {args.write_baseline}: {e}") from e
        print(f"readytoship: wrote {n} finding ids to {args.write_baseline}", file=sys.stderr)
        # Writing a baseline accepts today's findings, so it succeeds unless the report is
        # incomplete.
        return policy.CHECK_ERROR if report.errors else policy.OK
    return policy.exit_code(report, args.fail_on)


def _colour() -> bool:
    """Colour in a terminal, unless NO_COLOR is set (no-color.org). FORCE_COLOR is for a CI log
    that shows it. An old Windows console prints the codes instead of using them."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR", "0") not in ("", "0"):
        return True
    if sys.stdout is None or not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False
    return os.name != "nt" or bool(os.environ.get("WT_SESSION") or os.environ.get("TERM"))


def _write(out: str) -> None:
    """Write `out` to stdout. When nothing reads it any more (`readytoship check app.aab |
    head`), or stdout was closed from the start (`>&-`), drop it without failing: the exit
    code must still say what was found."""
    if sys.stdout is None:
        return
    try:
        sys.stdout.write(out)
        sys.stdout.flush()
    except BrokenPipeError:
        # Python flushes stdout once more as it exits; point it at nothing so that can't fail.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


_KINDS = "give Android .apk/.aab files, or one iOS .ipa, .app or .zip of a .app"


def _today() -> date:
    """Today in UTC, so a run gives the same result wherever the CI machine is."""
    return datetime.now(UTC).date()


def _platform(paths: list[Path]) -> PlatformSupport:
    for p in paths:
        if p.suffix.lower() == ".xcarchive":
            inside = sorted((p / "Products" / "Applications").glob("*.app"))
            app = inside[0] if inside else p / "Products" / "Applications" / "X.app"
            raise UsageError(f"{p} is an Xcode archive; pass the app inside it: {app}")
        if not any(s.accepts(p) for s in PLATFORMS):
            what = "a folder" if p.is_dir() else f"a {p.suffix} file" if p.suffix else "a file"
            raise UsageError(f"{p} is {what}, not an app readytoship reads; {_KINDS}")
        if not p.exists():
            raise UsageError(f"cannot open {p}: {os.strerror(errno.ENOENT)}")
    matches = {s.platform for s in PLATFORMS for p in paths if s.accepts(p)}
    if len(matches) != 1:
        raise UsageError(f"{', '.join(map(str, paths))} mix platforms; {_KINDS}")
    return next(s for s in PLATFORMS if s.platform in matches)


def _check_ids(values: list[str] | None, support: PlatformSupport, option: str) -> set[str]:
    """The check ids named with --only or --skip, matched case-insensitively."""
    names = [v.strip() for value in values or [] for v in value.split(",") if v.strip()]
    ids = {c.info.id.lower(): c.info.id for c in support.checks}
    unknown = [n for n in names if n.lower() not in ids]
    if unknown:
        platform = support.platform.value
        raise UsageError(
            f"{option}: "
            + "; ".join(_unknown_check(n, list(ids.values()), platform) for n in unknown)
            + ". See `readytoship checks`."
        )
    return {ids[n.lower()] for n in names}


def _unknown_check(name: str, known: list[str], platform: str | None = None) -> str:
    """Why `name` is not a check here: another platform's check, or a near miss."""
    message = f"no {platform + ' ' if platform else ''}check called {name!r}"
    other = [
        s.platform.value
        for s in PLATFORMS
        if s.platform.value != platform and any(c.info.id == name.lower() for c in s.checks)
    ]
    if other:
        return f"{message} (it is an {other[0]} check)"
    close = difflib.get_close_matches(name.lower(), known, n=1, cutoff=0.6) or [
        k for k in known if len(name) > 2 and name.lower() in k
    ]
    return f"{message} (did you mean {close[0]}?)" if close else message


# --- listings --------------------------------------------------------------------------


def _checks(args: argparse.Namespace) -> int:
    infos = [check.info for support in PLATFORMS for check in support.checks]
    _write("".join(f"{i.platform.value:8} {i.id:20} {i.title}\n" for i in infos))
    return policy.OK


def _explain(args: argparse.Namespace) -> int:
    book = RuleBook.load()
    for support in PLATFORMS:
        for check in support.checks:
            info = check.info
            if info.id != args.check.lower():
                continue
            out = [f"{info.id} ({info.platform.value}): {info.title}\n"]
            if info.doc is not None:
                for heading, body in (
                    ("What it does", info.doc.what),
                    ("Why it matters", info.doc.why),
                    ("How to fix", info.doc.fix),
                ):
                    out.append(f"{heading}\n{_fill(book.fill(body))}\n")
                for item in info.doc.limitations:
                    out.append(_fill(book.fill(item), "Limitation: ") + "\n")
            for key in info.rules:
                rule = book.rule(key)
                checked = f" (checked {rule.checked})" if rule.checked else " (date not recorded)"
                out.append(f"Source: {rule.source}{checked}")
            _write("\n".join(out) + "\n")
            return policy.OK
    known = [c.info.id for s in PLATFORMS for c in s.checks]
    raise UsageError(_unknown_check(args.check, known) + ". See `readytoship checks`.")


def _fill(text: str, lead: str = "") -> str:
    return textwrap.fill(
        text,
        88,
        initial_indent=lead,
        subsequent_indent=" " * len(lead),
        break_long_words=False,  # keep URLs whole
        break_on_hyphens=False,
    )


def _rules(args: argparse.Namespace) -> int:
    book = RuleBook.load()
    today = args.as_of or _today()
    keys = book.sections()
    width = max(map(len, keys), default=0)
    out = []
    for key in keys:
        rule = book.rule(key)
        stale = "  STALE" if rule.stale(today) else ""
        out.append(f"{key:{width}}  checked {rule.checked or 'never'}{stale}  {rule.source}\n")
    _write("".join(out))
    return policy.OK


def _checklist(args: argparse.Namespace) -> int:
    items = [i for i in load_checklist() if args.store is None or i.store == args.store]
    if args.format == "json":
        out = checklist.json_text(items)
    elif args.format == "markdown":
        out = checklist.markdown(items)
    else:
        out = checklist.text(items)
    _write(out)
    return policy.OK


# --- argument parsing ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="readytoship",
        description="Find what in your Android or iOS build the app stores will refuse, or "
        "what will break under their new rules.",
        epilog="`readytoship APP` is short for `readytoship check APP`.",
    )
    p.add_argument("--version", action="version", version=f"readytoship {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    c = sub.add_parser("check", help="check a built app")
    c.add_argument(
        "apps",
        type=Path,
        nargs="+",
        metavar="APP",
        help="an .apk (plus its split .apks) or an .aab; or an .ipa or a .app folder",
    )
    c.add_argument("--format", choices=("text", "json", "sarif", "markdown"), default="text")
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
        type=_date,
        metavar="YYYY-MM-DD",
        help="judge deadlines as of this day (default: today, in UTC)",
    )
    c.add_argument(
        "--new-app",
        action="store_true",
        help="this is the app's first submission: apply the rules that bind new apps only",
    )
    c.add_argument(
        "--gradle-home",
        type=Path,
        metavar="DIR",
        help="name the dependency each failing native library comes from, using the Gradle cache "
        "in DIR (usually ~/.gradle); needs an .aab",
    )
    c.add_argument("--only", action="append", metavar="CHECK[,CHECK]", help="run only these checks")
    c.add_argument("--skip", action="append", metavar="CHECK[,CHECK]", help="skip these checks")
    c.add_argument("--baseline", type=Path, metavar="FILE", help="hide findings in this baseline")
    c.add_argument(
        "--write-baseline",
        type=Path,
        metavar="FILE",
        help="save this run's findings as a baseline; exits 0 once it is written, unless a "
        "check failed",
    )
    c.add_argument(
        "-v", "--verbose", action="store_true", help="show evidence, rule sources and finding ids"
    )
    c.add_argument(
        "--notes", action="store_true", help="list the notes, which are only counted by default"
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
    r.add_argument("--as-of", type=_date, metavar="YYYY-MM-DD")
    r.set_defaults(handler=_rules)

    k = sub.add_parser(
        "checklist",
        help="list the store-review items no build can show, to verify by hand before submitting",
    )
    k.add_argument("--store", choices=("play", "appstore"), help="only this store's items")
    k.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    k.set_defaults(handler=_checklist)
    return p


def _date(value: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise argparse.ArgumentTypeError("expected a date YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date YYYY-MM-DD") from None


def _level(value: str) -> Level:
    try:
        level = Level.parse(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e
    if level is Level.OK:
        raise argparse.ArgumentTypeError("use blocker, due, breaks or note")
    return level
