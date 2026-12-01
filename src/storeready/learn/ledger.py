"""The local ledger: every run, every finding, and every outcome, on this machine only.

SQLite in $STOREREADY_HOME (default ~/.storeready). Nothing here is ever sent anywhere;
`storeready learn export` writes an anonymous summary the user can choose to share.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from storeready import __version__
from storeready.core import Report
from storeready.learn.calibration import Counts

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    tool_version TEXT NOT NULL,
    platform TEXT NOT NULL,
    app_id TEXT NOT NULL,
    app_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    finding_id TEXT NOT NULL,
    check_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    level TEXT NOT NULL,
    signal TEXT NOT NULL,
    PRIMARY KEY (run_id, finding_id)
);
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    app_id TEXT NOT NULL,
    finding_id TEXT,          -- NULL for a miss (the store flagged what storeready didn't)
    signal TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('right', 'wrong', 'missed')),
    source TEXT NOT NULL,     -- 'user', 'store-email', 'store-accepted'
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS outcomes_by_signal ON outcomes(signal);
"""


def home() -> Path:
    return Path(os.environ.get("STOREREADY_HOME") or Path.home() / ".storeready")


@dataclass(frozen=True)
class RunFinding:
    finding_id: str
    check: str
    subject: str
    level: str
    signal: str


class Ledger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or home() / "ledger.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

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
                "INSERT OR REPLACE INTO findings VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (run_id, f.id, f.check, f.subject, f.level.label, f.signal)
                    for f in (*report.findings, *report.suppressed)
                    if f.level > 0
                ],
            )
        return run_id

    def last_run(self, app_id: str) -> tuple[int, list[RunFinding]] | None:
        with self._db() as db:
            row = db.execute(
                "SELECT id FROM runs WHERE app_id = ? ORDER BY id DESC LIMIT 1", (app_id,)
            ).fetchone()
            if row is None:
                return None
            rows = db.execute(
                "SELECT finding_id, check_id, subject, level, signal "
                "FROM findings WHERE run_id = ?",
                (row[0],),
            ).fetchall()
        return int(row[0]), [RunFinding(*r) for r in rows]

    def find(self, finding_id: str) -> tuple[str, RunFinding] | None:
        """The newest recorded finding with this id, and its app."""
        with self._db() as db:
            row = db.execute(
                "SELECT r.app_id, f.finding_id, f.check_id, f.subject, f.level, f.signal "
                "FROM findings f JOIN runs r ON r.id = f.run_id WHERE f.finding_id = ? "
                "ORDER BY r.id DESC LIMIT 1",
                (finding_id,),
            ).fetchone()
        return (row[0], RunFinding(*row[1:])) if row else None

    def outcome(
        self,
        app_id: str,
        finding_id: str | None,
        signal: str,
        verdict: str,
        source: str,
        note: str = "",
    ) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO outcomes (at, app_id, finding_id, signal, verdict, source, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_now(), app_id, finding_id, signal, verdict, source, note),
            )

    def counts(self) -> dict[str, Counts]:
        with self._db() as db:
            rows = db.execute(
                "SELECT signal, SUM(verdict = 'right'), SUM(verdict = 'wrong') FROM outcomes "
                "WHERE verdict IN ('right', 'wrong') GROUP BY signal"
            ).fetchall()
        return {signal: Counts(int(r), int(w)) for signal, r, w in rows}

    def misses(self) -> dict[str, int]:
        with self._db() as db:
            rows = db.execute(
                "SELECT signal, COUNT(*) FROM outcomes WHERE verdict = 'missed' GROUP BY signal"
            ).fetchall()
        return {signal: int(n) for signal, n in rows}

    def rejected(self, app_id: str) -> frozenset[str]:
        """Finding ids the user marked wrong for this app: suppressed in later runs."""
        with self._db() as db:
            rows = db.execute(
                "SELECT finding_id FROM outcomes WHERE app_id = ? AND source = "
                "'user' AND verdict = 'wrong' AND finding_id IS NOT NULL",
                (app_id,),
            ).fetchall()
        return frozenset(r[0] for r in rows)

    def stats(self) -> dict[str, int]:
        with self._db() as db:
            runs = db.execute("SELECT COUNT(*), COUNT(DISTINCT app_id) FROM runs").fetchone()
            outcomes = db.execute("SELECT COUNT(*) FROM outcomes").fetchone()
        return {"runs": runs[0], "apps": runs[1], "outcomes": outcomes[0]}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
