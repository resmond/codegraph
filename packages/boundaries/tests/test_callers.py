"""Who calls a Python function with what (codegraph_boundaries.callers)."""

from codegraph_boundaries.callers import PyNames, passed_to

LABELS = {
    "Mod.A.a": "PyModule",
    "Mod.A.a.f": "PyFunc",
    "Mod.A.a.each": "PyFunc",
    "Mod.A.a.K": "PyClass",
    "Mod.A.a.K.__init__": "PyFunc",
    "Mod.A.a.K.m": "PyFunc",
    "Mod.A.a.Sub": "PyClass",
    "Mod.A.a.Sub.m": "PyFunc",
    "Mod.A.A": "PyModule",
    "Mod.B.b": "PyModule",
}
NAMES = PyNames(LABELS, {"Mod.A.A": [("a", ["f"])], "Mod.B.b": [("A", ["*"])]})
BASES = {"Mod.A.a.K": [], "Mod.A.a.Sub": ["Mod.A.a.K"]}


def _imp(target, *args, **kw):
    r = {"tier": "import", "target": target, "name": target.rsplit(".", 1)[-1], "src": "x"}
    return r | {"args": list(args)} | kw


def _run(own, other=()):
    return passed_to(own, list(other), NAMES, BASES, set())


def test_names_through_imports():
    assert NAMES.find("a.f") == "Mod.A.a.f"
    assert NAMES.find("A.f") == "Mod.A.a.f"  # re-exported by A
    assert NAMES.find("b.f") == "Mod.A.a.f"  # by a star import of a re-export
    assert NAMES.find("json.loads") is None and not NAMES.in_project("json.loads")


def test_positions_keywords_and_constructors():
    got = _run([_imp("a.f", ["X()"], kw={"y": ["Y()"]}), _imp("a.K", ["Z()"])])
    (f,) = got["Mod.A.a.f"]
    assert f.argument("x", 0) == ["X()"] and f.argument("y", 1) == ["Y()"]
    assert f.argument("z", 2) == []  # left out
    (init,) = got["Mod.A.a.K.__init__"]
    assert init.argument("o", 1) == ["Z()"]  # 0 is self


def test_a_function_with_an_unseen_caller_is_left_out():
    call = _imp("a.f", ["X()"])
    assert "Mod.A.a.f" in _run([call])
    assert "Mod.A.a.f" not in _run([call, _imp("a.f", star=True)])
    by_name = {"tier": "name", "name": "f", "callee": "thing.f", "src": "x"}
    assert "Mod.A.a.f" not in _run([call], [by_name])
    given = _imp("lib.connect", ["Mod.A.a.f"])  # kept as a callback somewhere
    assert "Mod.A.a.f" not in _run([call, given])


def test_self_calls_reach_overrides():
    got = _run([{"tier": "self", "cls": "Mod.A.a.K", "name": "m", "src": "x", "args": [["X()"]]}])
    assert set(got) == {"Mod.A.a.K.m", "Mod.A.a.Sub.m"}


def test_a_function_called_through_a_parameter():
    inside = {
        "tier": "name", "name": "make", "callee": "make", "src": "Mod.A.a.each",
        "fn": ["_param_('Mod.A.a.each', 'make', 0)"], "args": [["Fem.FemMesh()"]],
    }  # fmt: skip
    got = _run([_imp("a.each", ["a.f"])], [inside])
    (f,) = got["Mod.A.a.f"]
    assert f.argument("mesh", 0) == ["Fem.FemMesh()"]
