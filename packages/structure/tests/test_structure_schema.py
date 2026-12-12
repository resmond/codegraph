"""What the structure step writes is declared in the fact schema."""

from pathlib import Path

import yaml
from codegraph_structure.neo4j_io import FILE_PROPS, WRITES_LABELS
from codegraph_structure.rules import Structure, rows

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "linkml" / "code_analysis.yaml"


def test_properties_and_label_are_in_the_schema():
    classes = yaml.safe_load(SCHEMA.read_text())["classes"]
    units = {u: {"module": "M", "lines": 1, "files": [f"{u}.py"]} for u in "abc"}
    s = Structure({}, units, {("a", "b"): 1.0, ("b", "c"): 1.0})
    files, clusters = rows(s, "p")
    assert set(files[0]) == {"uid", *FILE_PROPS}
    assert set(FILE_PROPS) <= set(classes["File"]["attributes"])
    assert set(clusters[0]) == set(classes["Cluster"]["attributes"])
    assert WRITES_LABELS == {"Cluster"}
