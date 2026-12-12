"""What came and what went between two runs of a project, and which commits can have done it.

A fact is a node or a link, known by its key: (kind, usr | id | path, "") or (kind, from, to).
Only its existence counts: a fact that moved in its file, or says something else (a signature, a
count), has not come or gone. Left out: control flow (blocks are named by position), links that
repeat a node (what contains it, where it is declared), library names (they come and go with the
links to them) and co-change (counted from commits).

Each fact that came or went gets one reason:
  code          one or more commits between the two revisions touch the file it is written in
                (for a link also, failing that, the file of its other end)
  rules         the extractor differs between the runs, or the revision is the same: nothing is
                known about the code
  unexplained   no commit touches its files: an effect of a change elsewhere, or parsing noise
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from codegraph_store.model import Graph

Fact = tuple[str, str, str]

LINKS = (
    "CALLS", "INCLUDES", "INHERITS", "OVERRIDES", "REFERENCES", "READS", "WRITES", "USES_TYPE",
    "IMPORTS", "PY_CALLS", "PY_READS", "PY_WRITES",
)  # fmt: skip
PY_NODES = ("PyModule", "PyClass", "PyFunc", "PyField")
# clang puts the file offset in the key of a static, a local or an unnamed declaration, so any
# edit above it would end one fact and begin another
OFFSET = re.compile(r"@\d+(?=@|$)")


def stable(key: str) -> str:
    return OFFSET.sub("@", key)


@dataclass(frozen=True)
class RunInfo:
    name: str
    rev: str  # full commit hash
    rules: tuple[str, str]  # (C++, Python): fingerprints, "" when the run has no such part


@dataclass
class Snapshot:
    """Every fact of one run by its stable key, with the key as it is in the graph (None when
    several facts share the stable key: unnamed declarations of one file)."""

    info: RunInfo
    facts: dict[Fact, tuple[str, str] | None] = field(default_factory=dict)
    home: dict[str, str] = field(default_factory=dict)  # key of a node -> its file
    names: dict[str, str] = field(default_factory=dict)  # key of a node -> a name to read
    kinds: set[str] = field(default_factory=set)

    @classmethod
    def of(cls, g: Graph, info: RunInfo) -> Snapshot:
        s = cls(info)
        s.home = {p: p for p in g.files}
        for usr, x in g.symbols.items():
            s.home[usr], s.names[usr] = x.get("file") or "", x.get("qname") or x.get("name") or usr
            s._add(x["label"], usr)
        s.names |= {u: x.get("name") or u for u, x in g.externals.items()}
        for path, f in g.files.items():
            if not f.get("external"):
                s._add("File", path)
        for label in PY_NODES:
            for i, n in g.py.get(label, {}).items():
                s.home[i] = n.get("file") or s.home.get(n.get("cls") or "", "")
                s._add(label, i)
        for kind in LINKS:
            for r in g.rels.get(kind, ()):
                s._add(kind, r["a"], r["b"])
        return s

    def _add(self, kind: str, a: str, b: str = "") -> None:
        key = (kind, stable(a), stable(b))
        self.kinds.add(kind)
        self.facts[key] = None if key in self.facts else (a, b)


@dataclass(frozen=True)
class Event:
    came: bool
    fact: Fact
    name_a: str
    name_b: str
    file: str
    reason: str  # code | rules | unexplained
    commits: tuple[str, ...]  # newest first


def is_python(kind: str, file: str) -> bool:
    return kind.startswith("Py") or kind in ("IMPORTS", "PY_CALLS", "PY_READS", "PY_WRITES") or (
        kind == "File" and file.endswith((".py", ".pyi"))
    )  # fmt: skip


def compare(old: Snapshot, new: Snapshot, commits: Sequence[tuple[str, set[str]]]) -> list[Event]:
    """``commits``: (hash, files) of the commits between the two revisions, newest first."""
    touching: dict[str, list[str]] = {}
    for sha, files in commits:
        for f in files:
            touching.setdefault(f, []).append(sha)
    same_rev = old.info.rev == new.info.rev
    differ = [a != b for a, b in zip(old.info.rules, new.info.rules, strict=True)]
    out = []
    for came, keys, snap in (
        (False, old.facts.keys() - new.facts.keys(), old),
        (True, new.facts.keys() - old.facts.keys(), new),
    ):
        for fact in sorted(keys):
            kind = fact[0]
            if kind not in old.kinds or kind not in new.kinds:
                continue  # a kind one of the runs does not record at all
            a, b = snap.facts[fact] or fact[1:]
            home, other = snap.home.get(a, ""), snap.home.get(b, "")
            by = touching.get(home) or touching.get(other) or []
            if same_rev or differ[is_python(kind, home or a)]:
                reason, by = "rules", []
            else:
                reason = "code" if by else "unexplained"
            names = snap.names.get(a, a), snap.names.get(b, b)
            out.append(Event(came, fact, *names, home, reason, tuple(by)))
    return out


# ---- git ----------------------------------------------------------------------------------------
def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout


def commit_of(root: Path, described: str) -> str:
    """The full hash of what ``git describe`` printed (a tag, or <tag>-<n>-g<hash>)."""
    return git(root, "rev-parse", "--verify", f"{described}^{{commit}}").strip()


def is_older(root: Path, rev: str, than: str) -> bool:
    """Is ``rev`` an ancestor of ``than`` (and not the same commit)?"""
    args = ["git", "-C", str(root), "merge-base", "--is-ancestor", rev, than]
    return rev != than and subprocess.run(args, capture_output=True).returncode == 0


def commits_between(root: Path, old: str, new: str) -> list[tuple[str, set[str]]]:
    """(hash, files) of each commit in ``old..new``, newest first; merges left out, since what
    they bring in is listed with the commits themselves."""
    out = git(
        root, "log", "--no-merges", "--no-renames", "--format=%x01%H", "--name-only",
        f"{old}..{new}",
    )  # fmt: skip
    found = []
    for part in out.split("\x01")[1:]:
        sha, *files = part.split("\n")
        found.append((sha, {f for f in files if f}))
    return found


def described(root: Path, shas: Iterable[str]) -> dict[str, tuple[str, str, str]]:
    """hash -> (short hash, commit date, subject)"""
    shas = sorted(set(shas))
    if not shas:
        return {}
    out = git(root, "log", "--no-walk=unsorted", "--format=%H%x02%h%x02%cs%x02%s", *shas)
    rows = [line.split("\x02", 3) for line in out.splitlines()]
    return {h: (short, day, subject) for h, short, day, subject in rows}
