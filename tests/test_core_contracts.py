"""Contracts of the shared core: baselines, the text report, the command line, the rule
watcher, and validators for the rule data and the SARIF output."""

from __future__ import annotations

import http.client
import json
import re
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

import gen_docs
import watch_rules
from helpers import apk, fixture, manifest
from readytoship import cli
from readytoship.cli import PLATFORMS, main
from readytoship.core import (
    STALE_AFTER_DAYS,
    SUPPRESSED,
    UNCHECKED,
    CheckInfo,
    Context,
    Evidence,
    Facts,
    Finding,
    Identity,
    Level,
    Platform,
    Report,
    RuleBook,
    run,
)
from readytoship.report import baseline, data, layout, markdown, policy, sarif, text

KNOWLEDGE = Path(cli.__file__).parent / "knowledge"
FIXTURES = Path(__file__).parent / "fixtures"
DAY = ("--as-of", "2026-12-01")


# --- A small app and checks, independent of any platform loader ---------------------------


@dataclass(frozen=True)
class _App:
    identity: Identity

    def facts(self) -> Facts:
        return Facts()


def _app(app_id: str = "com.example") -> _App:
    return _App(Identity(Platform.ANDROID, app_id, "1.0", (Path("app.apk"),)))


class _Emits:
    def __init__(self, *findings: Finding, check: str = "demo") -> None:
        self.info = CheckInfo(check, Platform.ANDROID, "Demo check", ())
        self.findings = findings

    def run(self, app: object, ctx: Context) -> Sequence[Finding]:
        return self.findings


class _Boom:
    info = CheckInfo("boom", Platform.ANDROID, "Always fails", ())

    def run(self, app: object, ctx: Context) -> Sequence[Finding]:
        raise RuntimeError("kaput")


def _run(*findings: Finding, enrichers: Sequence[Any] = (), checks: Sequence[Any] = ()) -> Report:
    ctx = Context(date(2026, 12, 1), RuleBook.load())
    return run(_app(), [_Emits(*findings), *checks], ctx, list(enrichers))


def _f(title: str, level: Level = Level.DUE, subject: str = "app", **kw: Any) -> Finding:
    return Finding("demo", level, subject, title, **kw)


# --- 1. Baselines notice a changed finding --------------------------------------------------


def test_baseline_shows_a_finding_again_when_its_title_changes(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    baseline.write(_run(_f("Targets API 35; needs 36.")), path)
    _, accepted = baseline.load(path)
    same = _run(_f("Targets API 35; needs 36."), enrichers=[baseline.suppressor(accepted)])
    assert not same.findings and len(same.suppressed) == 1
    moved = _run(_f("Targets API 35; needs 37."), enrichers=[baseline.suppressor(accepted)])
    assert [f.title for f in moved.findings] == ["Targets API 35; needs 37."]


def test_baseline_files_without_title_hashes_still_work(tmp_path: Path) -> None:
    finding = _f("Targets API 35; needs 36.")
    path = tmp_path / "old.json"
    old = {"version": 2, "platform": "android", "app": "com.example"}
    path.write_text(json.dumps({**old, "findings": {finding.id: "due"}}), encoding="utf-8")
    app, accepted = baseline.load(path)
    assert app == "android:com.example" and accepted.titles == {}
    hide = baseline.suppressor(accepted)
    assert SUPPRESSED in hide(finding.with_(title="anything")).tags
    assert SUPPRESSED not in hide(finding.with_(level=Level.BLOCKER)).tags


def test_baseline_stays_readable_by_older_releases(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    baseline.write(_run(_f("A thing.")), path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == 2 and all(isinstance(v, str) for v in saved["findings"].values())
    assert set(saved["titles"]) == set(saved["findings"])


# --- 2. The text report --------------------------------------------------------------------


EVIL = "x\n::error title=Injected::pwned \x1b[31mred\x07"


def test_text_report_escapes_control_characters_from_the_app() -> None:
    report = run(
        _App(Identity(Platform.ANDROID, EVIL, "1\r\n::warning::v", (Path("a.apk"),))),
        [_Emits(_f(EVIL, detail=EVIL, fix=EVIL, evidence=(Evidence("manifest", EVIL, EVIL),)))],
        Context(date(2026, 12, 1), RuleBook.load()),
    )
    out = text.render(report, frameworks=[EVIL], verbose=True)
    assert "\x1b" not in out and "\x07" not in out and "\r" not in out
    assert "\\x1b[31m" in out  # visible, not interpreted
    assert not [line for line in out.splitlines() if line.lstrip().startswith("::")]


def test_text_report_defuses_unicode_spaces_and_legacy_commands() -> None:
    sneaky = " ".join(["word"] * 30) + "\u2003::error::pwned and ##[error]pwned"
    out = text.render(_run(_f("A thing.", detail=sneaky)), verbose=True)
    assert not [line for line in out.splitlines() if line.strip().startswith("::")]
    assert "##[" not in out


def test_json_and_sarif_escape_control_characters() -> None:
    report = _run(_f(EVIL, detail=EVIL))
    for rendered in (data.render(report), sarif.render(report)):
        assert "\x1b" not in rendered and "\x07" not in rendered
        assert not [line for line in rendered.splitlines() if line.lstrip().startswith("::")]
        assert EVIL in rendered.encode().decode("unicode_escape")  # round-trips intact


def test_wrapped_text_keeps_urls_whole() -> None:
    url = "https://developer.android.com/" + "very-long-path-segment-" * 6 + "end"
    out = text.render(_run(_f("A thing.", detail="See " + url, fix="Read " + url)))
    assert out.count(url) == 2


def test_summary_counts_failed_checks() -> None:
    out = text.render(_run(checks=[_Boom()]))
    assert "othing to fix" not in out and out.startswith("INCOMPLETE: 1 check failed")


@pytest.mark.parametrize(
    ("levels", "options", "first"),
    [
        ([], {}, "NO BLOCKERS: 1 check found nothing to fix."),
        (
            [Level.OK],
            {"partial": True},
            "NO BLOCKERS: 1 check found nothing to fix. Not every check ran.",
        ),
        ([Level.NOTE], {}, "NO BLOCKERS: 1 note."),
        ([Level.DUE, Level.DUE, Level.BREAKS], {}, "NO BLOCKERS: 2 due later, 1 to test."),
        ([Level.BLOCKER], {}, "NOT READY: 1 blocker to fix before you upload."),
        (
            [Level.BLOCKER],
            {"partial": True, "fail_on": Level.DUE},  # the blocker explains the failure
            "NOT READY: 1 blocker to fix before you upload. Not every check ran.",
        ),
        (
            [Level.DUE],
            {"fail_on": Level.DUE},
            "NO BLOCKERS: 1 due later. This run fails because of --fail-on due.",
        ),
        ([Level.NOTE], {"fail_on": Level.DUE}, "NO BLOCKERS: 1 note."),
        (
            [Level.BLOCKER, Level.BLOCKER, Level.NOTE, Level.NOTE],
            {},
            "NOT READY: 2 blockers to fix before you upload. Also 2 notes.",
        ),
    ],
)
def test_the_verdict(levels: list[Level], options: dict[str, Any], first: str) -> None:
    report = _run(*(_f("X.", level, subject=str(i)) for i, level in enumerate(levels)))
    assert text.render(report, **options).splitlines()[0] == first
    label, said = first.split(": ", 1)
    shown = markdown.render(report, **options)
    assert shown.startswith(f"## readytoship: {label}\n\n**{said}**\n")


def _hide(*levels: Level) -> Any:
    """An enricher that hides findings of these levels, as a baseline does."""

    def enrich(f: Finding) -> Finding:
        return f.with_(tags=(*f.tags, SUPPRESSED)) if f.level in levels else f

    return enrich


@pytest.mark.parametrize(
    ("found", "hide", "first"),
    [
        (
            [Level.BLOCKER, Level.BLOCKER, Level.DUE],
            (Level.BLOCKER,),
            "NO NEW BLOCKERS: 1 due later. The baseline hides 2 blockers.",
        ),
        (
            [Level.BLOCKER, Level.DUE],
            (Level.BLOCKER, Level.DUE),
            "NO NEW BLOCKERS: 1 check found nothing new to fix. "
            "The baseline hides 1 blocker and 1 other finding.",
        ),
        (
            [Level.DUE, Level.DUE],
            (Level.DUE,),
            "NO BLOCKERS: 1 check found nothing new to fix. The baseline hides 2 findings.",
        ),
        (
            [Level.BLOCKER, Level.DUE],
            (Level.DUE,),
            "NOT READY: 1 blocker to fix before you upload. The baseline hides 1 finding.",
        ),
    ],
)
def test_the_verdict_says_what_a_baseline_hides(
    found: list[Level], hide: tuple[Level, ...], first: str
) -> None:
    report = _run(
        *(_f("X.", level, subject=str(i)) for i, level in enumerate(found)),
        enrichers=[_hide(*hide)],
    )
    verdict = layout.verdict(report)
    assert f"{verdict.label}: {verdict.text}" == first
    assert verdict.level is not Level.OK  # not shown in green
    assert "Hidden by the baseline: " in markdown.render(report)


def test_an_incomplete_report_still_says_what_was_found() -> None:
    report = _run(
        _f("X."),
        _f("Y.", Level.BLOCKER, subject="y"),
        enrichers=[_hide(Level.BLOCKER)],
        checks=[_Boom()],
    )
    verdict = layout.verdict(report, partial=True)
    assert (verdict.label, verdict.text) == (
        "INCOMPLETE",
        "1 check failed, so this build wasn't fully checked. Found 1 due later. "
        "Not every check ran. The baseline hides 1 blocker.",
    )
    assert "**Failed:** boom: " in markdown.render(report)


def test_only_a_complete_clean_run_is_green() -> None:
    def level(*findings: Finding, partial: bool = False) -> Level:
        return layout.verdict(_run(*findings), partial).level

    assert level() is Level.OK and level(_f("X.", Level.NOTE)) is Level.OK
    assert level(partial=True) is Level.DUE
    assert level(_f("X.", Level.NOTE, tags=(UNCHECKED,))) is Level.DUE


def test_a_failed_check_never_looks_like_a_pass() -> None:
    out = text.render(_run(_f("X.", Level.BLOCKER), checks=[_Boom()]))
    assert out.startswith("NOT READY: 1 blocker to fix before you upload. 1 check failed, so there")


def test_notes_are_counted_until_asked_for() -> None:
    report = _run(_f("Look here.", Level.NOTE, subject="a"), _f("And here.", Level.NOTE))
    quiet = text.render(report)
    assert "NOTE: 2 to review once (demo 2). Add --notes to show them." in quiet
    assert "Look here." not in quiet
    for loud in (text.render(report, notes=True), text.render(report, verbose=True)):
        assert "Look here." in loud and "Add --notes" not in loud
    assert "<summary>2 notes to review once</summary>" in markdown.render(report)


def test_what_was_not_checked_is_always_shown() -> None:
    """It is a note, but folding it away would let a half-checked app look fine."""
    report = _run(
        _f("Pass the ABI split too.", Level.NOTE, tags=(UNCHECKED,)), _f("X.", subject="x")
    )
    for out in (text.render(report), markdown.render(report)):
        assert "1 due later. Part of the app wasn't checked." in out
        assert "Pass the ABI split too." in out and "Add --notes" not in out
        assert out.lower().index("not checked: ready") < out.lower().index("due: the store")
    hidden = _run(
        _f("Pass the ABI split too.", Level.NOTE, tags=(UNCHECKED,)), enrichers=[_hide(Level.NOTE)]
    )
    assert "Part of the app wasn't checked." in text.render(hidden)


def test_many_unread_parts_do_not_slow_the_report() -> None:
    """Looking each finding up in a list of them made 6,000 unreadable files take 11 seconds."""
    compared = 0

    class Counted(str):
        __slots__ = ()
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:
            nonlocal compared
            compared += 1
            return str.__eq__(self, other)

    n = 300
    findings = [_f(Counted(f"File {i}."), Level.NOTE, str(i), tags=(UNCHECKED,)) for i in range(n)]
    layout.sections(_run(*findings))
    assert compared <= n * 2


def test_long_groups_are_cut_without_verbose() -> None:
    report = _run(*(_f(f"Screen {i:02}.", subject=f"{i:02}", detail="Same.") for i in range(14)))
    out = text.render(report)
    assert "Screen 09." in out and "Screen 10." not in out and "… and 4 more (add -v" in out
    assert "For all 14: Same." in out
    assert "Screen 13." in text.render(report, verbose=True)
    assert "… and 4 more (`readytoship check -v` lists them)" in markdown.render(report)
    blockers = _run(*(_f(f"S{i:02}.", Level.BLOCKER, f"{i:02}", detail="Same.") for i in range(14)))
    assert "S13." in text.render(blockers) and "S13." in markdown.render(blockers)


def test_colour_is_only_on_readytoships_own_words() -> None:
    report = _run(_f(EVIL, Level.BLOCKER, detail=EVIL, fix=EVIL), _f("N.", Level.NOTE, subject="n"))
    plain, coloured = text.render(report), text.render(report, colour=True)
    assert "\x1b" not in plain
    assert re.sub(r"\x1b\[[0-9;]*m", "", coloured) == plain
    painted = re.findall(r"\x1b\[1;[0-9]+m(.*?)\x1b\[0m", coloured)
    assert painted == ["NOT READY", "BLOCKER", "NOTE"]


def test_a_markdown_finding_is_one_line() -> None:
    """A GitHub run summary turns each line break into a <br>, which doubled the gaps."""
    out = markdown.render(_run(_f("X.", detail="Why.", fix="Do this.", source="https://a.test")))
    assert "- **X.** `demo`<br>Why.<br>Fix: Do this.<br>[Rule](https://a.test)" in out.splitlines()


# GitHub turns each of these into a link, a mention, an emoji or maths, even with the special
# character escaped. An element around that character is what stops it (tried on GitHub's API).
LIVE = {
    "@octocat": "<span>@</span>octocat",
    "pat@example.com": "pat<span>@</span>example.com",
    "cli/cli#1": "cli/cli<span>#</span>1",
    "GH-1": "GH<span>-</span>1",
    "$x$": "<span>$</span>x<span>$</span>",
    ":tada:": "<span>:</span>tada:",
    "https://evil.test": "https<span>:</span>//evil.test",
    "www.evil.test": "www<span>.</span>evil.test",
    "xmpp:a@b.c": "xmpp<span>:</span>a<span>@</span>b.c",
    "::error::x": "<span>:</span><span>:</span>error<span>:</span><span>:</span>x",
    "- item": "<span>-</span> item",
    "1. item": "1<span>.</span> item",
    "    code": "code",
    "</details><img src=x>": "&lt;/details&gt;&lt;img src=x&gt;",
    "[a](b) `c` **d** ~~e~~ _f_ | \\": (
        r"\[a\]\(b\) \`c\` \*\*d\*\* \~\~e\~\~ \_f\_ \| " + "\\" * 2
    ),
}


@pytest.mark.parametrize("bad", LIVE)
def test_markdown_shows_app_text_as_plain_words(bad: str) -> None:
    assert markdown.escape(bad) == LIVE[bad]
    report = run(
        _App(Identity(Platform.ANDROID, bad, "1", (Path("a.apk"),))),
        [_Emits(_f(bad, detail=bad, fix=bad, owner=bad)), _Boom()],
        Context(date(2026, 12, 1), RuleBook.load()),
    )
    out = markdown.render(report, [bad])
    assert bad not in out and out.count(LIVE[bad]) >= 6
    assert not any(line.startswith(("::", "##[", "- item", "1. ")) for line in out.splitlines())


def test_check_trace_is_shown_with_verbose_only() -> None:
    report = _run(checks=[_Boom()])
    assert report.errors[0].trace
    quiet = text.render(report)
    assert "run with -v for details" in quiet and "Traceback" not in quiet
    loud = text.render(report, verbose=True)
    assert "Traceback" in loud and "RuntimeError: kaput" in loud


def test_text_wording() -> None:
    both = text.render(
        _run(_f("one.", subject="a", detail="Same."), _f("two.", subject="b", detail="Same."))
    )
    assert "    For both: Same." in both
    assert "  One.  [demo]" in both  # a lower-case title is capitalised
    lib = text.render(_run(_f("libfoo.so (arm64-v8a) doesn't support 16 KB pages.")))
    assert "libfoo.so (arm64-v8a)" in lib  # a name is left as it is
    stale = text.render(replace(_run(_f("X.")), stale_rules=("a.b",)))
    assert f"over {STALE_AFTER_DAYS} days" in stale
    page = markdown.render(replace(_run(_f("X.")), stale_rules=("a.b",)))
    assert f"1 rule section not re-checked for over {STALE_AFTER_DAYS} days" in page


# --- 3/4/5/6. The command line ----------------------------------------------------------


def _err(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().err


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == policy.OK
    assert "COMMAND" in capsys.readouterr().out


def test_the_check_command_can_be_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    good = str(apk(tmp_path / "good.apk", manifest("optout")))
    options = ["--as-of", "2026-12-01"]
    assert main(["check", good, *options]) == policy.OK
    full = capsys.readouterr().out
    for short in ([good, *options], [*options, good]):
        assert main(short) == policy.OK
        assert capsys.readouterr().out == full
    assert main(["missing.aab"]) == policy.USAGE
    assert "cannot open missing.aab" in _err(capsys)
    # A folder that can't be opened, and a name too long to look up, are bad input, not a crash.
    (tmp_path / "folder").mkdir()
    monkeypatch.chdir(tmp_path)
    assert main(["folder"]) == main(["no/app"]) == policy.USAGE
    assert "folder is a folder" in _err(capsys)
    for word in ("chekc", "x" * 300):  # a misspelt command is still one
        with pytest.raises(SystemExit) as stop:
            main([word])
        assert stop.value.code == policy.USAGE and "invalid choice" in _err(capsys)
    for argv in (["--vers"], ["--version"], ["--help"]):  # readytoship's own options
        with pytest.raises(SystemExit) as stop:
            main(argv)
        assert stop.value.code == 0
    assert main(["--", "check", good, *options]) == policy.OK


def test_the_report_says_when_fail_on_is_why_the_run_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = str(apk(tmp_path / "old.apk", manifest("limits")))
    for fmt in ("text", "markdown"):
        assert main([old, "--fail-on", "due", "--format", fmt, "--only", "large-screens"]) == 1
        said = " ".join(capsys.readouterr().out.split())
        assert "This run fails because of --fail-on due." in said


def test_a_run_of_some_checks_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = str(apk(tmp_path / "good.apk", manifest("optout")))
    for options in (["--only", "target-api"], ["--skip", "target-api"]):
        for fmt in ("text", "markdown"):
            main([good, *options, "--format", fmt])
            assert "Not every check ran." in capsys.readouterr().out
    main([good])
    assert "Not every check ran." not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("env", "tty", "coloured"),
    [
        ({}, True, True),
        ({}, False, False),
        ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, True, False),
        ({"FORCE_COLOR": "1"}, False, True),
        ({"FORCE_COLOR": "0"}, False, False),
        ({"TERM": "dumb"}, True, False),
    ],
)
def test_colour_follows_the_terminal_and_the_environment(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    tty: bool,
    coloured: bool,
) -> None:
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("sys.stdout.isatty", lambda: tty, raising=False)
    assert cli._colour() is coloured
    monkeypatch.setattr(cli, "_colour", lambda: coloured)
    main([str(apk(tmp_path / "a.apk", manifest("optout")))])
    assert ("\x1b[" in capsys.readouterr().out) is coloured


def test_notes_are_listed_when_they_are_what_was_asked_for(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"resources.arsc": fixture("themed.arsc")}
    old = str(apk(tmp_path / "old.apk", manifest("services"), files=files))
    main([old])
    assert "Add --notes" in capsys.readouterr().out
    for options in (["--notes"], ["--fail-on", "note"], ["--only", "foreground-services"]):
        main([old, *options])
        assert "Add --notes" not in capsys.readouterr().out


def test_rejected_paths_are_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "somedir").mkdir()
    (tmp_path / "notes.txt").write_text("hi")
    (tmp_path / "random.zip").write_text("x")
    with zipfile.ZipFile(tmp_path / "docs.zip", "w") as zf:
        zf.writestr("readme.txt", "hi")
    for name, expected in (
        ("somedir", "somedir is a folder"),
        ("notes.txt", "notes.txt is a .txt file"),
        ("random.zip", "cannot open"),  # a .zip is read as a zipped iOS app
        ("docs.zip", "docs.zip must hold exactly one .app (in Payload/ or not)"),
        ("missing.apk", "missing.apk: No such file or directory"),
    ):
        assert main(["check", str(tmp_path / name)]) == policy.USAGE
        err = _err(capsys)
        assert expected in err and "Errno" not in err, err


def test_xcarchive_points_at_the_app_inside(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = tmp_path / "My.xcarchive" / "Products" / "Applications" / "X.app"
    app.mkdir(parents=True)
    assert main(["check", str(tmp_path / "My.xcarchive")]) == policy.USAGE
    assert str(app) in _err(capsys)


def test_a_bad_file_among_several_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    fake = tmp_path / "fake.apk"
    with zipfile.ZipFile(fake, "w") as z:
        z.writestr("a.txt", "no manifest")
    assert main(["check", str(good), str(fake)]) == policy.USAGE
    assert "fake.apk" in _err(capsys)


@pytest.mark.parametrize("value", ["2026-1-1", "20261201", "2026-W48-2", "2026-02-30", "soon"])
def test_as_of_wants_a_plain_date(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["rules", "--as-of", value])
    assert "expected a date YYYY-MM-DD" in _err(capsys)


def test_unknown_check_names_get_help(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = apk(tmp_path / "good.apk", manifest("optout"))
    assert main(["check", str(good), *DAY, "--only", "Target-API"]) == policy.OK
    capsys.readouterr()
    assert main(["check", str(good), "--only", "target-ap"]) == policy.USAGE
    assert "did you mean target-api?" in _err(capsys)
    assert main(["check", str(good), "--skip", "xcode-sdk"]) == policy.USAGE
    assert "it is an ios check" in _err(capsys)
    assert main(["explain", "Target-Api"]) == policy.OK
    assert main(["explain", "targt-api"]) == policy.USAGE
    assert "did you mean target-api?" in _err(capsys)


def test_write_baseline_succeeds_with_blockers(tmp_path: Path) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    assert main(["check", str(old), *DAY]) == policy.FAILED
    assert main(["check", str(old), *DAY, "--write-baseline", str(tmp_path / "b.json")]) == 0


def test_rules_and_explain_output(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["rules", *DAY]) == 0
    lines = capsys.readouterr().out.splitlines()
    starts = {line.index(" checked ") for line in lines}
    assert len(starts) == 1  # one column, however long the keys
    for support in PLATFORMS:
        for check in support.checks:
            main(["explain", check.info.id])
            assert "None" not in capsys.readouterr().out


def test_today_is_utc() -> None:
    assert cli._today() == datetime.now(UTC).date()


def test_exit_codes_are_the_documented_ones() -> None:
    assert (policy.OK, policy.FAILED, policy.USAGE, policy.CHECK_ERROR, policy.INTERNAL) == (
        0, 1, 2, 3, 4,
    )  # fmt: skip
    assert policy.exit_code(_run(checks=[_Boom()])) == policy.CHECK_ERROR


# --- 7. The rule watcher -------------------------------------------------------------------


class _Response:
    def __init__(self, body: bytes, content_type: str = "text/html") -> None:
        self.body, self.headers = body, {"Content-Type": content_type}

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


@pytest.fixture
def watcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(watch_rules, "SNAPSHOTS", tmp_path / "snaps")
    monkeypatch.setattr(watch_rules, "FINGERPRINTS", tmp_path / "rule-sources.json")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(
        watch_rules,
        "sources",
        lambda: {"https://a.test/x": ["rules: a"], "https://b.test/y": ["rules: b"]},
    )
    return tmp_path


def test_failed_fetches_fail_the_run_without_a_pull_request(
    watcher: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A page that can't be fetched fails the job and is named in the log; only changed or
    gone pages write the report that opens a pull request."""

    def forbidden(request: Any, timeout: float = 0) -> Any:
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    report = watcher / "report.md"
    assert watch_rules.main(["--report", str(report)]) == 1
    assert not report.exists()
    assert "https://a.test/x: HTTP 403" in capsys.readouterr().err


def test_dropped_connections_are_retried(watcher: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def flaky(request: Any, timeout: float = 0) -> Any:
        calls.append(request.full_url)
        if len(calls) == 1:
            raise http.client.RemoteDisconnected("closed")
        if len(calls) == 2:
            raise http.client.IncompleteRead(b"")
        return _Response(b"<main><p>Rule text</p></main>")

    monkeypatch.setattr(urllib.request, "urlopen", flaky)
    assert watch_rules.fetch("https://a.test/x") == "Rule text\n"
    assert len(calls) == 3

    def always(request: Any, timeout: float = 0) -> Any:
        raise http.client.RemoteDisconnected("closed")

    monkeypatch.setattr(urllib.request, "urlopen", always)
    assert watch_rules.main([]) == 1  # reported, not a crash


def test_empty_page_never_replaces_a_recorded_one(
    watcher: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch_rules.compare("https://a.test/x", "Rule text\n", watch_rules.Result())
    recorded = watch_rules.load_fingerprints()
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=0: _Response(b"<main><script>x()</script></main>"),
    )
    assert watch_rules.main([]) == 1
    result = watch_rules.Result()
    watch_rules.compare("https://a.test/x", "  \n", result)
    assert result.failed and watch_rules.load_fingerprints() == recorded
    saved = watch_rules.snapshot_path("https://a.test/x")
    assert saved.read_text(encoding="utf-8") == "Rule text\n"


def test_fragment_sections_follow_nesting() -> None:
    nested = b"""<main><div><div id="attr"><h3>Attr</h3><div><p>inner</p></div><p>more</p></div>
    <div id="next"><p>not this</p></div></div></main>"""
    assert watch_rules.text_of("https://x#attr", nested, "text/html") == "Attr\ninner\nmore\n"
    headings = (
        b"""<main><h2 id="a">A</h2><p>one</p><h3>Sub</h3><p>two</p><h2>B</h2><p>no</p></main>"""
    )
    assert watch_rules.text_of("https://x#a", headings, "text/html") == "A\none\nSub\ntwo\n"
    with pytest.raises(ValueError, match="no element"):
        watch_rules.text_of("https://x#gone", headings, "text/html")
    with pytest.raises(ValueError, match="no text"):
        watch_rules.text_of("https://x#e", b'<main><a id="e"></a></main>', "text/html")


# --- 8. Validators for the rule data ------------------------------------------------------


def _leaves(node: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _leaves(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _leaves(item, f"{path}[{i}]")
    else:
        yield path, node


RULES = tomllib.loads((KNOWLEDGE / "rules.toml").read_text(encoding="utf-8"))
_DATE_KEY = re.compile(r"(deadline|since|until|next_deadline)$")


def test_rules_dates_and_sources() -> None:
    today = datetime.now(UTC).date()
    for path, value in _leaves(RULES):
        key = path.rsplit(".", 1)[-1]
        if key == "checked":
            assert isinstance(value, date) and value <= today, path
        elif _DATE_KEY.search(key):
            assert isinstance(value, date), path
        if key.endswith("source"):
            assert isinstance(value, str) and value.startswith("https://"), path


def test_every_check_names_rules_that_exist() -> None:
    book = RuleBook.load()
    for support in PLATFORMS:
        for check in support.checks:
            for key in check.info.rules:
                book.rule(key)  # raises RuleError


def test_fixes_name_real_checks_and_owners() -> None:
    fixes = tomllib.loads((KNOWLEDGE / "fixes.toml").read_text(encoding="utf-8"))["fix"]
    ids = {c.info.id for s in PLATFORMS for c in s.checks}
    for fix in fixes:
        assert fix["check"] in ids, fix
        owner = fix.get("owner", "app")
        assert owner in ("app", "ndk") or owner.startswith("sdk:"), fix


def test_every_rule_date_is_on_the_timeline() -> None:
    """Rules in force or coming are on the timeline; past levels kept for --as-of (`history`)
    and the days rules were announced are not."""
    events = {e[0] for e in gen_docs._events(RuleBook.load())}
    for path, value in _leaves(RULES):
        past = ".history[" in path or path.endswith("announced")
        if isinstance(value, date) and not path.endswith(".checked") and not past:
            assert value in events, f"{path} = {value} is not in gen_docs._events"


# --- 8. SARIF against the 2.1.0 schema ------------------------------------------------------
#
# tests/fixtures/sarif-schema-2.1.0.json is the OASIS SARIF 2.1.0 (errata 01) schema, copied
# unchanged from docs.oasis-open.org (its "id" names the source); Copyright (c) OASIS Open,
# distributed under the OASIS IPR policy. jsonschema is not a dev dependency, so this is a
# small validator for the draft-04 keywords that schema uses.

SARIF_SCHEMA = json.loads((FIXTURES / "sarif-schema-2.1.0.json").read_text(encoding="utf-8"))
_TYPES: dict[str, Any] = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _is(value: Any, kind: str) -> bool:
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, _TYPES[kind])


def _errors(value: Any, schema: dict[str, Any], where: str = "$") -> list[str]:
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/definitions/"), ref
        return _errors(value, SARIF_SCHEMA["definitions"][ref.rsplit("/", 1)[1]], where)
    out: list[str] = []
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not any(_is(value, k) for k in kinds):
            return [f"{where}: {value!r:.60} is not {kinds}"]
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{where}: {value!r} not in {schema['enum']}")
    if "anyOf" in schema and all(_errors(value, s, where) for s in schema["anyOf"]):
        out.append(f"{where}: matches none of anyOf")
    if "oneOf" in schema and sum(not _errors(value, s, where) for s in schema["oneOf"]) != 1:
        out.append(f"{where}: does not match exactly one of oneOf")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        out += [f"{where}: missing {k}" for k in schema.get("required", []) if k not in value]
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                out += _errors(item, props[key], f"{where}.{key}")
            elif extra is False:
                out.append(f"{where}: unexpected property {key}")
            elif isinstance(extra, dict):
                out += _errors(item, extra, f"{where}.{key}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append(f"{where}: fewer than {schema['minItems']} items")
        if schema.get("uniqueItems"):
            seen = [json.dumps(v, sort_keys=True) for v in value]
            if len(seen) != len(set(seen)):
                out.append(f"{where}: items are not unique")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(value):
                out += _errors(item, schema["items"], f"{where}[{i}]")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{where}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{where}: above {schema['maximum']}")
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{where}: {value!r} does not match {schema['pattern']}")
        if schema.get("format") == "uri" and not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", value):
            out.append(f"{where}: {value!r} is not an absolute URI")
    return out


def test_the_validator_catches_mistakes() -> None:
    assert _errors({"version": "2.1.0"}, SARIF_SCHEMA)  # runs missing
    assert _errors({"version": "2.0", "runs": []}, SARIF_SCHEMA)
    bad = {"version": "2.1.0", "runs": [{"tool": {"driver": {}}, "results": [{"level": "bad"}]}]}
    assert len(_errors(bad, SARIF_SCHEMA)) >= 2


def test_sarif_report_matches_the_schema(tmp_path: Path) -> None:
    findings = (
        _f(
            "A blocker.",
            Level.BLOCKER,
            subject="a",
            detail="Why.",
            fix="Fix it.",
            source="https://x",
        ),
        _f("A note.", Level.NOTE, subject="b"),
        _f("Fine.", Level.OK, subject="c"),
    )
    first = _run(*findings, checks=[_Boom()])
    path = tmp_path / "b.json"
    baseline.write(first, path)
    hidden = _run(*findings, enrichers=[baseline.suppressor(baseline.load(path)[1])])
    for report in (first, hidden):
        doc = sarif.to_dict(report)
        assert doc["runs"][0]["results"]
        assert _errors(doc, SARIF_SCHEMA) == []
