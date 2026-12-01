"""Lift FreeCAD's type system from codegraph's C++ facts (graph-only; no source text).

Writes the graph-derived part of the FreeCAD type schema (linkml/freecad_types.yaml,
docs/freecad-type-system.md):

  (:DocumentObjectType|ExtensionType|ViewProviderType|PropertyType {type_name, origin: "cpp"})
  (t)-[:DERIVES_FROM]->(t2)              same kind, the nearest typed base
  (DocumentObjectType|ViewProviderType)-[:HAS_EXTENSION]->(:ExtensionType)
  (t)-[:DECLARES_PROPERTY {name, origin: "cpp"}]->(:PropertyType)   member fields
  (t)-[:IMPLEMENTED_BY]->(:Symbol:Class)

The output is derived from facts that cg-load replaces, so run ``cg-lift-types`` after every
load (the reload deletes the facts these nodes link to; the lift replaces its own nodes). What
clang facts cannot show - view-provider
pairing, property group/doc, workbenches, *Python typedef bases, Python features - is left to a
separate source scan. The rules live in ``lift.py`` (pure, unit-tested); Neo4j I/O in
``neo4j_io.py``. Entry point: ``cg-lift-types``.
"""
