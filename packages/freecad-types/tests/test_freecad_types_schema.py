"""The LinkML FreeCAD type schema matches what cg-lift-types and cg-scan-types create.

Active node labels and relationship types in packages/freecad-types/linkml/freecad_types.yaml
must be exactly the ones the lift and the scan write (read from their Cypher), so a change on
either side without the other fails here.
"""

import re
from pathlib import Path

import yaml
from codegraph_freecad_types.lift import ROOTS

PKG = Path(__file__).resolve().parents[1]
SCHEMA = PKG / "linkml" / "freecad_types.yaml"
WRITERS = [PKG / "src" / "codegraph_freecad_types" / n for n in ("neo4j_io.py", "scan_io.py")]


def active(schema: Path) -> tuple[set[str], set[str]]:
    doc = yaml.safe_load(schema.read_text())
    labels, rels = set(), set()
    for d in (doc.get("classes") or {}).values():
        a = (d or {}).get("annotations") or {}
        if "neo4j_label" in a and a.get("status", "active") != "planned":
            labels.add(a["neo4j_label"])
    for d in (doc.get("slots") or {}).values():
        a = (d or {}).get("annotations") or {}
        if "neo4j_rel" in a and a.get("status", "active") != "planned":
            rels.add(a["neo4j_rel"])
    return labels, rels


def created_relationships() -> set[str]:
    text = "".join(p.read_text() for p in WRITERS)
    created = set(re.findall(r"CREATE\W*?\(\w+\)-\[\w*:([A-Z][A-Z_]+)", text))
    created |= set(re.findall(r'edges\(\s*"([A-Z][A-Z_]+)"', text))  # write_lift's helper
    return created


def test_labels_match_the_lift_and_scan():
    labels, _ = active(SCHEMA)
    assert labels == set(ROOTS) | {"Workbench"}


def test_relationship_types_match_the_lift_and_scan():
    _, rels = active(SCHEMA)
    assert rels == created_relationships()
