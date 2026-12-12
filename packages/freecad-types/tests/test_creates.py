"""Objects created by type name: what is read in C++ and Python, and who it is credited to."""

from codegraph_freecad_types.creates import cpp_creations, py_creations
from codegraph_freecad_types.scan import GraphInputs, build_scan

CPP = r"""
// doc->addObject("Part::Commented");
/* several
   doc->addObject("Part::Commented"); */
void Part::make(App::Document* doc) {
    char quote = '"';  // a quote in a character does not open a string
    auto* a = doc->addObject("Part::Box", "Box");
    auto* b = doc->addObject<Sphere>("Ball");
    doCommand(Doc, "App.ActiveDocument.addObject('Part::Cone','%s')", name);
    doCommand(Doc, "App.ActiveDocument.addObject(\"Part::Torus\",\"%s\") // not a comment");
    doCommand(Doc, "App.ActiveDocument.addObject('%s','x')", type);
    group->addObject(object);
}
"""


def test_cpp_literal_template_and_command():
    assert [(c.type, c.how, c.line) for c in cpp_creations(CPP)] == [
        ("Part::Box", "literal", 7),
        ("Sphere", "template", 8),
        ("Part::Cone", "command", 9),
        ("Part::Torus", "command", 10),
    ]
    assert cpp_creations(CPP)[0].col == CPP.splitlines()[6].index("addObject") + 1


def test_python_in_a_raw_string_is_a_command():
    code = (
        'void f() {\n    run(R"PY(\npart = doc.addObject("Part::Box", "B")\n'
        "doc.addObject('Part::Cone')\n)PY\");\n"
        '    doc->addObject("Part::Cut");\n    run(R"(doc.addObject("Part::Fuse"))");\n}\n'
    )
    assert [(c.type, c.how, c.line) for c in cpp_creations(code)] == [
        ("Part::Box", "command", 3),
        ("Part::Cone", "command", 4),
        ("Part::Cut", "literal", 6),
        ("Part::Fuse", "command", 7),
    ]


PY = '''
def make(doc):
    """Example: make(doc) runs doc.addObject("Part::Documented")."""
    box = doc.addObject("Part::Box", "Box")
    body.newObject(type="PartDesign::Pad")
    (doc.
        addObject("Part::Cut"))
    Gui.doCommand("App.ActiveDocument.addObject(\\"Part::Cone\\")")
    group.addObject(box)
    doc.addObject(kind, "x")
    doc.getObject("Part::Box")
'''


def test_python_calls_and_commands_but_not_docstrings():
    assert [(c.type, c.how, c.line) for c in py_creations(PY)] == [
        ("Part::Box", "literal", 4),
        ("PartDesign::Pad", "literal", 5),
        ("Part::Cut", "literal", 7),
        ("Part::Cone", "command", 8),
    ]


def test_a_command_built_in_a_variable_counts_but_code_put_out_of_use_does_not():
    source = """def run():
    cmd = "App.ActiveDocument."
    cmd += 'addObject("Part::Circle", "Circle")'
    Gui.doCommandGui(cmd)
    '''
    doc.addObject("Part::Line")
    '''
"""
    assert [(c.type, c.how, c.line) for c in py_creations(source)] == [
        ("Part::Circle", "command", 3)
    ]


def scan(files, functions, types, modules=None):
    g = GraphInputs(
        {t: "DocumentObjectType" for t in types}, {}, {}, [], {}, {}, {}, set(),
        [f for f in files if f.endswith(".py")], {}, functions, modules or {},
    )  # fmt: skip
    return build_scan(g, files.get, (f for f in files if f.endswith(".cpp")))


def test_the_innermost_function_creates_and_short_names_are_resolved():
    types = ["Part::Box", "Part::Sphere", "Part::Cone"]
    r = scan({"a.cpp": CPP}, {"a.cpp": [(5, 13, "u:make", "Part::make")]}, types)
    assert {(u, t, how) for u, t, how in r.creates} == {
        ("u:make", "Part::Box", "literal"),
        ("u:make", "Part::Sphere", "template"),
        ("u:make", "Part::Cone", "command"),
    }
    assert list(r.unknown_types) == ["Part::Torus"]


def test_using_namespace_gives_the_type_its_name():
    code = "using namespace Part;\nvoid f() {\n    doc->addObject<Box>();\n}\n"
    r = scan({"a.cpp": code}, {"a.cpp": [(2, 4, "u:f", "f")]}, ["Part::Box"])
    assert list(r.creates) == [("u:f", "Part::Box", "template")]


def test_nested_functions_modules_and_repeats():
    source = """
doc.addObject("Part::Box")
def outer():
    def inner():
        doc.addObject("Part::Box")
        doc.addObject("Part::Box")
    inner()
"""
    spans = [(3, 7, "u:outer", "m.outer"), (4, 6, "u:inner", "m.outer.inner")]
    r = scan({"m.py": source}, {"m.py": spans}, ["Part::Box"], {"m.py": "u:m"})
    assert r.creates == {
        ("u:m", "Part::Box", "literal"): ["m.py:2:5"],
        ("u:inner", "Part::Box", "literal"): ["m.py:5:13", "m.py:6:13"],
    }


def test_a_place_outside_any_function_is_listed():
    code = 'const char* script = R"(doc.addObject("Part::Box"))";\n'
    r = scan({"a.cpp": code}, {}, ["Part::Box"])
    assert not r.creates
    assert r.outside == [("Part::Box", "a.cpp:1:29")]
