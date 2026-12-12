"""Rules of the structure trial. Needs networkx and scipy (see run.py), else skipped."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("networkx")
pytest.importorskip("scipy")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from structure import Structure, layer_of, unit_of  # noqa: E402


def make(files, symbols, rels):
    base = {"external": False, "lang": "cpp"}
    return SimpleNamespace(
        files={p: base | {"path": p, "module": m} for p, m in files.items()},
        symbols={u: {"label": "Function", "def": True, "lines": 5} | x for u, x in symbols.items()},
        py={},
        rels={k: [{"a": a, "b": b, "n": 1} for a, b in v] for k, v in rels.items()},
    )


def test_units_and_layers():
    assert unit_of("src/App/Doc.cpp") == unit_of("src/App/Doc.h") == "src/App/Doc"
    assert layer_of("src/Mod/Part/Gui/X.cpp") == (2, "Mod/Part")
    assert layer_of("src/Base/X.h") == (0, "Base")
    assert layer_of("src/Mod/Draft/Draft.py") is None


def test_links_join_source_and_header_and_skip_the_homeless():
    g = make(
        {
            "src/Mod/P/App/A.cpp": "Mod/P",
            "src/Mod/P/App/B.h": "Mod/P",
            "src/Mod/P/App/B.cpp": "Mod/P",
        },
        {
            "a": {"file": "src/Mod/P/App/A.cpp"},
            "b": {"file": "src/Mod/P/App/B.cpp"},
            "B": {"file": "src/Mod/P/App/B.h", "label": "Class"},
            "fwd": {"file": "src/Mod/P/App/B.h", "label": "Class", "def": False},
            "alias": {
                "file": "src/Mod/P/App/B.h",
                "label": "Type",
                "locs": ["src/Mod/P/App/B.h:1", "src/Mod/P/App/A.cpp:2"],
            },
        },
        {"CALLS": [("a", "b")], "USES_TYPE": [("b", "B"), ("b", "fwd"), ("a", "alias")]},
    )
    s = Structure.of(g)
    assert set(s.links) == {("src/Mod/P/App/A", "src/Mod/P/App/B")}
    assert s.links["src/Mod/P/App/A", "src/Mod/P/App/B"] == 1.0


def test_upward_links():
    g = make(
        {"src/Mod/P/App/A.cpp": "Mod/P", "src/Gui/V.h": "Gui", "src/App/D.h": "App"},
        {},
        {"INCLUDES": [("src/Mod/P/App/A.cpp", "src/Gui/V.h"), ("src/Gui/V.h", "src/App/D.h")]},
    )
    got = [(r["from"], r["to"]) for r in Structure.of(g).upward]
    assert got == [("src/Mod/P/App/A.cpp", "src/Gui/V.h")]


def test_clusters_and_rank():
    s = Structure({}, {u: {"module": "M"} for u in "abcxyz"})
    for group in ("abc", "xyz"):
        for p in group:
            for q in group:
                if p < q:
                    s.links[p, q] = 2.0
    s.links["a", "x"] = 0.5
    assert sorted(map(sorted, s.clusters("M"))) == [["a", "b", "c"], ["x", "y", "z"]]
    rank = s.rank("M")
    assert max(rank, key=rank.get) == "z"
