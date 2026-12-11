"""Flow records loaded: blocks of known functions, NEXT edges, and INTO from call sites."""

from __future__ import annotations

import ast
from pathlib import Path

from codegraph_extract_py import _extract
from codegraph_schema import JsonlWriter
from codegraph_store.model import build_graph

SRC = """
class Store:
    def __init__(self):
        self.items = []

    def lock(self):
        pass


def check(path):
    return path


def save(path):
    s = Store()
    if path:
        check(path)
    return s
"""


def _run(tmp: Path) -> Path:
    run = tmp / "run"
    rec = {"t": "run", "tool": "extract-py", "project": "graphkit-core", "rev": "x"}
    with JsonlWriter(run / "python.jsonl") as w, JsonlWriter(run / "flow.jsonl") as fw:
        w.write(rec)
        fw.write(rec)
        _extract(w, "src/graphkit_core/store.py", ast.parse(SRC), "src/", fw)
    return run


def test_flow_is_loaded_only_when_asked(tmp_path):
    run = _run(tmp_path)
    assert build_graph(run, "graphkit-core", flow=False).blocks == {}
    g = build_graph(run, "graphkit-core", flow=True)
    fn = "graphkit_core.store.save"
    assert f"{fn}#entry" in g.blocks and f"{fn}#exit" in g.blocks
    assert {r["a"] for r in g.rels["FLOW_CONTAINS"]} >= {fn, "graphkit_core.store.Store.lock"}
    kinds = {r["kind"] for r in g.rels["NEXT"] if r["a"].startswith(fn)}
    assert {"true", "false", "return"} <= kinds
    into = {(r["a"].split("#")[1], r["b"], tuple(r["lines"])) for r in g.rels["INTO"]}
    assert into == {
        ("body.0", "graphkit_core.store.Store.__init__#entry", (15,)),  # a class call -> __init__
        ("body.1.body.0", "graphkit_core.store.check#entry", (17,)),
    }


def test_profile_turns_flow_on(tmp_path):
    g = build_graph(_run(tmp_path), "graphkit-core")
    assert g.blocks
