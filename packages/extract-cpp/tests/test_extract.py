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
    assert entry["args"] == [f"-working-directory={tmp_path}", "-I."]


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
