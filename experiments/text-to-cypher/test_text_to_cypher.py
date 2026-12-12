"""The parts that need neither a model nor a database."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("t2c", Path(__file__).with_name("run.py"))
t2c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t2c)


def test_the_last_block_is_the_query_and_a_refusal_has_its_reason():
    two = "Try\n```cypher\nRETURN 1\n```\nbetter:\n```cypher\nRETURN 2;\n```"
    assert t2c.query_of(two) == ("RETURN 2", "")
    assert t2c.query_of("**CANNOT:** no commits") == ("", "no commits")
    assert t2c.query_of("I am not sure") == ("", "")


@pytest.mark.parametrize(
    "cypher",
    ["LOAD CSV FROM 'file:///x' AS r RETURN r", "CALL db.labels()", "RETURN apoc.version()"],
)
def test_what_reaches_past_the_graph_is_refused(cypher):
    assert "not allowed" in t2c.run_query(None, cypher, "freecad")[1]


def test_verdicts():
    def word(right, given, cannot=False, problem=""):
        return t2c.verdict(set(right), set(given), cannot=cannot, problem=problem)[0]

    assert word("ab", "ab") == "right"
    assert word("", "") == "right"
    assert word("abcde", "abcd") == "close"
    assert word("ab", "acde") == "part"
    assert word("ab", "x") == "wrong"
    assert word("", "x") == "wrong"
    assert word("ab", "") == "empty"
    assert word("ab", "", cannot=True) == "refused"
    assert word("ab", "", problem="syntax") == "failed"


def test_an_error_goes_back_to_the_model_and_the_first_verdict_is_kept(monkeypatch):
    q = t2c.Question("q", "Who?", "understanding", "freecad", "t", "RETURN 1", frozenset("a"))
    replies = iter(["```cypher\nRETRN 1\n```", "```cypher\nRETURN 'a'\n```"])
    asked = []

    def talk(messages):
        asked.append(list(messages))
        return {"choices": [{"message": {"content": next(replies)}}]}

    monkeypatch.setattr(
        t2c,
        "run_query",
        lambda s, c, p: (set(), "SyntaxError") if "RETRN" in c else ({"a"}, ""),
    )
    q = t2c.Question(**{**q.__dict__, "answer": "a letter"})
    rec = t2c.answer(q, {"a"}, "system", None, talk, 3)
    assert (rec["first"], rec["verdict"], len(rec["steps"])) == ("failed", "right", 2)
    assert asked[1][-1]["content"] == "SyntaxError"
