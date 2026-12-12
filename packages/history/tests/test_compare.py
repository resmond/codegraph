"""What came, what went and why: the rules, the ledger and the dates, on small made-up graphs."""

import subprocess
from dataclasses import replace

import pytest
from codegraph_history import compare as c
from codegraph_history.ledger import Ledger
from codegraph_history.stamp import stamps
from codegraph_schema.projects import load_project
from codegraph_schema.rules import _code, rules_of
from codegraph_store.model import Graph


def snap(rev: str, calls=(), symbols="abc", rules=("r", "r"), **moved) -> c.Snapshot:
    g = Graph()
    for u in symbols:
        g.symbols[u] = {"label": "Function", "file": f"{u}.cpp", "qname": f"N::{u}", **moved}
    for a, b in calls:
        g.rels["CALLS"].append({"a": a, "b": b, "n": 1})
    return c.Snapshot.of(g, c.RunInfo(f"run-{rev}", rev, rules))


def short(events) -> list[tuple]:
    return [("+" if e.came else "-", *e.fact, e.reason, e.commits) for e in events]


def test_only_existence_counts_and_the_file_finds_the_commits():
    old = snap("1", [("a", "b")], line=3)
    new = snap("2", [("a", "c"), ("b", "c")], line=9)
    got = short(c.compare(old, new, [("new", {"a.cpp"}), ("old", {"a.cpp", "x.cpp"})]))
    assert got == [
        ("-", "CALLS", "a", "b", "code", ("new", "old")),
        ("+", "CALLS", "a", "c", "code", ("new", "old")),
        ("+", "CALLS", "b", "c", "unexplained", ()),
    ]
    # the other end's file, when no commit touches the caller's
    assert short(c.compare(old, new, [("x", {"c.cpp"})]))[2][4:] == ("code", ("x",))


def test_a_changed_extractor_dates_nothing():
    old, new = snap("1"), snap("2", [("a", "b")], symbols="abcd", rules=("better", "r"))
    commits = [("x", {"a.cpp", "d.cpp"})]
    # CALLS is in one run only: the older one may not have recorded it
    assert short(c.compare(old, new, commits)) == [("+", "Function", "d", "", "rules", ())]
    same_revision = replace(new, info=c.RunInfo("again", "1", ("r", "r")))
    assert short(c.compare(old, same_revision, [])) == [("+", "Function", "d", "", "rules", ())]


def test_keys_lose_clangs_offsets():
    assert c.stable("c:x.cpp@120@F@f") == c.stable("c:x.cpp@97@F@f") == "c:x.cpp@@F@f"
    assert c.stable("c:@N@App@S@Doc@F@at#I#") == "c:@N@App@S@Doc@F@at#I#"
    old, new = snap("1", symbols=["c:x@12@f"]), snap("2", symbols=["c:x@40@f"])
    assert c.compare(old, new, []) == []
    two = snap("3", symbols=["c:x@1@f", "c:x@2@f"])
    assert two.facts["Function", "c:x@@f", ""] is None  # two facts, one key: neither is dated


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.org")
        return subprocess.run(
            ["git", "-C", str(tmp_path), *who, *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    def commit(**files):
        for name, text in files.items():
            (tmp_path / f"{name}.cpp").write_text(text)
        git("add", "-A")
        git("commit", "-q", "-m", " ".join(files))
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return tmp_path, commit


def test_ledger_and_dates(repo):
    root, commit = repo
    r1, r2, r3 = commit(a="1", b="1"), commit(a="2"), commit(b="2")
    r4 = commit(b="3")
    assert c.commits_between(root, r1, r3) == [(r3, {"b.cpp"}), (r2, {"a.cpp"})]
    assert c.commit_of(root, r2[:10]) == r2
    assert (
        c.is_older(root, r1, r2) and not c.is_older(root, r2, r1) and not c.is_older(root, r1, r1)
    )

    ledger, before = Ledger(":memory:"), None
    for now in (
        snap(r1, [("a", "b")]),
        snap(r2, [("a", "b"), ("a", "c"), ("c", "a")]),
        snap(r4, [("a", "c"), ("b", "c"), ("c", "a")]),
    ):
        commits = c.commits_between(root, before.info.rev, now.info.rev) if before else []
        events = c.compare(before, now, commits) if before else None
        ledger.add(now.info, "2026-12-01", len(now.facts), now.kinds, events)
        before = now
    assert [r.n for r in ledger.runs()] == [1, 2, 3] and ledger.first_run("CALLS") == 1
    begun = ledger.begun()
    # c -> a came in r2, which touches a.cpp: the other end. a -> b went; it has no beginning
    assert set(begun) == {("CALLS", "a", "c"), ("CALLS", "c", "a"), ("CALLS", "b", "c")}
    rows = {(r["a"], r["b"]): r["since"] for r in stamps(begun, before, root)["CALLS"]}
    assert r2.startswith(rows["a", "c"]) and rows["c", "a"] == rows["a", "c"]
    assert rows["b", "c"] == f"{r2[:10]}..{r4[:10]}"  # two commits touch b.cpp


def test_rules_ignore_comments_but_not_code():
    assert _code('"""Doc."""\nx = 1  # one\n') == _code("x = 1\n") != _code("x = 2\n")
    p = load_project("freecad")
    one = rules_of("codegraph_extract_py", p)
    assert one == rules_of("codegraph_extract_py", replace(p, root=p.root / "elsewhere"))
    assert one != rules_of("codegraph_extract_py", replace(p, python_exclude=("x",)))
    assert one != rules_of("codegraph_extract_cpp", p)
