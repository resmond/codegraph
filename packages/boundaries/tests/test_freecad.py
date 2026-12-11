"""Properties, Python proxies and Python source in C++ strings (docs/boundaries.md section 3)."""

from codegraph_boundaries import freecad
from codegraph_boundaries.rules import Lift

B = "freecad-python-cpp"
DO = "c:@N@Gui@S@Command@F@_doCommand#*1C#I#"


def _links(lift, rel, role=None):
    return {
        (x.src, x.dst, x.props["trust"])
        for x in lift.links
        if x.rel == rel and (role is None or x.props.get("role") == role)
    }


def _field(usr, name, type_, line=1):
    return {"usr": usr, "name": name, "type": type_, "file": "a.h", "line": line}


def test_property_fields_are_endpoints_and_python_attributes_use_them():
    lift = Lift()
    fields = [
        _field("f1", "Length", "App::PropertyLength"),
        _field("f2", "Length", "PropertyLength"),
        _field("f3", "props", "PropertyData"),  # any Property* type: kept by name
        _field("f4", "_Hidden", "PropertyBool"),
        _field("f5", "map", "std::map<int, Property *>"),
    ]
    freecad.property_endpoints(lift, fields, B)
    assert {e.key for e in lift.endpoints.values()} == {"Length", "props"}
    assert ("f1", "ep:fc-prop:Length", "exact") in _links(lift, "IMPLEMENTS")
    rec = {"src": "M.f", "cls": None, "base": "obj", "name": "Length", "lines": [3, 4]}
    freecad.attribute_uses(
        lift,
        [rec | {"write": True}, rec | {"write": False}, rec | {"name": "nope", "write": True}],
        {"M.f": "PyFunc"},
        {"M.f": "m.py"},
    )
    assert _links(lift, "USES", "writes") == {("M.f", "ep:fc-prop:Length", "pattern")}
    (w,) = [x for x in lift.links if x.props.get("role") == "writes"]
    assert w.props["n"] == 2 and w.props["evidence"] == ["m.py:3", "m.py:4"]


def _elements(*names):
    return "#define X \\\n" + " \\\n".join(f"    FC_PY_ELEMENT({n})" for n in names)


def test_proxy_methods_implement_what_cpp_calls_by_name():
    attrs = [
        {"write": True, "name": "Proxy", "base": "obj", "cls": "Mod.A.Base"},
        {"write": True, "name": "Proxy", "base": "v", "cls": "Mod.A.ViewProviderX"},
    ]
    bases = {"Mod.A.Base": [], "Mod.B.Wall": ["A.Base"], "Mod.A.ViewProviderX": [], "Mod.C.No": []}
    proxies = freecad.proxy_classes(attrs, bases)
    assert proxies == {"Mod.A.Base", "Mod.B.Wall", "Mod.A.ViewProviderX"}
    headers = {
        "App.FeaturePython": _elements("execute", "onChanged"),
        "Gui.ViewProviderFeaturePython": _elements("getIcon", "onChanged"),
    }
    methods = {
        "execute": ["Mod.B.Wall.execute", "Mod.C.No.execute"],
        "onChanged": ["Mod.B.Wall.onChanged", "Mod.A.ViewProviderX.onChanged"],
    }
    caller = {"App.FeaturePython.execute": {"usr": "imp", "file": "F.cpp", "line": 71}}
    lift = Lift()
    freecad.proxy_callbacks(lift, headers, caller, proxies, methods, B)
    assert _links(lift, "IMPLEMENTS") == {
        ("Mod.B.Wall.execute", "ep:py-callback:App.FeaturePython.execute", "exact"),
        ("Mod.B.Wall.onChanged", "ep:py-callback:App.FeaturePython.onChanged", "exact"),
        (
            "Mod.A.ViewProviderX.onChanged",
            "ep:py-callback:Gui.ViewProviderFeaturePython.onChanged",
            "exact",
        ),
    }
    assert _links(lift, "USES") == {("imp", "ep:py-callback:App.FeaturePython.execute", "exact")}


def _call(callee, *args, src="cmd", site="C.cpp:1:1"):
    return {"src": src, "callee": callee, "site": site, "args": list(args)}


def test_commands_in_strings_use_the_python_api():
    lift = Lift()
    for key in ("FreeCAD.getDocument", "App.Document.getObject", "App.Document.recompute"):
        lift.endpoint("py", key, "method", B)
    lift.endpoint("py", "Sketcher.SketchObject.addConstraint", "method", B)
    lift.endpoint("fc-prop", "Visibility", "property", B)
    n = len(lift.links)
    enum = {"enum": "Gui::Command::Doc"}
    freecad.code_strings(
        lift,
        [
            _call(
                DO,
                {"s": "C.cpp"},
                None,
                enum,
                {"s": "App.getDocument('%s').getObject('%s').Visibility = %s"},
                {"s": "x"},
            ),
            _call(DO, {"s": "C.cpp"}, None, enum, {"s": "App.ActiveDocument.recompute()"}),
            _call(DO, {"s": "C.cpp"}, None, enum, None),  # a stringstream
            _call(DO, {"s": "C.cpp"}, None, enum, {"s": "import ("}),
            _call("c:@N@Gui@F@cmdAppObjectArgs<#p1>", None, {"s": "addConstraint(%d, %.8g)"}),
            _call("c:@F@other#", {"s": "App.x()"}),
        ],
    )
    got = {(x.dst, x.props["role"], x.props["trust"]) for x in lift.links[n:]}
    assert got == {
        ("ep:py:FreeCAD.getDocument", "calls", "exact"),
        ("ep:py:App.Document.getObject", "calls", "exact"),
        ("ep:fc-prop:Visibility", "writes", "pattern"),
        ("ep:py:App.Document.recompute", "calls", "exact"),
        ("ep:py:Sketcher.SketchObject.addConstraint", "calls", "pattern"),
    }
    assert lift.notes["code_strings_built_at_run_time"] == 1
    assert lift.notes["code_strings_unparsable"] == 1
