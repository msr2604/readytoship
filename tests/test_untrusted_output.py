"""What a hostile file name, baseline or app text can do to a CI run, through the command line,
the reports and the GitHub Action."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from helpers import apk, manifest
from ios_helpers import app_files, info, macho, write_ipa
from readytoship.cli import main
from readytoship.core import (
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
from readytoship.report import baseline, data, sarif, text

ROOT = Path(__file__).parent.parent
DAY = ("--as-of", "2026-12-01")
posix = pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell")


# --- The action's "Check the build" step, run as the runner would ------------------------


def _step(name: str) -> str:
    """The shell script of one step of action.yml."""
    lines = (ROOT / "action.yml").read_text(encoding="utf-8").splitlines()
    start = lines.index(f"    - name: {name}")
    body = lines[lines.index("      run: |", start) + 1 :]
    end = next((i for i, line in enumerate(body) if line.startswith("    - ")), len(body))
    return "\n".join(line[8:] for line in body[:end]) + "\n"


def _check_step(
    ws: Path,
    app: str,
    sarif_path: str = "",
    args: str = "",
    summary: str = "true",
    page_limit: str = "1000000",
) -> tuple[int, str]:
    """Runs the step in `ws` with the real readytoship; its exit code and its outputs."""
    tool = ws.parent / "readytoship"
    tool.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m readytoship "$@"\n', encoding="utf-8")
    tool.chmod(0o755)
    outputs = ws.parent / "outputs"
    outputs.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "APP": app,
        "FAIL_ON": "blocker",
        "SARIF": sarif_path,
        "ARGS": f"{args} --as-of 2026-12-01",
        "READYTOSHIP": str(tool),
        "TOOL_PYTHON": sys.executable,
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_STEP_SUMMARY": str(ws.parent / "summary.md"),
        "RUNNER_TEMP": str(ws.parent),
        "SUMMARY": summary,
    }
    script = _step("Check the build")
    assert script.count("-lt 1000000 ") == 1
    script = script.replace("-lt 1000000 ", f"-lt {page_limit} ")
    done = subprocess.run(["bash", "-c", script], cwd=ws, env=env, capture_output=True, check=False)
    return done.returncode, outputs.read_text(encoding="utf-8")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """A workspace holding old.apk, which Google Play refuses (it targets API 35)."""
    folder = tmp_path / "ws"
    folder.mkdir()
    apk(folder / "old.apk", manifest("limits"))
    return folder


def test_markdown_is_utf8_whatever_the_console_uses(tmp_path: Path) -> None:
    """GitHub reads the summary page as UTF-8; Windows gives a redirected file another encoding."""
    app = apk(tmp_path / "caf\u00e9.apk", manifest("optout"))
    command = [sys.executable, "-m", "readytoship", str(app), "--format", "markdown"]
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    done = subprocess.run(command, env=env, capture_output=True, check=True)
    assert "caf\u00e9.apk" in done.stdout.decode("utf-8")


def test_action_log_is_coloured() -> None:
    assert 'FORCE_COLOR: "1"' in (ROOT / "action.yml").read_text(encoding="utf-8")


@posix
def test_action_shows_the_report_on_the_summary_page(ws: Path) -> None:
    page = ws.parent / "summary.md"
    for off in ("false", "False", ""):
        code, outputs = _check_step(ws, "old.apk", summary=off)
        assert code == 1 and not page.exists()
    code, outputs = _check_step(ws, "old.apk")
    assert code == 1 and "exit-code=1" in outputs
    assert page.read_text(encoding="utf-8").startswith("## readytoship: NOT READY\n")
    page.unlink()
    code, outputs = _check_step(ws, "missing.apk")  # no report: nothing to show
    assert code == 2 and "exit-code=2" in outputs and not page.exists()
    code, outputs = _check_step(ws, "old.apk", page_limit="10")  # too big for GitHub
    assert code == 1 and "exit-code=1" in outputs and not page.exists()


@posix
def test_action_reads_a_file_named_like_an_option_as_a_file(ws: Path) -> None:
    # A pull request adds a file that the pattern picks up before old.apk. As an option it
    # would write a baseline and make the step pass.
    shutil.copy(ws / "old.apk", ws / "--write-baseline=x.apk")
    code, _ = _check_step(ws, "*.apk")
    assert code == 2  # two base APKs: refused, not passed
    assert not (ws / "x.apk").exists()
    (ws / "old.apk").unlink()
    code, outputs = _check_step(ws, "*.apk")
    assert code == 1 and "exit-code=1\n" in outputs  # checked as the app it is


@posix
def test_action_reads_one_path_with_spaces_as_one_app(ws: Path) -> None:
    (ws / "my build").mkdir()
    shutil.copy(ws / "old.apk", ws / "my build" / "My App.apk")
    code, outputs = _check_step(ws, "my build/My App.apk", "r.sarif")
    assert code == 1 and "sarif=r.sarif\n" in outputs  # checked, not a usage error
    # Several paths on one line still work.
    assert _check_step(ws, "old.apk missing.apk")[0] == 2
    assert _check_step(ws, " old.apk ")[0] == 1


@posix
def test_action_fail_on_input_wins_over_args(ws: Path) -> None:
    # old.apk has a "breaks" finding for large-screens and nothing worse.
    assert _check_step(ws, "old.apk", args="--only large-screens --fail-on breaks")[0] == 0


@posix
def test_action_writes_sarif_into_a_folder_that_does_not_exist(ws: Path) -> None:
    code, outputs = _check_step(ws, "old.apk", "reports/new/r.sarif")
    assert code == 1 and "sarif=reports/new/r.sarif\n" in outputs
    written = (ws / "reports/new/r.sarif").read_text(encoding="utf-8")
    assert json.loads(written)["version"] == "2.1.0"


@posix
def test_action_never_leaves_another_file_as_the_sarif_report(ws: Path) -> None:
    stale = ws / "r.sarif"
    stale.write_text('{"version": "2.1.0", "runs": []}', encoding="utf-8")  # says: no findings
    code, outputs = _check_step(ws, "missing.apk", "r.sarif")
    assert code == 2 and "sarif=" not in outputs
    assert not stale.exists()
    # The file is replaced when the run does produce a report.
    stale.write_text('{"version": "2.1.0", "runs": []}', encoding="utf-8")
    code, outputs = _check_step(ws, "old.apk", "r.sarif")
    assert code == 1 and "sarif=r.sarif\n" in outputs
    assert json.loads(stale.read_text(encoding="utf-8"))["runs"][0]["results"]


@posix
def test_action_names_no_sarif_it_could_not_write(ws: Path) -> None:
    (ws / "r.sarif").mkdir()  # the redirect fails
    code, outputs = _check_step(ws, "old.apk", "r.sarif")
    assert code == 1 and "sarif=" not in outputs and "exit-code=1\n" in outputs


@posix
@pytest.mark.parametrize("name", ["old.apk", "./old.apk", "notes.txt", "baseline.json"])
def test_action_keeps_a_file_that_is_no_sarif_report(ws: Path, name: str) -> None:
    (ws / "notes.txt").write_text('about "2.1.0"', encoding="utf-8")
    (ws / "baseline.json").write_text('{"version": 2}', encoding="utf-8")
    before = (ws / name).read_bytes()
    code, outputs = _check_step(ws, "old.apk", name)
    assert code == 2 and outputs == "exit-code=2\n"
    assert (ws / name).read_bytes() == before


@posix
@pytest.mark.parametrize("newline", ["\n", "\r"])
def test_action_refuses_a_sarif_path_that_would_set_another_output(ws: Path, newline: str) -> None:
    code, outputs = _check_step(ws, "old.apk", f"r.sarif{newline}exit-code=0")
    assert code == 2 and outputs == "exit-code=2\n"


@posix
def test_action_args_can_quote_a_value_with_a_space(ws: Path) -> None:
    old, baseline = ws / "old.apk", ws / "my baseline.json"
    command = ["check", str(old), *DAY, "--write-baseline", str(baseline)]
    main(command)
    assert baseline.is_file()
    for args in ('--baseline "my baseline.json"', "--baseline='my baseline.json'"):
        code, outputs = _check_step(ws, "old.apk", "r.sarif", args=args)
        assert code == 0 and "exit-code=0\n" in outputs and "sarif=r.sarif\n" in outputs
    assert _check_step(ws, "old.apk", args="--baseline my baseline.json")[0] == 2


@posix
def test_action_args_are_never_run_as_shell_code(ws: Path) -> None:
    code, _ = _check_step(ws, "old.apk", args='--only "$(touch pwned)" `touch pwned`')
    assert code == 2 and not (ws / "pwned").exists()
    code, outputs = _check_step(ws, "old.apk", args='--only "target-api')  # never closed
    assert code == 2 and outputs == "exit-code=2\n"


def test_action_installs_without_importing_from_the_workspace() -> None:
    """`python -m venv` and `python -m pip` look for the module in the current folder first,
    which is the caller's checkout; -P stops that."""
    runs = re.findall(r"^.*python\S* .*-m \w+.*$", _step("Install readytoship"), re.I | re.M)
    assert len(runs) == 2
    assert all(" -P -m " in line for line in runs), runs


# --- Baselines ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (
            b'{"version": 2, "platform": "android", "app": "com.example.limits",'
            b' "findings": {"target-api:x": "note", "target-api:x": "blocker"}}',
            "appears twice",
        ),
        (b'{"version": 2, "version": 2}', "appears twice"),
        (b'{"version": 2, "app": "caf\xe9"}', "cannot read baseline"),  # not UTF-8
        (b"[" * 200_000, "nested too deeply"),
        (b'{"version": ' + b"9" * 5000 + b"}", "cannot read baseline"),  # int too long to parse
    ],
)
def test_a_baseline_that_cannot_be_trusted_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: bytes, says: str
) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    base = tmp_path / "baseline.json"
    base.write_bytes(content)
    assert main(["check", str(old), *DAY, "--baseline", str(base)]) == 2
    err = capsys.readouterr().err
    assert says in err and "Traceback" not in err


# --- A small app and check, independent of any platform loader ---------------------------

# Text an app can carry: workflow commands for a GitHub Actions log, and runs of the
# characters that start them.
EVIL = "##[error]pwned ::warning::pwned #### :::: ##"


@dataclass(frozen=True)
class _App:
    identity: Identity

    def facts(self) -> Facts:
        return Facts()


class _Emits:
    def __init__(self, *findings: Finding) -> None:
        self.info = CheckInfo("demo", Platform.IOS, "Demo check", ())
        self.findings = findings

    def run(self, app: object, ctx: Context) -> Sequence[Finding]:
        return self.findings


def _report(*findings: Finding, app_id: str = "com.example", file: str = "app.ipa") -> Report:
    app = _App(Identity(Platform.IOS, app_id, "1.0", (Path(file),)))
    return run(app, [_Emits(*findings)], Context(date(2026, 12, 1), RuleBook.load()))


def _f(subject: str, title: str = "A thing.", **more: object) -> Finding:
    return Finding("demo", Level.BLOCKER, subject, title).with_(**more)


# --- SARIF for GitHub code scanning ------------------------------------------------------


def test_sarif_results_have_a_line_and_the_fingerprint_github_tracks() -> None:
    report = _report(_f("one"), _f("two"))
    results = json.loads(sarif.render(report))["runs"][0]["results"]
    assert [r["locations"][0]["physicalLocation"]["region"] for r in results] == [
        {"startLine": 1},
        {"startLine": 1},
    ]
    prints = [r["partialFingerprints"] for r in results]
    hashes = [p["primaryLocationLineHash"] for p in prints]
    assert all(re.fullmatch(r"[0-9a-f]{16}:1", h) for h in hashes)
    assert len(set(hashes)) == 2  # two findings of one check on one file stay two alerts
    assert [p["readytoship/v1"] for p in prints] == [f.id for f in report.findings]
    again = json.loads(sarif.render(_report(_f("two"), _f("one"), file="other.ipa")))
    assert sorted(hashes) == sorted(
        r["partialFingerprints"]["primaryLocationLineHash"] for r in again["runs"][0]["results"]
    )


# --- Workflow commands in app text -------------------------------------------------------


def test_json_and_sarif_hold_no_workflow_command_and_lose_nothing() -> None:
    finding = _f(EVIL, EVIL, detail=EVIL, fix=EVIL, evidence=(Evidence("plist", EVIL, EVIL),))
    report = _report(finding, app_id=EVIL, file=f"{EVIL}.ipa")
    for rendered, original in (
        (data.render(report, [EVIL]), data.to_dict(report, [EVIL])),
        (sarif.render(report), sarif.to_dict(report)),
    ):
        assert "##[error]pwned ::warning::" in rendered  # the test proves nothing otherwise
        printed = data.for_log(rendered)
        assert json.loads(printed) == original
        lines = printed.splitlines()
        assert not [line for line in lines if "##[" in line or line.lstrip().startswith("::")]


@pytest.mark.parametrize("fmt", ["json", "sarif"])
def test_check_prints_json_without_a_workflow_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    name = "##[error]Pwned"
    binary = macho(["_OBJC_CLASS_$_UIWebView"])
    files = app_files(info(), {f"Frameworks/{name}.framework/{name}": binary})
    ipa = write_ipa(tmp_path / "app.ipa", files)
    assert (
        main(["check", str(ipa), *DAY, "--only", "uiwebview", "--fail-on", "due", "--format", fmt])
        == 1
    )
    out = capsys.readouterr().out
    assert "##[" not in out
    assert name in json.dumps(json.loads(out))  # still there for whoever parses it


def test_error_messages_hold_no_workflow_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check", str(tmp_path / "##[error]pwned.txt")]) == 2
    err = capsys.readouterr().err
    assert "pwned.txt" in err and "##[" not in err
    assert text.defuse("readytoship: ##[error]x") == "readytoship: # #[error]x"


# --- Names that are not valid text -------------------------------------------------------

# What Python makes of file-name bytes that are not UTF-8, and a lone surrogate from elsewhere.
UNDECODABLE = "caf\udcff.framework \ud800"


def test_finding_ids_are_unchanged_for_ordinary_names() -> None:
    f = Finding("large-screens", Level.BREAKS, "org.openfoodfacts.app.MainActivity", "t")
    assert f.id == "large-screens:59c2d1867d"  # the id shown in docs/output-formats.md
    assert _f("é 你好").id == "demo:" + hashlib.sha256("demo\0é 你好".encode()).hexdigest()[:10]


def test_a_name_with_undecodable_bytes_is_reported_not_a_crash(tmp_path: Path) -> None:
    report = _report(_f(UNDECODABLE, f"{UNDECODABLE} is old."), file="caf\udcff.ipa")
    assert not report.errors and len(report.findings) == 1
    assert report.findings[0].id != _f("caf.framework").id
    assert "is old" in text.render(report, verbose=True)
    assert json.loads(data.render(report))["findings"][0]["subject"] == UNDECODABLE
    log = json.loads(sarif.render(report))
    uri = log["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]
    assert uri == {"uri": "caf%FF.ipa"}
    path = tmp_path / "b.json"
    assert baseline.write(report, path) == 1
    again = run(
        report.app,
        [_Emits(*report.findings)],
        report.ctx,
        [baseline.suppressor(baseline.load(path)[1])],
    )
    assert not again.errors and not again.findings and len(again.suppressed) == 1


# --- Nobody reading stdout ---------------------------------------------------------------


def _cli(*args: str) -> list[str]:
    return [sys.executable, "-m", "readytoship", *args]


@posix
@pytest.mark.parametrize("fmt", ["text", "json", "sarif", "markdown"])
def test_exit_code_holds_when_nothing_reads_stdout(tmp_path: Path, fmt: str) -> None:
    old = apk(tmp_path / "old.apk", manifest("limits"))
    check = _cli("check", str(old), *DAY, "--format", fmt)
    # `readytoship check ... | true`: the reader has gone before anything is written.
    reader, writer = os.pipe()
    os.close(reader)
    try:
        piped = subprocess.run(check, stdout=writer, stderr=subprocess.PIPE, check=False)
    finally:
        os.close(writer)
    assert (piped.returncode, piped.stderr) == (1, b"")
    # `readytoship check ... >&-`: no stdout at all.
    closed = subprocess.run(
        ["sh", "-c", 'exec "$@" >&-', "sh", *check], stderr=subprocess.PIPE, check=False
    )
    assert (closed.returncode, closed.stderr) == (1, b"")


@posix
@pytest.mark.parametrize("command", [["checks"], ["rules"], ["explain", "16kb-pages"]])
def test_listings_exit_zero_when_nothing_reads_stdout(command: list[str]) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    try:
        piped = subprocess.run(_cli(*command), stdout=writer, stderr=subprocess.PIPE, check=False)
    finally:
        os.close(writer)
    assert (piped.returncode, piped.stderr) == (0, b"")
