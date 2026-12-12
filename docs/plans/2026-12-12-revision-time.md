# Plan: revision time (since when a fact holds, and what went)

Status: **agreed and built 2026-12-12** (`packages/history`: `cg-history`, `cg-when`), except the night
run, which waits for the owner's go-ahead. Section 3 differs from the sketch in
`docs/briefs/2026-12-11-revision-time.md`; section 5 says what was built and how well it dates.

## 1. What was measured

`measure.py` compares consecutive runs; `history.py` replays a Python project commit by commit.
A fact is a node or a link, known by its key (usr, path, id; type, from, to). Co-change counts are
left out, since they come from the commits themselves.

**Very little comes or goes; much more only moves.** Per commit (merges not counted):

| Runs compared | Facts | Came | Went | Something said changed, or only its place |
|---|---|---|---|---|
| FreeCAD, 1 to 10 December, 75 commits | 1.3 million | 87 | 12 | 130 |
| FreeCAD, last night's scope, 30 commits, without control flow | 1.5 million | 81 | 11 | 333 |
| the same, control flow only | 2.0 million | 166 | 96 | 691 |
| OpenSCAD, 41 commits | 113,000 | 16 | 10 | 76 |

FreeCAD has had 223 commits in the last 30 days. Keeping what went would add about 2,500 facts a
month (0.2%), or 24,000 (0.7%) with control flow. Size is no argument against it.

**A whole history fits.** NodeGraphQt, all 474 commits that touch its Python: 5,814 facts hold
today and 8,646 ended (control flow: 19,966 and 36,772). It took 5 and a half minutes.

**Which commit? One night's comparison often knows.** Commits between the two runs that touch the
file a fact is written in:

| | one | several | none |
|---|---|---|---|
| FreeCAD, six comparisons | 91% | 1% | 8% |
| FreeCAD, last night's 30 commits | 36% | 58% | 6% |
| OpenSCAD, seven comparisons | 74% | 17% | 9% |

**Git alone is not enough.** For the 841 calls in today's NodeGraphQt code, the commit that began
the call against what git says with no stored history: `git blame` on the call's line gives the
same commit for 68%, the last commit that changed how often the name occurs in the file
(`git log -S`) for 49%. Blame's misses go both ways: 152 earlier (the line was there before the
call resolved to this function, or before its file or class had its present name), 105 later (the
line was edited), 12 not found.

## 2. What would give wrong dates

- **A better extractor looks like a change in the code.** The same FreeCAD revision before and
  after the 11 December work: 76,000 facts came and 16 went, with no commit between.
  The schema version does not tell: two runs of `bee2c38680` both say 0.7 and differ by 200,000
  Python records. A run has to record which rules made it.
- **Noise.** Compiler-generated members and statics of class templates are seen or not depending
  on which file is parsed first (`docs/graph-gaps.md`, 2026-12-11). Over seven FreeCAD runs 88
  facts went and came back. The facts no commit explains (6 to 9% above) that were looked at
  are mostly of this kind.
- **Keys that are places.** Python ids are paths: rename a file or class and everything in it ends
  and begins again. clang puts file offsets in the keys of statics and locals, so some facts (108 of
  907 that went from FreeCAD, 182 of 423 from OpenSCAD) only moved.
- **A pinned project never changes.** The night run keeps NodeGraphQt at one tag, so it can only
  test this through its history, as above.

## 3. Design

1. **A ledger beside the graph, not closed facts inside it.** The brief's sketch keeps ended facts
   in the graph under their own labels and closes them. Every query would then need one more
   condition: the 40 starter queries, both lifts, the structure step, `cg-tests-for` and anything
   written by hand. One forgotten condition gives a wrong answer with no error. Instead a step
   after the load compares the run with the last one and writes one file per project (SQLite):
   each fact that came or went since the first run, with the revisions on both sides and the
   commits between them that touch its file.
2. **On live facts, one property: `since`**, the commit (or the revision range, when several fit),
   only on facts that came after the first run. No `since` means "there when we began". The load
   goes on replacing a project as now, and the step writes `since` again after it, for every fact
   that came since the first run: about 18,000 more each month at FreeCAD's present pace.
3. **Existence only.** A moved line is not an event. A change in what a fact says (signature,
   complexity) can be recorded later; there are few.
4. **No date rather than a wrong one.** Each run records the revision of the extractor's own code.
   When it differs from the last run's, facts that came are marked `rules changed` and get no
   `since`. A fact no commit explains gets none either. Keys are compared without clang's offsets.
5. **Control flow stays out**: most of the volume, and blocks are named by position.
6. **`cg-when <name>`** answers "since when does A call B" and "what came and went between two
   revisions" from the ledger, and falls back to blame for facts older than it, saying so.
7. **Python can be filled in backwards**, commit by commit, where the history matters. C++ cannot:
   each revision needs a build.

The ledger can be made again only while the run folders exist (21 GB now). Once they are
deleted it is the only copy, so it belongs in the backups.

## 4. Steps

1. Rules revision in the run records; the comparison and the ledger as a package, with tests.
2. Checked on NodeGraphQt's history (against `history.py`) and filled from the FreeCAD and OpenSCAD
   runs on disk: facts begin on 1 December for what schema 0.4 already had.
3. `since` in the schema (same commit), written to a scratch database, then `cg-when` and
   starter queries.
4. The night run: only after the owner's go-ahead.

Not measured: two runs of one revision under today's rules, and how long FreeCAD's Python takes
to replay.

## 5. What was built

**Dates are right where they are given.** `check_dates.py` replays NodeGraphQt's 474 commits to get the
true commit of every fact, then lets a comparison that sees only every Nth commit find it:

| Runs lie | Came or went | One commit named | and it is the right one | Several named | and the right one is among them |
|---|---|---|---|---|---|
| 5 commits apart | 14,872 | 53% | 99.8% | 47% | 100% |
| 20 | 13,452 | 29% | 99.7% | 71% | 99.7% |
| 60 | 10,981 | 13% | 100% | 87% | 99.9% |

This is Python; C++ has effects of headers and parsing noise on top and was not checked this way.

**FreeCAD, 1 to 11 December** (nine runs, three minutes): 6,186 facts came and 853 went. For 95% of
those that came a commit is known, and 5,865 facts in today's graph have a date. OpenSCAD is filled
from the same days. The runs of 10 and 11 December are joined by a second run of `bee2c38680` made
with the new extractors, so the change of rules cost no dates.

**Differences from section 3**
- Two properties, not one: `since_day` beside `since`, because a commit hash cannot be compared.
- For a link, when no commit touches the file it is written in, the file of its other end counts
  too: a call can begin to resolve because the function called has moved.
- The last run's folder is read again for each comparison instead of keeping all its keys.
- Filling Python backwards (section 3, item 7) was not built; `check_dates.py` shows how.

**Limits**
- A change of the loader's own rules (`store/model.py`) needs no care: both runs are built with
  today's loader. A change to an extractor does (`docs/running-the-pipeline.md`).
- The runs before 12 December carry no fingerprint; they were declared comparable after checking
  that no extractor changed between them, and that today's Python extractor gives the same records
  as the last of them.
- Noise in a file that a commit happens to touch gets that commit's date.
