"""C++ control flow from libclang cursors (schema 0.7), on small sources parsed with the real
libclang. Skipped where libclang 21 is not installed."""

from __future__ import annotations

from pathlib import Path

import pytest

ci = pytest.importorskip("clang.cindex")
from codegraph_extract_cpp import flow  # noqa: E402
from codegraph_extract_cpp.toolchain import Toolchain  # noqa: E402

LIB = Toolchain.libclang_path


def _fn(tmp_path: Path, src: str, name: str):
    if not LIB.exists():
        pytest.skip("libclang 21 not installed")
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(LIB))
    f = tmp_path / "f.cpp"
    f.write_text(src)
    tu = ci.Index.create().parse(str(f), args=["-std=c++17"])
    for c in tu.cursor.walk_preorder():
        if c.spelling == name and c.is_definition() and c.location.file.name == str(f):
            return flow.build(c)
    raise AssertionError(name)


def edges(f):
    return {(a, b, k) for a, b, k in f.edges}


def test_if_else_guard_and_return(tmp_path):
    f, p = _fn(
        tmp_path,
        """
int f(int a, int* q) {
  if (!q) return 0;
  int x = 1;
  if (a > 1) { x = 2; } else { x = 3; }
  if (a) x++;
  return x;
}
""",
        "f",
    )
    assert ("body.0", "body.0.then.0", "true") in edges(f)
    # int x = 1 and the next test share a block, keyed by its first statement
    assert ("body.1", "body.2.then.0", "true") in edges(f)
    assert ("body.1", "body.2.else.0", "false") in edges(f)
    assert ("body.3", "body.4", "false") in edges(f)  # no else: the test falls on
    assert not p["body.1"]["every_path"]  # the guard's return skips it
    assert p["body.1"]["every_valid_path"]  # an argument check is not a path
    assert ("body.0.then.0", "exit", "guard") in edges(f)
    assert p["body.4"]["every_path"] is False
    assert "body.1" in p["body.4"]["doms"]


def test_loops_switch_and_try(tmp_path):
    f, p = _fn(
        tmp_path,
        """
int g(int a) {
  for (int i = 0; i < 3; ++i) { if (i) continue; a += i; }
  for (;;) { if (a) break; }
  while (a > 0) --a;
  do { a++; } while (a < 5);
  switch (a) { case 1: case 2: a = 0; break; case 3: a = 1; default: a = 2; }
  try { if (a) throw 1; a = 7; } catch (int e) { a = e; }
  return a;
}
""",
        "g",
    )
    e = edges(f)
    assert ("body.0", "body.0.body.0", "true") in e and ("body.0", "body.1", "false") in e
    assert ("body.0.body.0.then.0", "body.0", "continue") in e
    assert not any(a == "body.1" and k == "false" for a, _, k in e)  # for (;;): no test
    assert any(k == "break" and b == "body.2" for _, b, k in e)
    assert ("body.3.test", "body.3.body.start", "back") in e  # do ... while
    cases = {b for a, b, k in e if a == "body.4" and k == "case"}
    assert cases == {"body.4.case.0", "body.4.case.2", "body.4.case.3"}
    assert ("body.4.case.2.0", "body.4.case.3", "fall") in e  # case 3 falls into default
    assert not any(a == "body.4" and k == "nomatch" for a, _, k in e)  # has a default
    assert ("body.5.body.0.then.0", "body.5.handlers.0", "raise") in e
    assert p["body.6"]["every_path"]


def test_loader_places_calls_and_writes_in_blocks(tmp_path):
    """Extractor records -> loader: blocks of the function, INTO the callee, WRITES by block."""
    import json

    from codegraph_extract_cpp.extract import TuExtractor
    from codegraph_store.model import Graph, read_cpp

    if not LIB.exists():
        pytest.skip("libclang 21 not installed")
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(LIB))

    class Tc:
        def is_project_file(self, path):
            return path.startswith(str(tmp_path))

        def rel(self, path):
            return path.removeprefix(str(tmp_path) + "/")

        def module_of(self, rel):
            return "."

        def base_args(self, lang="c++"):
            return []

    src = tmp_path / "src" / "a.cpp"
    src.parent.mkdir()
    src.write_text(
        "struct D { int n; void touch() { n = 1; }\n"
        "  void run(bool c) {\n"
        "    if (c) {\n"
        "      touch();\n"
        "    }\n"
        "    n += 2;\n"
        "  }\n"
        "};\n"
        "void use(D& d) { d.run(true); }\n"
    )
    run = tmp_path / "run"
    (run / "tus").mkdir(parents=True)
    ex = TuExtractor(Tc(), ci.Index.create(), [], flow_paths=("src/",))
    ex.run({"file": str(src), "args": ["-std=c++17"]}, run / "tus" / "a.jsonl")
    recs = [json.loads(x) for x in (run / "tus" / "a.jsonl").read_text().splitlines()]
    assert any(r["t"] == "cppblock" for r in recs)
    g = Graph()
    read_cpp(g, run)
    run_usr = next(u for u, s in g.symbols.items() if s["name"] == "run")
    touch_usr = next(u for u, s in g.symbols.items() if s["name"] == "touch")
    into = {(r["a"].removeprefix(run_usr + "#"), r["b"]) for r in g.rels["INTO"]}
    assert ("body.0.then.0", f"{touch_usr}#entry") in into
    writes = {r["a"].removeprefix(run_usr + "#"): r["ops"] for r in g.rels["CPP_FLOW_WRITES"]}
    assert writes.get("body.1") == ["compound"]
    assert g.blocks[f"{run_usr}#body.1"]["every_path"]


def test_python_api_null_return_is_a_raise(tmp_path):
    f, p = _fn(
        tmp_path,
        """
struct PyObject;
PyObject* parse(PyObject*);
void touch();
PyObject* m(PyObject* args) {
  PyObject* r = parse(args);
  if (!r) { return nullptr; }
  touch();
  return r;
}
""",
        "m",
    )
    assert ("body.1.then.0", "exit", "raise") in edges(f)
    assert p["body.2"]["every_path"] and p["body.2"]["every_valid_path"]
    assert not p["body.2"]["every_exit"]


INIT = """
struct Ui { Ui(int); };
namespace ns { struct Base { Base(int); }; }
struct D : ns::Base {
  D(int n);
  D();
  template <class T> D(T t, int n) : ns::Base(n), m(n) { m = 2; }
  int m; Ui* ui; int plain = 3;
};
D::D(int n)
  : ns::Base(n)
  , m(n)
  , ui(new Ui(n))
{
  if (n) { m = 1; }
}
D::D() : D(0) {}
struct E { E(int = 1); int m; };
E::E(int) { m = 1; }
template <class T> struct F { T a; F(T t) : a(t) { a = t; } };
template <class T> auto g(T t) -> decltype(t) { return t; }
"""


def _all(tmp_path: Path, src: str) -> list:
    if not LIB.exists():
        pytest.skip("libclang 21 not installed")
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(LIB))
    f = tmp_path / "f.cpp"
    f.write_text(src)
    tu = ci.Index.create().parse(str(f), args=["-std=c++17"])
    assert not [d for d in tu.diagnostics if d.severity >= ci.Diagnostic.Error]
    found = [c for c in tu.cursor.walk_preorder() if c.kind.is_declaration() and c.is_definition()]
    return [(c, flow.build(c)) for c in found if flow.build(c)]


def test_initializer_list_is_a_block_before_the_body(tmp_path):
    fns = {(c.spelling, c.location.line): x for c, x in _all(tmp_path, INIT)}
    f, p = fns[("D", 10)]
    b = f.blocks["init"]
    assert (b.kind, b.line, b.end, b.stmts) == ("code", 11, 13, 3)
    assert {("entry", "init", "fall"), ("init", "body.0", "fall")} <= edges(f)
    assert p["init"]["every_path"] and "init" in p["body.0.then.0"]["doms"]
    f, _ = fns[("D", 17)]  # delegates, with an empty body
    assert {("entry", "init", "fall"), ("init", "exit", "fall")} == edges(f)
    assert f.blocks["init"].stmts == 1


def test_initializer_list_of_templates_and_what_is_not_one(tmp_path):
    fns = {c.spelling.split("<")[0] + str(c.location.line): x[0] for c, x in _all(tmp_path, INIT)}
    assert fns["D7"].blocks["init"].stmts == 2
    assert fns["F20"].blocks["init"].stmts == 1
    assert "init" not in fns["E19"].blocks
    assert "init" not in fns["g21"].blocks  # a trailing return type is not an initializer
