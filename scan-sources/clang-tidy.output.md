# clang-tidy output - a diagnostic line and what codegraph uses

<!-- Generated from clang-tidy.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** clang-tidy 21.1.8 (LLVM 21)  
**Checked against:** codegraph branch findings, 2026-12-17  
**Run by:** `cg-findings`  
**Upstream:** [clang-tidy](https://clang.llvm.org/extra/clang-tidy/); [Clang diagnostics format](https://clang.llvm.org/docs/UsersManual.html#formatting-of-diagnostics)

cg-findings runs clang-tidy on a project's own translation units with its compile database, the include setup of cg-extract-cpp and the project's own .clang-tidy (for FreeCAD, the checks its CI runs): files changed since the last scan first, then a rotating share, within a file count and a time budget. Each warning or error in the unit itself becomes a Finding (written to SARIF too), tied to its file, its C++ function and its Rule; notes are left out for now.

Set up or read in: `packages/findings/src/codegraph_findings/runners.py`

| Group | Offered | Consumed |
|---|---|---|
| [Parts of a diagnostic line (file:line:col - level - message [checks])](#diagnostic-line) | 7 | 6 |

<a id="diagnostic-line"></a>

## Parts of a diagnostic line (file:line:col - level - message [checks])

Offered by: Clang's diagnostic format, with clang-tidy's check names in brackets

### Consumed (6)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `file` | The file the diagnostic is in. | Kept only when it is the unit itself (headers are left to their own units) | code:Finding, code:finding_in_file | runners.py |
| `line` | The line of the diagnostic. | Finding.line; the smallest function definition holding it is the one the finding is in | code:finding_in_function | runners.py |
| `col` | The column of the diagnostic. | Finding.col |  | runners.py |
| `level` | warning or error (a clang-diagnostic-error means the file did not compile cleanly). | Finding.level |  | runners.py |
| `message` | The diagnostic's text. | Finding.message |  | runners.py |
| `checks` | The check that reported it, and its aliases (one check can have several names). | The first name is the rule; the others are kept as aliases | code:Rule, code:finding_rule | runners.py |

### Offered, not consumed (1)

| Element | Meaning |
|---|---|
| `note` | A note line that follows a diagnostic (where a macro was expanded, a path step). *The path steps of clang-analyzer checks; a candidate for SARIF codeFlows later* |
