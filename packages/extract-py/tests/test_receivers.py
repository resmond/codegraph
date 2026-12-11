"""Receiver origins: ``recv`` on pycall / pyattr records, and ``pyret``."""

import ast
import gc
import textwrap

from codegraph_extract_py import _extract


class _W:
    def __init__(self):
        self.rows = []

    def write(self, r):
        self.rows.append(r)


def _rows(src):
    w = _W()
    _extract(w, "src/M.py", ast.parse(textwrap.dedent(src)))
    return w.rows


def _recv(src):
    """(callee or base.attribute) -> origins."""
    out = {}
    for r in _rows(src):
        if r["t"] == "pycall":
            out[r["callee"]] = r.get("recv")
        elif r["t"] == "pyattr":
            out[f"{r['base']}.{r['name']}"] = r.get("recv")
    return out


def test_locals_loops_and_closures():
    got = _recv("""
        import FreeCAD as App
        def f():
            doc = App.newDocument("d")
            box = doc.addObject("Part::Box", "b")
            box.Length = 3
            for o in doc.Objects:
                o.touch()
            def inner():
                box.recompute()
            with open("x") as fh:
                fh.read()
            a, b = doc.pair()
            a.go()
            [].sort2()
            "x".up()
    """)
    made = "FreeCAD.newDocument('d').addObject('Part::Box')"
    assert got["box.Length"] == [made]
    assert got["box.recompute"] == [made]
    assert got["o.touch"] == ["FreeCAD.newDocument('d').Objects[0]"]
    assert got["fh.read"] is None and got["a.go"] is None  # not followed
    assert got["[].sort2"] == ["_items_"] and got["'x'.up"] == ["_value_"]


def test_several_assignments_and_cycles():
    got = _recv("""
        import Part
        def f(flag):
            s = None
            s = Part.read("a")
            s = s.fuse(s)
            s.check()
            t = Part.read("a") if flag else Part.makeBox(1, 1, 1)
            t.check2()
    """)
    assert got["s.check"] == ["Part.read('a')", "Part.read('a').fuse()"]
    assert got["t.check2"] == ["Part.makeBox()", "Part.read('a')"]


def test_self_attributes_and_parameters():
    got = _recv("""
        class V:
            def use(self):
                self.Object.Label = "x"
            def attach(self, vobj):
                self.Object = vobj.Object
    """)
    assert got["self.Object.Label"] == ["_param_('M.V.attach', 'vobj', 1).Object"]


def test_returns_are_each_functions_own():
    n = 60  # the scopes of finished functions are collected: their memo entries must not be reused
    src = "".join(f"def f{i}(d):\n    o = d.addObject('T::C{i}')\n    return o\n" for i in range(n))
    gc.collect()
    got = {r["src"]: r["recv"] for r in _rows(src) if r["t"] == "pyret"}
    assert got == {f"M.f{i}": [f"_param_('M.f{i}', 'd', 0).addObject('T::C{i}')"] for i in range(n)}
