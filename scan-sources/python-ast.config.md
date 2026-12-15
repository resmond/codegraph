# Python ast configuration - what is offered and what we set

<!-- Generated from python-ast.config.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** Python 3.13.18 (CPython, uv-managed); module ast  
**Checked against:** codegraph@2f4c22c, 2026-12-15  
**Run by:** `cg-extract-py`, `cg-lift-boundaries`  
**Upstream:** [ast - Abstract syntax trees (Python 3.13 documentation)](https://docs.python.org/3.13/library/ast.html); [Doc/library/ast.rst at v3.13.18](https://github.com/python/cpython/blob/v3.13.18/Doc/library/ast.rst); [warnings - Warning control](https://docs.python.org/3.13/library/warnings.html)

cg-extract-py reads each Python file a project's profile names (git ls-files with the profile's pathspecs, minus its excludes) and parses it with ast.parse, one file at a time in one process. A file that does not parse is written as a pyerror record and skipped; the run goes on. cg-lift-boundaries parses a few of FreeCAD's files again (its PLY grammar and CSG exporter, csg.py) to find what they read and write. Three things decide what ast sees: the interpreter that runs (its grammar is the one used), the parameters of the parse call, and the process settings around it (warnings, recursion limit). In the last night runs nothing failed to parse (FreeCAD 1939 files, LinuxCNC 407). cg-scan-types and the store's type helpers also call ast, but not in the night run, and are not covered here. How the output is read: python-ast.output.md.

Set up or read in: `pyproject.toml`, `packages/extract-py/src/codegraph_extract_py/__init__.py`, `packages/extract-py/src/codegraph_extract_py/flow.py`, `packages/extract-py/src/codegraph_extract_py/receivers.py`, `packages/boundaries/src/codegraph_boundaries/csg.py`

Status: **chosen** = set on purpose; **declined** = considered and left unset, with a reason; **unreviewed** = left unset and nobody has recorded looking at it.

| Status | Options |
|---|---|
| chosen | 3 |
| declined | 0 |
| unreviewed | 7 |

## Which Python parses

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `requires-python` - setting | chosen | >=3.13 (3.13.18 in use) | Whatever Python uv finds or installs that satisfies the workspace's requirement. | The interpreter uv runs the tools with. ast.parse accepts that interpreter's grammar, so the version decides which syntax parses at all. |

- `requires-python` - note: Newer syntax than the interpreter (a 3.14 feature in a project) fails as a pyerror; so does code only Python 2 accepted (print statements). Neither occurred in the last runs. No .python-version file pins the minor release, so an upgrade of uv's Python changes the grammar and the node classes (python-ast.output.md) without a commit here.

## The parse call

ast.parse(source, filename='<unknown>', mode='exec', *, type_comments=False, feature_version=None, optimize=-1), which is compile() with ast.PyCF_ONLY_AST. One call per file (cg-extract-py main; csg.py for cg-lift-boundaries).

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `source` - parameter | chosen | The file's bytes (cg-extract-py); a str read by codegraph (csg.py). | Required. | The text to parse, as str or bytes. Bytes are decoded by the parser itself, following the file's coding declaration (PEP 263) or byte order mark, defaulting to UTF-8. |
| `filename` - parameter | chosen | The path relative to the checkout (cg-extract-py); not set in csg.py. | '<unknown>' | The file name shown in a SyntaxError and in warnings. |
| `mode` - parameter | unreviewed |  | 'exec' | What kind of code to parse: 'exec' (a module), 'eval' (one expression), 'single' (one interactive statement) or 'func_type' (a PEP 484 signature type comment). |
| `type_comments` - parameter | unreviewed |  | False; the comments are ignored and type_comment is always None. | Also parse PEP 484 and PEP 526 type comments (# type: int) into the type_comment field of the nodes that can carry one, and # type: ignore comments into Module.type_ignores. |
| `feature_version` - parameter | unreviewed |  | None; the running interpreter's grammar. | Parse with an older Python version's grammar, as (major, minor), best effort; the lowest supported is (3, 7). |
| `optimize` - parameter | unreviewed |  | -1; the tree is returned as parsed. | Optimise the tree before returning it, as compile() would at that level (constant folding; level 2 also drops docstrings); new in 3.13. |
| `PyCF_ALLOW_TOP_LEVEL_AWAIT` - flag-value | unreviewed |  | Off; top-level await is a SyntaxError. | Accept await, async for and async with at the top level of a module; only through compile() with ast.PyCF_ONLY_AST, which ast.parse does not offer. |

- `source` - note: With bytes, a Latin-1 file that says so in its coding line still parses; column offsets are UTF-8 byte offsets either way.
- `filename` - note: Makes the pyerror records and the SyntaxWarning lines in the night log name the file.
- `mode` - note: 'exec' is what a file is; the others are for fragments.
- `type_comments` - note: Older code annotated by comment (common before Python 3.5) would give the receivers more types. A misplaced type comment then becomes a SyntaxError, so files that parse today could fail.
- `feature_version` - note: Would reject syntax newer than a project's own minimum Python, which the projects' CI already does; it cannot parse Python 2.
- `optimize` - note: Would change what is recorded (folded constants, missing docstrings for pymod.doc and get_docstring), so it would be wrong for facts about the source.
- `PyCF_ALLOW_TOP_LEVEL_AWAIT` - note: Only notebooks and REPL snippets use it; project files cannot.

## Settings around the parse

Not parameters of the call, but they decide what happens while it runs. cg-extract-py catches SyntaxError and ValueError (a null byte in the source) per file; anything else stops the run.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `warnings filter (SyntaxWarning)` - setting | unreviewed |  | Shown once per location, on stderr. | What happens to warnings the compiler emits while parsing, such as an invalid escape sequence in a string ('\.'): shown, ignored, or raised as an error. |
| `sys.setrecursionlimit` - setting | unreviewed |  | 1000 | How deep Python code may recurse. The parser has its own fixed nesting limit and gives a SyntaxError ('too many nested parentheses') past it; ast.unparse and recursive visitors are bound by this limit and raise RecursionError. |

- `warnings filter (SyntaxWarning)` - note: They land in the night run's extract log; the file still parses. The last FreeCAD run had one (src/Tools/fcbt/DistTools.py:168, invalid escape sequence). Recording them as facts would be a filter with a recording handler.
- `sys.setrecursionlimit` - note: cg-extract-py walks trees with its own stacks, but ast.unparse (callee and base text) is recursive: a deeply nested expression would raise RecursionError, which is not caught and would stop the project's extract.

## Set per stream

Profile keys each stream sets for each of its projects (codegraph_schema/projects/*.toml). They are codegraph's options, not ast's, but they decide which files are parsed and what module each becomes. Every key a profile sets under [python] must be listed here (checked). flow.load is listed too: it decides whether the control flow built from the tree is loaded.

The values each stream gives them: [streams/](streams/).

| Profile key | Meaning | When not set |
|---|---|---|
| `python.paths` | git pathspecs of the files to parse (git ls-files in the checkout); an empty list means the project's Python is not indexed. | No Python parsed. |
| `python.exclude` | Path prefixes left out of what the pathspecs list (vendored code). | None left out. |
| `python.strip_prefix` | Prefix taken off a file's path before it becomes a module id, so that the id is the import name (src/Mod/Part/Init.py -> Mod.Part.Init). | Nothing taken off. |
| `flow.load` | Whether cg-load takes the control-flow records (flow.jsonl: pyblock, pyflow) with the facts. They are written either way. | false |
