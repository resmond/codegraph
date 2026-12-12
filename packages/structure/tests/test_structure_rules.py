"""Rules of the structure step, on small made-up graphs."""

from types import SimpleNamespace

from codegraph_structure.rules import Structure, layer_of, rows, unit_of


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
    got = [(r["from"], r["to"]) for r in Structure.of(g).upward(g)]
    assert got == [("src/Mod/P/App/A.cpp", "src/Gui/V.h")]


def test_clusters():
    s = Structure({}, {u: {"module": "M"} for u in "abcxyz"})
    for group in ("abc", "xyz"):
        for p in group:
            for q in group:
                if p < q:
                    s.links[p, q] = 2.0
    s.links["a", "x"] = 0.5
    assert sorted(map(sorted, s.clusters("M"))) == [["a", "b", "c"], ["x", "y", "z"]]
    assert s.stability("M") == 1.0


def test_rows_give_every_file_its_units_values():
    units = {f"src/M/{u}": {"module": "M", "lines": 10, "files": [f"src/M/{u}.py"]} for u in "abcd"}
    units["src/M/a"]["files"] = ["src/M/a.cpp", "src/M/a.h"]
    units["src/N/x"] = {"module": "N", "lines": 1, "files": ["src/N/x.py"]}
    s = Structure({}, units)
    s.links = {
        ("src/M/b", "src/M/a"): 1.0,
        ("src/M/c", "src/M/a"): 1.0,
        ("src/N/x", "src/M/a"): 1.0,
    }
    files, clusters = rows(s, "p")
    by = {f["uid"]: f for f in files}
    assert len(files) == 6
    for name in ("p:src/M/a.cpp", "p:src/M/a.h"):
        assert (by[name]["unit"], by[name]["users"], by[name]["users_outside"]) == ("src/M/a", 3, 1)
        assert by[name]["cluster"] == "M#1"
    # alone, or in a module with fewer than three files: no cluster
    assert by["p:src/M/d.py"]["cluster"] is None and by["p:src/N/x.py"]["cluster"] is None
    assert clusters == [
        {
            "uid": "p:cluster:M#1", "project": "p", "id": "M#1", "module": "M", "size": 3,
            "stability": 1.0, "top": ["src/M/a", "src/M/b", "src/M/c"],
        }
    ]  # fmt: skip
