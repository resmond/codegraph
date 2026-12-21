"""The stream stamp: which databases a writer may write to and which may be stamped, and that no
command writes to Neo4j around the check (no database)."""

import ast
import re
import tomllib
from pathlib import Path

import pytest
from codegraph_store import stamp

REPO = Path(__file__).resolve().parents[3]


def found(*stamps, content=False):
    return {"stamps": [{"stream": s, "instance": None} for s in stamps], "content": content}


@pytest.mark.parametrize(
    ("db", "why"),
    [
        (found("cadcam"), None),
        (found("acme"), "stamped for stream 'acme'"),
        (found(content=True), "holds data and has no stream stamp"),
        (found(), "is empty and has no stream stamp"),
        (found("cadcam", "cadcam"), "2 stream stamps"),
    ],
)
def test_a_writer_writes_only_to_its_streams_database(db, why):
    got = stamp.problem(db, "cadcam")
    assert got == why if why is None else why in got


def test_check_names_the_stream_and_refuses(monkeypatch):
    monkeypatch.setattr(stamp, "read", lambda driver, db: found("acme", content=True))
    with pytest.raises(stamp.Refused, match="stream cadcam: will not write"):
        stamp.check(None, "neo4j")
    monkeypatch.setattr(stamp, "read", lambda driver, db: found("cadcam", content=True))
    stamp.check(None, "neo4j")


def test_stamping_is_for_an_empty_database_or_an_adopted_one():
    assert stamp.may_stamp(found(), adopt=False) is None
    assert "--adopt" in stamp.may_stamp(found(content=True), adopt=False)
    assert stamp.may_stamp(found(content=True), adopt=True) is None
    assert "already stamped" in stamp.may_stamp(found("acme"), adopt=True)


CYPHER_WRITE = re.compile(
    r"\b(MERGE|CREATE)\s*\(|\bDETACH DELETE\b|\bMATCH\b[\s\S]*\b(SET|REMOVE|DELETE)\b"
)
#: commands that write without lock.writer, and why that is allowed
OWN_WRITES = {
    "codegraph_store.lock": "the lock node itself, after stamp.check",
    "codegraph_store.stamp": "the stamp itself",
    "codegraph_pipeline.cli": "stamps a try database (try-check)",
}


def _modules() -> dict[str, Path]:
    out = {}
    for f in REPO.glob("packages/*/src/**/*.py"):
        parts = f.relative_to(REPO).with_suffix("").parts[3:]  # after packages/<package>/src
        out[".".join(p for p in parts if p != "__init__")] = f
    return out


def _imports(name: str, f: Path, known: set[str]) -> set[str]:
    pkg = name if f.name == "__init__.py" else name.rsplit(".", 1)[0]
    out = set()
    for n in ast.walk(ast.parse(f.read_text())):
        if isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                base = ".".join(pkg.split(".")[: len(pkg.split(".")) - n.level + 1] + [base]).strip(
                    "."
                )
            out |= {f"{base}.{a.name}" for a in n.names} | {base}
        elif isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
    return out & known


def _writes(f: Path) -> bool:
    strings = [
        n.value
        for n in ast.walk(ast.parse(f.read_text()))
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    return any(CYPHER_WRITE.search(s) for s in strings)


def test_no_command_writes_around_the_check():
    """A command (a console script) that reaches write Cypher through its imports calls
    lock.writer, which checks the stamp first."""
    mods = _modules()
    graph = {m: _imports(m, f, set(mods)) for m, f in mods.items()}
    writes = {m for m, f in mods.items() if _writes(f)}
    scripts = set()
    for toml in REPO.glob("packages/*/pyproject.toml"):
        entry = tomllib.loads(toml.read_text()).get("project", {}).get("scripts", {})
        scripts |= {v.split(":")[0] for v in entry.values()}
    assert "codegraph_store.cli" in scripts
    bad = []
    for cmd in sorted(scripts - set(OWN_WRITES)):
        seen, todo = set(), [cmd]
        while todo:
            m = todo.pop()
            if m not in seen:
                seen.add(m)
                todo += graph.get(m, ())
        text = mods[cmd].read_text()
        # a command that opens its sessions read-only cannot write, whatever it imports
        read_only = "READ_ACCESS" in text and "execute_query" not in text
        if seen & writes and "writer(" not in text and not read_only:
            bad.append(cmd)
    assert bad == []
