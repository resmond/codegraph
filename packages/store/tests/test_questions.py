"""Questions with known answers: the format, the score, and the text search (no database)."""

import subprocess
from pathlib import Path

import pytest
from codegraph_store import questions as qs

RAW = {
    "id": "q",
    "ask": "Who calls f?",
    "goal": "change-planning",
    "project": "freecad",
    "from": "a test",
    "cypher": "RETURN 1",
    "expect": ["a", "b"],
    "checked": "by hand",
    "answer": "a short name",
}


def q(**changes):
    return qs.parse({k: v for k, v in {**RAW, **changes}.items() if v is not None})


def test_the_committed_questions_are_well_formed():
    found = qs.read(Path(__file__).resolve().parents[3] / "questions")
    assert len(found) >= 30
    assert {x.goal for x in found} == set(qs.GOALS)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"recal": 0.5}, "unknown keys"),
        ({"goal": "fun"}, "goal must be"),
        ({"expect": None}, "`expect` or `text`"),
        ({"checked": None}, "`checked`"),
        ({"recall": 0.5}, "needs a `gap`"),
        ({"gap": "because"}, "needs a `gap`, and back"),
        ({"expect": None, "text": {"find": "x"}}, "`find` and `in`"),
        ({"expect": None, "text": {"find": "x", "in": ["*"], "give": "rows"}}, "text.give"),
    ],
)
def test_a_mistake_in_a_question_is_refused(changes, message):
    with pytest.raises(qs.QuestionError, match=message):
        q(**changes)


def test_verdicts():
    right = {"a", "b", "c", "d"}
    assert qs.score(q(), right, right).verdict == "ok"
    assert qs.score(q(), right, right | {"x"}).verdict == "WORSE"
    assert qs.score(q(), right, set()).verdict == "WORSE"
    half = q(gap="why", recall=0.5)
    assert qs.score(half, right, {"a", "b"}).verdict == "gap"
    assert qs.score(half, right, {"a"}).verdict == "WORSE"
    assert qs.score(half, right, {"a", "b", "c"}).verdict == "better"
    assert qs.score(half, right, {"a", "b", "x"}).verdict == "WORSE"  # precision has no floor here


def test_without_a_gap_one_miss_in_a_hundred_is_still_worse():
    right = {str(i) for i in range(100)}
    assert qs.score(q(), right, right - {"7"}).verdict == "WORSE"


def test_nothing_expected_and_something_given():
    assert qs.score(q(expect=[]), set(), {"x"}).verdict == "WORSE"
    assert qs.score(q(expect=[]), set(), set()).verdict == "ok"


def test_call_sites_are_compared_by_line():
    assert qs.normal(["src/a.py:3:14", "src/b.py:9", "A::b", None]) == {
        "src/a.py:3",
        "src/b.py:9",
        "A::b",
    }


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
        subprocess.run(["git", "-C", tmp_path, *who, *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "m.py").write_text(
        "def f(x):\n    return x\n\ndef g():\n    def h():\n        return f(1)\n    return f(2)\n"
    )
    git("add", ".")
    git("commit", "-qm", "one")
    git("tag", "one")
    (tmp_path / "m.py").write_text("f(3)\n")
    git("commit", "-qam", "two")
    return tmp_path


def test_search_reads_the_revision_not_the_checkout(repo):
    text = qs.Text(r"\bf\(", ("*.py",), r"\bdef ")
    assert qs.search(text, repo, "one") == {"m.py:6", "m.py:7"}
    assert qs.search(text, repo, "HEAD") == {"m.py:1"}


def test_search_gives_functions_files_and_matches(repo):
    def ask(give, find=r"\bf\(", skip=r"\bdef "):
        return qs.search(qs.Text(find, ("*.py",), skip, give), repo, "one")

    assert ask("function") == {"m.py::h", "m.py::g"}
    assert ask("file") == {"m.py"}
    assert ask("match", r"def (\w+)", "") == {"f", "g", "h"}


def test_a_stale_pattern_is_an_error_not_a_pass(repo):
    with pytest.raises(qs.QuestionError, match="finds nothing"):
        qs.search(qs.Text("gone", ("*.py",)), repo, "one")


def test_check_reports_errors_and_unloaded_projects():
    class Broken:
        def run(self, *a, **k):
            raise RuntimeError("syntax")

    assert qs.check(q(), Broken(), {"freecad": "abc"}).verdict == "ERROR"
    assert qs.check(q(), Broken(), {}).verdict == "skip"


def test_the_shape_of_an_answer_is_known():
    assert q().shape == "a short name"
    with pytest.raises(qs.QuestionError, match="no `answer`"):
        q(answer=None)
    lines = q(answer=None, expect=None, checked=None, text={"find": "f", "in": ["*.py"]})
    assert "path:line" in lines.shape


@pytest.mark.parametrize(("dated", "verdict"), [([], "skip"), ([1], "WORSE")])
def test_dates_are_asked_only_where_there_are_some(dated, verdict):
    class Graph:
        def run(self, query, **k):
            rows = dated if query == qs.DATED else []
            return type("R", (), {"value": lambda self: rows})()

    asked = q(cypher="MATCH (f:PyFunc {project: $project}) RETURN f.since")
    assert qs.check(asked, Graph(), {"freecad": "abc"}).verdict == verdict
