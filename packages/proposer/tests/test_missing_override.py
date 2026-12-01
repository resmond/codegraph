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


# ---- class rule: once one member is marked override, clang wants all of them -----------------
from codegraph_proposer.missing_override import apply_class_rule  # noqa: E402


def class_header(macro: str) -> str:
    return "\n".join(
        [
            "class MaterialsExport Value: public Base::BaseClass",  # 1
            "{",  # 2
            f"    {macro};",  # 3  declares getTypeId (and more)
            "public:",  # 4
            "    virtual ~Value() = default;",  # 5  missing override
            "};",
        ]
    )


def mcand(name, line, file="src/Mod/Material/App/Value.h", locs=None):
    return Candidate(
        f"c:@N@Materials@S@Value@F@{name}#",
        f"Materials::Value::{name}",
        "CXX_METHOD",
        file,
        line,
        tuple(locs if locs is not None else (f"{file}:{line}",)),
        f"Base::BaseClass::{name}",
        "src/Base/BaseClass.h",
    )


def run_class_rule(macro, extra=()):
    files = {"src/Mod/Material/App/Value.h": class_header(macro)}
    cands = [mcand("~Value", 5), mcand("getTypeId", 3), *extra]
    judged = [(c, *judge(c, files.get, "src/Mod/Material/")) for c in cands]
    assert [v for _c, v, _d in judged][:2] == ["propose", "macro-generated"]
    return apply_class_rule(judged, files.get, "src/Mod/Material/")


def test_plain_typesystem_macro_gets_a_companion_proposal():
    out = run_class_rule("TYPESYSTEM_HEADER()")
    assert [v for _c, v, _d in out] == ["propose", "propose-macro"]
    macro = out[1][2]
    assert (
        macro["change"]["edit"]
        == "replace `TYPESYSTEM_HEADER(` with `TYPESYSTEM_HEADER_WITH_OVERRIDE(`"
    )
    assert macro["change"]["applies_with"] == [out[0][2]["id"]]
    assert macro["anchor"]["line"] == 3 and "Winconsistent-missing-override" in macro["rationale"]


def test_macro_already_with_override_needs_nothing():
    out = run_class_rule("TYPESYSTEM_HEADER_WITH_OVERRIDE()")
    assert [v for _c, v, _d in out] == ["propose", "macro-generated"]


def test_property_header_blocks_the_class():
    # PROPERTY_HEADER_WITH_OVERRIDE adds more than `override`: not switched automatically
    out = run_class_rule("PROPERTY_HEADER(Materials::Value)")
    assert [v for _c, v, _d in out] == ["class-inconsistent", "macro-generated"]
    assert out[0][2] is None


def test_unknown_macro_blocks_the_class():
    out = run_class_rule("SOME_PROJECT_HEADER()")
    assert out[0][1] == "class-inconsistent"


def test_one_macro_declaring_two_overrides_gives_one_proposal():
    out = run_class_rule("TYPESYSTEM_HEADER()", extra=[mcand("getClassName", 3)])
    assert [v for _c, v, _d in out] == ["propose", "propose-macro", "propose-macro"]
    assert sum(1 for _c, _v, d in out if d and d["change"]["tool"] == "manual") == 1


def test_class_without_proposals_is_left_alone():
    files = {"src/Mod/Material/App/Value.h": class_header("PROPERTY_HEADER(Materials::Value)")}
    c = mcand("getTypeId", 3)
    judged = [(c, *judge(c, files.get, "src/Mod/Material/"))]
    assert apply_class_rule(judged, files.get, "src/Mod/Material/") == judged


def test_q_object_does_not_block_the_class():
    # Q_OBJECT disables -Winconsistent-missing-override for its own declarations
    files = {"src/Mod/Material/App/Value.h": class_header("Q_OBJECT")}
    cands = [mcand("~Value", 5), mcand("metaObject", 3)]
    judged = [(c, *judge(c, files.get, "src/Mod/Material/")) for c in cands]
    out = apply_class_rule(judged, files.get, "src/Mod/Material/")
    assert [v for _c, v, _d in out] == ["propose", "macro-generated"]
