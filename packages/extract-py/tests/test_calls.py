"""Python call records and their tiers (schema 0.5), and their resolution by the loader."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from codegraph_extract_py import _extract
from codegraph_schema import JsonlWriter
from codegraph_store.model import build_graph

HELPERS = """
def check(obj):
    return obj
"""

IMPORTER = """
import os
import FreeCAD
from importCSG import check as chk
from . import helpers

def local_helper():
    pass

class Base:
    def setup(self):
        pass

class Thing(Base):
    def run(self, obj):
        local_helper()          # local
        chk(obj)                # import: helpers module by a unique suffix
        helpers.check(obj)      # import, relative
        self.setup()            # self: found in the base class
        FreeCAD.Vector(1, 2, 3) # import, outside the project: not loaded
        obj.recompute()         # name
        len(obj)                # builtin: not recorded
        os.path.join("a", "b")  # import, outside the project
"""


TEST = "from thing import Thing\n\ndef test_it():\n    Thing()\n"


def _write(tmp: Path, files: dict[str, str]) -> Path:
    run = tmp / "run"
    with JsonlWriter(run / "python.jsonl") as w:
        w.write({"t": "run", "tool": "extract-py", "project": "freecad", "rev": "x"})
        for rel, src in files.items():
            _extract(w, rel, ast.parse(src), "src/")
    return run


def _records(run: Path) -> list[dict]:
    return [json.loads(line) for line in (run / "python.jsonl").read_text().splitlines()]


def test_call_tiers(tmp_path):
    run = _write(tmp_path, {"src/Mod/X/importCSG.py": HELPERS, "src/Mod/X/thing.py": IMPORTER})
    calls = [r for r in _records(run) if r["t"] == "pycall" and r["src"].endswith(".run")]
    got = [(r["callee"], r["tier"], r.get("target") or r.get("cls")) for r in calls]
    assert sorted(got) == sorted(
        [
            ("local_helper", "local", "Mod.X.thing.local_helper"),
            ("chk", "import", "importCSG.check"),
            ("helpers.check", "import", "Mod.X.helpers.check"),
            ("self.setup", "self", "Mod.X.thing.Thing"),
            ("FreeCAD.Vector", "import", "FreeCAD.Vector"),
            ("obj.recompute", "name", None),
            ("os.path.join", "import", "os.path.join"),
        ]
    )
    cls = next(r for r in _records(run) if r["t"] == "pyclass" and r["name"] == "Thing")
    assert cls["base_ids"] == ["Mod.X.thing.Base"]


def test_loader_resolves_inside_the_project_only(tmp_path):
    run = _write(
        tmp_path,
        {
            "src/Mod/X/importCSG.py": HELPERS,
            "src/Mod/X/thing.py": IMPORTER,
            "src/Mod/X/XTest/test_thing.py": TEST,
        },
    )
    g = build_graph(run, "freecad")
    edges = {(r["a"].rsplit(".", 1)[-1], r["b"], r["tier"]) for r in g.rels["PY_CALLS"]}
    assert edges == {
        ("run", "Mod.X.thing.local_helper", "local"),
        ("run", "Mod.X.importCSG.check", "import"),  # by suffix
        ("run", "Mod.X.thing.Base.setup", "self"),  # through the base class
        ("test_it", "Mod.X.thing.Thing", "import"),
    }
    # helpers.check: there is no Mod.X.helpers module here, so it stays unresolved
    assert g.notes["pycall_import_unresolved"] == 3  # helpers.check, FreeCAD.Vector, os.path.join
    assert g.py["PyFunc"]["Mod.X.XTest.test_thing.test_it"]["test"] is True
    assert "test" not in g.py["PyFunc"]["Mod.X.thing.Thing.run"]
    assert "base_ids" not in g.py["PyClass"]["Mod.X.thing.Thing"]
