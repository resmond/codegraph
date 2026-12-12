"""What ``cg-history stamp`` writes is declared in the fact schema."""

from pathlib import Path

import yaml
from codegraph_history.compare import LINKS, PY_NODES
from codegraph_history.stamp import PROPS
from codegraph_store.neo4j_load import REL_SPECS

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "linkml" / "code_analysis.yaml"


def test_dates_are_in_the_schema():
    doc = yaml.safe_load(SCHEMA.read_text())
    for label in ("File", "Symbol", *PY_NODES):
        assert set(PROPS) <= set(doc["classes"][label]["attributes"]), label
    for kind in LINKS:
        a = doc["slots"][kind.lower()]["annotations"]
        assert a["neo4j_rel"] == REL_SPECS[kind][0]
        assert all(f"{p}:" in a["neo4j_rel_props"] for p in PROPS), kind
