"""cg-tests-for: the search, the run commands and the diff reading, without a database."""

from codegraph_store.tests_for import (
    Found,
    Node,
    Step,
    changed_lines,
    commands,
    gtest_filter,
    py_target,
    search,
)


def n(name, test=False, py=False, q=None):
    return Node(q or name, name, q or name, "x", test, py)


def walk(start, edges, **kw):
    return search(start, lambda nodes: {x.uid: edges.get(x.uid, []) for x in nodes}, **kw)


def test_a_busy_function_on_the_way_costs_more_than_a_quiet_one():
    near = n("TestBody", True, q="near")
    far = n("TestBody", True, q="far")
    edges = {
        "f": [Step(n("quiet")), Step(n("busy"))],
        "quiet": [Step(near)],
        "busy": [Step(far), *(Step(n(f"c{i}")) for i in range(63))],
    }
    found = walk(n("f"), edges)
    assert [f.test for f in found] == ["near", "far"]
    assert found[0].cost == 2.5 and found[1].cost == 5.5
    assert found[0].path == ["near", "quiet", "f"] and found[0].trust == "sure"


def test_the_cheapest_path_wins_whatever_order_it_is_found_in():
    t = n("test_x", True, True)
    edges = {
        "f": [Step(t, "pattern", "App.X.f", 8), Step(n("g"))],
        "g": [Step(t)],
    }
    (found,) = walk(n("f"), edges)
    assert found.path == ["test_x", "g", "f"] and found.trust == "sure"


def test_an_override_calling_its_base_does_not_reach_another_override():
    base = n("execute", q="Feature::execute")
    other = n("execute", q="Mirror::execute")
    edges = {
        "Box::execute": [Step(base, "virtual")],
        "Feature::execute": [Step(other), Step(n("recompute"))],
        "Mirror::execute": [Step(n("TestBody", True, q="wrong"))],
        "recompute": [Step(n("TestBody", True, q="right"))],
    }
    found = walk(n("execute", q="Box::execute"), edges)
    assert [f.test for f in found] == ["right"] and found[0].trust == "likely"


def test_creating_the_class_reaches_its_virtual_method():
    base, other = n("execute", q="Feature::execute"), n("TestBody", True, q="other")
    edges = {
        "Box::execute": [
            Step(n("SetUp", True, q="T::SetUp"), "creates", "Part::Box"),
            Step(base, "virtual"),
        ],
        "Feature::execute": [Step(other, "creates", "Part::Feature")],
    }
    (found,) = walk(n("execute", q="Box::execute"), edges)
    assert found.fixture and found.path == ["T::SetUp", "[Part::Box]", "Box::execute"]
    assert found.steps == 1


def test_helpers_in_test_code_are_passed_through():
    helper = n("make", True, q="T::make")
    edges = {"f": [Step(helper)], "T::make": [Step(n("TestBody", True, q="T_a_Test::TestBody"))]}
    assert [f.test for f in walk(n("f"), edges)] == ["T_a_Test::TestBody"]


def test_cycles_and_limits_end():
    edges = {"f": [Step(n("g"))], "g": [Step(n("f")), Step(n("TestBody", True, q="t"))]}
    assert len(walk(n("f"), edges)) == 1
    assert walk(n("f"), edges, max_cost=1.5) == []


def test_run_commands():
    assert gtest_filter("ns::Shape_cut_Test::TestBody") == "Shape?cut:*/Shape?cut/*"
    assert gtest_filter("Shape::SetUp") == "Shape.*:*/Shape.*"
    assert py_target("Mod.Part.parttests.BRep.BRepTests.testX") == "parttests.BRep.BRepTests.testX"
    assert py_target("Mod.Test.TestDocument.Cases.setUp") == "TestDocument.Cases"
    a = Found("S_a_Test::TestBody", 1, 1, "sure", False, "tests/src/Mod/Part/App/x.cpp", [])
    b = Found("S_b_Test::TestBody", 1, 1, "sure", False, "tests/src/App/y.cpp", [])
    c = Found("Mod.Part.T.C.test_x", 1, 1, "sure", False, "src/Mod/Part/T.py", [])
    assert commands([a, b, c, c], "b") == [
        "b/tests/App_tests_run --gtest_filter='S?b:*/S?b/*'",
        "b/tests/Part_tests_run --gtest_filter='S?a:*/S?a/*'",
        "b/bin/FreeCADCmd -t T.C.test_x",
    ]


def test_changed_lines_are_the_old_sides():
    diff = """--- a/src/x.cpp
+++ b/src/x.cpp
@@ -10,2 +10,3 @@ void f()
@@ -40 +41 @@
@@ -50,0 +52,4 @@
--- /dev/null
+++ b/src/new.cpp
@@ -0,0 +1,9 @@
"""
    assert changed_lines(diff) == {"src/x.cpp": [(10, 11), (40, 40), (50, 50)]}
