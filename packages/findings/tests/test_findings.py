"""The findings step without Neo4j and without the analyzers: parsing, SARIF, fingerprints, the
ledger's new / unchanged / fixed, the file choice for clang-tidy, tags, the function a finding
is in."""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from codegraph_findings import catalogue, runners, sarif
from codegraph_findings.ledger import Ledger
from codegraph_findings.model import Finding, LineReader, attach_text, with_fingerprints
from codegraph_findings.neo4j_io import innermost, rows
from codegraph_schema.projects import CppProfile, Project


def f(line, rule="F401", file="a.py", text="import os", tool="ruff"):
    return Finding(tool=tool, rule=rule, file=file, line=line, col=1, text=text)


# ---- fingerprints ------------------------------------------------------------------------


def test_a_finding_keeps_its_fingerprint_when_code_above_it_moves():
    before = with_fingerprints([f(3)])
    after = with_fingerprints([f(9)])
    assert before[0].fingerprint == after[0].fingerprint


def test_equal_findings_in_a_file_are_told_apart_by_order():
    two = with_fingerprints([f(3), f(7)])
    assert two[0].fingerprint != two[1].fingerprint
    # dropping the first one makes the second one take its fingerprint: the honest reading of
    # "one of two equal lines went away" without more context
    assert with_fingerprints([f(7)])[0].fingerprint == two[0].fingerprint


def test_whitespace_does_not_change_a_fingerprint():
    assert (
        with_fingerprints([f(3, text="x  = 1")])[0].fingerprint
        == with_fingerprints([f(3, text="x = 1")])[0].fingerprint
    )


def test_line_text_comes_from_the_checkout(tmp_path):
    (tmp_path / "a.py").write_text("import os\n  x = 1\n")
    got = attach_text([f(2, text="")], LineReader(tmp_path))
    assert got[0].text == "x = 1"
    assert attach_text([f(9, text="")], LineReader(tmp_path))[0].text == ""


# ---- SARIF -------------------------------------------------------------------------------


def test_sarif_round_trip_keeps_what_we_read(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "x.cpp").write_text("int a;\n")
    one = Finding("clang-tidy", "bugprone-x", "src/x.cpp", 4, 2, 0, "warning", "m",
                  ("cert-y",))  # fmt: skip
    sarif.write("clang-tidy", "21.1.8", [one], tmp_path, tmp_path / "out.sarif")
    doc = json.loads((tmp_path / "out.sarif").read_text())
    assert doc["version"] == "2.1.0" and doc["runs"][0]["tool"]["driver"]["name"] == "clang-tidy"
    back = sarif.read_file(tmp_path / "out.sarif", tmp_path)
    assert back == [one]


def test_ruff_sarif_is_read(tmp_path):
    doc = {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "ruff", "version": "0.17.6", "rules": []}},
                "results": [
                    {
                        "level": "error",
                        "ruleId": "F401",
                        "message": {"text": "`os` imported but unused"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": (tmp_path / "m/a.py").as_uri()},
                                    "region": {
                                        "startLine": 3,
                                        "startColumn": 8,
                                        "endLine": 3,
                                        "endColumn": 10,
                                    },  # fmt: skip
                                }
                            }
                        ],
                    }
                ],
            }
        ],
    }
    (got,) = sarif.read(doc, tmp_path)
    assert (got.tool, got.rule, got.file, got.line, got.col, got.level) == (
        "ruff", "F401", "m/a.py", 3, 8, "error")  # fmt: skip


# ---- clang-tidy --------------------------------------------------------------------------


def project(root: Path) -> Project:
    return Project(
        name="t",
        root=root,
        cpp=CppProfile(
            build="build",
            project_dirs=("src",),
            exclude=("/3rdParty/",),
            skip_tu=("/3rdParty/",),
            skip_tu_names=("moc_",),
        ),  # fmt: skip
        python_paths=("src/*.py",),
        python_exclude=("src/skip/",),
    )


def test_tidy_output_keeps_the_units_own_diagnostics(tmp_path):
    p = project(tmp_path)
    unit = str(tmp_path / "src/a.cpp")
    out = "\n".join([
        f"{unit}:12:5: warning: use auto [modernize-use-auto]",
        f"{tmp_path}/src/a.h:3:1: warning: in a header [readability-x]",
        f"{unit}:20:1: error: no such file [clang-diagnostic-error]",
        f"{unit}:30:9: warning: narrowing [bugprone-narrowing-conversions,cppcoreguidelines-narrowing-conversions]",  # noqa: E501
        f"{unit}:31:9: note: expanded from here",
    ])  # fmt: skip
    got = runners.parse_tidy(out, p, "src/a.cpp")
    assert [(g.line, g.rule, g.level) for g in got] == [
        (12, "modernize-use-auto", "warning"),
        (20, "clang-diagnostic-error", "error"),
        (30, "bugprone-narrowing-conversions", "warning"),
    ]
    assert got[2].also == ("cppcoreguidelines-narrowing-conversions",)


def test_units_are_the_projects_own(tmp_path):
    p = project(tmp_path)
    (tmp_path / "build").mkdir()
    entries = [
        {"directory": str(tmp_path / "build"), "file": "../src/a.cpp"},
        {"directory": str(tmp_path / "build"), "file": str(tmp_path / "src/a.cpp")},  # twice
        {"directory": str(tmp_path / "build"), "file": str(tmp_path / "src/3rdParty/z.cpp")},
        {"directory": str(tmp_path / "build"), "file": str(tmp_path / "build/moc_b.cpp")},
        {"directory": str(tmp_path / "build"), "file": str(tmp_path / "src/moc_c.cpp")},
        {"directory": "/usr", "file": "/usr/src/other.cpp"},
    ]
    (tmp_path / "build/compile_commands.json").write_text(json.dumps(entries))
    assert runners.tidy_units(p) == ["src/a.cpp"]


def test_changed_files_come_first_then_the_rotation_wraps():
    units = ["a", "b", "c", "d", "e"]
    assert runners.choose(units, {"d"}, 3, 3) == ["d", "e", "a"]
    assert runners.choose(units, set(), 4, 2) == ["e", "a"]
    assert runners.choose(units, {"a", "b", "c"}, 0, 2) == ["a", "b"]


def test_python_files_follow_the_profile(tmp_path):
    p = project(tmp_path)
    for rel in ("src/a.py", "src/skip/b.py", "other/c.py", "src/d.txt"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x = 1\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    assert runners.python_files(p) == ["src/a.py"]


def test_a_projects_own_ruff_configuration_is_used(tmp_path):
    assert not runners.has_ruff_config(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    assert not runners.has_ruff_config(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n")
    assert runners.has_ruff_config(tmp_path)


# ---- the ledger --------------------------------------------------------------------------


def test_new_then_unchanged_then_fixed_within_the_scope(tmp_path):
    led = Ledger(tmp_path / "l.sqlite")
    a, b = with_fingerprints([f(3, file="a.py"), f(5, file="b.py", text="import re")])
    m = led.merge("ruff", [a, b], ["a.py", "b.py"], "2026-12-17")
    assert (m.found, m.new, m.fixed) == (2, 2, 0)
    assert {e.state("2026-12-17") for e in led.entries()} == {"new"}
    # next night: a moved down two lines, b gone
    a2 = with_fingerprints([replace(a, line=5, fingerprint="")])[0]
    m = led.merge("ruff", [a2], ["a.py", "b.py"], "2026-12-18")
    assert (m.found, m.new, m.fixed) == (1, 0, 1)
    states = {e.finding.file: e.state("2026-12-18") for e in led.entries(fixed_since="2026-12-11")}
    assert states == {"a.py": "unchanged", "b.py": "fixed"}
    assert [e.finding.line for e in led.entries() if e.finding.file == "a.py"] == [5]
    assert [e.finding.file for e in led.entries()] == ["a.py"]  # fixed ones only when asked


def test_files_outside_the_scope_keep_their_findings(tmp_path):
    led = Ledger(tmp_path / "l.sqlite")
    x, y = with_fingerprints([f(1, file="x.cpp", rule="r", tool="clang-tidy"),
                              f(1, file="y.cpp", rule="r", tool="clang-tidy")])  # fmt: skip
    led.merge("clang-tidy", [x, y], ["x.cpp", "y.cpp"], "2026-12-17")
    m = led.merge("clang-tidy", [], ["x.cpp"], "2026-12-18")  # only x read tonight
    assert m.fixed == 1
    assert [e.finding.file for e in led.entries()] == ["y.cpp"]


def test_one_tool_does_not_fix_anothers_findings(tmp_path):
    led = Ledger(tmp_path / "l.sqlite")
    led.merge("ruff", with_fingerprints([f(1)]), ["a.py"], "2026-12-17")
    led.merge("clang-tidy", [], ["a.py"], "2026-12-18")
    assert len(led.entries()) == 1


def test_a_finding_that_comes_back_is_open_again_and_keeps_its_first_day(tmp_path):
    led = Ledger(tmp_path / "l.sqlite")
    a = with_fingerprints([f(1)])
    led.merge("ruff", a, ["a.py"], "2026-12-17")
    led.merge("ruff", [], ["a.py"], "2026-12-18")
    led.merge("ruff", a, ["a.py"], "2026-12-19")
    (e,) = led.entries()
    assert (e.first_seen, e.fixed_on, e.state("2026-12-19")) == ("2026-12-17", None, "unchanged")


def test_meta_and_scans(tmp_path):
    led = Ledger(tmp_path / "l.sqlite")
    assert led.get("clang-tidy:cursor", "0") == "0"
    led.put("clang-tidy:cursor", "17")
    assert led.get("clang-tidy:cursor") == "17"
    led.merge("ruff", [], [], "2026-12-17", version="0.17.6", config="own", rev="abc")
    assert led.scans()[0]["version"] == "0.17.6"


# ---- tags and the graph rows -------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "rule", "want"),
    [
        ("ruff", "F401", ["style"]),
        ("ruff", "F821", ["bug"]),
        ("ruff", "UP032", ["modernize"]),
        ("ruff", "ZZZ1", []),
        ("clang-tidy", "bugprone-macro-parentheses", ["bug"]),
        ("clang-tidy", "readability-function-cognitive-complexity", ["complexity"]),
        ("clang-tidy", "readability-braces-around-statements", ["style"]),
        ("clang-tidy", "clang-diagnostic-error", ["build"]),
        ("clang-tidy", "clang-analyzer-core.NullDereference", ["bug"]),
        ("clang-tidy", "cppcoreguidelines-slicing", ["bug"]),
    ],
)
def test_rules_are_tagged_by_the_longest_prefix(tool, rule, want):
    assert catalogue.tags(tool, rule) == want


def test_a_finding_is_in_the_smallest_function_around_it():
    fns = sorted([(10, 50, "outer"), (20, 30, "inner"), (60, 70, "other")])
    assert innermost(fns, 25) == "inner"
    assert innermost(fns, 15) == "outer"
    assert innermost(fns, 55) is None
    assert innermost([], 5) is None


def test_rows_carry_state_tags_and_the_function_by_language():
    from codegraph_findings.ledger import Entry

    cpp = with_fingerprints([f(12, rule="bugprone-x", file="s.cpp", tool="clang-tidy")])[0]
    py = with_fingerprints([f(3)])[0]
    got = rows(
        "p",
        [Entry(cpp, "2026-12-17", "2026-12-17", None), Entry(py, "2026-12-10", "2026-12-17", None)],
        "2026-12-17",
        {"s.cpp": [(10, 20, "p:usr")], "a.py": [(1, 9, "p:a.f")]},
    )
    assert got[0]["cpp_fn"] == "p:usr" and got[0]["py_fn"] is None
    assert got[1]["py_fn"] == "p:a.f" and got[1]["cpp_fn"] is None
    assert [r["state"] for r in got] == ["new", "unchanged"]
    assert got[0]["tags"] == ["bug"] and got[0]["standing"] == "found"
    assert got[0]["uid"] == f"p:finding:{cpp.fingerprint}" and got[0]["file_uid"] == "p:s.cpp"


def test_hot_first_ranks_unscanned_by_importance_then_oldest_scan():
    units = ["a", "b", "c", "d", "e"]
    scores = {"a": 1, "b": 50, "c": 10, "d": 99, "e": 5}
    seen = {"d": "2026-12-17", "e": "2026-12-10"}
    # changed first; then never scanned, most important first; then the oldest scan
    assert runners.rank(units, {"a"}, scores, seen, 4) == ["a", "b", "c", "e"]
    assert runners.rank(units, set(), scores, seen, 5) == ["b", "c", "a", "e", "d"]
    assert runners.rank(units, set(), {}, {}, 2) == ["a", "b"]


def test_tidy_output_with_paths_relative_to_the_compile_directory(tmp_path):
    p = project(tmp_path)  # LinuxCNC compiles in src/, so clang-tidy prints emc/x.cc
    out = "\n".join([
        "emc/ini/x.cc:7:2: warning: insecure strcpy [clang-analyzer-security.insecureAPI.strcpy]",
        "other/x.cc:9:1: warning: not this unit [readability-x]",
    ])  # fmt: skip
    got = runners.parse_tidy(out, p, "src/emc/ini/x.cc")
    assert [(g.line, g.rule) for g in got] == [(7, "clang-analyzer-security.insecureAPI.strcpy")]
