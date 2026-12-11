"""Annotation file format (pure; no Neo4j).

A refactor proposal is one YAML file, ``annotations/proposals/<id>.yaml``:

    id: rp-missing-override-1a2b3c4d      # stable: kind + hash of key
    kind: refactor-proposal
    proposal: missing-override            # the generator that made it
    key: c:@N@Surface@S@Cut@F@getViewProviderName#1   # USR (C++) or qualified name (Python)
    symbol: Surface::Cut::getViewProviderName         # readable, informational
    anchor: {file: src/Mod/Surface/App/FeatureCut.h, line: 41, snippet_sha: 9f86d081}
    rationale: ...
    change: {tool: clang-tidy, check: modernize-use-override, file: ..., line: ...}
    evidence_query: MATCH (f:Function {project: 'freecad', usr: $key})-[:OVERRIDES]->(b) ...
    project: freecad                      # optional (schema 0.4); keys are unique per project
    status: proposed                      # proposed | under-review | accepted | rejected |
    reviewer: null                        # applied | merged-upstream
    review_note: null
    created: {run: 2026-11-30b-freecad-226841e6cd, at: 2026-11-30}

Humans own ``status``, ``reviewer`` and ``review_note``; generators may only create new
files or refresh ``anchor`` of a proposal still in status ``proposed``.

A trace-point (schema 0.6) is a named place inside a function, written by hand or by a session,
``annotations/trace-points/<id>.yaml``:

    id: tp-1a2b3c4d                       # stable: hash of project, key and name
    kind: trace-point
    name: before-save                     # unique within the function; address = key#name
    key: graphkit_core.store.Store.save   # the function's id (Python, schema 0.6)
    project: graphkit-core
    anchor: {file: src/graphkit_core/store.py, line: 42, quote: "self._lock()"}
    note: the lock is held from here on   # optional
    watch: [self._dirty]                  # optional: expressions worth looking at here
    status: active                        # active | retired

The overlay links it ``AT`` the basic block of that function holding ``anchor.line``; when the
code moves, ``quote`` is what a re-anchoring step will search for.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

STATUSES = ("proposed", "under-review", "accepted", "rejected", "applied", "merged-upstream")
REQUIRED = ("id", "kind", "proposal", "key", "symbol", "anchor", "rationale", "status")
HUMAN_FIELDS = ("status", "reviewer", "review_note")
TRACE_STATUSES = ("active", "retired")
TRACE_REQUIRED = ("id", "kind", "name", "key", "project", "anchor", "status")
KINDS = {
    "refactor-proposal": (REQUIRED, STATUSES),
    "trace-point": (TRACE_REQUIRED, TRACE_STATUSES),
}


class AnnotationError(ValueError):
    pass


def proposal_id(proposal: str, key: str) -> str:
    return f"rp-{proposal}-{hashlib.sha1(key.encode()).hexdigest()[:8]}"


def trace_point_id(project: str, key: str, name: str) -> str:
    return f"tp-{hashlib.sha1(f'{project}:{key}#{name}'.encode()).hexdigest()[:8]}"


def snippet_sha(text: str) -> str:
    return hashlib.sha1(" ".join(text.split()).encode()).hexdigest()[:8]


@dataclass
class Annotation:
    path: Path
    data: dict

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def key(self) -> str:
        return self.data["key"]


def validate(data: dict, where: str = "") -> None:
    if data.get("kind") not in KINDS:
        raise AnnotationError(f"{where}: unknown kind {data.get('kind')!r}")
    required, statuses = KINDS[data["kind"]]
    missing = [k for k in required if not data.get(k)]
    if missing:
        raise AnnotationError(f"{where}: missing {missing}")
    if data["status"] not in statuses:
        raise AnnotationError(f"{where}: status {data['status']!r} not in {statuses}")
    if not {"file", "line"} <= set(data["anchor"]):
        raise AnnotationError(f"{where}: anchor needs file and line")
    if data["kind"] == "trace-point":
        want = trace_point_id(data["project"], data["key"], data["name"])
        if data["id"] != want:
            raise AnnotationError(f"{where}: id must be {want} (from project, key and name)")
        if not isinstance(data.get("watch", []), list):
            raise AnnotationError(f"{where}: watch must be a list")


def read_all(root: Path) -> list[Annotation]:
    out, seen = [], {}
    for p in sorted(root.rglob("*.yaml")):
        data = yaml.safe_load(p.read_text()) or {}
        validate(data, str(p))
        if data["id"] in seen:
            raise AnnotationError(f"{p}: duplicate id {data['id']} (also {seen[data['id']]})")
        if p.stem != data["id"]:
            raise AnnotationError(f"{p}: file name must be <id>.yaml ({data['id']})")
        seen[data["id"]] = p
        out.append(Annotation(p, data))
    return out


def dump(data: dict) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def write_new_or_refresh(root: Path, data: dict) -> str:
    """Create a proposal file, or refresh the anchor of an untouched one.

    Returns "created", "refreshed", "unchanged" or "kept" (a human has acted on it: never
    touched).
    """
    validate(data, data.get("id", "?"))
    path = root / f"{data['id']}.yaml"
    if not path.exists():
        root.mkdir(parents=True, exist_ok=True)
        path.write_text(dump(data))
        return "created"
    old = yaml.safe_load(path.read_text()) or {}
    if old.get("status") != "proposed" or old.get("reviewer") or old.get("review_note"):
        return "kept"
    if old.get("anchor") == data["anchor"]:
        return "unchanged"
    path.write_text(dump(old | {"anchor": data["anchor"]}))
    return "refreshed"
