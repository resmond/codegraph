"""What the calls to each Python function pass, when all of them can be seen.

Pure rules over ``pycall`` records. A parameter's type is only as good as the list of callers,
so a function is left out when a call may reach it unseen: a call by method name on an unknown
object (``x.run(y)``) reaches any method ``run``, and ``*args`` hides what is passed. What stays
possible is a caller outside the project, or one that gets the function as a value.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

_PARAM = re.compile(r"^_param_\('([^']+)', '(\w+)', (-?\d+)\)$")


@dataclass(frozen=True)
class Passed:
    """One call: the origins of its arguments, and how far ``self`` shifts the positions."""

    args: tuple
    kw: dict
    shift: int

    def argument(self, name: str, pos: int) -> list[str] | None:
        """The origins passed to a parameter; [] when left out; None when unknown."""
        if name in self.kw:
            return self.kw[name]
        i = pos - self.shift
        return self.args[i] if pos >= 0 and 0 <= i < len(self.args) else []


class PyNames:
    """Dotted names as the code writes them -> ids of the project's functions and classes.

    ``ObjectsFem.makeAnalysis`` is ``Mod.Fem.ObjectsFem.makeAnalysis`` (a unique suffix), and
    ``Draft.make_line`` is what ``Draft``'s ``from draftmake.make_line import make_line`` names.
    ``imports``: module id -> (source module as written, names) of its ``from`` imports."""

    def __init__(
        self, labels: dict[str, str], imports: dict[str, list[tuple[str, list[str]]]] | None = None
    ) -> None:
        self.labels, self.imports = labels, imports or {}
        self._suffix: dict[str, set[str]] = defaultdict(set)
        for i in labels:
            parts = i.split(".")
            for k in range(len(parts)):
                self._suffix[".".join(parts[k:])].add(i)
        self._memo: dict[str, str | None] = {}

    def _one(self, dotted: str, module: bool) -> str | None:
        if dotted in self.labels and (self.labels[dotted] == "PyModule") == module:
            return dotted
        hits = [i for i in self._suffix.get(dotted, ()) if (self.labels[i] == "PyModule") == module]
        return hits[0] if len(hits) == 1 else None

    def in_project(self, dotted: str) -> bool:
        """Does the name start in one of the project's modules?"""
        parts = dotted.split(".")
        return any(self._one(".".join(parts[:k]), True) for k in range(1, len(parts)))

    def find(self, dotted: str) -> str | None:
        if dotted not in self._memo:
            self._memo[dotted] = None  # modules that import each other
            self._memo[dotted] = self._find(dotted)
        return self._memo[dotted]

    def _find(self, dotted: str) -> str | None:
        if "." not in dotted:
            return None
        if hit := self._one(dotted, False):
            return hit
        head, name = dotted.rsplit(".", 1)
        mod = self._one(head, True)
        for source, names in self.imports.get(mod, ()) if mod else ():
            if name in names or "*" in names:
                level = len(source) - len(source.lstrip("."))
                if level:
                    base = mod.split(".")[:-level]
                    source = ".".join([*base, *filter(None, [source.lstrip(".")])])
                if hit := self.find(f"{source}.{name}"):
                    return hit
        return None


def passed_to(
    own_calls: list[dict],
    other_calls: list[dict],
    names_of: PyNames,
    bases: dict[str, list[str]],
    static: set[str],
) -> dict[str, list[Passed]]:
    """``own_calls``: calls of the local, import and self tiers; ``other_calls``: those of the
    name tier (others are ignored).

    A function given as an argument and called through the parameter counts as called there:
    ``mesh_from_existing(create_nodes)`` with ``create_nodes(Fem.FemMesh())`` inside. Given to
    anything else, its callers are not all seen."""
    labels, find = names_of.labels, names_of.find

    def method(cls: str | None, name: str) -> str | None:
        seen, queue = set(), [cls]
        while queue:
            c = queue.pop(0)
            if c is None or c in seen:
                continue
            seen.add(c)
            if f"{c}.{name}" in labels:
                return f"{c}.{name}"
            queue += [find(b) for b in bases.get(c, [])]
        return None

    subclasses: dict[str, set[str]] = defaultdict(set)
    for c, bs in bases.items():
        for b in bs:
            if base := find(b):
                subclasses[base].add(c)

    def below(cls: str) -> set[str]:
        out, stack = set(), [cls]
        while stack:
            for c in subclasses.get(stack.pop(), ()):
                if c not in out:
                    out.add(c)
                    stack.append(c)
        return out

    out: dict[str, list[Passed]] = defaultdict(list)
    hidden: set[str] = set()  # functions with a caller whose arguments are not known
    names: set[str] = set()  # names called on something unknown: any function of that name
    given: set[str] = set()  # functions passed as a value
    through: dict[str, list[tuple[str, int, dict]]] = defaultdict(list)  # f -> its f_param(...)
    for c in other_calls:
        if c["tier"] != "name":
            continue
        params = [_PARAM.match(o) for o in c.get("fn", ())]
        if params and all(params):
            for m in params:
                through[m[1]].append((m[2], int(m[3]), c))
        elif c["name"] != "__init__":
            names.add(c["name"])
        elif c["callee"].startswith("super("):
            cls = c["src"].rsplit(".", 1)[0]
            hidden |= {m for b in bases.get(cls, []) if (m := method(find(b), "__init__"))}
    for c in [*own_calls, *other_calls]:
        for origins in (*c.get("args", ()), *c.get("kw", {}).values()):
            given |= {fid for o in origins or () if (fid := find(o))}
    for c in own_calls:
        if c["tier"] == "self":
            # self.m() runs the class's m, or a subclass's
            ids = {method(c["cls"], c["name"])}
            ids |= {m for s in below(c["cls"]) if (m := f"{s}.{c['name']}") in labels}
        else:
            fid = find(c["target"])
            if fid and labels[fid] == "PyClass":
                fid = method(fid, "__init__")
            elif fid is None and names_of.in_project(c["target"]):
                names.add(c["name"])  # made at run time, or a name that is not unique
            ids = {fid}
        for fid in ids:
            if fid is None or labels.get(fid) != "PyFunc":
                continue
            is_method = labels.get(fid.rsplit(".", 1)[0]) == "PyClass"
            shift = 1 if is_method and fid not in static else 0
            unbound = c["tier"] != "self" and shift and not fid.endswith(".__init__")
            if unbound or c.get("star"):  # Class.m(obj, x), or a class method; f(*args)
                hidden.add(fid)
            else:
                out[fid].append(Passed(tuple(c.get("args", ())), c.get("kw", {}), shift))
    followed = set()
    for fid, inner in through.items():
        for outer in out.get(fid, ()):
            for name, pos, c in inner:
                for o in outer.argument(name, pos) or ():
                    target = find(o)
                    if labels.get(target) == "PyFunc" and not c.get("star"):
                        out[target].append(Passed(tuple(c.get("args", ())), c.get("kw", {}), 0))
                        followed.add(target)
    hidden |= given - followed
    for fid in list(out):
        if fid in hidden or fid.rsplit(".", 1)[-1] in names:
            del out[fid]
    return dict(out)
