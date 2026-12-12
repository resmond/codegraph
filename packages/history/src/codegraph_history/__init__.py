"""Revision time (docs/plans/2026-12-12-revision-time.md): since when a fact holds, and what went.

A load replaces a project's facts, so the graph knows only now. ``cg-history`` compares each run
with the one before and keeps what came and went in a ledger, one SQLite file per project beside
the graph (``ledger.py``; the rules are in ``compare.py``). Facts that came, and whose commit is
known, get ``since`` in the graph (``stamp.py``). ``cg-when`` answers from the ledger (``when.py``).
"""
