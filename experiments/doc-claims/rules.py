"""Documentation entries as claims, and what the code says about each (no I/O but the caller's).

An *entry* is one documented INI setting: its exact text, lines and section. A *use* is one place
in the code that names the setting. `grade` compares them. Nothing here changes or judges the
original text: every caveat carries the evidence it rests on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING = re.compile(r"^(=+) (.*)")
SECTION = re.compile(r"^=== \[([A-Z0-9_]+(?:<\w+>)?)\]")
BULLET = re.compile(r"^\*+ `([A-Z][A-Z_0-9]+)\s*(?:=\s*([^`]*))?`(?:\s*-?\s*\((\w+)\))?")
DEFAULT = re.compile(
    r"\b[Dd]efault(?:s to| value is| is| value of|:)\s+(?:the value of\s+)?[`'\"]?"
    r"([-+]?\.?\d[\d.e+-]*|TRUE|FALSE|YES|NO|[A-Z_]{3,})\b"
)
CALL = r"(?:\w*[fF]ind\w*|get\w*|hasvariable|_get\w*|GetFromIni\w*)\s*(?:<[^>]*>)?\s*\("
COMMENT = re.compile(r"^\s*(?://|#|\*|/\*|;)")


@dataclass
class Entry:
    section: str
    key: str
    example: str
    type: str
    first: int
    last: int
    text: str = ""
    default: str = ""


@dataclass
class Use:
    kind: str  # read | hal | write | mention
    file: str
    line: int
    section: str = ""  # "" when decided at run time
    default: str = ""
    text: str = ""
    function: str = ""
    date: str = ""  # last change of the line
    commit: str = ""


@dataclass
class Caveat:
    grade: str  # contradicted | changed | unsaid
    text: str
    uses: list[Use] = field(default_factory=list)


def entries(text: str) -> list[Entry]:
    """Documented settings, in order. Bullets that follow each other share the text after them."""
    lines, out, section, run = text.splitlines(), [], "", []
    end = len(lines)
    marks = []
    for i, line in enumerate(lines, 1):
        if HEADING.match(line):
            m = SECTION.match(line)
            if m or line.startswith(("== ", "=== ")):
                section = m[1] if m else ""
            marks.append((i, None))
        elif section and (b := BULLET.match(line)):
            if "%" in (b[2] or "")[:2] and "= " not in line.split("`")[1]:
                marks.append((i, None))  # `FILTER_PROGRESS=%d`: a line a filter prints, no setting
                continue
            e = Entry(section, b[1], (b[2] or "").strip(), b[3] or "", i, i)
            marks.append((i, e))
        elif line.startswith("* "):
            marks.append((i, None))
    for n, (i, e) in enumerate(marks):
        if e is None:
            run = []
            continue
        stop = (marks[n + 1][0] if n + 1 < len(marks) else end + 1) - 1
        while stop > i and (not lines[stop - 1].strip() or lines[stop - 1].startswith("[[")):
            stop -= 1
        e.last, e.text = stop, "\n".join(lines[i - 1 : stop])
        out.append(e)
        run.append(e)
        # a bare bullet belongs to the one after it: `SCALE` / `OFFSET`, then one explanation
        if stop > i or len(BULLET.sub("", lines[i - 1]).strip()) > 3:
            for r in run[:-1]:
                r.last, r.text = stop, "\n".join(lines[r.first - 1 : stop])
            run = []
    for e in out:
        if len([x for x in out if x.last == e.last]) == 1:
            d = DEFAULT.search(e.text)
            e.default = d[1].rstrip(".") if d else ""
    return out


def key_pattern(key: str) -> str:
    """The key as code writes it; a number may be filled in at run time (`SPINDLE_{}_OVERRIDE`)."""
    return re.sub(r"_\d+(?=_|$)", r"_(?:\\d+|\\{\\w*\\}|%[dis])", key)


def family(section: str) -> str:
    """JOINT_0, JOINT_<num>, JOINT_%d -> JOINT_; DISPLAY -> DISPLAY."""
    return re.sub(r"^(JOINT|AXIS|SPINDLE)_.*", r"\1_", section)


def uses_in(file: str, text: str, key: str) -> list[Use]:
    k = key_pattern(key)
    word = re.compile(rf"(?<![A-Z0-9_]){k}(?![A-Z0-9_])")
    if not word.search(text):
        return []
    lines, out = text.splitlines(), []
    hal = file.endswith((".hal", ".tcl", ".hal.in"))
    for i, line in enumerate(lines):
        if not word.search(line):
            continue
        u = Use("mention", file, i + 1, text=line.strip()[:200])
        near = (
            (lines[i - 1] + " " if i else "") + line + (lines[i + 1] if i + 1 < len(lines) else "")
        )
        if COMMENT.match(line):
            pass
        elif m := re.search(
            rf"\[([A-Z]+(?:_\w+|_?\(\w+\)|_%[ds])?|%s_%d)\]\(?{k}(?![A-Z0-9_])", line
        ):
            # `[SECTION]KEY` is HAL's way to read a setting; in a program it is a string
            # unless the program writes a HAL file with it (PnCconf: `print("setp ... [%s_%d]KEY"`)
            makes = re.search(r"[\"'](?:setp|net|loadrt|sets|addf)\b", line)
            u.kind, u.section = ("hal" if hal or makes else "mention"), m[1].replace("%s_%d", "")
        elif m := re.search(rf"::([A-Z]+(?:_\w+|_\[[^]]*\])?)\({k}\)", line):
            u.kind, u.section = "read", m[1]
        elif m := re.search(rf"-var\s+{k}\b.*?-sec\s+(\w+)|GetFromIni\w*\s+{k}\s+(\w+)", line):
            u.kind, u.section = "read", m[1] or m[2]
        elif re.search(rf"print\w*\(.*{k}\s*=", line):
            u.kind = "write"
        elif re.search(rf"[\"']{k}[\"']", line) and (
            re.search(CALL, near)
            or re.search(rf"\w\(\s*[\"'][A-Z]+[\"']\s*,\s*[\"']{k}[\"']", line)
            or re.search(rf"ini\s+[\"']{k}[\"']", line)
        ):
            u.kind = "read"
            if m := re.search(
                rf"[\"']([A-Z][A-Z_0-9]+)[\"']\s*,\s*[\"']{k}[\"']", near
            ) or re.search(rf"[\"']{k}[\"']\s*,\s*[\"']([A-Z][A-Z_0-9]+)[\"']", near):
                u.section = m[1]
            after = near[re.search(rf"[\"']{k}[\"']", near).end() :]
            if m := re.match(
                r"(?:\s*,\s*[\"']?\w+[\"']?)??\s*\)?\s*(?:,\s*(?:fallback\s*=\s*|default\s*=\s*)?|or\s+)"
                r"([-+]?\.?\d[\d.e+-]*|true|false|True|False)\s*[),]?",
                after,
            ):
                u.default = m[1]
        out.append(u)
    return out


def number(s: str) -> float | str:
    s = {"true": "1", "yes": "1", "on": "1", "false": "0", "no": "0"}.get(s.lower(), s)
    try:
        return float(s)
    except ValueError:
        return s


def grade(e: Entry, uses: list[Use], date: str, before: dict[str, list[Use]]) -> list[Caveat]:
    """`date`: when the entry's own lines last changed; `before`: its reads at that commit, by file.

    A line that moved or was rewritten is no caveat, nor is a new reader. Another default is."""
    reads = [u for u in uses if u.kind in ("read", "hal")]
    here = [u for u in reads if not u.section or family(u.section) == family(e.section)]
    if not reads:
        others = [u for u in uses if u.kind != "read"]
        return [
            Caveat("contradicted", "No code or sample HAL file here reads this setting.", others)
        ]
    if not here:
        where = ", ".join(sorted({f"[{u.section}]" for u in reads}))
        return [
            Caveat("contradicted", f"The code reads it from {where}, not [{e.section}].", reads)
        ]
    out = []
    given = [u for u in here if u.default]
    if e.default and given and all(number(u.default) != number(e.default) for u in given):
        found = ", ".join(sorted({u.default for u in given}))
        out.append(
            Caveat(
                "contradicted",
                f"The text gives the default {e.default}; the code has {found}.",
                given,
            )
        )
    here = [u for u in here if u.kind == "read"]
    for f in sorted({u.file for u in here if u.date > date}):
        now = [u for u in here if u.file == f]
        a, b = ({number(u.default) for u in us if u.default} for us in (before.get(f, []), now))
        if a and b and a != b:
            was, has = (", ".join(sorted(map(str, v))) for v in (a, b))
            out.append(
                Caveat(
                    "changed", f"{f}: the default was {was} when this was written; now {has}.", now
                )
            )
    told = [u for u in given if u.kind == "read" and u.default not in ("-1", "False")]
    if not e.default and len({number(u.default) for u in told}) > 1:
        found = ", ".join(sorted({u.default for u in told}))
        out.append(
            Caveat(
                "unsaid",
                f"The text gives no default, and programs assume different ones: {found}.",
                told,
            )
        )
    return out
