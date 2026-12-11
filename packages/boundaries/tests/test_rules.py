"""Boundary lift rules on small records shaped like the extractors' output (schema 0.5)."""

from __future__ import annotations

from codegraph_boundaries import rules

B = "freecad-python-cpp"
GEN = "build/release/src/Mod/Part/App/TopoShapePy.cpp"
CB = "c:@N@Part@S@TopoShapePy@F@staticCallback_fuse#*$@S@_object#S0_#S0_#S"
IMPL = "c:@N@Part@S@TopoShapePy@F@fuse#*$@S@_object#S0_#1"
GET = "c:@N@Part@S@TopoShapePy@F@staticCallback_getShapeType#"

INITS = [
    {
        "t": "init",
        "var": "c:@N@Part@S@TopoShapePy@Type",
        "type": "PyTypeObject",
        "file": GEN,
        "line": 30,
        "rows": [
            [
                {"s": "Part.Shape", "at": "tp_name"},
                {"var": "c:@N@Part@S@TopoShapePy@Methods", "name": "M", "at": "tp_methods"},
                {"var": "c:@N@Part@S@TopoShapePy@GetterSetter", "name": "G", "at": "tp_getset"},
            ]
        ],
    },
    {
        "t": "init",
        "var": "c:@N@Part@S@TopoShapePy@Methods",
        "type": "PyMethodDef[2]",
        "file": GEN,
        "line": 59,
        "rows": [[{"s": "fuse"}, {"fn": CB, "name": "cb"}, None, {"s": "doc"}], []],
    },
    {
        "t": "init",
        "var": "c:@N@Part@S@TopoShapePy@GetterSetter",
        "type": "PyGetSetDef[1]",
        "file": GEN,
        "line": 80,
        "rows": [[{"s": "ShapeType"}, {"fn": GET, "name": "g"}, None]],
    },
    {
        "t": "init",
        "var": "c:@N@App@S@FreeCADModulePy@Methods",
        "type": "PyMethodDef[1]",
        "file": "build/release/src/App/FreeCADModulePy.cpp",
        "line": 21,
        "rows": [[{"s": "newDocument"}, {"fn": "c:@N@App@S@ApplicationPy@F@sNewDocument#"}]],
    },
    {  # LinuxCNC-style: PyMemberDef over a struct field, positional PyModuleDef
        "t": "init",
        "var": "c:emc.cc@Stat_members",
        "type": "PyMemberDef[1]",
        "file": "src/emc.cc",
        "line": 1136,
        "rows": [[{"s": "state"}, None, {"field": "c:@S@Stat@FI@state", "path": "status.state"}]],
    },
    {
        "t": "init",
        "var": "c:emc.cc@Stat_type",
        "type": "PyTypeObject",
        "file": "src/emc.cc",
        "line": 1675,
        "rows": [[None, {"s": "linuxcnc.stat"}, {"var": "c:emc.cc@Stat_members", "name": "m"}]],
    },
]


def test_cpython_tables_and_wrappers():
    lift = rules.Lift()
    rules.cpython_tables(lift, INITS, B)
    rules.static_callbacks(
        lift, [{"src": CB, "dst": IMPL, "sites": [f"{GEN}:2246:25"], "k": "calls"}]
    )
    assert {"ep:py:Part.Shape", "ep:py:Part.Shape.fuse", "ep:py:Part.Shape.ShapeType"} <= set(
        lift.endpoints
    )
    impl = {
        (lk.src, lk.props.get("wrapper"))
        for lk in lift.links
        if lk.rel == "IMPLEMENTS" and lk.dst == "ep:py:Part.Shape.fuse"
    }
    assert impl == {(CB, True), (IMPL, False)}
    member = next(
        lk for lk in lift.links if lk.rel == "IMPLEMENTS" and lk.dst == "ep:py:linuxcnc.stat.state"
    )
    assert member.src == "c:@S@Stat@FI@state" and member.props["path"] == "status.state"
    assert lift.endpoints["ep:py:Part.Shape.ShapeType"].kind == "attribute"


def test_module_stub_and_class_stub():
    lift = rules.Lift()
    rules.cpython_tables(lift, INITS, B)
    rules.freecad_module_stubs(lift, INITS, ["src/App/FreeCAD.module.pyi"], B)
    assert "ep:py:FreeCAD.newDocument" in lift.endpoints
    stub = "class TopoShape:\n    ShapeType: str\n\n    def fuse(self): ...\n"
    rules.stub_declarations(lift, {"src/Mod/Part/App/TopoShape.pyi": stub}, {GEN})
    decl = {
        (lk.dst, tuple(lk.props.get("evidence", [])))
        for lk in lift.links
        if lk.rel == "DECLARES" and lk.src.endswith(".pyi")
    }
    assert ("ep:py:Part.Shape.fuse", ("src/Mod/Part/App/TopoShape.pyi:4",)) in decl
    assert ("ep:py:Part.Shape.ShapeType", ("src/Mod/Part/App/TopoShape.pyi:2",)) in decl
    gens = {(lk.src, lk.dst) for lk in lift.links if lk.rel == "GENERATES"}
    assert ("src/Mod/Part/App/TopoShape.pyi", GEN) in gens
    assert ("src/App/FreeCAD.module.pyi", "build/release/src/App/FreeCADModulePy.cpp") in gens


def test_pycxx_module_functions():
    ctor = "c:@N@Part@S@Module@F@Module#"
    callargs = [
        {
            "src": ctor,
            "callee": "c:@N@Py@S@ExtensionModule>#$@N@Part@S@Module@F@ExtensionModule#*1C#",
            "site": "AppPartPy.cpp:471:11",
            "args": [{"s": "Part"}],
        },
        {
            "src": ctor,
            "callee": "c:@N@Py@S@ExtensionModule>#$@N@Part@S@Module@F@add_varargs_method#*1C#",
            "site": "AppPartPy.cpp:545:9",
            "args": [{"s": "makeBox"}, {"fn": "c:@N@Part@S@Module@F@makeBox#", "name": "mb"}],
        },
    ]
    lift = rules.Lift()
    rules.pycxx_modules(lift, callargs, B)
    assert lift.endpoints["ep:py:Part.makeBox"].kind == "function"
    impl = [lk for lk in lift.links if lk.rel == "IMPLEMENTS"]
    assert [(lk.src, lk.props["evidence"]) for lk in impl] == [
        ("c:@N@Part@S@Module@F@makeBox#", ["AppPartPy.cpp:545"])
    ]


def test_python_uses_exact_and_pattern():
    lift = rules.Lift()
    rules.cpython_tables(lift, INITS, B)
    rules.freecad_module_stubs(lift, INITS, ["src/App/FreeCAD.module.pyi"], B)
    pycalls = [
        {
            "src": "m.f",
            "tier": "import",
            "target": "FreeCAD.newDocument",
            "name": "newDocument",
            "line": 3,
            "col": 4,
        },
        {"src": "m.f", "tier": "name", "name": "fuse", "line": 5, "col": 8},
        {"src": "m.f", "tier": "name", "name": "append", "line": 6, "col": 8},  # no endpoint
        {"src": "gone", "tier": "name", "name": "fuse", "line": 1, "col": 0},  # unknown caller
    ]
    rules.python_uses(lift, pycalls, {"m.f": "PyFunc"}, {"m.f": "src/m.py"})
    uses = {
        (lk.dst, lk.props["trust"], tuple(lk.props["evidence"]))
        for lk in lift.links
        if lk.rel == "USES"
    }
    assert uses == {
        ("ep:py:FreeCAD.newDocument", "exact", ("src/m.py:3:5",)),
        ("ep:py:Part.Shape.fuse", "pattern", ("src/m.py:5:9",)),
    }


def test_by_name_calls_with_too_many_candidates_are_not_linked():
    lift = rules.Lift()
    for owner in ("A", "B", "C", "D"):
        lift.endpoint("py", f"{owner}.recompute", "method", B)
    rules.python_uses(
        lift,
        [{"src": "m.f", "tier": "name", "name": "recompute", "line": 1, "col": 0}],
        {"m.f": "PyFunc"},
        {},
    )
    assert not [lk for lk in lift.links if lk.rel == "USES"]
    assert lift.notes["uses_name_too_many_candidates"] == 1


def test_a_type_is_named_as_add_type_names_it():
    def typ(var, tp):
        row = [None, {"s": tp, "at": "tp_name"}]
        return {"var": f"{var}@Type", "type": "PyTypeObject", "file": "a", "line": 1, "rows": [row]}

    def add(var, name):
        args = [{"var": f"{var}@Type", "name": "T"}, None, {"s": name}]
        return {"src": "init", "callee": "c:@N@Base@F@addType#*", "site": "a:1:1", "args": args}

    inits = [typ("E", "Part.TopoShape"), typ("S", "Part.Shape"), typ("X", "Part.Other")]
    lift = rules.Lift()
    got = rules.public_type_names(lift, inits, [add("E", "Edge"), add("S", "Shape")])
    assert [i["rows"][0][1]["s"] for i in got] == ["Part.Edge", "Part.Shape", "Part.Other"]
    assert inits[0]["rows"][0][1]["s"] == "Part.TopoShape"  # the facts are not changed
