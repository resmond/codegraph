"""Refresh the generated parts of scan-sources/git.output.yaml.

The commit placeholders of ``git log --format`` come from git's own documentation of the
installed release, ``Documentation/pretty-formats.adoc`` (the list under "Placeholders that
expand to information extracted from the commit"). Fetch it for the release tag, e.g.
https://raw.githubusercontent.com/git/git/v2.53.0/Documentation/pretty-formats.adoc

What we consume is found in the watched files (the group's ``token``). Hand-written fields
(``use``, ``maps_to``, ``note``, ``name_clash``) are kept per element.
"""

from __future__ import annotations

import re
import subprocess

from . import watched_text
from .libclang import _consumed, _merge

START = "- Placeholders that expand to information extracted from the commit:"


def _plain(text: str) -> str:
    """AsciiDoc to plain text."""
    text = re.sub(r"linkgit:([\w-]+)\[\d\]", r"\1", text)
    text = text.replace("{nbsp}", " ").replace("++", "")
    text = re.sub(r"(?<![\w%])\+([^+\s][^+]*)\+(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_\s][^_]*)_(?!\w)", r"\1", text)
    text = text.replace("`", "")
    return " ".join(text.split())


def _first_sentence(text: str) -> str:
    text = _plain(text)
    m = re.match(r"(.+?[.;])(\s+(?=[A-Z])|$)", text)  # not at "e.g. missing"
    out = (m.group(1) if m else text).strip().rstrip(";")
    return out[:1].upper() + out[1:]


def commit_placeholders(adoc: str) -> list[tuple[str, str]]:
    """(placeholder, first sentence of its meaning), in the page's order."""
    lines = adoc.splitlines()
    i = lines.index(START) + 1
    out: list[tuple[str, str]] = []
    while i < len(lines):
        line = lines[i]
        if line.startswith("- ") or line.startswith("NOTE"):
            break
        m = re.match(r"^\+(%[^+]+)\+::\s*(.*)$", line) or re.match(
            r"^\+\+%\((\w+)\+\+.*?::\s*(.*)$", line
        )
        if not m:
            i += 1
            continue
        name = m.group(1) if m.group(1).startswith("%") else f"%({m.group(1)})"
        text = [m.group(2)]
        i += 1
        stop = r"^\+{1,2}%|^\*\*|^\+$|^(ifn?def|endif)::"
        while i < len(lines) and lines[i].strip() and not re.match(stop, lines[i]):
            text.append(lines[i].strip())
            i += 1
        out.append((name, _first_sentence(" ".join(text))))
    return out


def installed_version() -> str:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True)
    return out.stdout.split()[-1]


def refresh(doc: dict, adoc: str) -> dict:
    """``doc`` with its generated group rebuilt from ``adoc`` (pretty-formats.adoc)."""
    texts = watched_text(doc)
    for g in doc["groups"]:
        if not g.get("generated"):
            continue
        old = {e["name"]: e for e in g["elements"]}
        rows = []
        for name, meaning in commit_placeholders(adoc):
            files = _consumed(g, name, texts)
            r = {"name": name, "doc": meaning, "consumed": bool(files)}
            if files:
                r["consumed_in"] = files
            rows.append(_merge(old, r))
        g["elements"] = rows
    doc["version"] = f"git {installed_version()}"
    return doc
