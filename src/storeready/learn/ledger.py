"""The local ledger: every run, every finding, and every outcome, on this machine only.

SQLite in $STOREREADY_HOME (default ~/.storeready). Nothing here is ever sent anywhere;
`storeready learn export` writes an anonymous summary the user can choose to share.

Invariants:
- findings are stored at the level the *check* gave them, before calibration changed it, so
  what was learned never feeds on its own adjustments;
- an outcome is recorded at most once per (run, finding, source, key): repeating a command
  never double-counts;
- a user's verdict on a finding is the latest one they gave.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from storeready import __version__
from storeready.core import SUPPRESSED, Finding, Level, Report
from storeready.learn.calibration import Counts

SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    tool_version TEXT NOT NULL,
    platform TEXT NOT NULL,
    app_id TEXT NOT NULL,
    app_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_by_app ON runs(platform, app_id, app_version);
CREATE TABLE IF NOT EXISTS findings (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    finding_id TEXT NOT NULL,
    check_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    level INTEGER NOT NULL,           -- as the check reported it, before calibration
    strong_level INTEGER,             -- what it would be if its evidence were trusted
    signal TEXT NOT NULL,
    suppressed INTEGER NOT NULL,
    PRIMARY KEY (run_id, finding_id)
);
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    run_id INTEGER REFERENCES runs(id),
    app_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,         -- '' for a miss
    signal TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('right', 'wrong', 'missed')),
    source TEXT NOT NULL,             -- 'user', 'store-email', 'store-accepted'
    key TEXT NOT NULL DEFAULT '',     -- what a miss was about
    note TEXT NOT NULL DEFAULT '',
    UNIQUE (run_id, finding_id, source, key)
);
CREATE INDEX IF NOT EXISTS outcomes_by_signal ON outcomes(signal);
"""


def home() -> Path:
    return Path(os.environ.get("STOREREADY_HOME") or Path.home() / ".storeready")


def install_id() -> str:
    """A random id for this installation, so shared exports from one install count as one
    contributor. It identifies nothing else."""
    path = home() / "install-id"
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    value = uuid.uuid4().hex
    path.write_text(value + "\n")
    return value


@dataclass(frozen=True)
class RunFinding:
    finding_id: str
    check: str
    subject: str
    level: Level
    strong_level: Level | None
    signal: str
    suppressed: bool = False

    @property
    def claims_refusal(self) -> bool:
        """Whether the finding says, or would say if trusted, that the store refuses it."""
        return max(self.level, self.strong_level or Level.OK) >= Level.DUE


@dataclass(frozen=True)
class Run:
    id: int
    platform: str
    app_id: str
    version: str
    findings: tuple[RunFinding, ...]


class Ledger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or home() / f"ledger-v{SCHEMA_VERSION}.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA journal_mode=WAL")  # parallel CI jobs on one machine
            with db:
                yield db
        finally:
            db.close()

    # --- runs ----------------------------------------------------------------------

    def record(self, report: Report) -> int:
        ident = report.app.identity
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO runs (at, tool_version, platform, app_id, app_version) "
                "VALUES (?, ?, ?, ?, ?)",
                (_now(), __version__, ident.platform.value, ident.app_id, ident.version),
            )
            run_id = int(cur.lastrowid or 0)
            db.executemany(
                "INSERT INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [_row(run_id, f) for f in (*report.findings, *report.suppressed) if f.level],
            )
        return run_id

    def last_run(self, app_id: str, platform: str = "", version: str = "") -> Run | None:
        query = "SELECT id, platform, app_id, app_version FROM runs WHERE app_id = ?"
        args: list[str] = [app_id]
        if platform:
            query, args = query + " AND platform = ?", [*args, platform]
        if version:
            query, args = query + " AND app_version = ?", [*args, version]
        with self._db() as db:
            row = db.execute(query + " ORDER BY id DESC LIMIT 1", args).fetchone()
            if row is None:
                return None
            rows = db.execute(
                "SELECT finding_id, check_id, subject, level, strong_level, signal, suppressed "
                "FROM findings WHERE run_id = ?",
                (row[0],),
            ).fetchall()
        findings = tuple(
            RunFinding(
                fid,
                check,
                subject,
                Level(level),
                None if strong is None else Level(strong),
                signal,
                bool(sup),
            )
            for fid, check, subject, level, strong, signal, sup in rows
        )
        return Run(int(row[0]), row[1], row[2], row[3], findings)

    def apps_with(self, finding_id: str) -> list[tuple[str, str]]:
        """(platform, app_id) of every app whose runs had this finding, newest first."""
        with self._db() as db:
            rows = db.execute(
                "SELECT r.platform, r.app_id, MAX(r.id) AS newest FROM findings f "
                "JOIN runs r ON r.id = f.run_id WHERE f.finding_id = ? "
                "GROUP BY r.platform, r.app_id ORDER BY newest DESC",
                (finding_id,),
            ).fetchall()
        return [(p, a) for p, a, _ in rows]

    # --- outcomes ------------------------------------------------------------------

    def outcome(
        self,
        run: Run,
        finding: RunFinding | None,
        verdict: str,
        source: str,
        *,
        signal: str = "",
        key: str = "",
        note: str = "",
    ) -> bool:
        """Record one outcome. Store outcomes are recorded once (False if already there); a
        user's verdict replaces their earlier one for the same finding in the same run."""
        on_conflict = (
            "DO UPDATE SET verdict = excluded.verdict, at = excluded.at, note = excluded.note"
            if source == "user"
            else "DO NOTHING"
        )
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO outcomes "
                "(at, run_id, app_id, finding_id, signal, verdict, source, key, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                f"ON CONFLICT (run_id, finding_id, source, key) {on_conflict}",
                (
                    _now(),
                    run.id,
                    run.app_id,
                    finding.finding_id if finding else "",
                    signal or (finding.signal if finding else ""),
                    verdict,
                    source,
                    key,
                    note,
                ),
            )
            return cur.rowcount > 0

    def counts(self) -> dict[str, Counts]:
        """Right and wrong per signal. A user's verdicts count once per finding and app: the
        latest one."""
        with self._db() as db:
            rows = db.execute(
                """
                WITH latest_user AS (
                    SELECT signal, verdict FROM outcomes o WHERE source = 'user' AND id = (
                        SELECT MAX(id) FROM outcomes WHERE source = 'user'
                        AND app_id = o.app_id AND finding_id = o.finding_id)
                ), counted AS (
                    SELECT signal, verdict FROM outcomes WHERE source != 'user'
                    UNION ALL SELECT signal, verdict FROM latest_user
                )
                SELECT signal, SUM(verdict = 'right'), SUM(verdict = 'wrong') FROM counted
                WHERE verdict IN ('right', 'wrong') GROUP BY signal
                """
            ).fetchall()
        return {signal: Counts(int(r), int(w)) for signal, r, w in rows}

    def misses(self) -> dict[str, int]:
        with self._db() as db:
            rows = db.execute(
                "SELECT signal, COUNT(*) FROM outcomes WHERE verdict = 'missed' GROUP BY signal"
            ).fetchall()
        return {signal: int(n) for signal, n in rows}

    def rejected(self, app_id: str) -> frozenset[str]:
        """Finding ids whose latest user verdict for this app is 'wrong': hidden from then on,
        until the user says 'right'."""
        with self._db() as db:
            rows = db.execute(
                "SELECT finding_id FROM outcomes o WHERE source = 'user' AND app_id = ? "
                "AND verdict = 'wrong' AND id = (SELECT MAX(id) FROM outcomes WHERE "
                "source = 'user' AND app_id = o.app_id AND finding_id = o.finding_id)",
                (app_id,),
            ).fetchall()
        return frozenset(r[0] for r in rows)

    def stats(self) -> dict[str, int]:
        with self._db() as db:
            runs = db.execute("SELECT COUNT(*), COUNT(DISTINCT app_id) FROM runs").fetchone()
            outcomes = db.execute("SELECT COUNT(*) FROM outcomes").fetchone()
        return {"runs": runs[0], "apps": runs[1], "outcomes": outcomes[0]}


def _row(run_id: int, f: Finding) -> tuple[object, ...]:
    level = f.original_level if f.original_level is not None else f.level
    strong = f.strong_level if f.strong_level is not None else None
    return (
        run_id,
        f.id,
        f.check,
        f.subject,
        int(level),
        None if strong is None else int(strong),
        f.signal,
        int(SUPPRESSED in f.tags),
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
