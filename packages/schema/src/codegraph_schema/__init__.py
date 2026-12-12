"""Fact records shared by all extractors and the loader.

Every output file is JSON Lines; each line is one record with a type key ``t``.
Records are regenerable facts (decision §2): they can be deleted and rebuilt at any time.

Record types (schema 0.5):
  run       one per run: tool, versions, source revision, start time, settings, rules (a
            fingerprint of the extractor's code: rules.py)
  tu        one per C++ translation unit: parse time, diagnostics, counts
  sym       a declaration or definition: usr, kind, name, qname, file, line range, flags
  edge      k = contains | inherits | calls | uses_type | includes | imports | overrides
            calls: n (call count) and sites (unique "file:line:col" of each call, max 200)
            overrides: method -> the base-class method it directly overrides (0.2)
            includes: one per #include line, with its line, even when the header was
            already included (0.3; earlier runs list only headers actually entered)
            refs: function or variable -> function it names without calling it, with n and
            sites like calls (0.5)
  callarg   a call with a string literal, enum constant or function among its arguments: src,
            callee, site, args (each {"s"}, {"enum"}, {"fn", "name"} or null) (0.5)
  init      a namespace-scope variable with a brace initialiser holding strings or functions:
            var, type, file, line, rows (lists of values as in callarg, plus {"field", "path"}
            for offsetof) (0.5)
  ret       a function returns a string literal: src, site, s (0.5). callarg, init and ret are
            facts for the boundary lift, not loaded
  pymod / pyclass / pyfunc   Python module, class (with base_ids, 0.5), function
  pycall    a Python call: src, callee text, line, col, tier (local | import | self | name),
            target (local / import) or cls (self), name (0.5)
  churn     per-file git statistics; cochange: file pair changed together
  pyblock   a basic block of a Python function (flow.jsonl): id = <function id>#<key>, fn, key,
            kind (entry | exit | code | loop | handler), line, end, stmts, idom, every_path,
            every_exit, reachable (0.6)
  pyflow    an edge between two blocks of one function: a, b, kind (0.6)
  edge writes / reads   C++: a function writes or reads a field or a namespace- or class-scope
            variable of the project: src, dst, dst_name, n, sites, ops on writes (assign |
            compound | incdec | init | call | part) (0.7)
  pyattr    Python attribute access in one scope: src, cls, base (self | cls | class | source
            text of another object), name, write, ops (assign | augment | del | item | call |
            define), lines, recv (origins of another object: extract-py's receivers.py) (0.7)
  pyret     What a Python function returns: src, recv (origins) (0.7)
  pyfield   What a class's attribute is given, in its body or by self.name = ...: cls, name,
            recv (origins; null when one value is not understood) (0.7)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import IO, Any

SCHEMA_VERSION = "0.7"

__all__ = ["SCHEMA_VERSION", "JsonlWriter", "dumps", "module_of"]


def module_of(rel: str) -> str:
    """Workbench or top-level area of a path relative to the FreeCAD checkout.

    src/Mod/Part/... -> Mod/Part, src/App/... -> App, build/.../src/Gui/... -> Gui,
    tests/... -> tests.
    """
    parts = rel.split("/")
    if parts[:2] == ["src", "Mod"] and len(parts) > 2:
        return "Mod/" + parts[2]
    if parts[0] == "src" and len(parts) > 1:
        return parts[1]
    if parts[0] == "build":
        try:
            i = parts.index("src")
            return module_of("/".join(parts[i:]))
        except ValueError:
            return "build"
    return parts[0]


def dumps(record: dict[str, Any]) -> str:
    return json.dumps(record, separators=(",", ":"), ensure_ascii=False)


class JsonlWriter:
    """Write records to ``path`` atomically: a ``.tmp`` file renamed on close."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh: IO[str] = self.tmp.open("w", encoding="utf-8")
        self.count = 0

    def write(self, record: dict[str, Any]) -> None:
        self._fh.write(dumps(record))
        self._fh.write("\n")
        self.count += 1

    def close(self) -> None:
        self._fh.close()
        self.tmp.replace(self.path)

    def abort(self) -> None:
        self._fh.close()
        self.tmp.unlink(missing_ok=True)

    def __enter__(self) -> JsonlWriter:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.close()
        else:
            self.abort()
