"""SARIF 2.1.0 in and out: every analyzer's results pass through this one format.

ruff writes SARIF itself (``--output-format sarif``); clang-tidy's diagnostics are written as
SARIF by :func:`write` here. :func:`read` turns either back into :class:`Finding` records. Only
the parts listed in ``scan-sources/ruff.output.yaml`` and ``clang-tidy.output.yaml`` are read.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import unquote, urlparse

from .model import Finding

SCHEMA_URI = "https://json.schemastore.org/sarif-2.1.0.json"


def _rel(uri: str, root: Path) -> str:
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else uri
    p = Path(path)
    try:
        return str(p.resolve().relative_to(root.resolve())) if p.is_absolute() else path
    except ValueError:
        return path


def read(doc: dict, root: Path) -> list[Finding]:
    """The results of every run in a SARIF log, as findings with paths relative to ``root``."""
    out = []
    for run in doc.get("runs", []):
        tool = run["tool"]["driver"]["name"]
        for r in run.get("results", []):
            locs = r.get("locations") or []
            if not locs:
                continue
            phys = locs[0]["physicalLocation"]
            region = phys.get("region") or {}
            props = r.get("properties") or {}
            out.append(
                Finding(
                    tool=tool,
                    rule=r.get("ruleId") or "",
                    file=_rel(phys["artifactLocation"]["uri"], root),
                    line=int(region.get("startLine") or 0),
                    col=int(region.get("startColumn") or 0),
                    end=int(region.get("endLine") or 0),
                    level=r.get("level") or "warning",
                    message=(r.get("message") or {}).get("text", ""),
                    also=tuple(props.get("aliases") or ()),
                )
            )
    return out


def read_file(path: Path, root: Path) -> list[Finding]:
    return read(json.loads(path.read_text()), root)


def write(tool: str, version: str, findings: list[Finding], root: Path, path: Path) -> None:
    """A SARIF log of one run of ``tool`` (absolute file URIs, as ruff writes them)."""
    rules = sorted({f.rule for f in findings})
    results = []
    for f in findings:
        region = {"startLine": f.line, "startColumn": f.col}
        if f.end:
            region["endLine"] = f.end
        res = {
            "ruleId": f.rule,
            "level": f.level,
            "message": {"text": f.message},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": (root / f.file).resolve().as_uri()},
                        "region": region,
                    }
                }
            ],
        }
        if f.also:
            res["properties"] = {"aliases": list(f.also)}
        results.append(res)
    doc = {
        "$schema": SCHEMA_URI,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": tool,
                        "version": version,
                        "rules": [{"id": r} for r in rules],
                    }
                },
                "results": results,
            }
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1))
