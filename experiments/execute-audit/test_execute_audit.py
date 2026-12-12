"""The audit's reading rules: whose member a line touches, and what depends on which property."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cpp_effects import (  # noqa: E402
    GEOMETRY,
    Facts,
    Source,
    branches,
    call_receiver,
    from_parameter,
    is_new,
    is_own,
    named_property,
    property_flags,
    receiver_before,
)
from py_effects import PyAudit  # noqa: E402


def test_receiver_of_a_member():
    assert receiver_before("    ") is None
    assert receiver_before("    this->") is None
    assert receiver_before("    if (other->") == "other"
    assert receiver_before("  static_cast<A*>(x)->get()->") is not None
    assert call_receiver("doc->getObject(name)->touch();", "touch") == "doc->getObject(name)"
    assert call_receiver("touch();", "touch") is None


def test_a_comment_is_not_a_receiver():
    src = Source(lambda _p: "// they have\n// recomputed.\n    Touched.touch();\n")
    before, text = src.around("a.cpp:3:5")
    assert receiver_before(before) is None and text.startswith("Touched.touch")


def test_own_new_and_parameter_objects():
    assert is_own(None, "") and is_own("getExtendedObject()", "")
    assert is_own("me", "auto me = getContainer();") and not is_own("me", "auto me = other();")
    assert is_new("obj", 'auto* obj = doc->addObject("A");')
    body = (
        "void B::set(App::DocumentObject* f)\n{ auto* p = static_cast<F*>(f); p->X.setValue(1); }"
    )
    assert from_parameter("p", body) and from_parameter("f", body)
    assert not from_parameter("q", body)


def test_onchanged_branches():
    body = "void A::onChanged(const P* prop)\n{\n if (prop == &X || prop == &Y) {\n  f();\n }\n}"
    assert branches(body, 10) == [(12, 14, {"X", "Y"})]
    assert branches("{ if (prop != &X) { f(); } }", 1) == []


def test_onchanged_branch_for_the_geometry():
    body = "{\n if (prop == this->getPropertyOfGeometry()) {\n  f();\n }\n}"
    assert branches(body, 1) == [(2, 4, GEOMETRY)]


def test_property_pointer_with_a_name():
    body = 'auto* p = obj->getPropertyByName("Placement"); auto* q = all[i]; q = r;'
    assert named_property("p", body) == ("obj", "Placement")
    assert named_property("q", body) is None
    assert named_property('getPropertyByName<App::PropertyLink>("Base")', "") == ("this", "Base")


def test_a_type_reaches_its_bases_through_a_template():
    """clang gives ``class Area: Extendable<Info>`` an instance of its own, with no bases."""

    def cls(name, kind="CLASS_DECL"):
        return {"label": "Class", "qname": name, "kind": kind}

    f = Facts(
        {
            "area": cls("M::Area"),
            "instance": cls("M::Extendable"),
            "template": cls("M::Extendable", "CLASS_TEMPLATE"),
            "root": cls("App::DocumentObject"),
        },
        {},
        templates={"M::Extendable": "template"},
    )
    f.bases |= {"area": ["instance"], "template": ["root"]}
    assert f.derives("area", "App::DocumentObject")


def test_property_flags():
    body = 'A::A()\n{ ADD_PROPERTY_TYPE(Len, (1.0), "G", App::Prop_Output, "doc"); }'
    assert property_flags(body) == {"Len": "App::Prop_Output"}


PY = """class Base:
    def execute(self, obj):
        self.work(obj)
        helper(obj.Link, obj)
class Op(Base):
    def work(self, obj):
        obj.Length = 1
        obj.Width.Value = 2
        obj.Link.Label2 = "x"
    def onChanged(self, obj, prop):
        if prop == "Length":
            obj.Area = 3
        if prop == "Other":
            obj.Never = 4
def helper(other, me):
    other.Count = 1
    me.Total = 2
    me.Document.removeObject("a")
"""


def _param(fn, name, pos, rest=""):
    return [f"_param_('m.{fn}', '{name}', {pos}){rest}"]


def _records():
    def func(i, line, end, parent=None):
        return {
            "t": "pyfunc", "id": f"m.{i}", "name": i.rsplit(".", 1)[-1], "file": "m.py",
            "line": line, "end": end, "args": 2, "method": bool(parent), "parent": parent or "m",
        }  # fmt: skip

    def write(fn, base, name, line, recv):
        return {
            "t": "pyattr", "src": f"m.{fn}", "base": base, "name": name, "write": True,
            "lines": [line], "recv": recv,
        }  # fmt: skip

    def call(fn, line, col, callee, args, recv=None):
        return {
            "t": "pycall", "src": f"m.{fn}", "line": line, "col": col, "callee": callee,
            "name": callee.rsplit(".", 1)[-1], "args": args, "recv": recv,
        }  # fmt: skip

    ex, work, ch = "Base.execute", "Op.work", "Op.onChanged"
    return [
        {"t": "pymod", "id": "m", "file": "m.py"},
        {"t": "pyclass", "id": "m.Base", "name": "Base", "file": "m.py", "base_ids": []},
        {"t": "pyclass", "id": "m.Op", "name": "Op", "file": "m.py", "base_ids": ["m.Base"]},
        func(ex, 2, 4, "m.Base"),
        func(work, 6, 9, "m.Op"),
        func(ch, 10, 14, "m.Op"),
        func("helper", 15, 18),
        call(ex, 3, 8, "self.work", [_param(ex, "obj", 1)]),
        call(ex, 4, 8, "helper", [_param(ex, "obj", 1, ".Link"), _param(ex, "obj", 1)]),
        write(work, "obj", "Length", 7, _param(work, "obj", 1)),
        write(work, "obj.Width", "Value", 8, _param(work, "obj", 1, ".Width")),
        write(work, "obj.Link", "Label2", 9, _param(work, "obj", 1, ".Link")),
        write(ch, "obj", "Area", 12, _param(ch, "obj", 1)),
        write(ch, "obj", "Never", 14, _param(ch, "obj", 1)),
        write("helper", "other", "Count", 16, _param("helper", "other", 0)),
        write("helper", "me", "Total", 17, _param("helper", "me", 1)),
        call("helper", 18, 4, "me.Document.removeObject", [["_value_"]],
             _param("helper", "me", 1, ".Document")),
    ]  # fmt: skip


def test_python_effects_follow_the_object():
    calls = [{"a": "m.Base.execute", "b": "m.helper", "sites": ["m.py:4:9"]}]
    names = {"Label2", "Count", "Length"}
    audit = PyAudit(_records(), calls, Source(lambda _p: PY), names)
    assert audit.types() == ["m.Base", "m.Op"]
    got = {(e.kind, e.what, e.trust) for e in audit.effects("m.Op")}
    assert ("own-input", "Length", "sure") in got
    assert ("own-input", "Width", "sure") in got  # obj.Width.Value = 2 sets obj.Width
    assert ("other-object", "obj.Link.Label2", "sure") in got
    assert ("own-input", "Total", "sure") in got  # the object, under the helper's name for it
    assert ("document", "removeObject", "sure") in got
    assert ("own-input", "Area", "likely") in got  # through onChanged("Length")
    assert not any(what == "Never" for _, what, _ in got)  # nothing writes Other


def test_python_reaction_to_a_property_set_by_another():
    audit = PyAudit(_records(), [], Source(lambda _p: PY), {"Length"})
    got = {e.what for e in audit.reaction("m.Op", {"Length"})}
    assert got == {"Area"}
    assert {e.what for e in audit.reaction("m.Op", {"Other"})} == {"Never"}
    assert not audit.reaction("m.Op", {"Width"})


def test_references_and_extensions_from_the_class_text():
    text = (
        "class Op:\n"
        '    def __init__(self, obj):\n        obj.addProperty("App::PropertyLinkSub", "Face")\n'
        '        obj.addProperty("App::PropertyLink", "Job")\n'
        '        obj.addExtension("Part::AttachExtensionPython")\n'
        '        vobj.addExtension("Gui::ViewProviderExtensionPython")\n'
    )
    record = {"t": "pyclass", "id": "m.Op", "name": "Op", "file": "m.py", "base_ids": []}
    audit = PyAudit([record | {"line": 1, "end": 6}], [], Source(lambda _p: text), set())
    assert audit.references("m.Op") == {"Face"}
    assert audit.declared("m.Op") == {"Face", "Job"}
    assert audit.extensions("m.Op") == {"Part::AttachExtension"}
