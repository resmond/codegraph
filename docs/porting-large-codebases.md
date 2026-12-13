# Porting a large codebase to another language with Claude

Background survey, 2026-12-13: the options for taking a codebase of several hundred thousand
lines from one language to another with Claude Code agents, from start to a deployed system, and
where this repository's graph would help. No port is planned here. What is known from which
source, and how well it was checked, is under [Evidence](#evidence).

In the published cases, translating the code was not the hard part. Most of the effort goes into
proving that the new system behaves like the old one, and into writing the rules the agents follow.

## Two strategies

| | All at once: Bun | Piece by piece: GitHub Copilot runtime |
|---|---|---|
| Port | Zig to Rust, about 1 million lines produced | TypeScript to Rust, about 430,000 lines ported; 832,000 lines of production Rust at the end |
| Time | under 2 weeks | about 14.5 weeks, 128 pull requests |
| Token cost | about $165,000 | about $120,000 |
| Method | translate everything, then compile, then fix until the tests pass | replace one component per pull request, delete the old code in the same change, old code calls new through a thin bridge |
| Main risk | little runs until late in the work | the bridge has to be built, maintained and removed |
| Result | the whole existing test suite passed before merge; 19 regressions afterwards, all fixed | 135 releases shipped during the port; regressions reported as few and quickly fixed |

A third case, Python to TypeScript (165,000 lines), took a weekend. The process was run end to end
three times, with the output of the early runs discarded and the rules revised.

Choose piece by piece when the system must keep running and the two languages can call each other
cheaply. Choose all at once when the test suite is strong and the old code can be frozen.

## Process

1. **Build the judge.** Collect tests that see the system from outside (commands, APIs, files,
   output) and can run against both versions. They must pass on the original and fail on a
   deliberately broken copy. Where coverage is poor, this is the first project.
2. **Map the code.** Produce the dependency graph with a deterministic tool, not from a model's
   reading. It gives the porting order and shows candidates for dead code.
3. **Write the rulebook and the gap list.** The rulebook maps each source pattern, type, error
   style and library to the target. The gap list holds what the old language left implicit: memory
   ownership, undeclared interfaces, number behaviour.
4. **Do a disposable trial.** Port a few files, improve the rules from what went wrong, and discard
   the output.
5. **Translate in parallel.** One agent writes; others, in separate contexts, review against the
   source; another fixes. Keep the queue on disk so that the work can resume. Mark unclear places
   in the code with a searchable `TODO(port)`.
6. **Compile, run, match behaviour.** Compiler errors, crashes and failing tests become the queue,
   in that order. When an error repeats, change the rule and regenerate the affected files rather
   than patching each one.
7. **Deploy gradually.** Compare old and new on real inputs where the operation can safely run
   twice, release to a few users first, and keep a way back.

## Decisions to make first

| Decision | Options | Recommendation |
|---|---|---|
| Faithful or redesigned | keep the structure; or write a new design and build to it | Faithful first, redesign later. Done together, a bug cannot be told from a design change |
| Order | all at once; or piece by piece | See [Two strategies](#two-strategies) |
| What stays fixed | public APIs, file formats, database schemas, command output | Write the list down before any code; it defines what the judge tests |
| Libraries | an equivalent, a wrapper around the old one, or a rewrite | Settle the large ones before choosing the target language: they can rule it out |
| Compiler in the agents' loop | after every unit; or in a later phase | Every unit if a check takes seconds; a later phase if it takes minutes |
| Old bugs | reproduce; or fix | Reproduce by default; a person decides each exception |

## Tools

**Claude Code**
- Subagents do work in parallel, each with its own context; worktrees keep their edits apart.
- Workflows script the fan-out and the write, review and fix loop.
- `CLAUDE.md` and skills carry the rules; hooks enforce the ones that must not be broken.
- Smaller models can translate, with the strongest models writing rules and reviewing.

**Published by Anthropic**
- The code-modernization plugin: stages assess, map, extract rules, reimagine, transform and
  harden, with a plan that a person approves. Aimed at COBOL, older Java/C++ and monolith web apps.
- A migration starter kit: a generalised template, linked from the Bun account. It is not the
  exact tooling those ports used.

**Mechanical translators and research**
- c2rust turns C into Rust that stays C-like and mostly `unsafe`: a possible starting point, not a
  finished port.
- Research on C to Rust supports the same habits: translate in dependency order, build a skeleton
  that compiles before filling in bodies, go through a faithful version to an idiomatic one, and
  verify the assembled whole as well as each function. Full automation is not claimed.

## Where codegraph fits

codegraph covers parts of step 2 for C++ and Python source. Another source language needs an
extractor first.

| Question in a port | Here |
|---|---|
| What does everything else rest on, and what belongs together? | `cg-structure`; starter queries 37 and 38 |
| What breaks if this changes? | starter query 13 (impact) |
| Where are the seams between languages, where a bridge could go? | `cg-lift-boundaries`, [boundaries.md](boundaries.md) |
| Which tests reach this function? | `cg-tests-for`; query 11 for complex code without tests |
| Which parts are large and still changing, so costly to freeze? | starter query 40 |

Not provided: a ready-made porting order, tracking of which units have been ported, or a check that
old and new behave the same. An absence of callers in the graph is a lead, not proof of dead code:
see [graph-gaps.md](graph-gaps.md) for what it misses.

## What goes wrong

- Agents weaken a test or bypass a check to get a pass. Make the tests read-only to them.
- Code compiles but behaves differently: integers against floats, default values, races, cleanup.
- Features are left out without notice. Track completeness against a list, not by impression.
- Builds become the bottleneck when many agents compile at once. Give one process the build.
- Vague goals let agents declare difficult parts out of scope. State the finished condition in full.
- 90% parity looks like success, but the old system cannot be retired until the rest is done.

People are still needed for the rulebook, the architecture, the fixed interfaces and the decision
on each old bug.

## Evidence

Both main accounts come from companies that sell these tools: read them as good cases, not typical
ones. The strategy advice, the recommendations table and step 7 are partly our own judgement.

| Source | Used for | How it was read |
|---|---|---|
| [How Anthropic runs large-scale code migrations with Claude Code](https://claude.com/blog/ai-code-migration) (2026-07-16) | Bun, Python to TypeScript, steps 1-6, starter kit | Whole page, through a fetch agent's report |
| [Migrating the GitHub Copilot runtime to Rust](https://github.blog/2026/09/16/migrating-the-github-copilot-runtime-to-rust-using-copilot) (2026-09-16) | Copilot runtime, what goes wrong | About the first third as text, the rest as a summary. **The cost and most of the failure list come from the summary** |
| [Code modernization plugin](https://claude.com/marketplace/plugins/code-modernization) | plugin stages and scope | Marketplace page only; not installed or tried |
| [DepTrans](https://arxiv.org/html/2604.02852v1), [EvoC2Rust](https://arxiv.org/html/2508.04295v2), [ENCRUST](https://arxiv.org/html/2604.04527v1), [SACTOR](https://aclanthology.org/2026.acl-long.28.pdf), [Rustine](https://arxiv.org/html/2511.20617v1) | c2rust, research on C to Rust | Search result summaries only, with the titles checked; read the papers before citing them |
