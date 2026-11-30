"""Annotations: human-owned records attached to facts by a stable key (decision 2, option B).

Files in the repo's ``annotations/`` directory are the record; Neo4j only holds an overlay
rebuilt from them after every fact load (``cg-load --annotations``), so a wipe loses nothing.
The first annotation kind is the refactor proposal (``annotations/proposals/*.yaml``):

  (:Annotation:RefactorProposal {id, key, proposal, status, ...})-[:PROPOSAL_TARGETS]->(:Symbol)

An annotation whose key no longer resolves (renamed or removed symbol) is loaded with
``orphan: true`` and reported, never dropped. Format and rules: ``model.py``.
"""
