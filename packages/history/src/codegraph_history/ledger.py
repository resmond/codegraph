"""The ledger: one SQLite file per project, with its runs and every fact that came or went.

It is kept outside ~/.cache on purpose: it can be made again only while the run folders it was
filled from exist. Where: ``$CODEGRAPH_HISTORY``, else ``~/.local/share/codegraph/history``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from codegraph_schema import streams

from .compare import Event, Fact, RunInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  n INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, rev TEXT NOT NULL, day TEXT NOT NULL,
  rules_cpp TEXT NOT NULL, rules_py TEXT NOT NULL, facts INTEGER NOT NULL,
  compared INTEGER NOT NULL  -- 0: nothing to compare with (the first run, or a lost folder)
);
CREATE TABLE IF NOT EXISTS kind (kind TEXT PRIMARY KEY, first_run INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS event (
  id INTEGER PRIMARY KEY, run INTEGER NOT NULL REFERENCES run(n), came INTEGER NOT NULL,
  kind TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
  name_a TEXT NOT NULL, name_b TEXT NOT NULL, file TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_commit (event INTEGER NOT NULL REFERENCES event(id), sha TEXT);
CREATE INDEX IF NOT EXISTS event_fact ON event (kind, a, b);
CREATE INDEX IF NOT EXISTS event_name_a ON event (name_a);
CREATE INDEX IF NOT EXISTS event_name_b ON event (name_b);
CREATE INDEX IF NOT EXISTS commit_event ON event_commit (event);
"""


def ledger_path(project: str) -> Path:
    """The stream's history folder (``$CODEGRAPH_HISTORY`` wins)."""
    return streams.state("history")[0] / f"{project}.sqlite"


@dataclass(frozen=True)
class Run:
    n: int
    info: RunInfo
    day: str


@dataclass(frozen=True)
class Entry:
    """An event with the runs it lies between."""

    event: Event
    before: Run
    after: Run


class Ledger:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def runs(self) -> list[Run]:
        rows = self.db.execute("SELECT n, name, rev, rules_cpp, rules_py, day FROM run ORDER BY n")
        return [Run(n, RunInfo(name, rev, (c, p)), day) for n, name, rev, c, p, day in rows]

    def first_run(self, kind: str) -> int | None:
        row = self.db.execute("SELECT first_run FROM kind WHERE kind = ?", (kind,)).fetchone()
        return row[0] if row else None

    def add(
        self, info: RunInfo, day: str, facts: int, kinds: set[str], events: list[Event] | None
    ) -> int:
        """Record a run and what came and went since the last one, all or nothing. ``events``
        None: there was nothing to compare with."""
        with self.db:
            n = self.db.execute("SELECT coalesce(max(n), 0) + 1 FROM run").fetchone()[0]
            self.db.execute(
                "INSERT INTO run VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (n, info.name, info.rev, day, *info.rules, facts, events is not None),
            )
            self.db.executemany(
                "INSERT OR IGNORE INTO kind VALUES (?, ?)", [(k, n) for k in sorted(kinds)]
            )
            for e in events or ():
                cur = self.db.execute(
                    "INSERT INTO event (run, came, kind, a, b, name_a, name_b, file, reason) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (n, e.came, *e.fact, e.name_a, e.name_b, e.file, e.reason),
                )
                self.db.executemany(
                    "INSERT INTO event_commit VALUES (?, ?)",
                    [(cur.lastrowid, sha) for sha in e.commits],
                )
        return n

    def entries(self, where: str = "1", args: tuple = ()) -> Iterator[Entry]:
        """Events, oldest first; ``where`` is SQL over the ``event`` table."""
        runs = {r.n: r for r in self.runs()}
        for i, n, came, kind, a, b, name_a, name_b, file, reason in self.db.execute(
            "SELECT id, run, came, kind, a, b, name_a, name_b, file, reason FROM event "
            f"WHERE {where} ORDER BY id",
            args,
        ).fetchall():
            shas = self.db.execute(
                "SELECT sha FROM event_commit WHERE event = ? ORDER BY rowid", (i,)
            )
            e = Event(
                bool(came), (kind, a, b), name_a, name_b, file, reason, tuple(s for (s,) in shas)
            )
            yield Entry(e, runs[n - 1], runs[n])

    def begun(self) -> dict[Fact, Entry]:
        """Facts there now that came since the first run, for a reason in the code."""
        last: dict[Fact, Entry] = {}
        for x in self.entries():
            last[x.event.fact] = x
        return {f: x for f, x in last.items() if x.event.came and x.event.reason == "code"}
