"""Questions made of several steps: the form, the passing of inputs, the recording (no database)."""

import copy
import json

import pytest
from codegraph_store import steps as st

RAW = {
    "id": "q",
    "ask": "What is around it?",
    "goal": "change-planning",
    "project": "freecad",
    "examples": [{"type": "T"}],
    "inputs": {"type": {"ask": "Which?"}, "few": {"ask": "How many?", "default": 5}},
    "step": [
        {
            "id": "one",
            "ask": "Which function?",
            "inputs": {"type": "inputs.type"},
            "cypher": "RETURN $type",
            "nodes": [{"key": "f", "label": "Function", "about": [{"file": "f_file"}]}],
            "limits": [],
        },
        {
            "id": "two",
            "ask": "Who calls it?",
            "inputs": {"fs": ["one.f"], "few": "inputs.few"},
            "cypher": "RETURN $fs, $few",
            "nodes": [{"key": "g", "label": "Function"}],
            "links": [{"from": "g", "to": "f", "type": "CALLS", "about": ["n"]}],
            "limits": [],
        },
    ],
}


def changed(step=None, **changes):
    raw = copy.deepcopy(RAW) | changes
    if step:
        raw["step"][1] |= step
    return raw


def test_the_committed_files_are_well_formed():
    assert "change-execute" in {q.id for q in st.read()}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (changed(gaol="x"), "unknown keys"),
        (changed(examples=[{}]), "give"),
        (changed(examples=[{"type": "T", "x": 1}]), "no such input"),
        (changed({"inputs": {"fs": "three.f", "few": "inputs.few"}}), "not from an earlier step"),
        (changed({"inputs": {"fs": "two.g", "few": "inputs.few"}}), "not from an earlier step"),
        (changed({"inputs": {"fs": "one.h", "few": "inputs.few"}}), "no such column"),
        (changed({"inputs": {"fs": ["one.f", "inputs.few"], "few": "inputs.few"}}), "mixes"),
        (changed({"inputs": {"fs": "one.f"}}), "not its inputs"),
        (changed({"id": "one"}), "used twice"),
        (changed({"part": "answer"}), "part must be one of"),
        (changed({"links": [{"from": "g", "to": "f", "type": {"col": "k"}}]}), "a link's type"),
    ],
)
def test_a_mistake_in_a_file_is_refused(raw, message):
    with pytest.raises(st.StepError, match=message):
        st.parse(raw)


def test_a_step_gets_the_distinct_values_of_an_earlier_column():
    asked = []

    def ask(cypher, params):
        asked.append(params)
        if len(asked) == 1:
            values = ("a", "b", "a", None)
            return ["f", "f_file"], [{"f": v, "f_file": "x"} for v in values]
        return ["g", "f", "n"], []

    found = st.run(st.parse(RAW), {"type": "T"}, ask)
    assert asked[0] == {"project": "freecad", "type": "T"}
    assert asked[1] == {"project": "freecad", "fs": ["a", "b"], "few": 5}
    assert found["two"] == []


def test_a_column_that_is_not_described_is_refused():
    with pytest.raises(st.StepError, match="differ in .*extra"):
        st.run(st.parse(RAW), {"type": "T"}, lambda c, p: (["f", "f_file", "extra"], []))


def test_the_recorded_results_fit_the_question():
    """A changed step needs a new recording."""
    files = sorted((st.FOLDER / "recorded").glob("*.json"))
    assert files
    questions = {q.id: q for q in st.read()}
    for f in files:
        text = f.read_text()
        record = json.loads(text)
        q = questions[record["question"]]
        rows = record["steps"]
        assert list(rows) == [s.id for s in q.steps]
        assert all(set(r) == s.columns for s in q.steps for r in rows[s.id])
        assert record["revision"] and record["inputs"] == st.given(q, record["inputs"])
        assert st.as_json(record) == text
