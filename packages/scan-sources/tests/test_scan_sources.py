"""scan-sources records: valid, rendered, and in agreement with the code and the profiles."""

from __future__ import annotations

import pytest
from codegraph_scan_sources import (
    RECORDS,
    SCHEMA,
    check,
    check_all,
    check_config,
    code_only,
    load,
    profile_comments,
    record_files,
)
from codegraph_scan_sources.render import render

FILES = record_files()


def test_there_are_records():
    assert (RECORDS / "libclang.config.yaml") in FILES
    assert (RECORDS / "libclang.output.yaml") in FILES
    assert (RECORDS / "python-ast.config.yaml") in FILES
    assert (RECORDS / "python-ast.output.yaml") in FILES
    assert (RECORDS / "git.config.yaml") in FILES
    assert (RECORDS / "git.output.yaml") in FILES
    assert (RECORDS / "compile-database.config.yaml") in FILES
    assert (RECORDS / "compile-database.output.yaml") in FILES
    assert (RECORDS / "streams" / "cadcam.yaml") in FILES


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_record_is_valid(path):
    from linkml.validator import validate

    doc = load(path)
    target = {"tool_config": "ToolConfig", "tool_output": "ToolOutput", "stream": "Stream"}[
        doc["kind"]
    ]
    report = validate(doc, str(SCHEMA), target)
    assert not report.results, [r.message for r in report.results][:10]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_markdown_is_current(path):
    md = path.with_suffix(".md")
    assert md.exists(), f"{md.name} missing: uv run cg-scan-sources render"
    assert md.read_text() == render(load(path), path.name), (
        f"{md.name} is stale: uv run cg-scan-sources render"
    )


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_record_agrees_with_code_and_profiles(path):
    assert check(load(path)) == []


def test_every_profile_is_one_of_the_streams_projects():
    assert [x for x in check_all() if x.startswith("profile ")] == []


def test_profile_comments_are_the_reasons_at_line_end():
    c = profile_comments("freecad")
    assert c["cpp.exclude"] == "vendored code inside them"
    assert "name" not in c  # no comment on that line


def test_libclang_output_lists_every_kind_the_bindings_offer():
    ci = pytest.importorskip("clang.cindex")
    doc = load(RECORDS / "libclang.output.yaml")
    groups = {g["id"]: {e["name"] for e in g["elements"]} for g in doc["groups"]}
    assert groups["cursor-kinds"] == {k.name for k in ci.CursorKind.get_all_kinds()}
    assert groups["type-kinds"] == {k.name for k in ci.TypeKind}


def test_python_ast_output_lists_every_class_and_helper_of_this_python():
    from codegraph_scan_sources.pyast import helpers, node_classes

    doc = load(RECORDS / "python-ast.output.yaml")
    groups = {g["id"]: {e["name"] for e in g["elements"]} for g in doc["groups"]}
    assert groups["node-classes"] == {c.__name__ for c in node_classes()}
    assert groups["helpers"] == set(helpers())


def test_rst_entries_give_each_name_of_a_directive_its_first_sentence():
    from codegraph_scan_sources.pyast import rst_entries

    rst = (
        ".. class:: Load()\n           Store()\n\n"
        "   Variable references, see :class:`Name`. More text.\n\n"
        ".. class:: Call(func, args, keywords)\n\n"
        "   A function call. ``func`` is the function, :ref:`see <calls>`.\n"
    )
    got = rst_entries(rst, "class")
    assert got["Load"] == got["Store"] == "Variable references, see Name."
    assert got["Call"] == "A function call."


def test_git_records_describe_the_installed_git():
    import shutil

    if not shutil.which("git"):
        pytest.skip("no git")
    from codegraph_scan_sources.gitlog import installed_version

    for name in ("git.config.yaml", "git.output.yaml"):
        assert load(RECORDS / name)["version"] == f"git {installed_version()}", (
            f"{name}: git was upgraded; refresh (scan-sources/README.md)"
        )


def test_commit_placeholders_are_read_from_the_page():
    from codegraph_scan_sources.gitlog import START, commit_placeholders

    adoc = (
        f"{START}\n+%H+:: commit hash\n+%aN+:: author name (respecting .mailmap, see\n"
        "\tlinkgit:git-shortlog[1])\n++%(describe++`[:<option>,...]`++)++::\n"
        "human-readable name, like linkgit:git-describe[1]; empty string.\n\n- Next section:\n"
        "+%Z+:: not this one\n"
    )
    assert commit_placeholders(adoc) == [
        ("%H", "Commit hash"),
        ("%aN", "Author name (respecting .mailmap, see git-shortlog)"),
        ("%(describe)", "Human-readable name, like git-describe; empty string."),
    ]


def test_check_stream_wants_a_build_for_every_c_and_cpp_project():
    from codegraph_scan_sources import check_stream

    doc = {"stream": "s", "projects": ["openscad", "nodegraphqt"], "builds": []}
    assert check_stream(doc) == ["stream s: openscad parses C or C++ but has no build"]
    doc["builds"] = [
        {"project": "openscad", "producer": "p", "recipe": "r"},
        {"project": "freecad", "producer": "p", "recipe": "r"},
    ]
    assert check_stream(doc) == ["stream s: build of freecad, which is not one of its projects"]


# ---- the checks themselves -------------------------------------------------------------


def test_code_only_drops_comments_and_docstrings_but_keeps_strings():
    src = '"""Uses tu.get_includes() in prose."""\nx = f(a)  # .get_includes\ny = "-nostdinc"\n'
    out = code_only(src)
    assert "get_includes" not in out
    assert '"-nostdinc"' in out
    assert out.count("\n") == src.count("\n")


def _doc(tmp_watch, status, token, **extra):
    return {
        "tool": "t",
        "watch": [tmp_watch],
        "groups": [
            {
                "id": "g",
                "options": [{"id": "o", "name": "o", "status": status, "token": token, **extra}],
            }
        ],
    }


def test_check_config_flags_tokens_that_disagree(tmp_path, monkeypatch):
    import codegraph_scan_sources as s

    monkeypatch.setattr(s, "REPO", tmp_path)
    (tmp_path / "w.py").write_text("tu = index.parse(f, options=FLAG_A)\n# FLAG_C in a comment\n")
    assert check_config(_doc("w.py", "chosen", "FLAG_A")) == []
    assert check_config(_doc("w.py", "chosen", "FLAG_B"))  # chosen but not set
    assert check_config(_doc("w.py", "unreviewed", "FLAG_A"))  # set but recorded as unset
    assert check_config(_doc("w.py", "unreviewed", "FLAG_C")) == []  # comment only
    assert check_config(_doc("w.py", "declined", "FLAG_B"))  # declined needs a reason
    assert check_config(_doc("w.py", "declined", "FLAG_B", reason="r")) == []


def test_check_config_wants_every_profile_key_listed(tmp_path, monkeypatch):
    import codegraph_scan_sources as s

    monkeypatch.setattr(s, "REPO", tmp_path)
    doc = {
        "tool": "t",
        "watch": [],
        "groups": [],
        "stream_keys": {"sections": ["cpp"], "keys": [{"key": "cpp.build", "meaning": "m"}]},
    }
    problems = check_config(doc)
    assert any("cpp.compiler" in p for p in problems)


# ---- lineage ---------------------------------------------------------------------------------


def test_lineage_writes_are_active_in_the_schema():
    import yaml
    from codegraph_scan_sources import FACTS
    from codegraph_scan_sources.lineage import WRITES_LABELS, WRITES_RELS

    doc = yaml.safe_load(FACTS.read_text())
    status = {}
    for d in list(doc["classes"].values()) + list(doc["slots"].values()):
        a = (d or {}).get("annotations") or {}
        for k in ("neo4j_label", "neo4j_rel"):
            if k in a:
                status[a[k]] = a.get("status", "active")
    for name in WRITES_LABELS | WRITES_RELS:
        assert status.get(name) == "active", name


def test_lineage_model_holds_together():
    from codegraph_scan_sources.lineage import model

    m = model()
    for key in ("tools", "elements", "options", "kinds", "builds"):
        ids = [r["id"] for r in m[key]]
        assert len(ids) == len(set(ids)), f"{key}: ids must be unique"
    kinds = {k["id"]: k for k in m["kinds"]}
    elements = {e["id"] for e in m["elements"]}
    for f in m["feeds"]:
        assert f["element"] in elements and f["kind"] in kinds
    tools = {t["id"] for t in m["tools"]}
    assert {e["tool"] for e in m["elements"]} <= tools
    assert all(set(ts) <= tools for ts in m["uses"].values())
    # A relationship name alone is not a kind: CALLS comes from two slots, told apart by its ends.
    calls = [k for k in m["kinds"] if k["neo4j"] == "CALLS"]
    assert len(calls) >= 2 and len({(k["domain"], k["range"]) for k in calls}) == len(calls)
    assert kinds["code:calls"]["fed"]


def test_lineage_holds_the_profiles_skips():
    """Each profile key that leaves code out of the parse is a build option of the run."""
    from codegraph_scan_sources import profile_value
    from codegraph_scan_sources.lineage import PROFILE_SKIPS, model

    builds = {b["id"]: b for b in model()["builds"]}
    for project in ("freecad", "openscad", "linuxcnc"):
        for key in PROFILE_SKIPS:
            bid = f"{project}:profile-{key.replace('.', '-').replace('_', '-')}"
            if profile_value(project, key) in (None, "", []):
                assert bid not in builds
            else:
                assert builds[bid]["project"] == project and builds[bid]["note"]
    assert "3rdParty" in builds["freecad:profile-cpp-skip-tu"]["ours"]
    # Each limits the tools that read it: a C++ skip is not a limit of Python ast, nor the reverse.
    assert builds["freecad:profile-cpp-skip-tu"]["limits"] == ["libclang"]
    assert builds["freecad:profile-python-exclude"]["limits"] == ["python-ast"]
    assert builds["freecad:build-type"]["limits"] == ["compile-database", "libclang"]
    assert all(b["limits"] for b in builds.values())


def test_every_kind_of_fact_has_lineage():
    """The gate: each active kind in the fact schema and the FreeCAD types schema is fed by an
    outside tool's element or made by one of codegraph's stages (stages.yaml)."""
    from codegraph_scan_sources.lineage import model

    m = model()
    orphans = [k["id"] for k in m["kinds"] if not (k["fed"] or k["made"])]
    assert not orphans, f"no lineage: {orphans} - map a tool element or add it to stages.yaml"
    assert any(k["id"].startswith("fc:") for k in m["kinds"])


def test_stages_agree_with_their_code():
    """stages.yaml against the stages themselves: what each writer says it writes, and every
    graph name a stage takes appears in its package's source."""
    from codegraph_boundaries.io import WRITES_LABELS as B_LABELS
    from codegraph_boundaries.io import WRITES_RELS as B_RELS
    from codegraph_findings.neo4j_io import WRITES_LABELS as F_LABELS
    from codegraph_findings.neo4j_io import WRITES_RELS as F_RELS
    from codegraph_scan_sources import REPO, load
    from codegraph_scan_sources.lineage import STAGES, WRITES_LABELS, WRITES_RELS, model
    from codegraph_structure.neo4j_io import WRITES_LABELS as S_LABELS

    m = model()
    kinds = {k["id"]: k for k in m["kinds"]}
    makes: dict[str, set[str]] = {}
    for r in m["makes"]:
        makes.setdefault(r["stage"], set()).add(kinds[r["kind"]]["neo4j"])
    assert makes["cg-lift-boundaries"] == B_LABELS | B_RELS
    assert makes["cg-structure"] == S_LABELS
    assert makes["cg-findings"] == F_LABELS | F_RELS
    assert makes["cg-scan-sources-load"] == WRITES_LABELS | WRITES_RELS
    tools = {t["id"] for t in m["tools"]}
    names = {k["neo4j"] for k in m["kinds"]}
    for s in load(STAGES)["stages"]:
        assert set(s.get("makes") or []) <= set(kinds), s["id"]
        assert set(s.get("tools") or []) <= tools, s["id"]
        src = "".join(
            p.read_text() for p in (REPO / "packages" / s["package"] / "src").rglob("*.py")
        )
        for name in s.get("takes") or []:
            assert name in names, f"{s['id']}: {name} is no kind of fact"
            assert name in src, f"{s['id']}: {name} does not appear in its source"


def test_lineage_page_is_current():
    from codegraph_scan_sources.lineage import PAGE, render_page

    assert PAGE.read_text() == render_page(), "run: uv run cg-scan-sources render"
