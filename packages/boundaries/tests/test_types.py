"""The receiver type model on a small FreeCAD-shaped world."""

import pytest
from codegraph_boundaries import freecad, rules
from codegraph_boundaries.callers import Passed
from codegraph_boundaries.types import TypeModel

B = "freecad-python-cpp"


def _type(var, name, folder, stub):
    return {
        "var": f"{var}@Type",
        "type": "PyTypeObject",
        "file": f"build/release/{folder}/{stub}Py.cpp",
        "line": 1,
        "rows": [[{"s": name, "at": "tp_name"}]],
    }


@pytest.fixture
def model():
    lift = rules.Lift()
    for key in (
        "App.Document.addObject App.Document.recompute App.Document.getObject App.DocumentObject"
        " App.DocumentObject.touch App.DocumentObject.Document Part.Shape.fuse Part.Face.Area2"
        " FreeCAD.newDocument Sketcher.SketchObject.solve Sketcher.Sketch.solve Base.Vector"
    ).split():
        lift.endpoint("py", key, "method", B)
    fields = [
        {"usr": "f1", "name": "Length", "type": "PropertyLength", "parent": "Box"},
        {"usr": "f2", "name": "Shape", "type": "PropertyPartShape", "parent": "Feature"},
        {"usr": "f3", "name": "Label", "type": "App::PropertyString", "parent": "DO"},
    ]
    for f in fields:
        f |= {"file": "a.h", "line": 1}
    freecad.property_endpoints(lift, fields, B)
    inits = [
        _type("DocPy", "App.Document", "src/App", "Document"),
        _type("DOPy", "App.DocumentObject", "src/App", "DocumentObject"),
        _type("ShapePy", "Part.Shape", "src/Mod/Part/App", "TopoShape"),
        _type("FacePy", "Part.Face", "src/Mod/Part/App", "TopoShapeFace"),
        _type("SketchPy", "Sketcher.SketchObject", "src/Mod/Sketcher/App", "SketchObject"),
        _type("VecPy", "Base.Vector", "src/Base", "Vector"),
    ]
    stubs = {
        "src/App/FreeCAD.module.pyi": "def newDocument(n: str = '') -> Document: ...",
        "src/App/Document.pyi": (
            "class Document:\n"
            "    def getObject(self, n) -> DocumentObject | None: ...\n"
            "    def addObject(self, t) -> DocumentObject: ...\n"
        ),
        "src/App/DocumentObject.pyi": "class O:\n    Document: Final[Document] = None\n",
        "src/Mod/Part/App/TopoShape.pyi": "class S:\n    def fuse(self, t) -> TopoShape: ...\n",
    }
    classes = {
        "DO": "App::DocumentObject", "Feature": "Part::Feature", "Box": "Part::Box",
        "SketchC": "Sketcher::SketchObject", "PPS": "Part::PropertyPartShape",
    }  # fmt: skip
    inherits = {
        "Feature": ["DO"], "Box": ["Feature"], "SketchC": ["Feature"],
        "FacePy": ["ShapePy"], "SketchPy": ["DOPy"],
    }  # fmt: skip
    py_of = {"DO": "DOPy", "SketchC": "SketchPy"}
    params = {("M.P.execute", 1): "App::DocumentObject"}
    returns = {
        "Mod.Fem.Make.box": ["_param_('Mod.Fem.Make.box', 'doc', 0).addObject('Part::Box')"],
        "Mod.Fem.Make.loop": ["Make.loop()"],
    }
    return TypeModel(lift, stubs, inits, classes, inherits, py_of, fields, params, returns)


DOC = "FreeCAD.newDocument()"


@pytest.mark.parametrize(
    ("origins", "name", "want"),
    [
        ([DOC], "recompute", ("typed", ["ep:py:App.Document.recompute"])),
        ([f"{DOC}.addObject('Part::Box')"], "Length", ("typed", ["ep:fc-prop:Length"])),
        # inherited from the C++ class, and from its binding class
        ([f"{DOC}.addObject('Part::Box')"], "Label", ("typed", ["ep:fc-prop:Label"])),
        ([f"{DOC}.addObject('Part::Box')"], "touch", ("typed", ["ep:py:App.DocumentObject.touch"])),
        # the value of a property, and what a method returns
        ([f"{DOC}.addObject('Part::Box').Shape"], "fuse", ("typed", ["ep:py:Part.Shape.fuse"])),
        ([f"{DOC}.addObject('Part::FeaturePython').Shape.fuse()"], "fuse",
         ("typed", ["ep:py:Part.Shape.fuse"])),
        # an object of unknown kind may be a derived one: not Sketcher.Sketch, no such object
        ([f"{DOC}.getObject('s')"], "solve", ("narrowed", ["ep:py:Sketcher.SketchObject.solve"])),
        ([f"{DOC}.Sketch001"], "solve", ("narrowed", ["ep:py:Sketcher.SketchObject.solve"])),
        (["_param_('M.P.execute', 'obj', 1)"], "Document",
         ("typed", ["ep:py:App.DocumentObject.Document"])),
        (["FreeCAD"], "Vector", ("typed", ["ep:py:Base.Vector"])),
        (["Make.box()"], "Length", ("typed", ["ep:fc-prop:Length"])),
        # known type, no such member; then receivers that are not known
        ([DOC], "Nonsense", ("none", [])),
        (["_value_"], "fuse", ("none", [])),
        (["_items_[0]"], "fuse", None),
        (["Make.loop()"], "fuse", None),
        (["_param_('M.other', 'x', 0)"], "fuse", None),
        ([DOC, "json.loads()"], "recompute", None),
        (None, "recompute", None),
    ],
)  # fmt: skip
def test_member(model, origins, name, want):
    assert model.member(origins, name) == want


def _param(fid, pos=0):
    return f"_param_('{fid}', 'p', {pos})"


def test_parameters_take_the_type_every_caller_passes(model):
    box, sketch = f"{DOC}.addObject('Part::Box')", f"{DOC}.addObject('Sketcher::SketchObject')"

    def calls(*origins):
        return [Passed((o,), {}, 0) for o in origins]

    model.passed = {
        "M.one": calls([box], [], [_param("M.one")]),  # None, and itself again, say nothing
        "M.two": calls([box], [sketch]),
        "M.unknown": calls([box], None),
        "M.mixed": calls([box], [f"{box}.Shape"]),
        "M.chain": calls([_param("M.one")]),
    }
    length = ("typed", ["ep:fc-prop:Length"])
    assert model.member([_param("M.one")], "Length") == length
    assert model.member([_param("M.chain")], "Length") == length
    # a box and a sketch are both Part::Feature: Length belongs to one kind below it
    assert model.member([_param("M.two")], "Shape") == ("typed", ["ep:fc-prop:Shape"])
    assert model.member([_param("M.two")], "Length") == ("narrowed", ["ep:fc-prop:Length"])
    assert model.member([_param("M.unknown")], "Length") is None
    assert model.member([_param("M.mixed")], "Length") is None
