# git output - what the calls give back and what codegraph uses

<!-- Generated from git.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** git 2.53.0  
**Checked against:** codegraph@d7a07ea, 2026-12-15  
**Run by:** `cg-extract-git`, `cg-history`, `cg-extract-py`, `cg-lift-boundaries`, `scripts/nightly.sh`  
**Upstream:** [Documentation/pretty-formats.adoc at v2.53.0](https://github.com/git/git/blob/v2.53.0/Documentation/pretty-formats.adoc); [git-log, Generating patch text / --numstat](https://git-scm.com/docs/git-log); [git-describe](https://git-scm.com/docs/git-describe); [git-status, porcelain format](https://git-scm.com/docs/git-status#_porcelain_format_version_1)

Each git call gives back text in a documented layout. cg-extract-git reads one long git log: a header line per commit in its own --format, then one --numstat line per file. From it come churn per file (commits, lines added and deleted, first and last author time, authors, top three authors) and co-change pairs, which the loader puts on File nodes and CO_CHANGED relations. cg-history reads the commits between two runs' revisions, and the other calls give names, file lists and file contents. This page lists every commit placeholder git offers for --format, with git's own meaning and whether codegraph uses it, then the layouts of the other outputs. Nothing per commit reaches the graph today: Commit and Repository are planned in the fact schema.

Set up or read in: `packages/extract-git/src/codegraph_extract_git/__init__.py`, `packages/history/src/codegraph_history/compare.py`, `packages/history/src/codegraph_history/cli.py`

| Group | Offered | Consumed |
|---|---|---|
| [Commit placeholders of --format](#commit-placeholders) | 60 | 6 |
| [Literal placeholders of --format](#format-literals) | 4 | 1 |
| [--numstat lines](#numstat) | 3 | 3 |
| [What the other calls give back](#other-calls) | 8 | 8 |

<a id="commit-placeholders"></a>

## Commit placeholders of --format

Everything --format can print about a commit. The night run's history uses three; cg-history four more. The rest (dates in other forms, emails, committer, signatures, notes, reflog) is not read.

Offered by: git log --format (pretty-formats.adoc, "Placeholders that expand to information extracted from the commit")

### Consumed (6)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `%H` | Commit hash | Commit hash: the header of each commit (cg-extract-git); the commits between two runs and described commits (cg-history) |  | __init__.py, compare.py |
| `%h` | Abbreviated commit hash | Short hash in cg-history's explanations |  | compare.py |
| `%aN` | Author name (respecting .mailmap, see git-shortlog or git-blame) | Author, as .mailmap maps it: authors per file and the top three | code:File | __init__.py |
| `%at` | Author date, UNIX timestamp | Author time, seconds since 1970: first and last change of a file | code:File | __init__.py |
| `%cs` | Committer date, short format (YYYY-MM-DD) | Committer day of a run's revision (the ledger) and of described commits |  | cli.py, compare.py |
| `%s` | Subject | Subject of a described commit in cg-history's explanations |  | compare.py |

### Offered, not consumed (54)

| Element | Meaning |
|---|---|
| `%T` | Tree hash |
| `%t` | Abbreviated tree hash |
| `%P` | Parent hashes *Parents are not read; merges are left out instead (--no-merges).* |
| `%p` | Abbreviated parent hashes |
| `%an` | Author name *%aN is used instead; the same today, as no checkout has a .mailmap.* |
| `%ae` | Author email |
| `%aE` | Author email (respecting .mailmap, see git-shortlog or git-blame) |
| `%al` | Author email local-part (the part before the @ sign) |
| `%aL` | Author local-part (see %al) respecting .mailmap, see git-shortlog or git-blame) |
| `%ad` | Author date (format respects --date= option) |
| `%aD` | Author date, RFC2822 style |
| `%ar` | Author date, relative |
| `%ai` | Author date, ISO 8601-like format |
| `%aI` | Author date, strict ISO 8601 format |
| `%as` | Author date, short format (YYYY-MM-DD) |
| `%ah` | Author date, human style (like the --date=human option of git-rev-list) |
| `%cn` | Committer name |
| `%cN` | Committer name (respecting .mailmap, see git-shortlog or git-blame) |
| `%ce` | Committer email |
| `%cE` | Committer email (respecting .mailmap, see git-shortlog or git-blame) |
| `%cl` | Committer email local-part (the part before the @ sign) |
| `%cL` | Committer local-part (see %cl) respecting .mailmap, see git-shortlog or git-blame) |
| `%cd` | Committer date (format respects --date= option) |
| `%cD` | Committer date, RFC2822 style |
| `%cr` | Committer date, relative |
| `%ct` | Committer date, UNIX timestamp *Author time is used, not commit time: a rebased or cherry-picked change keeps its author time.* |
| `%ci` | Committer date, ISO 8601-like format |
| `%cI` | Committer date, strict ISO 8601 format |
| `%ch` | Committer date, human style (like the --date=human option of git-rev-list) |
| `%d` | Ref names, like the --decorate option of git-log |
| `%D` | Ref names without the " (", ")" wrapping. |
| `%(decorate)` | Ref names with custom decorations. |
| `%(describe)` | Human-readable name, like git-describe; empty string for undescribable commits. |
| `%S` | Ref name given on the command line by which the commit was reached (like git log --source), only works with git log |
| `%e` | Encoding |
| `%f` | Sanitized subject line, suitable for a filename |
| `%b` | Body *Message bodies are not read (trailers such as Co-authored-by are lost).* |
| `%B` | Raw body (unwrapped subject and body) |
| `%N` | Commit notes |
| `%GG` | Raw verification message from GPG for a signed commit |
| `%G?` | Show "G" for a good (valid) signature, "B" for a bad signature, "U" for a good signature with unknown validity, "X" for a good signature that has expired, "Y" for a good signature made by an expired key, "R" for a good signature made by a revoked key, "E" if the signature cannot be checked (e.g. missing key) and "N" for no signature |
| `%GS` | Show the name of the signer for a signed commit |
| `%GK` | Show the key used to sign a signed commit |
| `%GF` | Show the fingerprint of the key used to sign a signed commit |
| `%GP` | Show the fingerprint of the primary key whose subkey was used to sign a signed commit |
| `%GT` | Show the trust level for the key used to sign a signed commit |
| `%gD` | Reflog selector, e.g., refs/stash@{1} or refs/stash@{2 minutes ago}; the format follows the rules described for the -g option. |
| `%gd` | Shortened reflog selector; same as %gD, but the refname portion is shortened for human readability (so refs/heads/master becomes just master). |
| `%gn` | Reflog identity name |
| `%gN` | Reflog identity name (respecting .mailmap, see git-shortlog or git-blame) |
| `%ge` | Reflog identity email |
| `%gE` | Reflog identity email (respecting .mailmap, see git-shortlog or git-blame) |
| `%gs` | Reflog subject |
| `%(trailers)` | Display the trailers of the body as interpreted by git-interpret-trailers. *Could give co-authors and reviewers.* |

<a id="format-literals"></a>

## Literal placeholders of --format

Characters the format puts between the placeholders.

Offered by: pretty-formats.adoc, placeholders that expand to a single literal character

### Consumed (1)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `%xNN` | %x followed by two hexadecimal digits is replaced with a byte with the hexadecimal digits' value. | %x01 and %x02 separate commits and fields in cg-history's output (bytes that never occur in a subject) |  | compare.py |

### Offered, not consumed (3)

| Element | Meaning |
|---|---|
| `%n` | Newline. |
| `%%` | A raw %. |
| `colour, padding and wrapping (%C..., %<(...), %>(...), %w(...), %m)` | Layout for people: colours, column widths, line wrapping, left and right marks. |

<a id="numstat"></a>

## --numstat lines

One line per file a commit changed, after the commit's header line: added, tab, deleted, tab, path.

Offered by: git diff --numstat, as git log prints it per commit

### Consumed (3)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `added` | Number of lines added; - for a binary file. | Summed per file into churn.added (a - counts 0) | code:File | __init__.py |
| `deleted` | Number of lines deleted; - for a binary file. | Summed per file into churn.deleted | code:File | __init__.py |
| `path` | The file's path from the top of the checkout; quoted in C style when it holds unusual bytes (core.quotePath), shown as old => new when renames are detected. | The file of churn and co-change, kept only if it ends in one of git.suffixes; the commit's files form its co-change pairs (Non-ASCII paths come out as UTF-8 (core.quotePath=false); a path with a tab, newline or double quote is still quoted, and renames are not detected (git.config.md).) | code:File, code:co_changed | __init__.py |

<a id="other-calls"></a>

## What the other calls give back

### Consumed (8)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `describe --tags --always` | The nearest tag, then -N-gHASH when the commit is N commits past it (FreeCAD now, weekly-2026.12.09-115-g3a62306260); the abbreviated hash alone when no tag is reachable. | rev of every run record; cg-history reads the hash back out of it (A tag added upstream changes the name of the same commit; cg-history resolves names to hashes.) |  | nightly.sh, extract-git, extract-py, extract-cpp |
| `rev-parse --short=10 HEAD` | The commit hash, abbreviated to 10 characters or more if needed to be unique. | The run folder's name (runs/DATE-PROJECT-HASH) |  | nightly.sh |
| `status --porcelain --untracked-files=no` | One line per changed tracked file: two status letters (index, worktree), a space, the path; stable across git versions. | Only whether there is any output: the checkout is synced only when there is none |  | nightly.sh |
| `ls-files` | Tracked paths, one per line, relative to the checkout. | The Python files cg-extract-py parses (split on whitespace) (Split on whitespace and not NUL-separated: a path with a space or quoting would break (none in the projects' Python paths today).) | code:File, code:Module, code:module_contains, code:py_declared_in | extract-py |
| `ls-tree -r --name-only` | Every path in a commit's tree, one per line. | The .pyi stubs and named files cg-lift-boundaries reads at the run's revision |  | boundaries io.py |
| `show SHA:PATH` | The file's content in that commit. | The text cg-lift-boundaries parses, as of the run's revision |  | boundaries io.py |
| `log --name-only OLD..NEW` | Each commit's header (our format) followed by the paths it changed, one per line. | cg-history: which files changed between two runs, to tell code changes from extractor changes |  | compare.py |
| `merge-base --is-ancestor` | Exit status only: 0 when the first commit is an ancestor of the second, 1 when not. | cg-history: whether a run's revision is older than another's |  | compare.py |
