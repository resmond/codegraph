"""docs/schema-guide.md names only labels and relationship types the schemas declare.

The guide is what sessions read before writing Cypher; a renamed label or relationship that the
guide still mentions would send them to an empty result (an unknown name is not an error).
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GUIDE = ROOT / "docs" / "schema-guide.md"
SCHEMAS = [
    ROOT / "packages" / "schema" / "linkml" / "code_analysis.yaml",
    ROOT / "packages" / "freecad-types" / "linkml" / "freecad_types.yaml",
]


def declared() -> tuple[set[str], set[str]]:
    labels, rels = set(), set()
    for p in SCHEMAS:
        doc = yaml.safe_load(p.read_text())
        for d in (doc.get("classes") or {}).values():
            if "neo4j_label" in ((d or {}).get("annotations") or {}):
                labels.add(d["annotations"]["neo4j_label"])
        for d in (doc.get("slots") or {}).values():
            if "neo4j_rel" in ((d or {}).get("annotations") or {}):
                rels.add(d["annotations"]["neo4j_rel"])
    return labels, rels


def test_guide_names_exist_in_the_schemas():
    text = GUIDE.read_text()
    labels, rels = declared()
    named_labels = {
        part
        for token in re.findall(r"`(:[A-Z][A-Za-z]*(?::[A-Z][A-Za-z]*)*)`", text)
        for part in token.strip(":").split(":")
    }
    named_rels = set(re.findall(r"\[:([A-Z][A-Z_]+)\]", text))
    assert named_labels and named_rels
    assert named_labels - labels == set()
    assert named_rels - rels == set()
