"""The command line, and the only module that wires the others together.

storeready check APP... [--format text|json|sarif] [--fail-on LEVEL] [--baseline FILE]
storeready feedback FINDING_ID right|wrong [--note TEXT]
storeready learn status | email FILE --app ID | accepted --app ID | export | merge FILE...
storeready checks | rules
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from storeready import __version__, advice, android, ios
from storeready.core import (
    SUPPRESSED,
    Context,
    Enricher,
    Finding,
    Level,
    LoadError,
    PlatformSupport,
    RuleBook,
    run,
)
from storeready.learn import calibration, messages, share
from storeready.learn.ledger import Ledger
from storeready.report import baseline, data, policy, sarif, text

PLATFORMS: tuple[PlatformSupport, ...] = (android.SUPPORT, ios.SUPPORT)
# Checks the App Store's upload scan also performs: its verdict is an outcome for them.
UPLOAD_SCANNED = frozenset(messages.CHECKS.values())


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except LoadError as e:
        print(f"storeready: {e}", file=sys.stderr)
        return policy.USAGE
    except ValueError as e:
        print(f"storeready: {e}", file=sys.stderr)
        return policy.USAGE


# --- check -----------------------------------------------------------------------------


def _check(args: argparse.Namespace) -> int:
    paths: list[Path] = args.apps
    support = _platform(paths)
    app = support.load(paths)
    checks = [
        c
        for c in support.checks
        if (not args.only or c.info.id in args.only) and c.info.id not in args.skip
    ]
    unknown = set(args.only or ()) | set(args.skip)
    unknown -= {c.info.id for c in support.checks}
    if unknown:
        raise ValueError(
            f"unknown check(s) for {support.platform.value}: {', '.join(sorted(unknown))}"
        )

    built_with = advice.frameworks(support.platform, app.facts())
    learning = _learning_enabled(args)
    ledger = Ledger() if learning else None
    enrichers: list[Enricher] = [advice.advisor(built_with)]
    if ledger is not None:
        prior = calibration.load_prior()
        enrichers.append(calibration.Calibration(prior, ledger.counts()).adjust)
        enrichers.append(_suppress(ledger.rejected(app.identity.app_id), "feedback"))
    if args.baseline:
        enrichers.append(baseline.suppressor(baseline.load(args.baseline)))

    ctx = Context(today=args.as_of or date.today(), rules=RuleBook.load())
    report = run(app, checks, ctx, enrichers)
    if ledger is not None:
        ledger.record(report)
    if args.write_baseline:
        n = baseline.write(report, args.write_baseline)
        print(f"storeready: wrote {n} finding ids to {args.write_baseline}", file=sys.stderr)

    if args.format == "json":
        out = data.render(report, built_with)
    elif args.format == "sarif":
        out = sarif.render(report)
    else:
        out = text.render(report, built_with, verbose=args.verbose)
        if args.show_suppressed and report.suppressed:
            out += "\nSuppressed:\n" + "".join(
                f"  - {f.title} ({f.id})\n" for f in report.suppressed
            )
    sys.stdout.write(out)
    return policy.exit_code(report, Level.parse(args.fail_on))


def _platform(paths: list[Path]) -> PlatformSupport:
    supports = {s.platform for s in PLATFORMS for p in paths if s.accepts(p)}
    if len(supports) != 1 or any(not any(s.accepts(p) for s in PLATFORMS) for p in paths):
        raise ValueError("give Android .apk/.aab files, or one iOS .ipa or .app")
    return next(s for s in PLATFORMS if s.platform in supports)


def _suppress(ids: frozenset[str], why: str) -> Enricher:
    def enrich(f: Finding) -> Finding:
        return f.with_(tags=(*f.tags, SUPPRESSED, why)) if f.id in ids else f

    return enrich


def _learning_enabled(args: argparse.Namespace) -> bool:
    return not (getattr(args, "no_learn", False) or os.environ.get("STOREREADY_NO_LEARN"))


# --- feedback and learn ----------------------------------------------------------------


def _feedback(args: argparse.Namespace) -> int:
    ledger = Ledger()
    found = ledger.find(args.finding_id)
    if found is None:
        raise ValueError(
            f"no recorded finding {args.finding_id}; run `storeready check` "
            "first (ids are shown with --verbose and in JSON)"
        )
    app_id, finding = found
    ledger.outcome(app_id, finding.finding_id, finding.signal, args.verdict, "user", args.note)
    hint = " It is hidden for this app from now on." if args.verdict == "wrong" else ""
    print(f"Recorded: {finding.check} on {finding.subject} was {args.verdict}.{hint}")
    return policy.OK


def _learn_status(args: argparse.Namespace) -> int:
    ledger = Ledger()
    stats = ledger.stats()
    cal = calibration.Calibration(calibration.load_prior(), ledger.counts())
    print(f"Ledger: {ledger.path}")
    print(f"{stats['runs']} runs over {stats['apps']} apps; {stats['outcomes']} outcomes.")
    signals = sorted(set(cal.prior) | set(cal.local))
    if signals:
        print("\nSignal                                     right  wrong  precision")
        for s in signals:
            c = cal.counts(s)
            print(f"{s[:42]:42} {c.right:5}  {c.wrong:5}  {c.precision:9.0%}")
    misses = ledger.misses()
    if misses:
        print("\nFlagged by the store but not by storeready (candidates for new rules):")
        for signal, n in sorted(misses.items(), key=lambda kv: -kv[1]):
            print(f"  {n:3}  {signal}")
    return policy.OK


def _learn_email(args: argparse.Namespace) -> int:
    ledger = Ledger()
    last = ledger.last_run(args.app)
    if last is None:
        raise ValueError(f"no recorded run for {args.app}; check the app first")
    issues, unknown = messages.parse(Path(args.file).read_text(errors="replace"))
    if not issues and not unknown:
        raise ValueError("no ITMS codes found in that text")
    result = messages.match(issues, last[1])
    for f in result.right:
        ledger.outcome(args.app, f.finding_id, f.signal, "right", "store-email")
    for issue in result.missed:
        ledger.outcome(
            args.app, None, f"{issue.check}/missed:{issue.code}", "missed", "store-email", issue.key
        )
    print(
        f"Confirmed {len(result.right)} finding(s); {len(result.missed)} issue(s) the store "
        "flagged that storeready missed."
    )
    if unknown:
        print(f"Codes storeready has no check for yet: {', '.join('ITMS-' + c for c in unknown)}")
    return policy.OK


def _learn_accepted(args: argparse.Namespace) -> int:
    """The store accepted the upload: findings it would have rejected were wrong."""
    ledger = Ledger()
    last = ledger.last_run(args.app)
    if last is None:
        raise ValueError(f"no recorded run for {args.app}; check the app first")
    wrong = [f for f in last[1] if f.check in UPLOAD_SCANNED]
    for f in wrong:
        ledger.outcome(args.app, f.finding_id, f.signal, "wrong", "store-accepted")
    print(f"Recorded {len(wrong)} finding(s) the store did not flag.")
    return policy.OK


def _learn_export(args: argparse.Namespace) -> int:
    ledger = Ledger()
    body = share.export(ledger.counts(), ledger.misses())
    out = json.dumps(body, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(out)
        print(
            f"Wrote {args.output}. It holds only counts per signal; read it before sharing.",
            file=sys.stderr,
        )
    else:
        sys.stdout.write(out)
    return policy.OK


def _learn_merge(args: argparse.Namespace) -> int:
    exports = [json.loads(Path(f).read_text()) for f in args.files]
    sys.stdout.write(share.to_toml(share.merge(exports)))
    return policy.OK


# --- listings --------------------------------------------------------------------------


def _checks(args: argparse.Namespace) -> int:
    for support in PLATFORMS:
        for check in support.checks:
            info = check.info
            print(f"{info.platform.value:8} {info.id:20} {info.title}")
    return policy.OK


def _rules(args: argparse.Namespace) -> int:
    book = RuleBook.load()
    today = args.as_of or date.today()
    for key in book.sections():
        rule = book.rule(key)
        stale = "  STALE" if rule.stale(today) else ""
        print(f"{key:22} checked {rule.checked}{stale}  {rule.source}")
    return policy.OK


# --- argument parsing ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="storeready",
        description="Lists what in your Android or iOS app breaks under the app stores' rules.",
    )
    p.add_argument("--version", action="version", version=f"storeready {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="check an Android or iOS app")
    c.add_argument(
        "apps",
        type=Path,
        nargs="+",
        metavar="APP",
        help="an .apk (plus split .apks) or .aab, or an .ipa or .app",
    )
    c.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    c.add_argument(
        "--json", dest="format", action="store_const", const="json", help="same as --format json"
    )
    c.add_argument(
        "--fail-on",
        default="blocker",
        metavar="LEVEL",
        help="exit 1 when a finding is at least this level (default: blocker)",
    )
    c.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="judge deadlines as of this day",
    )
    c.add_argument("--only", nargs="+", metavar="CHECK", help="run only these checks")
    c.add_argument("--skip", nargs="+", default=[], metavar="CHECK", help="skip these checks")
    c.add_argument("--baseline", type=Path, help="hide findings listed in this baseline")
    c.add_argument(
        "--write-baseline",
        type=Path,
        metavar="FILE",
        help="write this run's findings as a baseline",
    )
    c.add_argument(
        "--no-learn", action="store_true", help="don't record this run or use what was learned"
    )
    c.add_argument(
        "-v", "--verbose", action="store_true", help="show evidence, rule sources and finding ids"
    )
    c.add_argument("--show-suppressed", action="store_true")
    c.set_defaults(handler=_check)

    f = sub.add_parser("feedback", help="say whether a finding was right")
    f.add_argument("finding_id")
    f.add_argument("verdict", choices=("right", "wrong"))
    f.add_argument("--note", default="")
    f.set_defaults(handler=_feedback)

    learn = sub.add_parser("learn", help="what storeready has learned, and teaching it more")
    lsub = learn.add_subparsers(dest="learn_command", required=True)
    lsub.add_parser("status", help="history and per-signal precision").set_defaults(
        handler=_learn_status
    )
    e = lsub.add_parser("email", help="read an App Store Connect email (ITMS codes)")
    e.add_argument("file", help="the email as a text file")
    e.add_argument("--app", required=True, help="the app's bundle id or package name")
    e.set_defaults(handler=_learn_email)
    a = lsub.add_parser("accepted", help="the store accepted the last checked build")
    a.add_argument("--app", required=True)
    a.set_defaults(handler=_learn_accepted)
    x = lsub.add_parser("export", help="anonymous counts to share with the project")
    x.add_argument("-o", "--output")
    x.set_defaults(handler=_learn_export)
    m = lsub.add_parser("merge", help="(maintainers) merge exports into calibration.toml")
    m.add_argument("files", nargs="+")
    m.set_defaults(handler=_learn_merge)

    sub.add_parser("checks", help="list every check").set_defaults(handler=_checks)
    r = sub.add_parser("rules", help="list rule data and when it was last checked")
    r.add_argument("--as-of", type=date.fromisoformat)
    r.set_defaults(handler=_rules)
    return p
