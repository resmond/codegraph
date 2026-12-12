"""C++ half of the execute() audit: what a document object's recompute changes.

Pure rules over a run's facts (``build_graph``) and the source text at each site, which says
whose member a line touches (``Length.setValue`` / ``other->Length.setValue``). Every concrete
object type is walked from its own ``execute`` and the ``extensionExecute`` of its extensions;
calls on the object itself go to the method that type really has (virtual dispatch).
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cache

from codegraph_freecad_types.lift import TEMPLATE_DEFAULT_BASES
from codegraph_freecad_types.scan_cpp import split_args, strip_comments

# Methods that change the document itself (App::Document), or an object's set of properties.
DOCUMENT = {
    "addObject", "addObjects", "removeObject", "copyObject", "moveObject", "importObjects",
    "importLinks", "recompute", "recomputeFeature", "openTransaction", "commitTransaction",
    "abortTransaction", "breakDependency", "undo", "redo", "clearDocument",
}  # fmt: skip
STRUCTURE = {"addDynamicProperty", "removeDynamicProperty", "renameDynamicProperty"}
TOUCH = {"touch", "enforceRecompute", "purgeTouched", "recomputeFeature"}
PREFS = re.compile(r"^(Set|Remove|Clear|Insert|Rename)")  # ParameterGrp methods
# Property methods that do not change the value
QUIET = re.compile(
    r"^(get|is|has|test|find|begin|end|size|copy$|Paste$|setStatus|setReadOnly|setContainer"
    r"|setScope|enableNotify|aboutTo|purgeTouched|setAllowExternal|setSinglePropertyMode)"
)
FILES = re.compile(r"^(Base::ofstream|std::basic_ofstream|QFile::|fopen)")
FILE_METHODS = {"deleteFile", "renameFile", "copyTo", "createDirectory", "deleteDirectory"}
LOGGING = {"_s_fclvl"}
MAX_DEPTH = 8
_EXEC, _CHANGED = re.compile(r"DocumentObjectExecReturn \*\(\)$"), re.compile(r"Property \*\)$")
ENTRY = {
    "recompute": _EXEC, "execute": _EXEC, "extensionExecute": _EXEC,
    "onChanged": _CHANGED, "extensionOnChanged": _CHANGED,
}  # fmt: skip
GEOMETRY = {"Shape", "Mesh", "Points", "FemMesh", "Path"}  # what getPropertyOfGeometry returns
REFERENCES = (
    "App::PropertyLinkSub", "App::PropertyLinkSubList", "App::PropertyXLink",
    "App::PropertyXLinkSubList",
)  # fmt: skip
WRITTEN = {"own-input", "own-result", "own-placement"}


def last_name(what: str) -> str:
    """``App::GeoFeature::Placement``, ``joint->Placement1``, ``obj.Link.Label`` -> the name."""
    return re.split(r"::|->|\.", what)[-1]


@dataclass(frozen=True)
class Effect:
    kind: str  # document, structure, other-object, other-touch, own-input, own-result, ...
    what: str  # the property, method or variable
    site: str  # file:line
    fn: str  # the function it is written in
    trust: str  # sure: followed on the object itself; likely: through another object or a name


@dataclass
class Facts:
    """Indexes over one Graph."""

    symbols: dict[str, dict]
    externals: dict[str, dict]
    calls: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    writes: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    owner: dict[str, str] = field(default_factory=dict)  # member usr -> class usr
    methods: dict[str, dict[str, str]] = field(default_factory=lambda: defaultdict(dict))
    bases: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    below: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # overrides
    by_qname: dict[str, str] = field(default_factory=dict)
    templates: dict[str, str] = field(default_factory=dict)  # qualified name -> class template

    @classmethod
    def of(cls, g) -> Facts:
        f = cls(g.symbols, g.externals)
        for r in g.rels["CALLS"]:
            f.calls[r["a"]].append(r)
        for r in g.rels["WRITES"]:
            f.writes[r["a"]].append(r)
        for r in g.rels["INHERITS"]:
            f.bases[r["a"]].append(r["b"])
        for r in g.rels["OVERRIDES"]:
            f.below[r["b"]].add(r["a"])
        for r in g.rels["CONTAINS_SYM"]:
            f.owner[r["b"]] = r["a"]
        for u, s in g.symbols.items():
            if s["label"] == "Class":
                f.by_qname.setdefault(s["qname"], u)
                if s.get("kind") == "CLASS_TEMPLATE":
                    f.templates[s["qname"]] = u
        return f

    def name(self, u: str) -> str:
        s = self.symbols.get(u) or self.externals.get(u) or {}
        return s.get("qname") or s.get("name") or u

    def line(self, cls: str) -> list[str]:
        """The class, then its bases, nearest first. An External base that names a project
        class template (``App::PropertyListsT``) goes on at the template, as in cg-lift-types."""
        out, todo = [], deque([cls])
        while todo:
            c = todo.popleft()
            if c not in out:
                out.append(c)
                todo += self.bases.get(c, [])
                if c in self.symbols and not self.bases.get(c):  # an instance, without its bases
                    todo += [self.templates.get(self.symbols[c]["qname"], c)]
                if c in self.externals:  # an instance of a project class template
                    name = self.externals[c]["name"]
                    for q in (name, *TEMPLATE_DEFAULT_BASES.get(name, ())):
                        todo += [u for u in (self.by_qname.get(q),) if u]
        return out

    def derives(self, cls: str | None, *roots: str) -> bool:
        return bool(cls) and any(self.name(c) in roots for c in self.line(cls))

    def overriders(self, m: str) -> set[str]:
        out, todo = set(), [m]
        while todo:
            for x in self.below.get(todo.pop(), ()):
                if x not in out:
                    out.add(x)
                    todo.append(x)
        return out

    def dispatch(self, cls: str, m: str) -> str:
        """The method that a call of ``m`` on an object of exactly ``cls`` runs."""
        over = self.overriders(m)
        if not over:
            return m
        line = self.line(cls)
        rank = {c: i for i, c in enumerate(line)}
        best = min(
            (x for x in over | {m} if self.owner.get(x) in rank),
            key=lambda x: rank[self.owner[x]],
            default=m,
        )
        return best


class Source:
    def __init__(self, read: Callable[[str], str]) -> None:
        self._read, self._files, self._bodies = read, {}, {}

    def lines(self, path: str) -> list[str]:
        if path not in self._files:
            self._files[path] = self._read(path).splitlines()
        return self._files[path]

    def around(self, site: str) -> tuple[str, str]:
        """(text before, text from) a site, with the neighbouring lines a call is split over."""
        path, line, col = site.rsplit(":", 2)
        ls, n, c = self.lines(path), int(line) - 1, int(col) - 1
        if n >= len(ls):
            return "", ""
        above = [re.sub(r"//.*", "", x) for x in ls[max(0, n - 2) : n]]
        return "\n".join([*above, ls[n][:c]]), "\n".join([ls[n][c:], *ls[n + 1 : n + 3]])

    def body(self, s: dict) -> str:
        key = (s["file"], s["line"])
        if key not in self._bodies:
            lines = self.lines(s["file"])[s["line"] - 1 : s.get("end", s["line"])]
            self._bodies[key] = "\n".join(lines)
        return self._bodies[key]


_MEMBER = re.compile(r"(?:->|\.)\s*$")


def receiver_before(before: str) -> str | None:
    """The expression a member is reached through: None for the object itself (``X``,
    ``this->X``), else the text left of the ``->`` or ``.``."""
    m = _MEMBER.search(before)
    if not m:
        return None
    left, depth, i = before[: m.start()].rstrip(), 0, len(before[: m.start()].rstrip())
    while i > 0:
        ch = left[i - 1]
        if ch in ")]":
            depth += 1
        elif ch in "([":
            if not depth:
                break
            depth -= 1
        elif not depth and not (ch.isalnum() or ch in "_:" or left[i - 2 : i] == "->" or ch == "."):
            if not (ch == ">" or (ch == "-" and left[i : i + 1] == ">")):
                break
        i -= 1
    expr = left[i:].strip()
    return None if expr == "this" else expr


@cache
def call_receiver(text: str, name: str) -> str | None:
    """The same for a call site, which starts at the whole expression (``a->b().name(``)."""
    m = re.search(rf"\b{re.escape(name)}\s*(?:<[^;(]*>)?\s*\(", text) if name else None
    return receiver_before(text[: m.start()]) if m else None


@cache
def is_own(expr: str | None, body: str) -> bool:
    """Does the receiver name the object being recomputed? ``this``, what an extension gets
    from ``getExtendedObject()``, or a local variable set from one of them."""
    if expr is None or re.fullmatch(r"\(?\*?this\)?", expr):
        return True
    if re.match(r"^(getExtendedObject|getContainer)\s*\(\s*\)$", expr):
        return True
    if re.fullmatch(r"\w+", expr):
        sets = re.findall(rf"\b{expr}\s*=\s*([^;=][^;]*);", body)
        return bool(sets) and all(
            re.match(
                r"^(\w+_cast<[^>]*>\s*\(\s*)?(this|getExtendedObject\s*\(\s*\)|getContainer\s*\(\s*\))\s*\)?$",
                x.strip(),
            )
            for x in sets
        )
    return False


@cache
def from_parameter(expr: str | None, body: str) -> bool:
    """Does the receiver start at a parameter of the function (also through one cast)? Then it
    can be any object the caller passes, the recomputed one included."""
    m = expr and re.match(r"^\w+", expr)
    if not m:
        return False
    head = body.split("{", 1)[0]
    names = {m.group(0)}
    names |= set(re.findall(rf"\b{m.group(0)}\s*=\s*\w+_cast<[^;]*>\(\s*(\w+)\s*\)", body))
    return any(re.search(rf"[\s*&]{n}\s*[,)=]", head) for n in names)


@cache
def branches(body: str, first: int) -> list[tuple[int, int, set[str]]]:
    """The ``if (prop == &X || prop == &Y) { ... }`` blocks of an onChanged: (first line, last
    line, names). What is written there happens only when one of those properties changes."""
    out = []
    for m in re.finditer(r"\bif\s*\(", body):
        depth, i = 1, m.end()
        while i < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[i], 0)
            i += 1
        cond = body[m.end() : i]
        names = set(re.findall(r"==\s*&\s*(?:this->)?(\w+)", cond))
        if re.search(r"==\s*(?:this->)?getPropertyOfGeometry\(\)", cond):
            names |= GEOMETRY
        if not names or "!=" in cond:
            continue
        rest = re.match(r"\s*\{", body[i:])
        if rest:
            j, depth = i + rest.end(), 1
            while j < len(body) and depth:
                depth += {"{": 1, "}": -1}.get(body[j], 0)
                j += 1
        else:
            j = body.find(";", i) + 1 or len(body)
        out.append((first + body.count("\n", 0, i), first + body.count("\n", 0, j), names))
    return out


@cache
def named_property(expr: str, body: str) -> tuple[str, str] | None:
    """(object expression, property name) of a pointer got with ``getPropertyByName``."""
    get = (
        r"(?:([\w>().-]+?)\s*(?:->|\.)\s*)?getPropertyByName\s*(?:<[^;(]*>)?\s*\(\s*\"(\w+)\"\s*\)"
    )
    if m := re.search(get, expr):
        return m.group(1) or "this", m.group(2)
    if re.fullmatch(r"\w+", expr):
        found = {
            (m.group(1) or "this", m.group(2))
            for x in re.findall(rf"\b{expr}\s*=\s*([^;{{]*)", body)
            if (m := re.search(get, x))
        }
        if len(found) == 1:
            return found.pop()
    return None


@cache
def is_new(expr: str | None, body: str) -> bool:
    """A receiver the same function created (``auto* o = doc->addObject(...)``)."""
    m = expr and re.match(r"^\w+", expr)
    return bool(m) and bool(re.search(rf"\b{m.group(0)}\s*=\s*[^;]*\baddObject\b", body))


def property_flags(body: str) -> dict[str, str]:
    """Property name -> its flags text, from the ADD_PROPERTY macros of a constructor."""
    out, code = {}, strip_comments(body)
    for m in re.finditer(r"\b(EXTENSION_ADD_PROPERTY_TYPE|ADD_PROPERTY_TYPE)\s*\(", code):
        args, _ = split_args(code, m.end() - 1)
        if len(args) > 3:
            out[args[0].strip()] = args[3]
    return out


class Audit:
    def __init__(self, facts: Facts, source: Source) -> None:
        self.f, self.s = facts, source
        self.flags: dict[tuple[str, str], str] = {}  # (class usr, property) -> flags
        for u, s in facts.symbols.items():
            if s.get("kind") == "CONSTRUCTOR" and s.get("def") and not s.get("test"):
                body = self.s.body(s)
                if "ADD_PROPERTY" in body:
                    for name, fl in property_flags(body).items():
                        self.flags[(facts.owner.get(u, ""), name)] = fl
        self._kind: dict[str, str] = {}
        self.property_names = {
            s["name"]
            for u, s in facts.symbols.items()
            if s["label"] == "Field" and "Property" in (s.get("type") or "")
        }

    # -- what a field is ---------------------------------------------------------------
    def field_type(self, fld: str) -> str | None:
        """The class of a field's declared type, resolved against its owner's namespaces."""
        t = re.sub(
            r"\b(const|mutable|struct|class)\b|[*&]", "", self.f.symbols[fld].get("type") or ""
        )
        t, owner = t.strip(), self.f.name(self.f.owner.get(fld, ""))
        parts = owner.split("::")
        for k in range(len(parts), -1, -1):
            if u := self.f.by_qname.get("::".join([*parts[:k], t])):
                return u
        return None

    def field_kind(self, fld: str) -> str:
        """``result`` (geometry or output), ``property``, ``state`` (a plain member)."""
        if fld not in self._kind:
            t, kind = self.field_type(fld), "state"
            if self.f.derives(t, "App::Property"):
                geo = ("App::PropertyGeometry", "App::PropertyComplexGeoData")
                kind = (
                    "result" if self.f.derives(t, *geo) or self.f.name(t) in RESULT else "property"
                )
            self._kind[fld] = kind
        return self._kind[fld]

    def is_output(self, cls: str, fld: str) -> bool:
        name = self.f.symbols[fld]["name"]
        fl = next((self.flags[(c, name)] for c in self.f.line(cls) if (c, name) in self.flags), "")
        return "Prop_Output" in fl

    # -- the walk ----------------------------------------------------------------------
    def entries(
        self, cls: str, names: tuple = ("recompute", "execute", "extensionExecute")
    ) -> list[str]:
        out = []
        for name in names:
            for c in self.f.line(cls):
                hit = next(
                    (
                        m
                        for m in self._members.get(c, ())
                        if self.f.symbols[m].get("name") == name
                        and ENTRY[name].search(self.f.symbols[m].get("sig") or "")
                    ),
                    None,
                )
                if hit and hit not in out:
                    out.append(hit)
                    if not name.startswith("extension"):
                        break  # an extension's runs whatever the class's own execute does
        return out

    @property
    def _members(self) -> dict[str, list[str]]:
        if not hasattr(self, "_m"):
            self._m = defaultdict(list)
            for m, c in self.f.owner.items():
                if m in self.f.symbols:
                    self._m[c].append(m)
        return self._m

    def types(self) -> list[str]:
        return [
            u
            for u, s in self.f.symbols.items()
            if s["label"] == "Class"
            and not s.get("test")
            and self.f.derives(u, "App::DocumentObject")
        ]

    def effects(self, cls: str) -> dict[Effect, tuple[str, ...]]:
        """Each effect of recomputing an object of exactly ``cls``, with its shortest path."""
        found: dict[Effect, tuple[str, ...]] = {}
        self._walk(cls, self.entries(cls), found, None)
        return self._changed(cls, found, set())

    def reaction(self, cls: str, changed: set[str]) -> dict[Effect, tuple[str, ...]]:
        """What an object of ``cls`` does when someone else changes these properties of it."""
        return self._changed(cls, {}, changed)

    def properties(self, cls: str) -> set[str]:
        return {
            self.f.symbols[m]["name"]
            for c in self.f.line(cls)
            for m in self._members.get(c, ())
            if self.f.symbols[m]["label"] == "Field" and self.field_kind(m) != "state"
        }

    def references(self, cls: str) -> set[str]:
        """Its properties that name faces or edges of another object: FreeCAD rewrites them when
        that object's shape changes (``PropertyLinkBase::updateElementReferences``)."""
        out = set()
        for c in self.f.line(cls):
            for m in self._members.get(c, ()):
                s = self.f.symbols[m]
                if s["label"] == "Field" and self.f.derives(self.field_type(m), *REFERENCES):
                    out.add(s["name"])
        return out

    def _changed(self, cls: str, found: dict, seed: set[str]) -> dict:
        """Setting a property calls the object's onChanged: the branches for what was written."""
        written: set[str] = set()
        for _ in range(4):
            now = seed | {last_name(e.what) for e in found if e.kind in WRITTEN}
            if now == written:
                break
            written = now
            self._walk(cls, self.entries(cls, ("onChanged", "extensionOnChanged")), found, written)
        return found

    def _walk(self, cls: str, entries: list[str], found: dict, written: set[str] | None) -> None:
        seen, todo = set(), deque((e, True, (e,)) for e in entries)
        while todo:
            fn, own, path = todo.popleft()
            if (fn, own) in seen:
                continue
            seen.add((fn, own))
            s = self.f.symbols.get(fn)
            if not s or not s.get("def"):
                continue
            guards = branches(self.s.body(s), s["line"]) if written is not None and own else []
            for e, step, line in self._step(cls, fn, s, own):
                if any(a <= line <= b and not names & written for a, b, names in guards):
                    continue
                if e is not None:
                    if written is not None:
                        e = replace(e, trust="likely")  # depends on which property, and how
                    found.setdefault(e, path)
                elif len(path) < MAX_DEPTH:
                    todo.append((step[0], step[1], (*path, step[0])))

    def _step(self, cls: str, fn: str, s: dict, own: bool):
        body, here = self.s.body(s), self.f.name(fn)

        def effect(kind, what, site, trust):
            place = site.rsplit(":", 1)[0]
            return Effect(kind, what, place, here, trust), None, int(place.rsplit(":", 1)[1])

        for r in self.f.writes.get(fn, ()):
            fld = r["b"]
            if fld not in self.f.symbols:
                continue  # a member of a library or of a template's instance
            sym, what = self.f.symbols[fld], self.f.name(fld)
            holder = self.f.owner.get(fld)
            for site in r["sites"]:
                if sym["label"] == "Variable":
                    if sym["name"] not in LOGGING and "FC_LOG" not in sym["name"]:
                        yield effect("global", what, site, "sure")
                    continue
                kind = self.field_kind(fld)
                in_object = self.f.derives(holder, "App::DocumentObject", "App::Extension")
                if not in_object:
                    continue  # a helper's own field: not a document object's state
                before, text = self.s.around(site)
                who = receiver_before(before)
                mine = own and is_own(who, body)
                fresh = not mine and is_new(who, body)
                if kind != "state":
                    m = re.match(r"\w+\s*(?:\.|->)\s*(\w+)\s*\(", text)
                    if m and QUIET.match(m.group(1)):
                        continue
                if fresh:
                    yield effect("new-object", what, site, "likely")
                elif not mine:
                    # ``this`` of an object reached by a call, or whatever the caller passes
                    vague = (who is None and not own) or from_parameter(who, body)
                    yield effect(
                        "other-object" if kind != "state" else "other-state",
                        what,
                        site,
                        "likely" if vague else "sure",
                    )
                elif kind == "state":
                    yield effect("own-state", what, site, "sure")
                elif kind == "result" or self.is_output(cls, fld):
                    yield effect("own-result", what, site, "sure")
                elif sym["name"] == "Placement":
                    yield effect("own-placement", what, site, "sure")
                else:
                    yield effect("own-input", what, site, "sure")

        for r in self.f.calls.get(fn, ()):
            m = r["b"]
            callee = self.f.symbols.get(m)
            if not callee:
                name = self.f.name(m)
                if FILES.match(name):
                    yield effect("file", name, r["sites"][0], "likely")
                continue
            q, name, holder = callee["qname"], callee["name"], self.f.owner.get(m)
            hq = self.f.name(holder) if holder else ""
            for site in r["sites"]:
                _, text = self.s.around(site)
                who = call_receiver(text, name)
                if hq == "App::Document":
                    if name in DOCUMENT:
                        yield effect("document", q, site, "sure")
                    break
                if name in STRUCTURE:
                    mine = own and is_own(who, body)
                    yield effect("structure" if mine else "other-structure", q, site, "sure")
                    break
                if hq == "ParameterGrp" or hq == "Base::ParameterGrp":
                    if PREFS.match(name):
                        yield effect("preference", q, site, "sure")
                    break
                if hq == "Base::FileInfo" and name in FILE_METHODS:
                    yield effect("file", q, site, "sure")
                    break
                if q.startswith("Gui::"):
                    yield effect("gui", q, site, "sure")
                    break
                if name == "updateElementReferences":
                    yield effect("link-update", q, site, "sure")
                    break
                if self.f.derives(holder, "App::Property"):
                    # a property reached by pointer; one that is a field has a WRITES fact
                    last = re.split(r"->|\.", who)[-1].strip() if who else ""
                    got = re.fullmatch(r"(?:(.+?)(?:->|\.))?get(\w+)\(\)", who or "")
                    if got and got.group(2) in self.property_names:  # getPlacement().setValue(x)
                        if not QUIET.match(name) and not (callee.get("sig") or "").endswith(
                            "const"
                        ):
                            mine = own and is_own(got.group(1), body)
                            at = "own-input" if mine else "other-object"
                            if mine and got.group(2) == "Placement":
                                at = "own-placement"
                            yield effect(at, f"{who}->{got.group(2)}", site, "likely")
                        continue
                    if (
                        not QUIET.match(name)
                        and not (callee.get("sig") or "").endswith("const")
                        and callee["kind"] == "CXX_METHOD"
                        and who
                        and re.search(rf"\b{re.escape(last)}\s*(->)\s*{name}\b", text)
                    ):
                        if got := named_property(who, body):
                            mine = own and is_own(got[0], body)
                            at = "own-input" if mine else "other-object"
                            yield effect(at, f"{got[0]}->{got[1]}", site, "likely")
                        else:
                            yield effect("property-by-pointer", f"{who}->{name}", site, "likely")
                    continue
                is_object = self.f.derives(holder, "App::DocumentObject", "App::Extension")
                if is_object and name in TOUCH:
                    if not (own and is_own(who, body)):
                        vague = not who or from_parameter(who, body)
                        yield effect("other-touch", q, site, "likely" if vague else "sure")
                    continue
                if SKIP.match(callee.get("file") or "") or hq in SKIP_CLASSES:
                    break
                if is_object and callee["kind"] != "CONSTRUCTOR":
                    mine = own and is_own(who, body)
                    qualified = re.match(rf"(?:this->)?[\w:]+::{re.escape(name)}\s*\(", text)
                    yield (
                        None,
                        (
                            (self.f.dispatch(cls, m) if mine and not qualified else m),
                            mine,
                        ),
                        int(site.rsplit(":", 2)[1]),
                    )
                elif not is_object and callee["kind"] not in ("CONSTRUCTOR", "DESTRUCTOR"):
                    yield None, (m, False), int(site.rsplit(":", 2)[1])


SKIP = re.compile(
    r"^src/(Base|Gui|3rdParty)/|^src/App/(Application|Document|PropertyContainer|Expression\w*|ElementMap|StringHasher|MappedName)\."
)
SKIP_CLASSES = {"App::DocumentObject", "App::PropertyContainer", "App::ExtensionContainer"}
RESULT = {"Path::PropertyPath", "Fem::PropertyFemMesh", "Fem::PropertyPostDataObject"}
