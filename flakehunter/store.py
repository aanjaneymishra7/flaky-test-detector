"""History of test runs in a single SQLite file, so it can be cached between CI jobs."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .junit import TestResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    run_key TEXT NOT NULL UNIQUE,
    commit_sha TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    test_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('pass', 'fail', 'skip')),
    duration REAL NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, test_id, attempt)
);
CREATE INDEX IF NOT EXISTS results_test ON results(test_id);
"""


@dataclass
class Attempt:
    run_key: str
    commit: str
    branch: str
    started_at: str
    attempt: int
    outcome: str
    duration: float
    message: str


class Store:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path))
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def ingest(self, run_key: str, results: list[TestResult], commit: str = "", branch: str = "",
               started_at: str | None = None) -> bool:
        """Store one CI run. Re-ingesting the same run_key is a no-op (returns False), so retried CI jobs don't double count."""
        started_at = started_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.db:
            if self.db.execute("SELECT 1 FROM runs WHERE run_key = ?", (run_key,)).fetchone():
                return False
            run_id = self.db.execute("INSERT INTO runs (run_key, commit_sha, branch, started_at) VALUES (?, ?, ?, ?)",
                                     (run_key, commit, branch, started_at)).lastrowid
            attempts: dict[str, int] = {}
            for r in results:
                attempts[r.test_id] = attempts.get(r.test_id, 0) + 1     # 2nd occurrence in one run = a retry
                self.db.execute("INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)",
                                (run_id, r.test_id, attempts[r.test_id], r.outcome, r.duration, r.message))
        return True

    def prune(self, keep_runs: int) -> int:
        """Drop all but the newest keep_runs runs, so the window tracks the suite as it is now."""
        with self.db:
            cur = self.db.execute("DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY started_at DESC, id DESC LIMIT ?)",
                                  (keep_runs,))
        return cur.rowcount

    def run_count(self, branch: str | None = None) -> int:
        q, args = "SELECT COUNT(*) FROM runs", ()
        if branch:
            q, args = q + " WHERE branch = ?", (branch,)
        return self.db.execute(q, args).fetchone()[0]

    def history(self, branch: str | None = None) -> dict[str, list[Attempt]]:
        """test_id -> attempts, oldest run first and attempts in order within a run."""
        q = """SELECT r.test_id, u.run_key, u.commit_sha, u.branch, u.started_at, r.attempt, r.outcome, r.duration, r.message
               FROM results r JOIN runs u ON u.id = r.run_id"""
        args: tuple = ()
        if branch:
            q += " WHERE u.branch = ?"
            args = (branch,)
        q += " ORDER BY u.started_at, u.id, r.attempt"
        out: dict[str, list[Attempt]] = {}
        for test_id, *rest in self.db.execute(q, args):
            out.setdefault(test_id, []).append(Attempt(*rest))
        return out
