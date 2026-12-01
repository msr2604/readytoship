"""The command line, and the only module that wires the others together.

storeready check APP... [--format text|json|sarif] [--fail-on LEVEL] [--baseline FILE]
storeready feedback FINDING_ID right|wrong [--app ID] [--note TEXT]
storeready learn status | email FILE --app ID | accepted --app ID | export | merge FILE...
storeready checks | rules
"""

from __future__ import annotations

import argparse
import email
import email.policy
import json
import os
import sqlite3
import sys
import traceback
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
    UsageError,
    run,
)
from storeready.learn import calibration, messages, share
from storeready.learn.ledger import Ledger, Run, install_id
from storeready.report import baseline, data, policy, sarif, text

PLATFORMS: tuple[PlatformSupport, ...] = (android.SUPPORT, ios.SUPPORT)
# Checks the App Store's upload scan also performs: its verdict is an outcome for them.
UPLOAD_SCANNED = frozenset(messages.CHECKS.values())


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (LoadError, UsageError) as e:
        print(f"storeready: {e}", file=sys.stderr)
        return policy.USAGE
    except Exception:  # a bug in storeready, not in the user's input: say so plainly
        print("storeready: internal error; please report it with this trace:", file=sys.stderr)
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
            f"unknown check(s) for {support.platform.value}: {', '.join(sorted(unknown))}"
        )
    expected_app = baseline.load(args.baseline) if args.baseline else None
    app = support.load(paths)
    checks = [
        c for c in support.checks if (not only or c.info.id in only) and c.info.id not in skip
    ]

    built_with = advice.frameworks(support.platform, app.facts())
    enrichers: list[Enricher] = [advice.advisor(built_with)]
    local = _local_learning(args)
    ledger = _open_ledger() if local or _recording(args) else None
    if ledger is not None and local:
        enrichers.append(calibration.Calibration(calibration.load_prior(), ledger.counts()).adjust)
        enrichers.append(_suppress(ledger.rejected(app.identity.app_id), "feedback"))
    else:
        enrichers.append(calibration.Calibration(calibration.load_prior(), {}).adjust)
    if expected_app is not None:
        base_app, ids = expected_app
        if base_app != app.identity.app_id:
            raise UsageError(
                f"{args.baseline} is a baseline for {base_app}, not {app.identity.app_id}"
            )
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
        n = baseline.write(report, args.write_baseline)
        print(f"storeready: wrote {n} finding ids to {args.write_baseline}", file=sys.stderr)
    if ledger is not None and _recording(args):
        _safely(lambda: ledger.record(report), "record this run")
    return policy.exit_code(report, args.fail_on)


def _platform(paths: list[Path]) -> PlatformSupport:
    matches = {s.platform for s in PLATFORMS for p in paths if s.accepts(p)}
    if len(matches) != 1 or any(not any(s.accepts(p) for s in PLATFORMS) for p in paths):
        raise UsageError("give Android .apk/.aab files, or one iOS .ipa or .app")
    return next(s for s in PLATFORMS if s.platform in matches)


def _check_ids(values: list[str] | None) -> set[str]:
    return {v.strip() for value in values or [] for v in value.split(",") if v.strip()}


def _suppress(ids: frozenset[str], why: str) -> Enricher:
    def enrich(f: Finding) -> Finding:
        return f.with_(tags=(*f.tags, SUPPRESSED, why)) if f.id in ids else f

    return enrich


def _recording(args: argparse.Namespace) -> bool:
    return not (args.no_learn or os.environ.get("STOREREADY_NO_LEARN") or _in_ci())


def _local_learning(args: argparse.Namespace) -> bool:
    """Local history changes results, so it is off in CI (where results must not depend on
    the machine) unless STOREREADY_LEARN=1 asks for it. The shipped community prior always
    applies: it is the same for everyone on a given version."""
    if args.no_learn or os.environ.get("STOREREADY_NO_LEARN"):
        return False
    return not _in_ci() or os.environ.get("STOREREADY_LEARN") == "1"


def _in_ci() -> bool:
    return bool(os.environ.get("CI"))


def _open_ledger() -> Ledger | None:
    ledger: Ledger | None = None

    def open_() -> None:
        nonlocal ledger
        ledger = Ledger()

    _safely(open_, "open the learning ledger")
    return ledger


def _safely(action: object, what: str) -> None:
    """Learning must never cost the user their report: failures are warnings."""
    try:
        action()  # type: ignore[operator]
    except (sqlite3.Error, OSError) as e:
        print(f"storeready: warning: couldn't {what} ({e}); continuing without it", file=sys.stderr)


# --- feedback and learn ----------------------------------------------------------------


def _feedback(args: argparse.Namespace) -> int:
    ledger = Ledger()
    apps = ledger.apps_with(args.finding_id)
    if args.app:
        apps = [(p, a) for p, a in apps if a == args.app]
    if not apps:
        raise UsageError(
            f"no recorded finding {args.finding_id}"
            + (f" for {args.app}" if args.app else "")
            + "; run `storeready check` first (ids are in --verbose and JSON)"
        )
    if len(apps) > 1:
        names = ", ".join(f"{a} ({p})" for p, a in apps)
        raise UsageError(
            f"{args.finding_id} was found in several apps ({names}); say which with --app"
        )
    platform, app_id = apps[0]
    last = ledger.last_run(app_id, platform)
    finding = (
        next((f for f in last.findings if f.finding_id == args.finding_id), None) if last else None
    )
    if last is None or finding is None:
        raise UsageError(f"{args.finding_id} isn't in the latest run of {app_id}; check it again")
    ledger.outcome(last, finding, args.verdict, "user", note=args.note)
    hint = (
        " It is hidden for this app until you say it was right." if args.verdict == "wrong" else ""
    )
    print(f"Recorded: {finding.check} on {finding.subject} in {app_id} was {args.verdict}.{hint}")
    return policy.OK


def _learn_status(args: argparse.Namespace) -> int:
    ledger = Ledger()
    stats = ledger.stats()
    cal = calibration.Calibration(calibration.load_prior(), ledger.counts())
    print(f"Ledger: {ledger.path}")
    print(f"{stats['runs']} runs over {stats['apps']} apps; {stats['outcomes']} outcomes.")
    signals = sorted(set(cal.prior) | set(cal.local))
    if signals:
        print(f"\n{'Signal':54} right  wrong  precision")
        for s in signals:
            c = cal.counts(s)
            print(f"{s[:54]:54} {c.right:5}  {c.wrong:5}  {c.precision:9.0%}")
    misses = ledger.misses()
    if misses:
        print("\nFlagged by the store but not by storeready (candidates for new rules):")
        for signal, n in sorted(misses.items(), key=lambda kv: -kv[1]):
            print(f"  {n:3}  {signal}")
    return policy.OK


def _run_for(ledger: Ledger, args: argparse.Namespace) -> Run:
    run_ = ledger.last_run(args.app, args.platform, args.version or "")
    if run_ is None:
        version = f" {args.version}" if args.version else ""
        raise UsageError(
            f"no recorded {args.platform} run for {args.app}{version}; check the build first"
        )
    return run_


def _learn_email(args: argparse.Namespace) -> int:
    ledger = Ledger()
    run_ = _run_for(ledger, args)
    parsed = messages.parse(read_message(Path(args.file)))
    if not parsed.issues and not parsed.unknown and not parsed.unreadable:
        raise UsageError('no ITMS issues ("ITMS-#####: title - ...") found in that file')
    result = messages.match(parsed.issues, list(run_.findings))
    confirmed = sum(ledger.outcome(run_, f, "right", "store-email") for f in result.right)
    for issue in result.missed:
        ledger.outcome(
            run_,
            None,
            "missed",
            "store-email",
            signal=f"{issue.check}/missed:{issue.code}",
            key=issue.key,
        )
    print(
        f"Confirmed {len(result.right)} finding(s) ({confirmed} new); {len(result.missed)} "
        "issue(s) the store flagged that storeready missed."
    )
    if parsed.unknown:
        print(
            "Codes storeready has no check for yet: "
            + ", ".join("ITMS-" + c for c in parsed.unknown)
        )
    if parsed.unreadable:
        print(
            "Couldn't read the details of: "
            + ", ".join("ITMS-" + c for c in parsed.unreadable)
            + " (nothing recorded)."
        )
    return policy.OK


def read_message(path: Path) -> str:
    """The text of an email saved as plain text or as an .eml file (decoding MIME parts,
    quoted-printable soft line breaks and charsets)."""
    raw = path.read_bytes()
    head = raw[:2048].decode("utf-8", errors="replace")
    if "\nSubject:" in "\n" + head or head.startswith(("From:", "Received:", "Return-Path:")):
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        body = msg.get_body(preferencelist=("plain", "html"))
        if body is not None:
            return str(body.get_content())
    return raw.decode("utf-8", errors="replace")


def _learn_accepted(args: argparse.Namespace) -> int:
    """The store accepted the upload: findings that claimed it would be refused were wrong."""
    ledger = Ledger()
    run_ = _run_for(ledger, args)
    wrong = [
        f
        for f in run_.findings
        if f.check in UPLOAD_SCANNED and f.claims_refusal and not f.suppressed
    ]
    new = sum(ledger.outcome(run_, f, "wrong", "store-accepted") for f in wrong)
    print(
        f"Recorded {new} finding(s) that claimed a refusal the store did not make"
        + (f" ({len(wrong) - new} already recorded)." if new < len(wrong) else ".")
    )
    return policy.OK


def _learn_export(args: argparse.Namespace) -> int:
    ledger = Ledger()
    body = share.export(ledger.counts(), ledger.misses(), install_id())
    out = json.dumps(body, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(
            f"Wrote {args.output}. It holds only counts per signal and a random install id; "
            "read it before sharing.",
            file=sys.stderr,
        )
    else:
        sys.stdout.write(out)
    return policy.OK


def _learn_merge(args: argparse.Namespace) -> int:
    exports = []
    for name in args.files:
        try:
            exports.append(json.loads(Path(name).read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as e:
            raise UsageError(f"cannot read {name}: {e}") from e
    merged, skipped = share.merge(exports)
    for reason in skipped:
        print(f"storeready: skipped {reason}", file=sys.stderr)
    sys.stdout.write(share.to_toml(merged))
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
        type=_level,
        default=Level.BLOCKER,
        metavar="LEVEL",
        help="exit 1 when a finding is at least this level: blocker (default), due, breaks or note",
    )
    c.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="judge deadlines as of this day",
    )
    c.add_argument("--only", action="append", metavar="CHECK[,CHECK]", help="run only these checks")
    c.add_argument("--skip", action="append", metavar="CHECK[,CHECK]", help="skip these checks")
    c.add_argument("--baseline", type=Path, help="hide findings listed in this baseline")
    c.add_argument(
        "--write-baseline",
        type=Path,
        metavar="FILE",
        help="write this run's findings as a baseline",
    )
    c.add_argument(
        "--no-learn",
        action="store_true",
        help="don't record this run or use local history (CI does this by default)",
    )
    c.add_argument(
        "-v", "--verbose", action="store_true", help="show evidence, rule sources and finding ids"
    )
    c.add_argument("--show-suppressed", action="store_true")
    c.set_defaults(handler=_check)

    f = sub.add_parser("feedback", help="say whether a finding was right")
    f.add_argument("finding_id")
    f.add_argument("verdict", choices=("right", "wrong"))
    f.add_argument("--app", help="the app, when the same finding id appears in several")
    f.add_argument("--note", default="")
    f.set_defaults(handler=_feedback)

    learn = sub.add_parser("learn", help="what storeready has learned, and teaching it more")
    lsub = learn.add_subparsers(dest="learn_command", required=True)
    lsub.add_parser("status", help="history and per-signal precision").set_defaults(
        handler=_learn_status
    )
    e = lsub.add_parser("email", help="read an App Store Connect email (ITMS codes)")
    e.add_argument("file", help="the email as text or as a saved .eml file")
    _run_options(e, platforms=("ios",))
    e.set_defaults(handler=_learn_email)
    a = lsub.add_parser("accepted", help="the store accepted the checked build")
    _run_options(a, platforms=("ios", "android"))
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


def _run_options(p: argparse.ArgumentParser, platforms: tuple[str, ...]) -> None:
    p.add_argument("--app", required=True, help="the app's bundle id or package name")
    p.add_argument("--platform", choices=platforms, default=platforms[0])
    p.add_argument("--version", help="the build's version (default: the latest checked)")


def _level(text_: str) -> Level:
    try:
        return Level.parse(text_)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e
