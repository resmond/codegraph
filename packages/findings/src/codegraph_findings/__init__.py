"""The findings step (brief-2026-12-17-open-source-analysis-base, first phase).

Open-source analyzers run over a project's checkout at night:

- **ruff** over the project's Python files (its own ruff configuration when it has one, else
  ruff's default rules);
- **clang-tidy** over C++ translation units, with the project's own ``.clang-tidy`` (FreeCAD's
  CI runs the same checks), on the files changed since the last scan plus a rotating share of
  the rest, within a time budget.

Every result is written as SARIF 2.1.0 into the night's folder (ruff writes SARIF itself;
clang-tidy's diagnostics are turned into SARIF here), read back into one shape, the
:class:`~codegraph_findings.model.Finding`, and kept in a ledger per project, which says what is
new, unchanged or fixed since the scans before. The graph gets one ``:Finding`` per open finding
(and those fixed in the last week), tied to its ``:File`` and to the innermost ``:Function`` or
``:PyFunc`` around it, and one ``:Rule`` per analyzer rule, tagged from ``rules.yaml``.
"""
