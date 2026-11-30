"""missing-override rules on header snippets shaped like FreeCAD's."""

from codegraph_proposer.missing_override import Candidate, classify, judge

HEADER = "\n".join(
    [
        "class SurfaceExport Cut: public Part::Spline",  # 1
        "{",  # 2
        "    PROPERTY_HEADER_WITH_OVERRIDE(Surface::Cut);",  # 3  macro-generated methods
        "public:",  # 4
        "    App::DocumentObjectExecReturn* execute(void);",  # 5  missing
        "    short mustExecute() const override;",  # 6  already marked
        "    const char* getViewProviderName() const final",  # 7  final, over two lines
        '    { return "SurfaceGui::ViewProviderCut"; }',  # 8
        "    void onChanged(const App::Property* prop)",  # 9  missing, over two lines
        "        ;",  # 10
        "};",
    ]
)
FILES = {"src/Mod/Surface/App/FeatureCut.h": HEADER}


def cand(name, line, file="src/Mod/Surface/App/FeatureCut.cpp", locs=None):
    locs = locs if locs is not None else (f"src/Mod/Surface/App/FeatureCut.h:{line}", f"{file}:40")
    return Candidate(
        f"c:@N@Surface@S@Cut@F@{name}#",
        f"Surface::Cut::{name}",
        "CXX_METHOD",
        file,
        40,
        tuple(locs),
        f"Part::Feature::{name}",
        "src/Mod/Part/App/PartFeature.h",
    )


def verdict(c):
    return judge(c, FILES.get, "src/Mod/Surface/")[0]


def test_classify_locations():
    assert classify("    PROPERTY_HEADER_WITH_OVERRIDE(Surface::Cut);", "getTypeId") == "macro"
    assert classify("DEF_STD_CMD_A(CmdSurfaceFilling)", "activated") == "macro"
    assert classify("void CmdSurfaceCut::activated(int iMsg)", "activated") == "definition"
    assert classify("Cut::~Cut()", "~Cut") == "definition"
    assert classify("    App::DocumentObjectExecReturn* execute(void);", "execute") == "declaration"


def test_missing_override_is_proposed_with_evidence():
    v, data = judge(cand("execute", 5), FILES.get, "src/Mod/Surface/")
    assert v == "propose"
    assert data["anchor"] == {
        "file": "src/Mod/Surface/App/FeatureCut.h",
        "line": 5,
        "snippet_sha": data["anchor"]["snippet_sha"],
    }
    assert data["declaration"] == "App::DocumentObjectExecReturn* execute(void)"
    assert "Part::Feature::execute" in data["rationale"]
    assert data["change"]["check"] == "modernize-use-override"
    assert data["status"] == "proposed" and data["id"].startswith("rp-missing-override-")


def test_declaration_spanning_lines_is_read_to_its_end():
    assert verdict(cand("onChanged", 9)) == "propose"
    assert verdict(cand("getViewProviderName", 7)) == "already-marked"  # 'final' on line 7


def test_skips():
    assert verdict(cand("mustExecute", 6)) == "already-marked"
    assert verdict(cand("getTypeId", 3)) == "macro-generated"
    outside = cand("execute", 5, locs=("src/Mod/Part/App/Other.h:5",))
    other = FILES | {"src/Mod/Part/App/Other.h": HEADER}
    assert judge(outside, other.get, "src/Mod/Surface/")[0] == "outside-module"
    assert verdict(cand("execute", 5, locs=("src/Mod/Surface/App/Missing.h:5",))) == "no-source"


# The two cases the first pilot run on Mod/Surface got wrong (all 14 proposals were false):
COMMAND_CPP = "\n".join(
    [
        "DEF_STD_CMD_A(CmdSurfaceFilling)",  # 1: macro declares activated/isActive
        "",
        "void CmdSurfaceFilling::activated(int iMsg)",  # 3: out-of-class definition
        "{ }",
        "class EdgeSelection: public Gui::SelectionFilterGate",  # 5: class local to the .cpp
        "{",
        "    bool allow(App::Document* d, App::DocumentObject* o, const char* s) override;",  # 7
        "};",
        "bool GeomFillSurface::EdgeSelection::allow(App::Document*, App::DocumentObject*, "
        "const char*)",  # 9: out-of-class definition
    ]
)


def cpp_only(qname, def_line, other_line):
    f = "src/Mod/Surface/Gui/Command.cpp"
    return Candidate(
        "c:" + qname,
        qname,
        "CXX_METHOD",
        f,
        def_line,
        (f"{f}:{other_line}", f"{f}:{def_line}"),
        "Gui::Command::x",
        "src/Gui/Command.h",
    )


def test_macro_declared_command_is_not_proposed_at_its_definition():
    files = {"src/Mod/Surface/Gui/Command.cpp": COMMAND_CPP}
    c = cpp_only("CmdSurfaceFilling::activated", 3, 1)
    assert judge(c, files.get, "src/Mod/Surface/")[0] == "macro-generated"


def test_class_local_to_a_cpp_uses_its_in_class_declaration():
    files = {"src/Mod/Surface/Gui/Command.cpp": COMMAND_CPP}
    c = cpp_only("SurfaceGui::GeomFillSurface::EdgeSelection::allow", 9, 7)
    assert judge(c, files.get, "src/Mod/Surface/")[0] == "already-marked"


def test_only_a_definition_known():
    files = {"src/Mod/Surface/Gui/Command.cpp": COMMAND_CPP}
    c = Candidate(
        "c:x",
        "CmdSurfaceFilling::activated",
        "CXX_METHOD",
        "src/Mod/Surface/Gui/Command.cpp",
        3,
        (),
        "b",
        None,
    )
    assert judge(c, files.get, "src/Mod/Surface/")[0] == "no-declaration"


def test_explicit_specialisation_split_over_lines_is_a_definition():
    # PartDesign: template<> on its own line, the qualified name on the next.
    lines = ["template<>", "const char* PartDesign::FeaturePython::getViewProviderName() const"]
    stmt = " ".join(lines)
    assert classify(lines[0], "getViewProviderName", stmt) == "definition"
    assert classify("template<> PyObject* X::getPyObject()", "getPyObject") == "definition"
