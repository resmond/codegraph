"""cg-check-results: the schema gate on results collections (R38), without Neo4j."""

import json

import pytest
from codegraph_store.results import gate, read_records, schema_for, schema_problems

pytest.importorskip("linkml")

GOOD = {
    "uid": "freecad:c:@N@App@S@X@F@f#",
    "qname": "App::X::f",
    "answer": {
        "mutates": ["links"],
        "mutates_via": [],
        "directness": "direct",
        "conditional": "always",
        "evidence": ["src/App/X.cpp:12"],
        "confidence": "high",
    },
    "provenance": {"job": "dag-mutation", "revision": "r1", "route": "static"},
}


def test_gate(tmp_path):
    check = schema_problems(schema_for("dag-mutation"))
    bad_enum = GOOD | {"answer": GOOD["answer"] | {"conditional": "sometimes"}}
    bad_ev = GOOD | {"uid": "freecad:b", "answer": GOOD["answer"] | {"evidence": ["a.cpp:1-3"]}}
    no_answer = GOOD | {"uid": "freecad:c", "answer": None}
    extra = GOOD | {"uid": "freecad:d", "invented": 1}
    stale = GOOD | {"uid": "freecad:e", "provenance": GOOD["provenance"] | {"revision": "r0"}}
    missing = GOOD | {"uid": "freecad:f"}
    run = tmp_path / "run"
    run.mkdir()
    rows = [GOOD, bad_enum, bad_ev, no_answer, extra, stale, missing]
    # bad_enum shares GOOD's uid and comes later: a resumed run's last record is the one checked
    (run / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    records = read_records(run)
    assert len(records) == 6
    nodes = {r["uid"]: ["Symbol"] for r in rows if r["uid"] != "freecad:f"}
    got = {r["uid"]: r for r in gate(records, check, nodes, {"freecad": "r1"})}
    assert got[GOOD["uid"]]["status"] == "rejected"  # the later, bad record
    assert any("sometimes" in x for x in got[GOOD["uid"]]["reasons"])
    assert got["freecad:b"]["status"] == "rejected"
    assert got["freecad:c"]["status"] == "rejected"
    assert got["freecad:d"]["status"] == "rejected"  # closed: unknown fields are errors
    assert got["freecad:e"]["status"] == "stale"
    assert got["freecad:f"]["reasons"] == ["graph: no node with this uid"]
    assert gate([GOOD], check)[0]["status"] == "accepted"  # no graph check
