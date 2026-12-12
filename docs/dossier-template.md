# Upstream pull request dossier: template

A dossier makes the case for one upstream pull request built from reviewed refactor proposals
(`annotations/proposals/`). It has two layers:

1. **The PR description** - a few paragraphs in the upstream project's own voice and
   conventions. A maintainer must be able to review the PR from it alone. No codegraph
   vocabulary (graph, facts, runs, annotations, profiles); say what changed and why.
2. **The full dossier** - this template, filled in and frozen. The PR description links to it
   once ("How the candidates were found and checked"). It never goes into the upstream tree.

Rules:
- **Frozen and self-contained.** Paste every number, query and result as text; do not link to
  a live database or dashboard. A reader needs nothing else to follow it; anyone can reproduce
  it from the commands in section 8, but nobody has to.
- **One dossier per PR**, one project, one proposal kind, ideally one module.
- **Only verified proposals.** Every proposal in it is `accepted` by a human reviewer, and the
  change was applied, built and tested on a branch before the dossier was written. "Build
  pending" is not ready (a missing-override change that marks only some methods of a class
  `override` fails `-Winconsistent-missing-override` for the whole header).
- **Options as they were weighed.** "Considered options" in section 2 lists only what was really
  considered, in the project's terms. Give a reason only if there was one at the time, and leave the
  cell empty otherwise. Copy it from your own record of decisions as text, without its names, ids or
  internal remarks.
- **Honest about automation.** Section 7 says what tools did and what a person checked, following
  the upstream project's policy on AI-assisted and tool-generated contributions (check it first).

---

## PR description (layer 1)

```markdown
<Title in the project's style, e.g. "Material: mark overriding methods override">

<One paragraph: what changes, where, how many lines/files, and that behaviour is unchanged.>

<One paragraph: why - the concrete benefit in this codebase (e.g. the compiler now rejects a
method whose base signature changes, instead of silently adding a new virtual).>

<One paragraph: how it was checked - built and tested (which tests), compared with the main
branch; any limits.>

Found with static analysis and reviewed by hand; details of the method and the full review:
<link to the full dossier>. <AI/tool-assistance statement as the project's policy asks.>
```

---

## Full dossier (layer 2)

# <Title>

> Frozen <YYYY-MM-DD>. Project <name> at <commit> (<tag or branch>). codegraph <commit>,
> proposal kind `<kind>`. Branch with the change: <branch> at <commit>.

## 1. Summary
- Change: <what, in one sentence>
- Scope: <N> edits in <M> files, module(s) <...>; behaviour change: <none expected / ...>
- Result: builds; tests <passed: list>; no new warnings <or: list>

## 2. Why
<The rationale in the project's terms, with one concrete example from this change.>

### Considered options
<What else was weighed for this change, one table per question. Leave the part out when there was no
real alternative.>

**<The question, e.g. "Which fix removes the crash without slowing the import?">**

| Option | Outcome | Why |
|---|---|---|
| <the one in this PR> | accepted | <its reason, with the measurement if there is one> |
| <another that was tried or weighed> | rejected | <its reason> |
| <one left for later> | deferred | <its reason>. Look again when: <condition> |

## 3. How the candidates were found
- Method: <proposal kind, in plain words: what pattern is searched for and why it matters>
- Input: <project> at <commit>, parsed with <parser and version>; scope <module/path>
- Evidence query (run read-only against the index of that commit):

```cypher
<the query, exactly as run>
```

- Funnel:

| Step | Count |
|---|---:|
| Candidates found | <n> |
| Excluded by rule: <rule 1, e.g. declared by a macro> | <n> |
| Excluded by rule: <rule 2> | <n> |
| Proposed | <n> |
| Rejected in review | <n> |
| **In this PR** | **<n>** |

## 4. Review record
Every proposal, including the rejected ones:

| Symbol | Location | Decision | Reviewer | Note |
|---|---|---|---|---|
| `<qualified name>` | `<file>:<line>` | accepted / rejected | <name> | <one line> |

## 5. Applying the change
- Tool: <e.g. clang-tidy <version>, check `<name>`; or manual>
- Command, exactly as run:

```bash
<command>
```

- Diff: <files changed, insertions, deletions>; edits made by hand beyond the tool: <none / list>

## 6. Verification
| Check | Main branch | With the change |
|---|---|---|
| Configure + build | <rc, warnings> | <rc, warnings> |
| <unit test binary> | <passed/failed/skipped> | <...> |
| <project's own test suite for the module> | <...> | <...> |

Not covered: <what was not built or tested, and why>.

## 7. How this was produced
- Automated: <finding candidates, drafting rationales, applying the edit with tool X, ...>
- By a person: <reviewed every proposal against the source, ran the build and tests, wrote the
  PR description, ...>
- AI assistance: <which steps, which tool, as the project's contribution policy asks>

## 8. Reproduce
```bash
<commands: index the project at <commit>, run the proposer for the module, apply, build, test>
```

## 9. Limits
<What the method cannot see (e.g. methods declared by macros, out-of-class definitions,
generated code), and anything a maintainer should check by eye.>
