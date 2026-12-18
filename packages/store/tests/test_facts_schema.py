"""The LinkML fact schema matches what cg-load and the annotation overlay write.

Active (not `status: planned`) node labels and relationship types in
packages/schema/linkml/code_analysis.yaml must be exactly those the code creates; a change on
either side without the other fails here.
"""

from pathlib import Path

import yaml
from codegraph_store.model import KIND_LABEL
from codegraph_store.neo4j_load import FACT_LABELS, REL_SPECS

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "linkml" / "code_analysis.yaml"

# Written outside store: the annotation overlay (packages/annotations).
OVERLAY_LABELS = {"Annotation", "RefactorProposal", "TracePoint"}
OVERLAY_RELS = {"PROPOSAL_TARGETS", "AT"}
# Written by the boundary lift (packages/boundaries, io.WRITES_*; checked there too).
LIFT_LABELS = {"Boundary", "Endpoint"}
# Written by the structure step (packages/structure, neo4j_io.WRITES_LABELS; checked there too).
STRUCTURE_LABELS = {"Cluster"}
# Written by the findings step (packages/findings, neo4j_io.WRITES_*; checked there too).
FINDINGS_LABELS = {"Finding", "Rule"}
FINDINGS_RELS = {"FOUND_IN", "OF_RULE"}
LIFT_RELS = {"HAS_ENDPOINT", "DECLARES", "IMPLEMENTS", "USES", "GENERATES"}
# Written by the lineage step (packages/scan-sources, lineage.WRITES_*; checked there too).
LINEAGE_LABELS = {"ParseTool", "ToolElement", "ToolOption", "FactKind", "BuildOption", "Stage"}
LINEAGE_RELS = {
    "OFFERS",
    "HAS_OPTION",
    "FEEDS",
    "PARSED_WITH",
    "BUILT_WITH",
    "LIMITS",
    "MAKES",
    "TAKES",
    "USES_TOOL",
}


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


def test_labels_match_the_loader():
    written = (
        set(FACT_LABELS)
        | set(KIND_LABEL.values())
        | {"Run", "External"}
        | OVERLAY_LABELS
        | LIFT_LABELS
        | STRUCTURE_LABELS
        | LINEAGE_LABELS
        | FINDINGS_LABELS
    )
    labels, _ = active(SCHEMA)
    assert labels == written


def test_relationship_types_match_the_loader():
    written = (
        {rtype for rtype, _a, _b in REL_SPECS.values()}
        | OVERLAY_RELS
        | LIFT_RELS
        | LINEAGE_RELS
        | FINDINGS_RELS
    )
    _, rels = active(SCHEMA)
    assert rels == written
