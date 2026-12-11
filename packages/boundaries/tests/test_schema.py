"""What the boundary lift writes is active in the fact schema (status not planned)."""

from pathlib import Path

import yaml
from codegraph_boundaries import io

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "linkml" / "code_analysis.yaml"


def test_writes_are_active_in_the_schema():
    doc = yaml.safe_load(SCHEMA.read_text())
    status = {}
    for d in list(doc["classes"].values()) + list(doc["slots"].values()):
        a = (d or {}).get("annotations") or {}
        for k in ("neo4j_label", "neo4j_rel"):
            if k in a:
                status[a[k]] = a.get("status", "active")
    for name in io.WRITES_LABELS | io.WRITES_RELS:
        assert status.get(name) == "active", name


def test_boundaries_file_names_known_mechanisms():
    doc = yaml.safe_load(SCHEMA.read_text())
    known = set(doc["enums"]["BoundaryMechanism"]["permissible_values"])
    for b in io.boundary_records():
        assert set(b["mechanisms"]) <= known, b["id"]
