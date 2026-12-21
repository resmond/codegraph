# ruff: noqa: E501  (the page's HTML and CSS)
"""Check the INI guide of LinuxCNC against its code: one page, every documented setting.

    uv run python experiments/doc-claims/run.py --out DIR

Writes DIR/claims.json and DIR/page.html (the original beside our caveats). DIR holds text of the
LinuxCNC documentation, so keep it outside this repository. Read-only on the checkout and the graph.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import rules
from codegraph_schema import projects
from codegraph_store import settings
from neo4j import READ_ACCESS, GraphDatabase

PAGE = "docs/src/config/ini-config.adoc"
CODE = ["src", "include", "lib", "tcl", "scripts", "share", "configs"]
SUFFIX = (".c", ".cc", ".h", ".hh", ".py", ".tcl", ".in", ".hal", ".comp", ".sh", "")
FUNCTIONS = """MATCH (f {project: 'linuxcnc'}) WHERE (f:Function OR f:PyFunc) AND f.file IN $files
RETURN f.file AS file, f.line AS line, f.end AS end, coalesce(f.qname, f.id) AS name"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout


def blame(root: Path, file: str) -> list[tuple[str, str]]:
    """(commit, day) per line, ignoring changes of white space."""
    rows, days, commit = [], {}, ""
    for line in git(root, "blame", "-w", "--porcelain", "HEAD", "--", file).splitlines():
        if m := re.match(r"([0-9a-f]{40}) \d+ \d+", line):
            commit = m[1]
        elif line.startswith("committer-time "):
            days[commit] = int(line.split()[1])
        elif line.startswith("\t"):
            rows.append(commit)
    return [(c[:10], datetime.fromtimestamp(days[c], UTC).date().isoformat()) for c in rows]


@cache
def old(root: Path, commit: str, file: str) -> str:
    """The file as it was; empty if it did not exist (or had another name)."""
    r = subprocess.run(
        ["git", "-C", str(root), "show", f"{commit}:{file}"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--root", type=Path, help="checkout; default: the linuxcnc profile's")
    args = ap.parse_args()
    root = args.root or Path(projects.load_project("linuxcnc").root).expanduser()
    rev = git(root, "rev-parse", "--short=10", "HEAD").strip()
    entries = rules.entries(git(root, "show", f"HEAD:{PAGE}"))
    files = [f for f in git(root, "ls-files", *CODE).splitlines() if Path(f).suffix in SUFFIX]
    texts = {}
    for f in files:
        p = root / f
        if p.is_file() and not p.is_symlink():
            texts[f] = p.read_text(errors="replace")
    samples = {
        f: p.read_text(errors="replace")
        for f in git(root, "ls-files", "configs").splitlines()
        if f.endswith((".ini", ".inc")) and (p := root / f).is_file()
    }
    keys = {e.key for e in entries} - {e.section for e in entries}
    found = [
        # ("DISPLAY", "EDITOR") names the section, when the setting asked about is [DISPLAY]DISPLAY
        [u for f, t in texts.items() for u in rules.uses_in(f, t, e.key) if u.section not in keys]
        for e in entries
    ]

    reading = sorted({u.file for us in found for u in us if u.kind == "read"})
    s = settings.resolve()
    with (
        GraphDatabase.driver(s.uri, auth=s.credentials()) as driver,
        driver.session(database=s.database, default_access_mode=READ_ACCESS) as q,
    ):
        graph_rev = q.run("MATCH (r:Run {project: 'linuxcnc'}) RETURN r.rev AS rev").single()["rev"]
        functions = [r.data() for r in q.run(FUNCTIONS, files=reading)]
    blames = {f: blame(root, f) for f in reading}
    page = blame(root, PAGE)
    out = []
    for e, uses in zip(entries, found, strict=True):
        for u in uses:
            if u.kind != "read":
                continue
            u.commit, u.date = blames[u.file][u.line - 1]
            inside = [
                f for f in functions if f["file"] == u.file and f["line"] <= u.line <= f["end"]
            ]
            u.function = max(inside, key=lambda f: f["line"])["name"] if inside else ""
        commit, day = max(page[e.first - 1 : e.last], key=lambda c: c[1])
        before = {}
        for f in {u.file for u in uses if u.kind == "read" and u.date > day}:
            then = [u for u in rules.uses_in(f, old(root, commit, f), e.key) if u.kind == "read"]
            then = [
                u
                for u in then
                if not u.section or rules.family(u.section) == rules.family(e.section)
            ]
            if then:
                before[f] = then
        word = re.compile(rf"^\s*{e.key}\s*=", re.M)
        sets = sorted(f for f, t in samples.items() if word.search(t))
        out.append(
            {
                "entry": asdict(e),
                "date": day,
                "samples": len(sets),
                "uses": [asdict(u) for u in uses],
                "caveats": [asdict(c) for c in rules.grade(e, uses, day, before)],
            }
        )
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {"page": PAGE, "rev": rev, "graph": graph_rev}
    (args.out / "claims.json").write_text(json.dumps({**meta, "claims": out}, indent=1))
    (args.out / "page.html").write_text(render(meta, out))
    reads = [u for o in out for u in o["uses"] if u["kind"] == "read"]
    print(f"{PAGE} at {rev}; graph {graph_rev}")
    print(f"{len(out)} settings; {sum(not o['caveats'] for o in out)} without a caveat")
    print("caveats:", dict(Counter(c["grade"] for o in out for c in o["caveats"])))
    print(
        f"reads: {len(reads)}, inside a function of the graph: {sum(bool(u['function']) for u in reads)}"
    )
    for o in out:
        for c in o["caveats"]:
            if c["grade"] != "unsaid":
                e = o["entry"]
                print(
                    f"  {PAGE}:{e['first']} [{e['section']}]{e['key']}: {c['text']} ({o['samples']} samples set it)"
                )


def render(meta: dict, claims: list[dict]) -> str:
    x = html.escape
    rows = []
    for o in claims:
        e, notes = o["entry"], []
        for c in o["caveats"]:
            ev = "".join(
                f"<li><code>{x(u['file'])}:{u['line']}</code> {x(u['function'])} {u['date']}"
                f"<br><code>{x(u['text'])}</code></li>"
                for u in c["uses"][:6]
            )
            more = len(c["uses"]) - 6
            ev += f"<li>and {more} more</li>" if more > 0 else ""
            notes.append(
                f"<div class='{c['grade']}'><b>{c['grade'].capitalize()}.</b> {x(c['text'])}"
                + (f"<details><summary>Evidence</summary><ul>{ev}</ul></details>" if ev else "")
                + "</div>"
            )
        later = sum(u["date"] > o["date"] for u in o["uses"] if u["kind"] == "read")
        if later:
            notes.append(
                f"<p class='quiet'>{later} of the lines that read it changed since the text did.</p>"
            )
        readers = sorted({u["function"] or u["file"] for u in o["uses"] if u["kind"] == "read"})
        if readers:
            names = x(", ".join(readers[:4])) + (
                f" and {len(readers) - 4} more" if len(readers) > 4 else ""
            )
            notes.append(f"<p class='quiet'>Read by {names}</p>")
        notes.append(
            f"<p class='quiet'>Text last changed {o['date']}. Set in {o['samples']} sample files.</p>"
        )
        rows.append(
            f"<section class='{' '.join(c['grade'] for c in o['caveats']) or 'clear'}'>"
            f"<h2>[{x(e['section'])}] {x(e['key'])}</h2><div class='pair'><figure><pre>{x(e['text'])}</pre>"
            f"<figcaption>LinuxCNC documentation, {meta['page']}, lines {e['first']}-{e['last']}, "
            f"revision {meta['rev']}</figcaption></figure><aside>{''.join(notes)}</aside></div></section>"
        )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>LinuxCNC INI guide, checked</title><style>
:root{{color-scheme:light dark;--line:#8886;--bad:#c43d2b;--warn:#b07a00}}
body{{font:16px/1.5 system-ui,sans-serif;max-width:1200px;margin:2rem auto;padding:0 1rem}}
section{{border-top:1px solid var(--line);padding:1rem 0}}h2{{font-size:1.05rem;margin:0 0 .5rem}}
.pair{{display:grid;grid-template-columns:3fr 2fr;gap:1.5rem}}@media(max-width:800px){{.pair{{display:block}}}}
figure{{margin:0;min-width:0}}pre{{white-space:pre-wrap;margin:0;font:14px/1.5 ui-monospace,monospace}}
figcaption,.quiet{{font-size:.85rem;opacity:.75}}aside{{min-width:0;overflow-wrap:anywhere}}
aside div{{border-left:4px solid;padding-left:.75rem;margin-bottom:.75rem}}ul{{padding-left:1.1rem;font-size:.85rem}}
div.contradicted{{border-color:var(--bad)}}div.changed,div.unsaid{{border-color:var(--warn)}}
body:has(#only:checked) section:not(.contradicted){{display:none}}</style>
<h1>LinuxCNC INI guide, checked against the code</h1>
<p>Left: the original, unchanged. Right: our observations, made by a program from a text search of the
code and the code graph ({x(meta["graph"])}). They are leads to check, not corrections.</p>
<label><input type="checkbox" id="only"> Only contradicted</label>
{"".join(rows)}</html>"""


if __name__ == "__main__":
    main()
