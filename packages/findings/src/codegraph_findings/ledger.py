"""The findings ledger: one SQLite file per project, every finding seen and when.

A load deletes a project's facts, its ``:Finding`` nodes with them, so the graph cannot remember
what was there last night; the ledger does. A scan reports what it found in the files it read
(its *scope*): a finding seen before in those files and not found now is fixed. Files the scan
did not read keep their findings as they were (clang-tidy reads a share of FreeCAD a night).

Where: ``$CODEGRAPH_FINDINGS``, else ``~/.local/share/codegraph/findings``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from codegraph_schema import streams

from .model import Finding

SCHEMA = """
CREATE TABLE IF NOT EXISTS finding (
  fp TEXT PRIMARY KEY, tool TEXT NOT NULL, rule TEXT NOT NULL, file TEXT NOT NULL,
  line INTEGER NOT NULL, col INTEGER NOT NULL, end_line INTEGER NOT NULL, level TEXT NOT NULL,
  message TEXT NOT NULL, also TEXT NOT NULL, text TEXT NOT NULL,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, fixed_on TEXT
);
CREATE INDEX IF NOT EXISTS finding_file ON finding (tool, file);
CREATE TABLE IF NOT EXISTS scan (
  n INTEGER PRIMARY KEY, day TEXT NOT NULL, tool TEXT NOT NULL, version TEXT NOT NULL,
  config TEXT NOT NULL, rev TEXT NOT NULL, files INTEGER NOT NULL, found INTEGER NOT NULL,
  new INTEGER NOT NULL, fixed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

COLS = "fp, tool, rule, file, line, col, end_line, level, message, also, text, first_seen, last_seen, fixed_on"  # noqa: E501


def ledger_path(project: str) -> Path:
    """The stream's findings folder (``$CODEGRAPH_FINDINGS`` wins)."""
    return streams.state("findings")[0] / f"{project}.sqlite"


@dataclass(frozen=True)
class Entry:
    finding: Finding
    first_seen: str
    last_seen: str
    fixed_on: str | None

    def state(self, day: str) -> str:
        if self.fixed_on:
            return "fixed"
        return "new" if self.first_seen == day else "unchanged"


@dataclass(frozen=True)
class Merged:
    found: int
    new: int
    fixed: int


class Ledger:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---- meta -----------------------------------------------------------------------------
    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))
        self.db.commit()

    # ---- a scan ---------------------------------------------------------------------------
    def merge(
        self,
        tool: str,
        findings: Iterable[Finding],
        scope: Iterable[str],
        day: str,
        *,
        version: str = "",
        config: str = "",
        rev: str = "",
    ) -> Merged:
        """Record one scan of ``tool`` over the files in ``scope``; return what it changed."""
        scope = set(scope)
        found = {f.fingerprint: f for f in findings}
        known = {
            r[0]: r[1]
            for r in self.db.execute(
                "SELECT fp, fixed_on FROM finding WHERE tool = ?", (tool,)
            ).fetchall()
        }
        new = 0
        for fp, f in found.items():
            values = (f.rule, f.file, f.line, f.col, f.end, f.level, f.message,
                      ",".join(f.also), f.text)  # fmt: skip
            if fp in known:
                # seen before (a finding fixed and back again is open again, first_seen kept)
                self.db.execute(
                    "UPDATE finding SET rule=?, file=?, line=?, col=?, end_line=?, level=?, "
                    "message=?, also=?, text=?, last_seen=?, fixed_on=NULL WHERE fp=?",
                    (*values, day, fp),
                )
            else:
                new += 1
                self.db.execute(
                    f"INSERT INTO finding ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                    (fp, tool, *values, day, day),
                )
        fixed = 0
        for fp, file in self.db.execute(
            "SELECT fp, file FROM finding WHERE tool = ? AND fixed_on IS NULL", (tool,)
        ).fetchall():
            if fp not in found and file in scope:
                self.db.execute("UPDATE finding SET fixed_on = ? WHERE fp = ?", (day, fp))
                fixed += 1
        self.db.execute(
            "INSERT INTO scan (day, tool, version, config, rev, files, found, new, fixed) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (day, tool, version, config, rev, len(scope), len(found), new, fixed),
        )
        self.db.commit()
        return Merged(len(found), new, fixed)

    # ---- reading --------------------------------------------------------------------------
    def entries(self, fixed_since: str | None = None) -> list[Entry]:
        """Open findings, and fixed ones whose fix is on or after ``fixed_since``."""
        rows = self.db.execute(
            f"SELECT {COLS} FROM finding WHERE fixed_on IS NULL OR fixed_on >= ?",
            (fixed_since or "9999",),
        ).fetchall()
        out = []
        for r in rows:
            f = Finding(
                tool=r[1], rule=r[2], file=r[3], line=r[4], col=r[5], end=r[6], level=r[7],
                message=r[8], also=tuple(x for x in r[9].split(",") if x), text=r[10],
                fingerprint=r[0],
            )  # fmt: skip
            out.append(Entry(f, r[11], r[12], r[13]))
        return out

    def since_first(self, tool: str) -> tuple[str | None, int, int]:
        """Since the tool's first scan: its day, findings still open that came up in a file
        after that file's first findings (new in code already read, not merely first read),
        and findings fixed."""
        (first,) = self.db.execute("SELECT min(day) FROM scan WHERE tool = ?", (tool,)).fetchone()
        (new,) = self.db.execute(
            "SELECT count(*) FROM finding f WHERE f.tool = ? AND f.fixed_on IS NULL AND "
            "f.first_seen > (SELECT min(g.first_seen) FROM finding g "
            "WHERE g.tool = f.tool AND g.file = f.file)",
            (tool,),
        ).fetchone()
        (fixed,) = self.db.execute(
            "SELECT count(*) FROM finding WHERE tool = ? AND fixed_on IS NOT NULL", (tool,)
        ).fetchone()
        return first, new, fixed

    def scans(self, limit: int = 20) -> list[dict]:
        cur = self.db.execute(f"SELECT * FROM scan ORDER BY n DESC LIMIT {int(limit)}")
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
