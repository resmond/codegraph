# ruff output - a SARIF result and what codegraph uses

<!-- Generated from ruff.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** ruff 0.17.6 (SARIF 2.1.0)  
**Checked against:** codegraph branch findings, 2026-12-17  
**Run by:** `cg-findings`  
**Upstream:** [SARIF 2.1.0 (OASIS Standard)](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html); [ruff output formats](https://docs.astral.sh/ruff/settings/#output-format)

cg-findings runs `ruff check --output-format sarif --exit-zero --no-cache` over a project's Python files: with the project's own ruff configuration when it has one, else with ruff's default rules (E4, E7, E9, F) and any user configuration ignored (--isolated). Each SARIF result becomes a Finding tied to its file, its Python function and its Rule; the ledger decides whether it is new, unchanged or fixed.

Set up or read in: `packages/findings/src/codegraph_findings/sarif.py`

| Group | Offered | Consumed |
|---|---|---|
| [Fields of a SARIF result](#result) | 10 | 8 |

<a id="result"></a>

## Fields of a SARIF result

Offered by: SARIF 2.1.0, section 3.27 (result object)

### Consumed (8)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `ruleId` | The stable identifier of the rule that was evaluated to produce the result. | The finding's rule; one Rule node per tool and rule id | code:Finding, code:Rule, code:finding_rule | sarif.py |
| `level` | The severity of the result (none, note, warning, error). | Finding.level (ruff writes error for every rule) |  | sarif.py |
| `message` | A message that describes the result. | Finding.message |  | sarif.py |
| `locations` | The locations where the result was detected; the first is the primary one. | The first location only |  | sarif.py |
| `artifactLocation` | The location of the artifact (the file). | The file, made relative to the checkout | code:finding_in_file | sarif.py |
| `startLine` | The line number of the first character in the region. | Finding.line; the smallest function holding it is the one the finding is in | code:finding_in_pyfunc | sarif.py |
| `startColumn` | The column number of the first character in the region. | Finding.col |  | sarif.py |
| `endLine` | The line number of the last character in the region. | Finding.end |  | sarif.py |

### Offered, not consumed (2)

| Element | Meaning |
|---|---|
| `endColumn` | The column number of the character following the end of the region. |
| `fixes` | Proposed fixes for the problem the result describes. *ruff's edits; a candidate for proposals (later phase), never applied by the night run* |
