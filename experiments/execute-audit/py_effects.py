"""Python half of the execute() audit: what a proxy's ``execute(self, obj)`` changes.

Pure rules over a run's Python records (``python.jsonl``) and the graph's resolved calls. The
recomputed object is the parameter after ``self``; it is followed into the methods and
functions it is passed to. An attribute written on anything else is another object's when the
place it came from says so, or (``likely``) when only its name says so.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict, deque
from dataclasses import replace

from codegraph_store.pynames import PyNames
from cpp_effects import WRITTEN, Effect, Source, last_name

DOC_CALLS = {
    "copyObject", "moveObject", "removeObject", "openTransaction", "commitTransaction",
    "abortTransaction", "mergeProject", "undo", "redo",
}  # fmt: skip
STRUCTURE = {"addProperty", "removeProperty", "renameProperty", "addExtension"}
TOUCH = {"touch", "enforceRecompute", "purgeTouched"}
GROUP = {"addObjects", "removeObjects", "setObjects", "newObject", "removeObjectsFromDocument"}
FILE_CALLS = re.compile(r"^(os\.(remove|unlink|rename|replace|mkdir|makedirs|rmdir)|shutil\.)")
PROCESS = re.compile(r"^(subprocess\.|os\.system)")
# Attributes whose value is a copy (geometry, placement, vectors): changing it changes nothing
VALUES = re.compile(
    r"(\.|^)(Shape|Placement|Rotation|Matrix|BoundBox|Points|Path|Curve|Surface|Mesh|Color|Axis"
    r"|copy\(\)|toShape\(\)|(Faces|Edges|Vertexes|Wires|Solids|Commands|SubShapes)(\[0\])?)"
    r"(\[0\])?$"
)
MADE = re.compile(
    r"^(FreeCAD(?!\.(ActiveDocument|getDocument))|App|Part|Path|Mesh|DraftVecUtils|DraftGeomUtils|lazy_loader)\b.*\)(\[0\])?$"
)
RESULT = {"Shape", "Path", "Mesh", "FemMesh"}
AMBIGUOUS = {
    "Placement",
    "Name",
    "Label",
    "Radius",
    "Base",
    "Rotation",
    "Color",
    "Center",
    "Axis",
    "Tolerance",
}
MAX_DEPTH = 6
_PARAM = re.compile(r"^_param_\('([^']+)', '(\w+)', (-?\d+)\)")


class PyAudit:
    def __init__(
        self,
        records: list[dict],
        calls: list[dict],  # PY_CALLS rows
        source: Source,
        properties: set[str],  # property names declared anywhere, C++ or Python
        output: set[str] = frozenset(),
        links: set[str] = frozenset(),  # properties declared as links to an object
    ) -> None:
        self.funcs = {r["id"]: r for r in records if r["t"] == "pyfunc"}
        self.classes = {r["id"]: r for r in records if r["t"] == "pyclass"}
        self.calls, self.attrs = defaultdict(list), defaultdict(list)
        for r in records:
            if r["t"] == "pycall":
                self.calls[r["src"]].append(r)
            elif r["t"] == "pyattr" and r["write"]:
                self.attrs[r["src"]].append(r)
        self.resolved: dict[tuple[str, str], set[str]] = defaultdict(set)
        for r in calls:
            for site in r["sites"]:
                self.resolved[(r["a"], site.split(":", 1)[1])].add(r["b"])
        self.s, self.properties, self.output, self.links = source, properties, output, links
        labels = {r["id"]: "PyModule" for r in records if r["t"] == "pymod"}
        labels |= dict.fromkeys(self.classes, "PyClass") | dict.fromkeys(self.funcs, "PyFunc")
        names = PyNames(labels)
        self._args: dict[str, dict] = {}
        self.bases = {
            c: [b for b in map(names.find, r.get("base_ids") or []) if b]
            for c, r in self.classes.items()
        }
        self._named: dict[str, set[str]] = defaultdict(set)
        self.methods: dict[str, dict[str, str]] = defaultdict(dict)
        for i, r in self.funcs.items():
            if r.get("method"):
                self.methods[r["parent"]][r["name"]] = i
                self._named[r["name"]].add(i)

    def line(self, cls: str) -> list[str]:
        out, todo = [], deque([cls])
        while todo:
            c = todo.popleft()
            if c in self.classes and c not in out:
                out.append(c)
                todo += self.bases.get(c, [])
        return out

    def method(self, cls: str, name: str, above: str | None = None) -> str | None:
        line = self.line(cls)
        if above in line:
            line = line[line.index(above) + 1 :]
        return next((self.methods[c][name] for c in line if name in self.methods[c]), None)

    def types(self) -> list[str]:
        """Classes with an ``execute`` of their own or a base's that takes the object: FreeCAD
        calls it on whatever is an object's ``Proxy``."""
        out = []
        for c, r in sorted(self.classes.items()):
            m = self.method(c, "execute")
            if m and self.funcs[m]["args"] >= 2 and not re.search(r"[Tt]ests?\b|/Test", r["file"]):
                out.append(c)
        return out

    def _parameters(self, fn: str) -> list[str]:
        """The function's parameter names, ``self`` included, from the source."""
        f = self.funcs[fn]
        if f["file"] not in self._args:
            tree = ast.parse("\n".join(self.s.lines(f["file"])))
            self._args[f["file"]] = {
                (n.name, n.lineno): [a.arg for a in (*n.args.posonlyargs, *n.args.args)]
                for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef)
            }
        return self._args[f["file"]].get((f["name"], f["line"]), [])

    def _branches(self, fn: str) -> list[tuple[int, int, set[str]]]:
        """``if prop == "X":`` / ``if prop in ("X", "Y"):`` blocks: (first line, last, names)."""
        f = self.funcs[fn]
        tree = ast.parse("\n".join(self.s.lines(f["file"])))
        out = []
        for n in ast.walk(tree):
            if isinstance(n, ast.If) and f["line"] <= n.lineno <= f["end"]:
                names = {
                    c.value
                    for t in ast.walk(n.test)
                    if isinstance(t, ast.Compare) and isinstance(t.ops[0], (ast.Eq, ast.In))
                    for c in ast.walk(t)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)
                }
                if names:
                    out.append((n.body[0].lineno, n.body[-1].end_lineno, names))
        return out

    def _own_parameter(self, fn: str) -> str | None:
        return next(iter(self._parameters(fn)[1:]), None)

    def effects(self, cls: str) -> dict[Effect, tuple[str, ...]]:
        found: dict[Effect, tuple[str, ...]] = {}
        self._walk(cls, self.method(cls, "execute"), found, None)
        return self._changed(cls, found, set())

    def reaction(self, cls: str, changed: set[str]) -> dict[Effect, tuple[str, ...]]:
        """What the proxy does when someone else changes these properties of its object."""
        return self._changed(cls, {}, changed)

    def _class_text(self, cls: str) -> str:
        return "\n".join(
            "\n".join(self.s.lines(r["file"])[r["line"] - 1 : r["end"]])
            for r in map(self.classes.get, self.line(cls))
        )

    def references(self, cls: str) -> set[str]:
        """The properties it adds that name faces or edges of another object."""
        kinds = r"App::Property(?:LinkSub|XLinkSub|XLink)(?:List)?(?:Global|Child|Hidden)?"
        return set(re.findall(rf'"{kinds}",\s*"(\w+)"', self._class_text(cls)))

    def declared(self, cls: str) -> set[str]:
        return set(re.findall(r'"App::Property\w+",\s*"(\w+)"', self._class_text(cls)))

    def extensions(self, cls: str) -> set[str]:
        """C++ extensions it gives its object at run time."""
        found = re.findall(r'(?<!v)obj\.addExtension\(\s*"([\w:]+)"', self._class_text(cls))
        return {re.sub("Python$", "", x) for x in found}

    def _changed(self, cls: str, found: dict, seed: set[str]) -> dict:
        written: set[str] = set()
        for _ in range(4):  # setting a property calls the proxy's onChanged(obj, name)
            now = seed | {last_name(e.what) for e in found if e.kind in WRITTEN}
            if now == written:
                break
            written = now
            self._walk(cls, self.method(cls, "onChanged"), found, written)
        return found

    def _walk(self, cls: str, entry: str | None, found: dict, written: set[str] | None) -> None:
        own = self._own_parameter(entry) if entry else None
        seen, todo = set(), deque([(entry, frozenset({own}), (entry,), False)] if own else [])
        while todo:
            fn, mine, path, vague = todo.popleft()
            if (fn, mine) in seen:
                continue
            seen.add((fn, mine))
            guards = self._branches(fn) if written is not None and len(path) == 1 else []
            for e, nxt, line in self._step(cls, fn, mine):
                if any(a <= line <= b and not names & written for a, b, names in guards):
                    continue
                if e is not None:
                    if vague or written is not None:
                        e = replace(e, trust="likely")
                    found.setdefault(e, path)
                elif len(path) < MAX_DEPTH:
                    todo.append((nxt[0], nxt[1], (*path, nxt[0]), vague or nxt[2]))

    def _shape(self, fn: str, mine: frozenset, origins: list[str] | None, text: str) -> str:
        """What an expression is: ``own`` (the recomputed object), ``self`` (the proxy),
        ``own-view``, ``view``, ``own-proxy``, ``value`` (a copy), ``object`` (reached from the
        object or a document), ``unknown``."""
        if origins is None:
            first = text.split(".", 1)[0]
            if first == "self":
                return "self" if text == "self" else "unknown"
            return "own" if text in mine else ("value" if VALUES.search(text) else "unknown")
        kinds = set()
        for o in origins:
            m = _PARAM.match(o)
            rest = o[m.end() :] if m else o
            if m and m.group(1) == fn and m.group(2) in mine:
                kinds.add(
                    "own"
                    if not rest
                    else "own-view"
                    if rest == ".ViewObject"
                    else "own-proxy"
                    if rest.startswith(".Proxy")
                    else "value"
                    if VALUES.search(rest)
                    else "object"
                )
            elif "addObject(" in o.rsplit(".", 1)[-1]:
                kinds.add("new")
            elif o.endswith(".ViewObject"):
                kinds.add("view")
            elif VALUES.search(o) or MADE.match(o) or o.startswith(("_items_", "_value_")):
                kinds.add("value")
            elif o.startswith("_self_("):
                kinds.add("self" if re.fullmatch(r"_self_\('[^']+'\)", o) else "unknown")
            elif re.match(r"^FreeCAD\.(ActiveDocument|getDocument)", o):
                kinds.add("object")
            elif re.fullmatch(r"[\w.]+", o):
                kinds.add("module")
            else:
                kinds.add("unknown")
        for k in (
            "own",
            "object",
            "new",
            "own-view",
            "view",
            "own-proxy",
            "self",
            "module",
            "unknown",
        ):
            if k in kinds:
                return k
        return "value"

    def _linked(self, fn: str, mine: frozenset, name: str) -> bool:
        """A local variable only ever set from a property of the object that is a link."""
        if not re.fullmatch(r"\w+", name):
            return False
        f = self.funcs[fn]
        text = "\n".join(self.s.lines(f["file"])[f["line"] - 1 : f["end"]])
        sets = re.findall(rf"^\s*{name}\s*=\s*(.+)$", text, re.M)
        own = "|".join(sorted(mine)) or "(?!)"
        got = [re.fullmatch(rf"(?:{own})\.(\w+)", x.strip()) for x in sets]
        return bool(got) and all(m and m.group(1) in self.links for m in got)

    def _step(self, cls: str, fn: str, mine: frozenset):
        f = self.funcs.get(fn)
        if not f:
            return
        file = f["file"]

        def effect(kind, what, line, trust):
            return Effect(kind, what, f"{file}:{line}", fn, trust), None, line

        for r in self.attrs.get(fn, ()):
            name, base = r["name"], r["base"] or ""
            kind = self._shape(fn, mine, r.get("recv"), base)
            if re.fullmatch(r"self\.(obj|Object|fp)", base):  # the proxies that keep their object
                # in another proxy it is that proxy's object; in a helper, the one it was made for
                foreign = f.get("parent") not in self.line(cls)
                kind = "object" if foreign and self.method(f["parent"], "execute") else "own"
            if kind == "object" and name == "Value":  # obj.Length.Value = x sets obj.Length
                kind, base, name = "own", base.rsplit(".", 1)[0], base.rsplit(".", 1)[-1]
            if kind == "unknown" and self._linked(fn, mine, base):
                kind = "object"
            for line in r["lines"]:
                if kind == "own":
                    if name == "Placement":
                        yield effect("own-placement", name, line, "sure")
                    elif name in RESULT or name in self.output:
                        yield effect("own-result", name, line, "sure")
                    elif name == "Proxy":
                        yield effect("own-state", name, line, "sure")
                    else:
                        yield effect("own-input", name, line, "sure")
                elif kind in ("self", "own-proxy"):
                    yield effect("own-state", name, line, "sure")
                elif kind == "own-view":
                    yield effect("view", f"{base}.{name}", line, "sure")
                elif kind == "view" or base.endswith(".ViewObject"):
                    yield effect("other-view", f"{base}.{name}", line, "sure")
                elif kind == "module":
                    yield effect("global", f"{base}.{name}", line, "sure")
                elif kind == "new":
                    yield effect("new-object", f"{base}.{name}", line, "sure")
                elif kind == "object" and name in self.properties:
                    yield effect("other-object", f"{base}.{name}", line, "sure")
                elif kind == "unknown" and name in self.properties - AMBIGUOUS:
                    yield effect("other-object", f"{base}.{name}", line, "likely")

        for c in self.calls.get(fn, ()):
            name, line, callee = c["name"], c["line"], c["callee"]
            recv = callee.rsplit(".", 1)[0] if "." in callee else ""
            target = c.get("target") or ""
            origins = c.get("recv")
            kind = self._shape(fn, mine, origins, recv) if recv else "module"
            site = f"{line}:{c['col'] + 1}"  # columns: from 0 in the records, from 1 in the graph
            to, by_name = self._targets(cls, fn, c, site)
            to = {x for x in to if x in self.funcs}
            if to:
                for x in sorted(to):
                    yield None, (x, self._bind(fn, mine, c, x), by_name), line
                continue
            is_doc = bool(re.search(r"(Document|^doc|\.doc)$", recv)) or any(
                re.search(r"(Document|getDocument\(.*\)|newDocument\(.*\))$", o)
                for o in origins or ()
            )
            first = (c.get("args") or [None])[0]
            if name == "addObject" and (is_doc or first == ["_value_"]):
                yield effect("document", "addObject", line, "sure" if is_doc else "likely")
            elif name in GROUP or (name in ("addObject", "removeObject") and not is_doc):
                if kind != "self":
                    k = "own-input" if kind == "own" else "other-object"
                    yield effect(k, f"{recv}.{name}", line, "likely")
            elif name in DOC_CALLS and recv:
                yield effect("document", name, line, "sure" if is_doc else "likely")
            elif name == "recompute" and kind == "own":
                yield effect("self-recompute", f"{recv}.recompute", line, "sure")
            elif name == "recompute" and recv and kind != "self":
                yield effect(
                    "document" if is_doc else "other-touch",
                    f"{recv}.recompute",
                    line,
                    "sure" if is_doc else "likely",
                )
            elif name in STRUCTURE and recv:
                yield effect(
                    "structure" if kind == "own" else "other-structure",
                    f"{recv}.{name}",
                    line,
                    "sure" if kind in ("own", "object") else "likely",
                )
            elif name in TOUCH and recv and kind not in ("own", "self"):
                yield effect(
                    "other-touch", f"{recv}.{name}", line, "sure" if kind == "object" else "likely"
                )
            elif re.match(r"^(Set|Rem)", name) and any("ParamGet(" in o for o in origins or ()):
                yield effect("preference", callee, line, "sure")
            elif (target or callee).startswith(("FreeCADGui.", "Gui.")) and not name.startswith(
                ("get", "is", "active", "update")
            ):
                yield effect("gui", callee, line, "sure")
            elif FILE_CALLS.match(target or callee):
                yield effect("file", callee, line, "sure")
            elif name == "open" and re.search(
                r"""open\([^)]*,\s*(mode\s*=\s*)?['"][wax]""", self.s.lines(file)[line - 1]
            ):
                yield effect("file", "open for writing", line, "sure")
            elif PROCESS.match(target or callee):
                yield effect("process", callee, line, "sure")

    def _targets(self, cls: str, fn: str, c: dict, site: str) -> tuple[set[str], bool]:
        """The project functions a call reaches, and whether only by the method's name."""
        if c["callee"] == f"self.{c['name']}" and (m := self.method(cls, c["name"])):
            return {m}, False
        if c["callee"] == f"super().{c['name']}" and (
            m := self.method(cls, c["name"], above=self.funcs[fn].get("parent"))
        ):
            return {m}, False
        hits = self.resolved.get((fn, site), set())
        if not hits and re.search(r"\.Proxy\.\w+$", c["callee"]):
            named = self._named.get(c["name"], set())  # another object's proxy: by method name
            return (named if len(named) == 1 else set()), True
        return hits, False

    def _bind(self, fn: str, mine: frozenset, c: dict, to: str) -> frozenset:
        """Which of the callee's parameters are the recomputed object."""
        names = self._parameters(to)
        f, shift = self.funcs[to], 0
        if f.get("method") and "staticmethod" not in (f.get("decorators") or []):
            left = c["callee"].split(".")[-2:-1]  # Class.method(self, obj) passes self itself
            shift = 0 if left == [self.classes[f["parent"]]["name"]] else 1
            if f["name"] == "__init__":
                shift = 1
        out = set()
        for i, a in enumerate(c.get("args") or []):
            if a and self._shape(fn, mine, a, "") == "own" and i + shift < len(names):
                out.add(names[i + shift])
        for k, a in (c.get("kw") or {}).items():
            if a and self._shape(fn, mine, a, "") == "own":
                out.add(k)
        return frozenset(out)
