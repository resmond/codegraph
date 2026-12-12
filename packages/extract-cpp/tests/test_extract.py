"""The C++ extractor's schema 0.5 records (refs, callarg, init) on small sources parsed with the
real libclang. Skipped where libclang 21 is not installed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ci = pytest.importorskip("clang.cindex")
from codegraph_extract_cpp.extract import TuExtractor  # noqa: E402
from codegraph_extract_cpp.toolchain import Toolchain  # noqa: E402

LIB = Toolchain.libclang_path


class _Tc:
    """Just what TuExtractor needs from a Toolchain: every file under ``root`` is project code."""

    def __init__(self, root: Path) -> None:
        self.root = str(root)

    def is_project_file(self, path: str) -> bool:
        return path.startswith(self.root)

    def rel(self, path: str) -> str:
        return path.removeprefix(self.root + "/")

    def module_of(self, rel: str) -> str:
        return "."

    def base_args(self, lang: str = "c++") -> list[str]:
        return []


def _run(tmp_path: Path, name: str, src: str) -> list[dict]:
    if not LIB.exists():
        pytest.skip("libclang 21 not installed")
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(LIB))
    f = tmp_path / name
    f.write_text(src)
    ex = TuExtractor(_Tc(tmp_path), ci.Index.create(), [])
    out = tmp_path / "out.jsonl"
    ex.run({"file": str(f), "args": ["-std=c++17"] if name.endswith(".cpp") else []}, out)
    return [json.loads(line) for line in out.read_text().splitlines()]


C_TABLE = """
typedef struct { const char *name; void *meth; int flags; const char *doc; } MethodDef;
typedef struct { int pos; } Inner;
typedef struct { Inner task; } Status;
typedef struct { const char *name; int type; unsigned long offset; } MemberDef;
static void *has_var(void *a) { return a; }
static MethodDef methods[] = {
    {"hasvariable", (void *)has_var, 1, "doc\\ntext"},
    {0, 0, 0, 0},
};
static MemberDef members[] = {
    {"pos", 1, __builtin_offsetof(Status, task.pos)},
};
"""


def test_c_initialiser_tables(tmp_path):
    recs = _run(tmp_path, "mod.c", C_TABLE)
    inits = {r["var"].rsplit("@", 1)[-1]: r for r in recs if r["t"] == "init"}
    m = inits["methods"]
    assert m["type"] == "MethodDef[2]" and m["line"] == 7
    name, fn, flags, doc = m["rows"][0]
    assert name == {"s": "hasvariable"} and doc == {"s": "doc\ntext"} and flags is None
    assert fn["name"] == "has_var"
    field = inits["members"]["rows"][0][2]
    assert field["path"] == "task.pos" and field["field"].endswith("@FI@pos")
    refs = [r for r in recs if r["t"] == "edge" and r["k"] == "refs"]
    assert [(r["src"].rsplit("@", 1)[-1], r["dst_name"]) for r in refs] == [("methods", "has_var")]


CPP_CALLS = """
namespace App { enum class ObjectStatus { Touch, Freeze }; }
struct Bits { void set(App::ObjectStatus) {} };
struct Module {
    Bits bits;
    int makeBox(int) { return 0; }
    void add(const char *name, int (Module::*m)(int), const char *doc) {}
    Module() {
        add("makeBox", &Module::makeBox, "Make a box");
        bits.set(App::ObjectStatus::Touch);
        makeBox(1);
    }
};
"""


def test_cpp_refs_and_call_arguments(tmp_path):
    recs = _run(tmp_path, "m.cpp", CPP_CALLS)
    refs = [r for r in recs if r["t"] == "edge" and r["k"] == "refs"]
    # &Module::makeBox is a reference; the direct call makeBox(1) is not
    assert [r["dst_name"] for r in refs] == ["Module::makeBox"]
    assert refs[0]["sites"] == ["m.cpp:9:33"]  # the name in &Module::makeBox
    calls = [r for r in recs if r["t"] == "callarg"]
    args = {r["callee"].split("@F@")[-1].split("#")[0]: r["args"] for r in calls}
    assert args["add"][0] == {"s": "makeBox"} and args["add"][1]["name"] == "Module::makeBox"
    assert args["set"] == [{"enum": "App::ObjectStatus::Touch"}]
    assert "makeBox" not in args  # an integer argument is not a key


def test_compile_db_drops_internal_cc1_entries(tmp_path):
    from codegraph_extract_cpp.toolchain import load_compile_db

    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": "a.cc",
                    "arguments": ["clang++", "-c", "-I.", "a.cc"],
                },
                {
                    "directory": str(tmp_path),
                    "file": "a.cc",
                    "arguments": ["clang", "-cc1", "-triple", "x86_64", "-I.", "a.cc"],
                },
            ]
        )
    )

    class Db:
        compile_db = db

    (entry,) = load_compile_db(Db())
    assert entry["args"] == [f"-working-directory={tmp_path}", f"-I{tmp_path}"]


def test_relative_include_paths_reach_project_headers(tmp_path):
    """LinuxCNC compiles in src/ with -I../include: its headers are project code."""
    from codegraph_extract_cpp.toolchain import _absolute_paths, load_compile_db

    d = "/w/src"
    args = [
        "-I",
        "../include",
        "-Iemc",
        "-I/usr/x/..",
        "-isystem",
        "sys",
        "-include",
        "a.h",
        "-DI=..",
    ]
    assert _absolute_paths(args, d) == [
        "-I", "/w/include", "-I/w/src/emc", "-I/usr/x/..", "-isystem", "/w/src/sys",
        "-include", "/w/src/a.h", "-DI=..",
    ]  # fmt: skip

    if not LIB.exists():
        pytest.skip("libclang 21 not installed")
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(LIB))
    (tmp_path / "src").mkdir()
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "stat.hh").write_text("struct Stat { int paused; };\n")
    (tmp_path / "src" / "a.cc").write_text("#include <stat.hh>\nint f(Stat *s);\n")
    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path / "src"),
                    "file": "a.cc",
                    "arguments": ["clang++", "-c", "-I../include", "a.cc"],
                }
            ]
        )
    )

    class Db:
        compile_db = db

    (entry,) = load_compile_db(Db())
    out = tmp_path / "out.jsonl"
    TuExtractor(_Tc(tmp_path), ci.Index.create(), []).run(entry, out)
    recs = [json.loads(line) for line in out.read_text().splitlines()]
    (inc,) = [r for r in recs if r.get("k") == "includes"]
    assert (inc["dst"], inc["project"]) == ("include/stat.hh", True)
    assert any(r["t"] == "sym" and r["qname"] == "Stat::paused" for r in recs)


CPP_NAMES = """
namespace std { template <class T> struct allocator {};
  struct string { string(const char *s, const allocator<char> &a = allocator<char>()); }; }
struct Builtins { static void init(const std::string &name, void *m); };
struct Node { std::string name() const { return "cylinder"; } };
static void reg() {
    int local = 1;
    Builtins::init("cylinder", 0);
    Builtins::init(std::string("cube"), &local);
}
"""


def test_returned_strings_and_implicit_std_string(tmp_path):
    recs = _run(tmp_path, "n.cpp", CPP_NAMES)
    rets = [r for r in recs if r["t"] == "ret"]
    assert [(r["s"], r["site"]) for r in rets] == [("cylinder", "n.cpp:5:42")]
    inits = [r for r in recs if r["t"] == "callarg" and "@S@Builtins@F@init#" in r["callee"]]
    # the literal through std::string's converting constructor; an explicit std::string(...)
    # and a local variable are not values, so the second call has no record
    assert [r["args"] for r in inits] == [[{"s": "cylinder"}, None]]
    ctors = [
        r["site"] for r in recs if r["t"] == "callarg" and "@S@string@F@string#" in r["callee"]
    ]
    assert ctors == ["n.cpp:9:20"]  # the explicit one only; the implicit one is not a call


STATE = """
#include <vector>
int g_count = 0;
struct In { int x; };
struct Obj { void touch(); };
struct L {
  L() : n(0) {}
  int* p; std::vector<int> v; int n; In in; Obj* link; Obj held; static int s;
  void set(int* q) {
    p = q; n += 1; ++n; v = {}; v.push_back(*q); in.x = 2; this->n = 3;
    link->touch(); held.touch(); g_count++; s = 1;
    int k = n; (void)k; v[0] = 1; arr[1] = 2;
  }
  int peek() { return v[0]; }
  int arr[3];
  int get() const { return n + (int)v.size() + in.x + (link ? 1 : 0); }
};
"""


def test_field_writes_and_reads(tmp_path):
    recs = _run(tmp_path, "state.cpp", STATE)
    acc = {
        (r["k"], r["src"].split("@F@")[-1].split("#")[0], r["dst_name"]): r.get("ops")
        for r in recs
        if r["t"] == "edge" and r["k"] in ("writes", "reads")
    }
    w = {(f, d): ops for (k, f, d), ops in acc.items() if k == "writes"}
    r = {(f, d) for (k, f, d) in acc if k == "reads"}
    assert w[("set", "L::p")] == ["assign"]
    assert w[("set", "L::n")] == ["assign", "compound", "incdec"]
    assert w[("set", "L::v")] == ["assign", "call", "item"]  # operator=, push_back, v[0] =
    assert w[("set", "L::arr")] == ["item"]
    assert ("peek", "L::v") not in w and ("peek", "L::v") in r  # a non-const [] that only reads
    assert w[("set", "In::x")] == ["assign"] and w[("set", "L::in")] == ["part"]
    assert w[("set", "L::held")] == ["call"]  # a by-value field: touch() changes it
    assert ("set", "L::link") not in w and ("set", "L::link") in r  # through a pointer
    assert w[("set", "g_count")] == ["incdec"] and w[("set", "L::s")] == ["assign"]
    assert ("set", "L::n") in r  # int k = n
    assert any(f.startswith("L") and d == "L::n" and ops == ["init"] for (f, d), ops in w.items())
    assert not any(f == "get" for f, _ in w)  # a const method writes nothing here
    assert {("get", "L::n"), ("get", "L::v"), ("get", "In::x"), ("get", "L::link")} <= r
