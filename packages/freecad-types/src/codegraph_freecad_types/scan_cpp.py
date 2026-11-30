"""Pure parsers for FreeCAD's C++ registration idioms (text in, facts out; no I/O).

The scan reads only spans the graph points at (a function's file and line range) plus the
registration macros, which clang's facts do not record:

* ``getViewProviderName()`` bodies -> the view-provider type names they return;
* ``template<> const char* X::getViewProviderName() const`` specialisations (the *Python
  template typedefs) -> the same, for X;
* ``ADD_PROPERTY_TYPE(Name, (default), "Group", flags, "doc")`` and friends in constructors ->
  property group and doc string;
* ``PROPERTY_SOURCE_TEMPLATE(Name, Parent)`` / ``..._ABSTRACT(...)`` lines -> *Python base types
  and abstract types.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_TYPE_NAME = re.compile(r"^[A-Za-z_]\w*(::[A-Za-z_]\w*)+$")
_SOURCE_MACRO = re.compile(
    r"^\s*(EXTENSION_)?PROPERTY_SOURCE(_TEMPLATE|_ABSTRACT)(?:_WITH_EXTENSIONS)?\s*"
    r"\(\s*([\w:]+)\s*,\s*([\w:<>]+)\s*\)",
    re.M,
)
_VP_SPECIALISATION = re.compile(
    r"template\s*<\s*>\s*const\s+char\s*\*\s*([\w:]+)::getViewProviderName\s*\(\s*\)\s*const"
    r"\s*\{(.*?)\}",
    re.S,
)
_PROPERTY_MACROS = ("EXTENSION_ADD_PROPERTY_TYPE", "ADD_PROPERTY_TYPE", "ADD_PROPERTY")


@dataclass(frozen=True)
class SourceMacro:
    name: str
    parent: str
    template: bool  # PROPERTY_SOURCE_TEMPLATE (a FeaturePythonT<> / ExtensionPythonT<> typedef)
    abstract: bool  # PROPERTY_SOURCE_ABSTRACT


@dataclass(frozen=True)
class PropertyMacro:
    name: str
    group: str | None
    doc: str | None


def strip_comments(code: str) -> str:
    """Remove // and /* */ comments, keeping string literals intact."""
    out, i, n = [], 0, len(code)
    while i < n:
        c = code[i]
        if c == '"':
            j = i + 1
            while j < n and code[j] != '"':
                j += 2 if code[j] == "\\" else 1
            out.append(code[i : j + 1])
            i = j + 1
        elif code.startswith("//", i):
            j = code.find("\n", i)
            i = n if j < 0 else j
        elif code.startswith("/*", i):
            j = code.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def type_names_returned(body: str) -> list[str]:
    """Qualified type names in string literals of a getViewProviderName() body, in order."""
    names = [s for s in _STRING.findall(strip_comments(body)) if _TYPE_NAME.match(s)]
    return list(dict.fromkeys(names))


def view_provider_specialisations(code: str) -> dict[str, list[str]]:
    """``template<> const char* X::getViewProviderName() const {...}`` -> {X: [names]}."""
    out: dict[str, list[str]] = {}
    for m in _VP_SPECIALISATION.finditer(strip_comments(code)):
        for name in type_names_returned(m.group(2)):
            names = out.setdefault(m.group(1), [])
            if name not in names:
                names.append(name)
    return out


def source_macros(code: str) -> list[SourceMacro]:
    return [
        SourceMacro(m.group(3), m.group(4), m.group(2) == "_TEMPLATE", m.group(2) == "_ABSTRACT")
        for m in _SOURCE_MACRO.finditer(strip_comments(code))
    ]


def split_args(text: str, start: int) -> tuple[list[str], int]:
    """Split the arguments of the call whose '(' is at ``start``; return (args, end index).

    Respects nested (), {}, [] and string / character literals.
    """
    assert text[start] == "("
    args, depth, i, cur = [], 0, start, []
    while i < len(text):
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < len(text) and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            cur.append(text[i : j + 1])
            i = j + 1
            continue
        if c in "([{":
            depth += 1
            if depth > 1:
                cur.append(c)
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur).strip())
                return args, i
            cur.append(c)
        elif c == "," and depth == 1:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    return args, i  # unbalanced: return what we have


def string_value(arg: str) -> str | None:
    """The string an argument denotes: one literal or adjacent literals, possibly wrapped in a
    translation macro (QT_TRANSLATE_NOOP("ctx", "text") -> "text"). None for anything else."""
    a = arg.strip()
    m = re.fullmatch(r"\w+\s*\((.*)\)", a, re.S)
    if m and _STRING.search(m.group(1)):  # macro call: use its last argument
        inner, _ = split_args("(" + m.group(1) + ")", 0)
        a = inner[-1] if inner else ""
    if not re.fullmatch(r'(\s*"(?:[^"\\]|\\.)*"\s*)+', a, re.S):
        return None
    return _unescape("".join(_STRING.findall(a)))


_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "'": "'"}


def _unescape(s: str) -> str:
    """C escapes \\n \\t \\" \\\\ \\' only; leaves UTF-8 text untouched."""
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), s)


def property_macros(body: str) -> list[PropertyMacro]:
    """ADD_PROPERTY_TYPE / EXTENSION_ADD_PROPERTY_TYPE / ADD_PROPERTY calls in a constructor body.

    ADD_PROPERTY_TYPE(name, (default), group, flags, doc); ADD_PROPERTY(name, (default)) has no
    group or doc.
    """
    code = strip_comments(body)
    out = []
    pattern = re.compile(r"\b(" + "|".join(_PROPERTY_MACROS) + r")\s*\(")
    for m in pattern.finditer(code):
        args, _ = split_args(code, m.end() - 1)
        if not args or not re.fullmatch(r"\w+", args[0]):
            continue
        typed = m.group(1) != "ADD_PROPERTY"
        group = string_value(args[2]) if typed and len(args) > 2 else None
        doc = string_value(args[4]) if typed and len(args) > 4 else None
        out.append(PropertyMacro(args[0], group, doc))
    return out
