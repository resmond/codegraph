"""What counts as came, went, changed and moved."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codegraph_store.model import Graph  # noqa: E402
from measure import compare, snapshot, without_offset  # noqa: E402


def graph(line: int, cc: int, calls: list[str]) -> Graph:
    g = Graph()
    for u in "abc":
        g.symbols[u] = {"label": "Function", "usr": u, "file": f"{u}.cpp", "line": line, "cc": cc}
    g.rels["CALLS"] = [{"a": "a", "b": b, "n": 1, "sites": [f"a.cpp:{line}:1"]} for b in calls]
    return g


def test_moved_is_not_changed_and_commits_are_matched_by_file():
    old, new = snapshot(graph(1, 1, ["b"]), "r1"), snapshot(graph(9, 1, ["b", "c"]), "r2")
    r = compare(old, new, [{"a.cpp"}, {"z.cpp"}])
    calls, functions = r["kinds"]["-CALLS-"], r["kinds"]["Function"]
    assert (calls["came"], calls["gone"], calls["moved"], calls["changed"]) == (1, 0, 1, 0)
    assert (functions["moved"], functions["changed"]) == (3, 0)
    assert r["dated"] == {"one": 1}
    assert compare(old, snapshot(graph(1, 2, ["b"]), "r3"), [])["kinds"]["Function"]["changed"] == 3


def test_clang_offsets_are_dropped_from_keys():
    assert without_offset(("c:x.cpp@120@F@f",)) == without_offset(("c:x.cpp@97@F@f",))
