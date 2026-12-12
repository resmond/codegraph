"""What Python objects of project classes are, and the calls that follow (pytypes.py)."""

import ast
import textwrap

from codegraph_extract_py import _extract
from codegraph_store.model import Graph, read_python
from codegraph_store.pynames import PyNames
from codegraph_store.pytypes import Func, PyClassRef, PyInst, PyModel


def model(labels, **kw):
    return PyModel(PyNames(labels), **kw)


LABELS = {
    "m": "PyModule",
    "m.Base": "PyClass",
    "m.Base.run": "PyFunc",
    "m.A": "PyClass",
    "m.A.go": "PyFunc",
    "m.B": "PyClass",
    "m.B.run": "PyFunc",
    "m.make": "PyFunc",
}
BASES = {"m.A": ["m.Base"], "m.B": ["m.Base"]}


def test_instances_methods_and_bases():
    m = model(LABELS, bases=BASES, returns={"m.make": ["m.A()", "m.B()"]})
    assert m.type_of("m.A") == PyClassRef("m.A")
    assert m.type_of("m.A()") == PyInst("m.A")
    assert m.called(["m.A()"], "run") == ["m.Base.run"]
    assert m.called(["m.B()"], "run") == ["m.B.run"]
    assert m.called(["m.A()", "m.B()"], "run") == ["m.B.run", "m.Base.run"]
    assert m.type_of("m.make()") == PyInst("m.Base")  # what both have in common
    assert m.called(["m.A()"], "nothing") == []
    assert m.called(["other.thing()"], "run") is None
    assert m.called(["_super_('m.B')"], "run") == ["m.Base.run"]


def test_fields_properties_and_the_unknown():
    fields = {("m.Base", "a"): ["m.A()"], ("m.Base", "x"): None}
    labels = LABELS | {"m.B.prop": "PyFunc"}
    m = model(
        labels,
        bases=BASES,
        fields=fields,
        returns={"m.B.prop": ["m.A()"]},
        properties={"m.B.prop"},
    )
    assert m.called(["_self_('m.B').a"], "go") == ["m.A.go"]  # a field set in the base
    assert m.called(["_self_('m.B').x"], "go") is None
    assert m.called(["_self_('m.B').prop"], "go") == ["m.A.go"]
    assert m.type_of("_self_('m.B').run") == Func(None)


def test_a_field_one_of_whose_values_is_unknown_is_unknown():
    m = model(LABELS, bases=BASES, fields={("m.A", "a"): ["m.B()", "elsewhere.f()"]})
    assert m.called(["m.A().a"], "run") is None


class _W:
    def __init__(self):
        self.rows = []

    def write(self, r):
        self.rows.append(r)


def calls(tmp_path, src):
    import json

    w = _W()
    _extract(w, "src/M.py", ast.parse(textwrap.dedent(src)))
    p = tmp_path / "python.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in w.rows))
    g = Graph()
    read_python(g, p)
    return {(r["a"], r["b"]): r["tier"] for r in g.rels["PY_CALLS"]}


def test_from_source_to_calls(tmp_path):
    got = calls(
        tmp_path,
        """
        class Tool:
            def cut(self): pass
            def me(self): return self

        class Op:
            kind = Tool()
            def __init__(self):
                self.tool = None
                self.tool = Tool()
            @classmethod
            def make(cls): return cls()
            def run(self):
                self.tool.cut()
                def inner():
                    self.run()

        class Pocket(Op):
            def run(self):
                super().run()
                self.tool.me().cut()

        def use(op):
            op.run()

        def main():
            use(Pocket())
            Op.make().run()
            Op().kind.cut()
        """,
    )
    typed = {k for k, t in got.items() if t == "typed"}
    assert typed == {
        ("M.Op.run", "M.Tool.cut"),
        ("M.Op.run.inner", "M.Op.run"),
        ("M.Pocket.run", "M.Op.run"),
        ("M.Pocket.run", "M.Tool.me"),
        ("M.Pocket.run", "M.Tool.cut"),
        ("M.use", "M.Pocket.run"),
        ("M.main", "M.Op.run"),
        ("M.main", "M.Tool.cut"),
    }
