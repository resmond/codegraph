"""Project profiles (schema 0.4): FreeCAD's rules unchanged, the others' rules, run detection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from codegraph_schema import module_of
from codegraph_schema.projects import load_project, names
from codegraph_store.model import build_graph, run_project


def test_profiles_exist():
    assert {"freecad", "openscad", "nodegraphqt", "linuxcnc"} <= set(names())
    with pytest.raises(KeyError):
        load_project("nope")


@pytest.mark.parametrize(
    "rel",
    ["src/Mod/Part/App/X.cpp", "src/App/Doc.h", "build/release/src/Gui/ui_x.h", "tests/src/Y.cpp"],
)
def test_freecad_modules_as_before(rel):
    assert load_project("freecad").module_of(rel) == module_of(rel)


def test_freecad_project_files_as_before(tmp_path):
    p = load_project("freecad", tmp_path)
    r = str(tmp_path)
    assert p.is_project_file(f"{r}/src/App/Document.cpp")
    assert not p.is_project_file(f"{r}/src/3rdParty/coin/x.h")
    assert p.is_project_file(f"{r}/tests/src/App/t.cpp")
    assert not p.is_project_file(f"{r}/tests/lib/3rdParty/gtest.h")
    assert p.is_project_file(f"{r}/build/release/src/Gui/ui_Dlg.h")
    assert not p.is_project_file("/usr/include/stdio.h")
    assert p.skip_tu(f"{r}/build/release/src/Gui/moc_Action.cpp")
    assert p.skip_tu(f"{r}/build/release/x/mocs_compilation.cpp")
    assert p.skip_tu(f"{r}/src/3rdParty/x.cpp")
    assert not p.skip_tu(f"{r}/src/App/Document.cpp")
    assert p.rel(f"{r}/build/release/src/Gui/autogen/include/../../../../../../src/Gui/A.h") == (
        "src/Gui/A.h"
    )


def test_openscad_rules(tmp_path):
    p = load_project("openscad", tmp_path)
    r = str(tmp_path)
    assert p.is_project_file(f"{r}/src/core/node.cc")
    assert not p.is_project_file(f"{r}/submodules/manifold/src/x.cpp")
    assert p.is_project_file(f"{r}/build/release/objects/parser.cxx")
    assert p.skip_tu(f"{r}/submodules/Clipper2/CPP/x.cpp")
    assert p.module_of("src/core/node.cc") == "src/core"
    assert p.module_of("src/openscad.cc") == "src"
    assert p.module_of("build/release/objects/parser.cxx") == "build"
    assert str(p.compiler) == "/usr/bin/clang++-21"


def test_linuxcnc_rules(tmp_path):
    p = load_project("linuxcnc", tmp_path)
    r = str(tmp_path)
    assert p.is_project_file(f"{r}/src/hal/hal_lib.c")
    assert p.is_project_file(f"{r}/src/objects/hal/components/and2.c")  # halcompile output
    assert p.is_project_file(f"{r}/include/rtapi.h")
    assert not p.is_project_file("/usr/include/stdio.h")
    assert p.module_of("src/emc/task/emctaskmain.cc") == "src/emc/task"
    assert p.module_of("src/hal/hal_lib.c") == "src/hal"  # not "build": objects stay in src/
    assert p.module_of("lib/python/qtvcp/core.py") == "lib/python/qtvcp"
    assert p.python_strip_prefix == "lib/python/" and p.sync["branch"] == "master"
    assert str(p.compiler) == "/usr/bin/clang++-21"
    assert p.is_generated("src/objects/hal/components/and2.c")
    assert not p.is_generated("src/hal/components/and2.comp")
    assert not p.is_generated("src/hal/hal_lib.c")


def test_generated_and_lang_in_the_loader(tmp_path):
    run = tmp_path / "run"
    (run / "tus").mkdir(parents=True)
    _write(
        run / "runs.jsonl",
        {"t": "run", "tool": "extract-cpp", "project": "linuxcnc", "rev": "x"},
    )
    _write(
        run / "tus" / "a.jsonl",
        {"t": "tu", "file": "src/objects/hal/components/and2.c", "errors": 0, "parse_s": 0.1},
        {
            "t": "edge",
            "k": "includes",
            "src": "src/emc/task/task.cc",
            "dst": "src/emc/nml_intf/emc.hh",
            "line": 1,
            "project": True,
        },
    )
    g = build_graph(run)
    assert g.files["src/objects/hal/components/and2.c"]["generated"] is True
    assert g.files["src/emc/task/task.cc"]["generated"] is False
    assert g.files["src/emc/nml_intf/emc.hh"]["lang"] == "cpp"


def test_freecad_and_openscad_generated_as_before():
    assert load_project("freecad").is_generated("build/release/src/Gui/ui_x.h")
    assert not load_project("freecad").is_generated("src/App/Document.cpp")
    assert load_project("openscad").is_generated("build/release/objects/parser.cxx")


def test_nodegraphqt_has_no_cpp():
    p = load_project("nodegraphqt")
    assert p.cpp is None and p.python_strip_prefix == "" and p.sync["ref"] == "v0.6.44"
    assert p.module_of("NodeGraphQt/base/node.py") == "NodeGraphQt/base"


def _write(path: Path, *records: dict) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def test_run_project_from_records(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    _write(old / "runs.jsonl", {"t": "run", "freecad_rev": "abc"})
    assert run_project(old) == "freecad"  # before schema 0.4: FreeCAD's
    py = tmp_path / "py"
    py.mkdir()
    _write(py / "python.jsonl", {"t": "run", "project": "nodegraphqt", "rev": "v0.6.44"})
    assert run_project(py) == "nodegraphqt"
    g = build_graph(py)
    assert (g.project.name, g.run["rev"], g.run["project"]) == (
        "nodegraphqt",
        "v0.6.44",
        "nodegraphqt",
    )
    mixed = tmp_path / "mixed"
    mixed.mkdir()
    _write(mixed / "runs.jsonl", {"t": "run", "project": "openscad"})
    _write(mixed / "git.jsonl", {"t": "run", "project": "freecad"})
    with pytest.raises(ValueError, match="several projects"):
        run_project(mixed)


# ---- checkout root: argument > $CODEGRAPH_<NAME>_ROOT > the stream's file > profile --------------
def test_checkout_root_resolution(monkeypatch, tmp_path):
    from codegraph_schema.projects import load_project, root_env

    monkeypatch.setenv("CODEGRAPH_STREAMS", str(tmp_path))
    monkeypatch.delenv("CODEGRAPH_OPENSCAD_ROOT", raising=False)
    cfg = tmp_path / "cadcam.toml"
    cfg.write_text('[stream]\nprofiles = "package"\n')
    default = load_project("openscad").root
    assert default.name == "openscad"  # profile default (~/src/openscad)

    cfg.write_text(
        '[stream]\nprofiles = "package"\n[projects.openscad]\nroot = "/data/checkouts/openscad"\n'
    )
    assert str(load_project("openscad").root) == "/data/checkouts/openscad"

    assert root_env("openscad") == "CODEGRAPH_OPENSCAD_ROOT"
    monkeypatch.setenv("CODEGRAPH_OPENSCAD_ROOT", "/env/openscad")
    assert str(load_project("openscad").root) == "/env/openscad"

    assert str(load_project("openscad", "/wt/openscad").root) == "/wt/openscad"
    assert load_project("freecad").root.name == "FreeCAD"  # other projects unaffected
