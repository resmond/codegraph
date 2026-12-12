"""Source-scan parsers and assembly, on snippets shaped like FreeCAD's code."""

from codegraph_freecad_types.scan import GraphInputs, Span, build_scan
from codegraph_freecad_types.scan_cpp import (
    property_macros,
    source_macros,
    type_names_returned,
    view_provider_specialisations,
)
from codegraph_freecad_types.scan_py import module_id, scan_module

# ---- C++ -----------------------------------------------------------------------------------


def test_view_provider_names_from_a_body_ignore_comments_and_non_type_strings():
    body = """const char* getViewProviderName() const override {
        // return "Old::ViewProvider";
        if (mode) return "PartGui::ViewProviderA";
        Base::Console().log("not a type");
        return "PartGui::ViewProviderB"; }"""
    assert type_names_returned(body) == ["PartGui::ViewProviderA", "PartGui::ViewProviderB"]


def test_template_specialisation_of_get_view_provider_name():
    code = """namespace App {
    template<> const char* Part::FeaturePython::getViewProviderName() const {
        return "PartGui::ViewProviderPython";
    }}"""
    assert view_provider_specialisations(code) == {
        "Part::FeaturePython": ["PartGui::ViewProviderPython"]
    }


def test_source_macros_template_abstract_and_plain():
    code = """PROPERTY_SOURCE(PartDesign::Pad, PartDesign::FeatureExtrude)
    PROPERTY_SOURCE_ABSTRACT(Part::Primitive, Part::Feature)
    // PROPERTY_SOURCE_TEMPLATE(Commented::Out, Part::Feature)
    PROPERTY_SOURCE_TEMPLATE(Part::FeaturePython, Part::Feature)
    EXTENSION_PROPERTY_SOURCE_TEMPLATE(App::GroupExtensionPython, App::GroupExtension)"""
    got = {(m.name, m.parent, m.template, m.abstract) for m in source_macros(code)}
    assert got == {
        ("Part::Primitive", "Part::Feature", False, True),
        ("Part::FeaturePython", "Part::Feature", True, False),
        ("App::GroupExtensionPython", "App::GroupExtension", True, False),
    }


def test_property_macros_parse_nested_defaults_concatenated_docs_and_plain_add_property():
    body = r"""Pad::Pad() {
        ADD_PROPERTY_TYPE(Length, (10.0), "Pad", App::Prop_None, "Pad length");
        ADD_PROPERTY_TYPE(Direction, (Base::Vector3d(0.0, 0.0, 1.0)), "Pad",
                          App::Prop_None, "Pad direction, "
                          "as a \"vector\"");
        ADD_PROPERTY_TYPE(Offset, (0.0), group, App::Prop_None,
                          QT_TRANSLATE_NOOP("App::Property", "Offset é"));
        ADD_PROPERTY(Type, ((long)0));
        EXTENSION_ADD_PROPERTY_TYPE(Group, (nullptr), "Base", App::Prop_None, "Children");
    }"""
    got = {(p.name, p.group, p.doc) for p in property_macros(body)}
    assert got == {
        ("Length", "Pad", "Pad length"),
        ("Direction", "Pad", 'Pad direction, as a "vector"'),
        ("Offset", None, "Offset é"),
        ("Type", None, None),
        ("Group", "Base", "Children"),
    }


# ---- Python --------------------------------------------------------------------------------

INIT_GUI = """
class PartDesignWorkbench(Workbench):
    def __init__(self):
        self.__class__.MenuText = translate("Workbench", "Part Design")
    def GetClassName(self):
        return "PartDesignGui::Workbench"
Gui.addWorkbench(PartDesignWorkbench())

class DraftWorkbench(FreeCADGui.Workbench):
    MenuText = "Draft"
    def GetClassName(self):
        return "Gui::PythonWorkbench"
FreeCADGui.addWorkbench(DraftWorkbench)
"""

PROXIES = """
class DraftObject:
    def __init__(self, obj, tp):
        obj.addProperty("App::PropertyString", "Kind", "Draft", "kind")

class Rectangle(DraftObject):
    def __init__(self, obj):
        super().__init__(obj, "Rectangle")
        obj.addProperty("App::PropertyDistance", "Length", "Draft",
                        QT_TRANSLATE_NOOP("App::Property", "Length of the rectangle"))
        obj.addProperty("App::PropertyLength", "FilletRadius", "Draft", _tip)

class ViewProviderRectangle:
    def attach(self, vobj):
        vobj.addProperty("App::PropertyBool", "ShowLabel", "Draft", "label")

def make_rectangle(doc):
    obj = doc.addObject("Part::Part2DObjectPython", "Rectangle")
    Rectangle(obj)
    return obj
"""


def test_module_id_matches_codegraph_pyclass_ids():
    assert (
        module_id("src/Mod/Draft/draftobjects/rectangle.py") == "Mod.Draft.draftobjects.rectangle"
    )


def test_workbench_registrations_with_class_name_and_menu_text():
    s = scan_module(INIT_GUI, "src/Mod/PartDesign/InitGui.py")
    wbs = {w.name: w for w in s.workbenches}
    assert wbs["PartDesignWorkbench"].gui_class_name == "PartDesignGui::Workbench"
    assert wbs["PartDesignWorkbench"].menu_text == "Part Design"
    assert wbs["PartDesignWorkbench"].class_id == "Mod.PartDesign.InitGui.PartDesignWorkbench"
    assert wbs["DraftWorkbench"].gui_class_name == "Gui::PythonWorkbench"
    assert wbs["DraftWorkbench"].menu_text == "Draft"


def test_feature_proxies_properties_and_view_provider_proxies():
    s = scan_module(PROXIES, "src/Mod/Draft/draftobjects/rectangle.py")
    mod = "Mod.Draft.draftobjects.rectangle"
    assert set(s.proxies) == {f"{mod}.DraftObject", f"{mod}.Rectangle"}
    assert s.proxies[f"{mod}.Rectangle"] == ["DraftObject"]
    assert s.view_provider_proxies == {f"{mod}.ViewProviderRectangle"}
    props = {(p.owner.rsplit(".", 1)[1], p.name, p.type, p.group, p.doc) for p in s.properties}
    assert (
        "Rectangle",
        "Length",
        "App::PropertyDistance",
        "Draft",
        "Length of the rectangle",
    ) in props
    assert ("Rectangle", "FilletRadius", "App::PropertyLength", "Draft", None) in props
    assert not any(n == "ShowLabel" for _, n, *_ in props)
    assert ("Part::Part2DObjectPython", "Rectangle") in s.instantiations


# ---- assembly ------------------------------------------------------------------------------

SOURCES = {
    "src/Mod/Part/App/PartFeature.cpp": """
        PROPERTY_SOURCE_TEMPLATE(Part::FeaturePython, Part::Feature)
        PROPERTY_SOURCE_TEMPLATE(Part::Part2DObjectPython, Part::Feature)
        template<> const char* Part::FeaturePython::getViewProviderName() const {
            return "PartGui::ViewProviderPython"; }""",
    "src/Mod/Part/App/PartFeature.h": "\n".join(
        [
            "class Feature {",
            "  const char* getViewProviderName() const override {"
            ' return "PartGui::ViewProviderPart"; }',
            "};",
        ]
    ),
    "src/Mod/PartDesign/App/FeaturePad.cpp": "\n".join(
        [
            "Pad::Pad() {",
            '  ADD_PROPERTY_TYPE(Length, (10.0), "Pad", App::Prop_None, "Pad length");',
            '  ADD_PROPERTY_TYPE(Placement, (0), "Base", App::Prop_None, "Pad placement");',
            '  ADD_PROPERTY_TYPE(Ghost, (0), "Base", App::Prop_None, "no such field");',
            "}",
        ]
    ),
    "src/Mod/PartDesign/InitGui.py": INIT_GUI,
    "src/Mod/Draft/draftobjects/rectangle.py": PROXIES,
}


def graph_inputs():
    return GraphInputs(
        labels={
            "App::DocumentObject": "DocumentObjectType",
            "Part::Feature": "DocumentObjectType",
            "PartDesign::Pad": "DocumentObjectType",
            "PartGui::ViewProviderPart": "ViewProviderType",
            "PartGui::ViewProviderPython": "ViewProviderType",
            "App::PropertyLength": "PropertyType",
            "App::PropertyDistance": "PropertyType",
            "App::PropertyString": "PropertyType",
        },
        parents={"Part::Feature": ["App::DocumentObject"], "PartDesign::Pad": ["Part::Feature"]},
        type_files={
            "PartDesign::Pad": "src/Mod/PartDesign/App/FeaturePad.cpp",
            "Part::Feature": "src/Mod/Part/App/PartFeature.h",
        },
        vp_functions=[
            Span("Part::Feature::getViewProviderName", "src/Mod/Part/App/PartFeature.h", 2, 2)
        ],
        constructors={
            "PartDesign::Pad": [
                Span("PartDesign::Pad::Pad", "src/Mod/PartDesign/App/FeaturePad.cpp", 1, 5)
            ]
        },
        class_usr={"PartDesignGui::Workbench": "c:wb"},
        type_usr={"Part::FeaturePython": "t:fp", "Part::Part2DObjectPython": "t:p2d"},
        fields={
            "PartDesign::Pad": {"Length": "App::PropertyLength"},
            "Part::Feature": {"Placement": "App::PropertyString"},
        },
        pyclass_ids={
            "Mod.PartDesign.InitGui.PartDesignWorkbench",
            "Mod.Draft.draftobjects.rectangle.Rectangle",
            "Mod.Draft.draftobjects.rectangle.DraftObject",
        },
        pymodule_files=["src/Mod/PartDesign/InitGui.py", "src/Mod/Draft/draftobjects/rectangle.py"],
    )


def scan():
    return build_scan(graph_inputs(), SOURCES.get, list(SOURCES))


def test_python_bases_become_types_of_the_parents_kind():
    r = scan()
    new = {p["type_name"]: (label, p) for label, p in r.new_types}
    label, props = new["Part::FeaturePython"]
    assert label == "DocumentObjectType" and props["python_base"] is True
    assert ("DocumentObjectType", "Part::FeaturePython", "Part::Feature") in r.derives
    assert ("DocumentObjectType", "Part::FeaturePython", "Symbol", "t:fp") in r.implemented_by


def test_view_providers_explicit_specialised_and_inherited():
    vp = {(o, v, inh) for o, v, inh, _ in scan().view_providers}
    assert ("Part::Feature", "PartGui::ViewProviderPart", False) in vp
    assert ("Part::FeaturePython", "PartGui::ViewProviderPython", False) in vp
    assert ("PartDesign::Pad", "PartGui::ViewProviderPart", True) in vp  # inherited
    assert ("Part::Part2DObjectPython", "PartGui::ViewProviderPart", True) in vp
    assert not any(o == "App::DocumentObject" for o, *_ in vp)  # no override anywhere above


def test_property_docs_from_constructor():
    assert ("DocumentObjectType", "PartDesign::Pad", "Length", "Pad", "Pad length") in (
        scan().property_docs
    )


def test_python_feature_types_properties_and_based_on():
    r = scan()
    rect = "Mod.Draft.draftobjects.rectangle.Rectangle"
    assert ("DocumentObjectType", {"type_name": rect, "origin": "python", "source": "scan"}) in (
        r.new_types
    )
    assert ("DocumentObjectType", rect, "Mod.Draft.draftobjects.rectangle.DraftObject") in r.derives
    assert (rect, "Part::Part2DObjectPython") in r.based_on
    assert any(o == rect and n == "Length" for o, n, *_ in r.py_properties)


def test_workbenches_gui_class_and_provided_types():
    r = scan()
    names = {w["name"]: w for w in r.workbenches}
    assert names["PartDesignWorkbench"]["module"] == "Mod/PartDesign"
    assert ("PartDesignWorkbench", "c:wb") in r.gui_class
    assert not any(w == "DraftWorkbench" for w, _ in r.gui_class)  # Gui::PythonWorkbench
    assert ("PartDesignWorkbench", "PartDesign::Pad") in r.provides
    assert (
        "Workbench",
        "PartDesignWorkbench",
        "PyClass",
        "Mod.PartDesign.InitGui.PartDesignWorkbench",
    ) in r.implemented_by


def test_workbenches_only_from_init_gui_and_names_unique():
    g = graph_inputs()
    example = "src/Tools/embedded/PySide/mainwindow.py"
    copy = "src/Mod/Other/InitGui.py"
    g.pymodule_files += [example, copy]
    sources = dict(SOURCES) | {
        example: "class BlankWorkbench(Workbench):\n    pass\nGui.addWorkbench(BlankWorkbench())",
        copy: INIT_GUI,  # registers PartDesignWorkbench again
    }
    r = build_scan(g, sources.get, list(SOURCES))
    names = [w["name"] for w in r.workbenches]
    assert "BlankWorkbench" not in names
    assert names.count("PartDesignWorkbench") == 1
    assert r.unmatched["duplicate workbench name"] == 2  # PartDesign + Draft again


def test_old_escape_sequences_do_not_warn():
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        scan_module('x = "\\K"\nclass A:\n    pass\n', "src/Mod/R/k.py")


def test_constructor_registering_an_inherited_field_gets_its_own_declaration():
    r = scan()
    assert ("DocumentObjectType", "PartDesign::Pad", "Length", "Pad", "Pad length") in (
        r.property_docs
    )
    assert (
        "DocumentObjectType",
        "PartDesign::Pad",
        "Placement",
        "App::PropertyString",
        "Base",
        "Pad placement",
        "Part::Feature",
    ) in r.registered
    assert r.unmatched["property macro without a field"] == 1  # Ghost


def test_a_test_case_that_adds_properties_is_no_feature_type():
    source = """
class Cases(unittest.TestCase):
    def test_it(self):
        self.obj.addProperty("App::PropertyInt", "Count", "Base", "")

class PostCases(PathTestUtils.PathTestBase):
    def test_it(self):
        self.obj.addProperty("App::PropertyInt", "Count", "Base", "")

class Feature:
    def __init__(self, obj):
        obj.addProperty("App::PropertyInt", "Count", "Base", "")
"""
    out = scan_module(source, "src/Mod/Test/TestDocument.py")
    assert set(out.proxies) == {"Mod.Test.TestDocument.Feature"}
    assert {p.owner for p in out.properties} == {"Mod.Test.TestDocument.Feature"}
