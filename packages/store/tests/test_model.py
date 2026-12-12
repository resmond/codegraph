# ruff: noqa: E501
import json
from pathlib import Path

from codegraph_store.model import Graph, build_graph, read_cpp


def _w(path: Path, recs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in recs))


def _sym(usr, file, line, d, kind="CXX_METHOD", **kw):
    return {
        "t": "sym",
        "usr": usr,
        "kind": kind,
        "name": usr,
        "qname": usr,
        "file": file,
        "line": line,
        "end": line + 5,
        "def": d,
        **kw,
    }


def make_run(tmp: Path) -> Path:
    run = tmp / "r1"
    _w(run / "runs.jsonl", [{"t": "run", "freecad_rev": "abc"}])
    # The same header symbols seen by two workers; definition in the .cpp.
    _w(
        run / "tus" / "a.jsonl",
        [
            _sym("C", "src/App/Doc.h", 10, True, kind="CLASS_DECL"),
            _sym("f", "src/App/Doc.h", 12, False, parent="C"),
            _sym("f", "src/App/Doc.cpp", 40, True, parent="C"),
            {"t": "metric", "usr": "f", "lines": 6, "cc": 3},
            {
                "t": "edge",
                "k": "calls",
                "src": "f",
                "dst": "ext::g",
                "dst_name": "std::g",
                "n": 2,
                "sites": ["src/App/Doc.cpp:41:5", "src/App/Doc.cpp:42:5"],
            },
            {"t": "edge", "k": "overrides", "src": "f", "dst": "Base::f", "dst_name": "B::f"},
            {
                "t": "edge",
                "k": "inherits",
                "src": "C",
                "dst": "Base",
                "dst_name": "B",
                "access": "public",
            },
            {"t": "edge", "k": "includes", "src": "src/App/Doc.cpp", "dst": "src/App/Doc.h"},
            {"t": "tu", "file": "src/App/Doc.cpp", "errors": 0, "parse_s": 1.0},
        ],
    )
    _w(
        run / "tus" / "b.jsonl",
        [
            _sym("C", "src/App/Doc.h", 10, True, kind="CLASS_DECL"),
            _sym("f", "src/App/Doc.h", 12, False, parent="C"),
            {
                "t": "edge",
                "k": "calls",
                "src": "f",
                "dst": "ext::g",
                "dst_name": "std::g",
                "n": 3,
                "sites": ["src/App/Doc.cpp:42:5", "src/App/Doc.cpp:43:9"],
            },
            {"t": "edge", "k": "overrides", "src": "f", "dst": "Base::f", "dst_name": "B::f"},
            {"t": "edge", "k": "includes", "src": "src/App/Doc.cpp", "dst": "src/App/Doc.h"},
            {
                "t": "edge",
                "k": "refs",
                "src": "f",
                "dst": "cb",
                "dst_name": "ns::cb",
                "n": 1,
                "sites": ["src/App/Doc.cpp:44:20"],
            },
            {"t": "callarg", "src": "f", "callee": "reg", "site": "x:1:1", "args": [{"s": "a"}]},
            {"t": "tu", "file": "tests/src/App/T.cpp", "errors": 1, "parse_s": 1.0},
        ],
    )
    _w(
        run / "python.jsonl",
        [
            {"t": "pymod", "id": "Mod.Part.A", "file": "src/Mod/Part/A.py", "lines": 9, "doc": ""},
            {"t": "pymod", "id": "Mod.Part.B", "file": "src/Mod/Part/B.py", "lines": 9, "doc": ""},
            {
                "t": "pyclass",
                "id": "Mod.Part.A.K",
                "name": "K",
                "parent": "Mod.Part.A",
                "file": "src/Mod/Part/A.py",
                "line": 1,
                "end": 5,
                "bases": [],
            },
            {
                "t": "edge",
                "k": "imports",
                "src": "Mod.Part.A",
                "dst": ".B",
                "names": ["x"],
                "line": 1,
            },
            {
                "t": "edge",
                "k": "imports",
                "src": "Mod.Part.A",
                "dst": "Part.B",
                "names": ["y"],
                "line": 2,
            },
            {"t": "edge", "k": "imports", "src": "Mod.Part.A", "dst": "numpy", "line": 3},
        ],
    )
    _w(
        run / "git.jsonl",
        [
            {
                "t": "churn",
                "file": "src/App/Doc.cpp",
                "commits": 7,
                "added": 1,
                "deleted": 1,
                "first": 1,
                "last": 2,
                "authors": 2,
                "top_authors": ["a"],
            },
            {"t": "cochange", "a": "src/App/Doc.cpp", "b": "src/App/Doc.h", "n": 4},
        ],
    )
    return run


def test_dedup_and_locations(tmp_path):
    g = build_graph(make_run(tmp_path))
    assert set(g.symbols) == {"C", "f"}
    f = g.symbols["f"]
    assert (f["file"], f["line"], f["def"]) == ("src/App/Doc.cpp", 40, True)
    assert f["locs"] == ["src/App/Doc.cpp:40", "src/App/Doc.h:12"]
    assert (f["label"], f["cc"]) == ("Function", 3)
    assert g.rels["CONTAINS_SYM"] == [{"a": "C", "b": "f"}]


def test_edges_externals_and_includes(tmp_path):
    g = build_graph(make_run(tmp_path))
    assert g.rels["CALLS"] == [
        {
            "a": "f",
            "b": "ext::g",
            "n": 3,  # max over TUs
            "sites": ["src/App/Doc.cpp:41:5", "src/App/Doc.cpp:42:5", "src/App/Doc.cpp:43:9"],
        }
    ]
    assert g.rels["OVERRIDES"] == [{"a": "f", "b": "Base::f"}]  # deduped across TUs
    assert g.rels["REFERENCES"] == [
        {"a": "f", "b": "cb", "n": 1, "sites": ["src/App/Doc.cpp:44:20"]}
    ]
    assert g.externals["cb"]["name"] == "ns::cb"  # callarg records are facts only, not loaded
    assert g.externals["Base::f"]["name"] == "B::f"
    assert g.externals["ext::g"]["name"] == "std::g"
    assert g.rels["INHERITS"] == [{"a": "C", "b": "Base", "access": "public"}]
    assert g.rels["INCLUDES"] == [{"a": "src/App/Doc.cpp", "b": "src/App/Doc.h"}]


def test_files_modules_git(tmp_path):
    g = build_graph(make_run(tmp_path))
    doc = g.files["src/App/Doc.cpp"]
    assert (doc["module"], doc["lang"], doc["tu"], doc["commits"]) == ("App", "cpp", True, 7)
    t = g.files["tests/src/App/T.cpp"]
    assert t["test"] and t["module"] == "tests" and t["errors"] == 1
    assert g.notes["tu_errors"] == 1
    assert "test" not in g.symbols["f"]
    assert g.rels["CO_CHANGED"] == [{"a": "src/App/Doc.cpp", "b": "src/App/Doc.h", "n": 4}]


def test_python_imports(tmp_path):
    g = build_graph(make_run(tmp_path))
    imp = {r["b"]: r for r in g.rels["IMPORTS"]}
    assert imp["Mod.Part.B"]["names"] == ["x", "y"]  # relative + suffix import merge
    assert imp["numpy"]["how"] == "external" and imp["numpy"]["lb"] == "PyExternal"
    assert g.rels["PY_CONTAINS"] == [
        {"a": "Mod.Part.A", "b": "Mod.Part.A.K", "la": "PyModule", "lb": "PyClass"}
    ]


def _flow_tu(file: str, line: int, body: list[str], call: int) -> list[dict]:
    """A TU defining ``main`` with a straight line of blocks, calling ``f`` on line ``call``."""
    keys = ["entry", *body, "exit"]
    blocks = [
        {
            "t": "cppblock",
            "id": f"main#{k}",
            "fn": "main",
            "key": k,
            "kind": k if k in ("entry", "exit") else "code",
            "line": line + i,
            "end": line + i,
        }
        for i, k in enumerate(keys)
    ]
    return [
        _sym("main", file, line, True, kind="FUNCTION_DECL"),
        *blocks,
        *(
            {"t": "cppflow", "a": f"main#{a}", "b": f"main#{b}", "kind": "fall"}
            for a, b in zip(keys, keys[1:], strict=False)
        ),
        {
            "t": "edge",
            "k": "calls",
            "src": "main",
            "dst": "f",
            "n": 1,
            "sites": [f"{file}:{call}:3"],
        },
    ]


def test_two_definitions_of_one_usr_are_not_mixed(tmp_path):
    run = tmp_path / "run"
    (run / "tus").mkdir(parents=True)
    f = [
        _sym("f", "src/f.cpp", 1, True),
        {"t": "cppblock", "id": "f#entry", "fn": "f", "key": "entry", "kind": "entry", "line": 1},
    ]
    _w(run / "tus" / "a.jsonl", f + _flow_tu("src/MainB.cpp", 50, ["body.0", "body.1"], 52))
    _w(run / "tus" / "b.jsonl", _flow_tu("src/MainA.cpp", 10, ["body.0"], 11))
    g = Graph()
    read_cpp(g, run)
    assert g.symbols["main"]["file"] == "src/MainA.cpp"
    assert {i: b["line"] for i, b in g.blocks.items() if b["fn"] == "main"} == {
        "main#entry": 10,
        "main#body.0": 11,
        "main#exit": 12,
    }
    assert {(r["a"], r["b"]) for r in g.rels["NEXT"]} == {
        ("main#entry", "main#body.0"),
        ("main#body.0", "main#exit"),
    }
    assert g.rels["INTO"] == [{"a": "main#body.0", "b": "f#entry", "lines": [11]}]
    assert g.notes["cpp_flow_function_defined_twice"] == 1
    assert g.notes["cpp_flow_calls_in_another_file"] == 1
