# git configuration - what is offered and what we set

<!-- Generated from git.config.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** git 2.53.0  
**Checked against:** codegraph@6fbe3b3, 2026-12-15 (options reviewed)  
**Run by:** `scripts/nightly.sh (sync, run folder)`, `cg-extract-git`, `cg-extract-py`, `cg-extract-cpp`, `cg-history`, `cg-lift-boundaries`  
**Upstream:** [git-log](https://git-scm.com/docs/git-log); [git-fetch](https://git-scm.com/docs/git-fetch); [git-merge](https://git-scm.com/docs/git-merge); [git-describe](https://git-scm.com/docs/git-describe); [git-config](https://git-scm.com/docs/git-config); [gitmailmap](https://git-scm.com/docs/gitmailmap)

The night run calls git in four ways. It syncs each project's checkout (only when nothing local can be lost), names each run by the checkout's revision, reads the history of the profile's paths with git log --numstat (cg-extract-git: churn per file and co-change pairs), and reads trees and file lists at a revision (cg-extract-py's file list, cg-lift-boundaries' files, cg-history's commits between two runs). git is the system's (Ubuntu) and runs with the user's ordinary configuration; on 2026-12-15 no configuration key that changes these outputs was set (log.*, diff.renames, core.quotePath, mailmap.*). cg-when also calls git blame, on demand only; it is not covered here. How the output is read: git.output.md.

Set up or read in: `scripts/nightly.sh`, `packages/extract-git/src/codegraph_extract_git/__init__.py`, `packages/extract-py/src/codegraph_extract_py/__init__.py`, `packages/extract-cpp/src/codegraph_extract_cpp/run.py`, `packages/history/src/codegraph_history/compare.py`, `packages/history/src/codegraph_history/cli.py`, `packages/boundaries/src/codegraph_boundaries/io.py`

Status: **chosen** = set on purpose; **declined** = considered and left unset, with a reason; **unreviewed** = left unset and nobody has recorded looking at it.

| Status | Options |
|---|---|
| chosen | 21 |
| declined | 7 |
| unreviewed | 0 |

## Which git, with which configuration

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `git --version` - setting | declined | 2.53.0 (Ubuntu package) | The system's git. | The installed git; options and output formats are those of its release. |
| `GIT_CONFIG_GLOBAL / GIT_CONFIG_NOSYSTEM` - setting | declined |  | The system, global (~/.gitconfig) and repository configuration all apply. | Point git at another global configuration file, or skip the system one, so that the user's settings do not apply. |

- `git --version` - why: Not pinned: the test fails when git is upgraded without a refresh (review 2026-12-15).; note: Not pinned or checked by codegraph; an upgrade without a refresh fails the test.
- `GIT_CONFIG_GLOBAL / GIT_CONFIG_NOSYSTEM` - why: The explicit flags cover the keys that matter, and nothing relevant is set (review 2026-12-15).; note: Keys such as diff.renames, core.quotePath, log.showSignature or mailmap.file would change what the calls give back. Today the explicit flags (--no-renames, the --format) cover the ones that matter most; the rest would change silently.

## Syncing a checkout (scripts/nightly.sh, step 1)

Per project, before the build. The profile's sync.policy decides: follow fast-forwards a branch, pin checks out a fixed ref.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `status --porcelain --untracked-files=no` - argument | chosen | Any output means "local changes" - the checkout is left as it is (return 3). | Untracked files are listed too. | List changed tracked files in a stable format; with --untracked-files=no new files are not listed. |
| `fetch --quiet origin BRANCH` - argument | chosen |  | Fetch every branch the remote's refspec names. | Download the branch from origin and update origin/BRANCH; tags that point into the fetched history come along (automatic tag following). |
| `merge --ff-only` - argument | chosen |  | Merge, creating a merge commit when the branches diverged. | Move the branch to origin/BRANCH only if no merge commit is needed; fail otherwise. |
| `checkout --quiet REF` - argument | chosen | The profile's sync.ref, for pin projects. | Not used for follow projects. | Check out a fixed tag or commit (a detached HEAD). |
| `--recurse-submodules / submodule update` - argument | chosen | git submodule update --init --recursive, after each fast-forward or pinned checkout | Submodules stay where they are. | Also move the submodules to the commits the new revision records. |
| `fetch --prune` - argument | declined |  | Kept. | Remove remote-tracking branches that no longer exist on the remote. |

- `status --porcelain --untracked-files=no` - why: "Only when nothing local can be lost" (nightly.sh, step 1).; note: Untracked files do not block a sync; a fast-forward or checkout does not touch them.
- `merge --ff-only` - why: "Only when nothing local can be lost" (nightly.sh, step 1).
- `--recurse-submodules / submodule update` - why: So that the build and the C++ parse see the submodule commits the synced revision records (review 2026-12-15).; note: Without it, a bumped submodule also shows as a local change, and the next night's clean check would leave the checkout as it is.
- `fetch --prune` - why: Nothing reads the other remote-tracking branches (review 2026-12-15).; note: Only one branch is fetched; nothing else reads remote-tracking branches.

## Naming the revision of a run

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `describe --tags --always` - argument | chosen | The rev of every run record and of the night log. | Only annotated tags; an error when none is reachable. | Name a commit by the nearest tag reachable from it (lightweight tags too, with --tags), plus the number of commits since and the abbreviated hash; with --always, the abbreviated hash when no tag is reachable. |
| `rev-parse --short=10 HEAD` - argument | chosen | The run folder's name (runs/DATE-PROJECT-HASH). | The full hash. | The checkout's commit hash, abbreviated to at least 10 characters. |

## Reading history (cg-extract-git)

One git log over the whole history of the profile's git.paths, parsed as it streams. Only files whose name ends in one of git.suffixes are counted.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `--no-merges` - argument | chosen |  | Merges are listed. | Leave out commits with more than one parent. |
| `--numstat` - argument | chosen |  | No file list. | For each file a commit changed, lines added, lines deleted and the path. |
| `--no-renames` - argument | chosen |  | Detected (diff.renames is true by default since git 2.9). | Do not detect renames; a renamed file is a deletion and an addition. |
| `--format=@@%H%x09%at%x09%aN` - argument | chosen | "@@" hash, tab, author time, tab, author name | The medium format (several lines, for people). | One header line per commit in our own layout: a marker, the hash, the author time and the author name (see git.output.md, commit placeholders). |
| `--first-parent` - argument | declined |  | Every commit reachable. | Follow only the first parent of merges, i.e. the history of the branch itself. |
| `-w / --ignore-all-space` - argument | declined |  | Every changed line counts. | Ignore whitespace when comparing lines, so reformatting does not count. |
| `-z / core.quotePath=false` - argument | chosen | -c core.quotePath=false (cg-extract-git) | Quoted. | Separate fields with NUL and print paths as they are. Otherwise a path with unusual characters (by default any byte above 0x7F) is quoted, in C style, in double quotes. |
| `.mailmap / mailmap.file` - setting | declined |  | The checkout's .mailmap, if it has one. | Map the names and emails authors used over the years to one canonical identity; %aN uses it. |
| `cg-extract-git --since` - argument | declined | Not passed by the night run. | All history. | Only commits after this date (git log --since). |
| `cg-extract-git --max-files` - argument | chosen | 30 | 30 | codegraph's own: a commit that touches more files than this adds no co-change pairs (it still counts as churn). |
| `cg-extract-git --min-pair` - argument | chosen | 3 | 3 | codegraph's own - a file pair is written only if changed together this often. |

- `--no-merges` - note: git log prints no file list for a merge unless asked (--diff-merges), so merges would add nothing but to the run record's commit count.
- `--no-renames` - note: A renamed file starts its history again (docs/extraction-tools.md, section 5). With detection, numstat prints "old => new" paths, which the parser does not read.
- `--first-parent` - why: Co-change needs each commit of a merged branch (review 2026-12-15).; note: Would drop the commits of merged branches and count each merge as one change instead.
- `-w / --ignore-all-space` - why: A reformat is still a change people had to review; ignoring it would drop about 1.4% of FreeCAD's file lines (5,481 of 398,335) and make the read 18% slower, 149 s instead of 126 s (review 2026-12-15).; note: Mass reformatting adds churn to every file it touches; --max-files keeps it out of co-change but not out of churn.
- `-z / core.quotePath=false` - why: A non-ASCII path must match its File in the graph; one argument does it (review 2026-12-15).; note: Paths with a tab, newline or double quote are still quoted; -z would cover those but needs a new parser. cg-history's --name-only read is not changed.
- `.mailmap / mailmap.file` - why: No checkout has one upstream; writing our own would be a private correction of their history (review 2026-12-15).; note: None of the checkouts has one, so the same person under two spellings counts twice.
- `cg-extract-git --since` - why: First and last change per file need the whole history; the read takes about 2 minutes for FreeCAD (review 2026-12-15).; note: Every night reads the whole history again.
- `cg-extract-git --max-files` - why: Such commits are mass reformatting and moves (cg-extract-git's docstring).

## Reading files and commits at a revision

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `ls-files PATHSPEC...` - argument | chosen | The profile's python.paths (cg-extract-py). | Every tracked file. | The tracked files of the working tree that match the pathspecs. |
| `ls-tree -r --name-only SHA` - argument | chosen | cg-lift-boundaries, to find the .pyi stubs and named files at the run's revision. | One level, with modes and object names. | Every file path in the commit's tree, recursively. |
| `show SHA:PATH` - argument | chosen | cg-lift-boundaries reads the files at the run's revision, not the working tree. | Not applicable. | A file's content as it was in that commit. |
| `log --no-merges --no-renames --name-only OLD..NEW` - argument | chosen | cg-history, to tell a fact that changed with the code from one the extractor changed. | Not applicable. | The commits reachable from NEW but not OLD, each with the paths it changed. |
| `rev-parse --verify REV^{commit}` - argument | chosen | cg-history turns the run's described rev back into a hash. | Not applicable. | The full hash of a revision, or an error if it is not a commit. |
| `merge-base --is-ancestor A B` - argument | chosen | cg-history, to tell whether one run is older than another in history. | Not applicable. | Exit status 0 if A is an ancestor of B, 1 if not. |
| `log -1 --format=%cs REV` - argument | chosen | cg-history's ledger records the day of each run's revision. | Not applicable. | The committer date of one commit, as YYYY-MM-DD. |

## Set per stream

Profile keys each stream sets for each of its projects (codegraph_schema/projects/*.toml). Every key a profile sets under [git] and [sync] must be listed here (checked). root is listed too: it is the checkout every call runs in.

The values each stream gives them: [streams/](streams/).

| Profile key | Meaning | When not set |
|---|---|---|
| `root` | The checkout, with full history (git log reads all of it). | Required. |
| `git.paths` | Pathspecs whose history is read (git log -- PATHS). | src |
| `git.suffixes` | File name endings counted; other files in the log are skipped. | .cpp, .cxx, .h, .hpp, .py, .pyi, .ui, .xml (CODE_SUFFIXES) |
| `sync.policy` | follow (fast-forward sync.branch) or pin (check out sync.ref). | Required for the sync step. |
| `sync.branch` | The branch a follow project must be on and is fast-forwarded to. | Required for follow. |
| `sync.ref` | The tag or commit a pin project is checked out at. | Required for pin. |
