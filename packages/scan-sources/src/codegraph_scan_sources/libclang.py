"""Refresh the generated parts of scan-sources/libclang.output.yaml.

What libclang offers comes from two places: the installed Python bindings (``clang.cindex``:
the kinds, classes and methods that exist, and their docstrings) and the C header
``clang-c/Index.h`` of the same release (the documented meaning of each cursor and type kind).
Ubuntu's libclang package does not install the header; fetch it for the release tag, e.g.
https://raw.githubusercontent.com/llvm/llvm-project/llvmorg-21.1.8/clang/include/clang-c/Index.h

What we consume is found in the watched extractor files (the group's ``token``). Hand-written
fields (``use``, ``maps_to``, ``note``) are kept per element.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from . import watched_text

HAND = ("use", "maps_to", "note", "name_clash")

# Bindings classes whose public members are listed, with the group id they go in.
CLASSES = {
    "tu-api": "TranslationUnit",
    "cursor-api": "Cursor",
    "type-api": "Type",
    "diagnostic-api": "Diagnostic",
    "location-api": "SourceLocation",
    "range-api": "SourceRange",
    "token-api": "Token",
    "inclusion-api": "FileInclusion",
    "file-api": "File",
}
# Members that are plumbing of the bindings, not output.
_PLUMBING = re.compile(
    r"^(from_|PARSE_|Display|_)|^(obj|data|xdata|int_data|ptr_data|"
    r"begin_int_data|end_int_data|register|name_map)$"
)


def _first_sentence(text: str) -> str:
    text = re.sub(r"\\[a-z]+\s+", "", text)  # \c, \p, \brief markers
    text = " ".join(text.split())
    m = re.match(r"(.+?[.:])(\s|$)", text)
    return (m.group(1) if m else text).strip()


def header_enum(header: str, enum: str, prefix: str) -> dict[int, tuple[str, str]]:
    """value -> (C name, first sentence of its doc comment) for one enum in Index.h. Aliases
    (``= CXCursor_Other``) are resolved and skipped as names."""
    body = re.search(r"enum " + enum + r"\s*\{(.*?)\n\};", header, re.S).group(1)
    names: dict[str, int] = {}
    out: dict[int, tuple[str, str]] = {}
    doc = ""
    pos = 0
    tok = re.compile(r"/\*\*(.*?)\*/|//[^\n]*|(" + prefix + r"\w+)\s*=\s*([^,\n]+)", re.S)
    for m in tok.finditer(body, pos):
        if m.group(1) is not None:
            doc = _first_sentence(re.sub(r"^\s*\*", "", m.group(1), flags=re.M))
            continue
        if m.group(2) is None:
            continue
        name, raw = m.group(2), m.group(3).strip()
        if re.fullmatch(r"-?(0x)?[0-9a-fA-F]+", raw):
            value = int(raw, 0)
        elif raw in names:
            names[name] = names[raw]
            doc = ""
            continue
        else:
            doc = ""
            continue
        names[name] = value
        if value not in out and not re.search(r"_(First|Last)", name):
            out[value] = (name, doc)
        doc = ""
    _RANGES[enum] = names
    return out


_RANGES: dict[str, dict[str, int]] = {}


def _cursor_category(value: int) -> str:
    r = _RANGES["CXCursorKind"]
    for cat, lo, hi in (
        ("declaration", "FirstDecl", "LastDecl"),
        ("reference", "FirstRef", "LastRef"),
        ("invalid", "FirstInvalid", "LastInvalid"),
        ("expression", "FirstExpr", "LastExpr"),
        ("statement", "FirstStmt", "LastStmt"),
        ("attribute", "FirstAttr", "LastAttr"),
        ("preprocessing", "FirstPreprocessing", "LastPreprocessing"),
        ("declaration", "FirstExtraDecl", "LastExtraDecl"),
    ):
        if r["CXCursor_" + lo] <= value <= r["CXCursor_" + hi]:
            return cat
    return "translation unit" if value == r.get("CXCursor_TranslationUnit") else "other"


def _type_category(value: int) -> str:
    r = _RANGES["CXTypeKind"]
    return "builtin" if r["CXType_FirstBuiltin"] <= value <= r["CXType_LastBuiltin"] else "other"


def _consumed(group: dict, name: str, texts: dict[str, str]) -> list[str]:
    pat = re.compile(re.escape(group["token"].format(name=name)) + r"(?!\w)")
    return sorted(Path(p).name for p, t in texts.items() if pat.search(t))


def _merge(old: dict[str, dict], new: dict) -> dict:
    keep = old.get(new["name"], {})
    for k in HAND:
        if keep.get(k):
            new[k] = keep[k]
    if new.get("name_clash"):  # found by name, but on another class: not consumed
        new["consumed"] = False
    return new


def refresh(doc: dict, header: str) -> dict:
    """Rebuild every group marked ``generated``; other groups are left as they are."""
    import clang.cindex as ci

    texts = watched_text(doc)
    kinds = {
        "cursor-kinds": header_enum(header, "CXCursorKind", "CXCursor_"),
        "type-kinds": header_enum(header, "CXTypeKind", "CXType_"),
    }
    for g in doc["groups"]:
        if not g.get("generated"):
            continue
        old = {e["name"]: e for e in g.get("elements", [])}
        els = []
        if g["id"] in kinds:
            enum = ci.CursorKind if g["id"] == "cursor-kinds" else ci.TypeKind
            cat = _cursor_category if g["id"] == "cursor-kinds" else _type_category
            members = (
                ci.CursorKind.get_all_kinds() if enum is ci.CursorKind else [k for k in ci.TypeKind]
            )
            for k in sorted(members, key=lambda k: k.value):
                c_name, d = kinds[g["id"]].get(k.value, (None, ""))
                files = _consumed(g, k.name, texts)
                e = {
                    "name": k.name,
                    "c_name": c_name,
                    "value": k.value,
                    "category": cat(k.value),
                    "doc": d or None,
                    "consumed": bool(files),
                    "consumed_in": files or None,
                }
                els.append(_merge(old, {x: y for x, y in e.items() if y is not None}))
        else:
            cls = getattr(ci, CLASSES[g["id"]])
            for name in sorted(n for n in dir(cls) if not _PLUMBING.search(n)):
                member = inspect.getattr_static(cls, name)
                fn = getattr(member, "fget", None) or getattr(member, "__func__", None) or member
                d = _first_sentence(inspect.getdoc(fn) or "") if callable(fn) else ""
                files = _consumed(g, name, texts)
                e = {
                    "name": name,
                    "doc": d or None,
                    "consumed": bool(files),
                    "consumed_in": files or None,
                }
                els.append(_merge(old, {x: y for x, y in e.items() if y is not None}))
        g["elements"] = els
    return doc
