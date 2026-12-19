"""The analyzers themselves: which files each one reads, how it is called, what comes back.

- ruff: every Python file of the profile (``[python] paths`` minus ``exclude``). The project's
  own ruff configuration when it has one (dovetail: its maintainers chose those rules), else
  ruff's default rules with any user-level configuration ignored (``--isolated``).
- clang-tidy: translation units of the profile's compile database, project files only (not
  ``skip_tu``, not generated). The project's own ``.clang-tidy`` applies (it is found beside the
  sources). Changed files first, then a rotating share, within a file count and a time budget:
  FreeCAD's checks take 10-40 s a file, so the whole tree is covered over several nights.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from codegraph_schema.projects import Project

from .model import Finding

RUFF_DEFAULT_SELECT = "E4,E7,E9,F"  # ruff's own default rule set, stated so it cannot drift
CLANG_TIDY = os.environ.get("CG_CLANG_TIDY", "clang-tidy-21")


# ---- ruff ---------------------------------------------------------------------------------


def python_files(p: Project) -> list[str]:
    if not p.python_paths:
        return []
    out = subprocess.run(
        ["git", "-C", str(p.root), "ls-files", *p.python_paths],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [f for f in out if not f.startswith(p.python_exclude) and (p.root / f).is_file()]


def has_ruff_config(root: Path) -> bool:
    if (root / "ruff.toml").is_file() or (root / ".ruff.toml").is_file():
        return True
    py = root / "pyproject.toml"
    if py.is_file():
        try:
            return "ruff" in (tomllib.loads(py.read_text()).get("tool") or {})
        except tomllib.TOMLDecodeError:
            return False
    return False


def ruff_bin() -> str:
    beside = Path(sys.executable).parent / "ruff"
    return str(beside) if beside.exists() else (shutil.which("ruff") or "ruff")


def tool_version(cmd: list[str]) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", out)
    return m.group(1) if m else "unknown"


@dataclass
class RuffRun:
    sarif: Path
    version: str
    config: str  # "own" | "ruff defaults"
    files: list[str]


def run_ruff(p: Project, sarif: Path) -> RuffRun:
    files = python_files(p)
    own = has_ruff_config(p.root)
    cmd = [ruff_bin(), "check", "--no-cache", "--exit-zero", "--output-format", "sarif"]
    if not own:
        cmd += ["--isolated", "--select", RUFF_DEFAULT_SELECT]
    if p.builtins:  # names the host injects (FreeCAD's App, Gui, ...): not undefined names
        cmd += ["--config", "builtins = [" + ", ".join(f'"{b}"' for b in p.builtins) + "]"]
    sarif.parent.mkdir(parents=True, exist_ok=True)
    if files:
        with sarif.open("w") as fh:
            subprocess.run([*cmd, *files], cwd=p.root, stdout=fh, check=True)
    else:
        sarif.write_text(json.dumps({"version": "2.1.0", "runs": []}))
    return RuffRun(sarif, tool_version([ruff_bin(), "--version"]),
                   ("own" if own else "ruff defaults")
                   + (f" + {len(p.builtins)} builtins" if p.builtins else ""), files)  # fmt: skip


# ---- clang-tidy ---------------------------------------------------------------------------


def tidy_units(p: Project) -> list[str]:
    """Relative paths of the project's own translation units in its compile database."""
    if p.cpp is None or p.build is None:
        return []
    db = p.build / "compile_commands.json"
    if not db.is_file():
        return []
    out = set()
    for e in json.loads(db.read_text()):
        path = os.path.normpath(os.path.join(e.get("directory", ""), e["file"]))
        if not p.is_project_file(path) or p.skip_tu(path):
            continue
        rel = p.rel(path)
        if rel.startswith("/") or p.is_generated(rel):
            continue
        out.add(rel)
    return sorted(out)


def changed_since(root: Path, rev: str | None) -> set[str]:
    if not rev:
        return set()
    r = subprocess.run(
        ["git", "-C", str(root), "diff", "--name-only", rev, "HEAD"], capture_output=True, text=True
    )
    return set(r.stdout.split()) if r.returncode == 0 else set()


def choose(units: list[str], changed: set[str], cursor: int, max_files: int) -> list[str]:
    """Changed units first, then the rotation from ``cursor`` on (wrapping), up to max_files."""
    first = [u for u in units if u in changed][:max_files]
    rest = [u for u in units[cursor:] + units[:cursor] if u not in changed]
    return first + rest[: max(0, max_files - len(first))]


def rank(
    units: list[str],
    changed: set[str],
    scores: dict[str, float],
    seen: dict[str, str],
    max_files: int,
) -> list[str]:
    """Hot-first choice: changed units first, then units never scanned, most important first
    (``scores``, e.g. users outside the file times commits), then the rest, longest unscanned
    first (``seen``: unit -> last scan day), up to max_files."""
    first = [u for u in units if u in changed][:max_files]
    rest = [u for u in units if u not in changed]
    rest.sort(key=lambda u: (u in seen, seen.get(u, ""), -scores.get(u, 0.0), u))
    return first + rest[: max(0, max_files - len(first))]


DIAG = re.compile(
    r"^(?P<file>[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+): (?P<level>(?:warning|error)): "
    r"(?P<message>.*) \[(?P<checks>[A-Za-z0-9.,_-]+)\]$"
)


def same_file(said: str, want: str) -> bool:
    """Is the path clang-tidy printed the unit? Absolute paths compare whole; a relative one
    (printed against the compile command's directory, e.g. LinuxCNC builds in src/) must end
    the unit's path."""
    said = os.path.normpath(said)
    if os.path.isabs(said):
        return said == want
    return want.endswith(os.sep + said)


def parse_tidy(output: str, p: Project, unit: str) -> list[Finding]:
    """Diagnostics of one run on ``unit``; only those in the unit itself (headers are reported
    by their own units, or not at all: FreeCAD's HeaderFilterRegex is empty)."""
    out = []
    want = os.path.normpath(str(p.root / unit))
    for line in output.splitlines():
        m = DIAG.match(line)
        if not m or not same_file(m["file"], want):
            continue
        checks = m["checks"].split(",")
        out.append(
            Finding(
                tool="clang-tidy",
                rule=checks[0],
                file=unit,
                line=int(m["line"]),
                col=int(m["col"]),
                level=m["level"],
                message=m["message"],
                also=tuple(checks[1:]),
            )
        )
    return out


@dataclass
class TidyRun:
    version: str
    done: list[str] = field(default_factory=list)  # units scanned to the end
    failed: list[str] = field(default_factory=list)  # timed out or crashed
    findings: list[Finding] = field(default_factory=list)
    stopped: bool = False  # the budget ran out before every chosen unit was started


def run_tidy(
    p: Project, units: list[str], jobs: int = 8, minutes: float = 40, timeout: int = 600, log=print
) -> TidyRun:
    from codegraph_extract_cpp.toolchain import Toolchain

    extra = [f"--extra-arg={a}" for a in Toolchain(p).base_args()]
    run = TidyRun(tool_version([CLANG_TIDY, "--version"]))
    deadline = time.monotonic() + minutes * 60

    def one(unit: str) -> tuple[str, str | None]:
        cmd = [CLANG_TIDY, "-p", str(p.build), "--quiet", *extra, unit]
        try:
            r = subprocess.run(cmd, cwd=p.root, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return unit, None
        return unit, r.stdout

    todo = list(units)
    running: set[Future] = set()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        while todo or running:
            while todo and len(running) < jobs:
                if time.monotonic() > deadline:
                    run.stopped = True
                    todo.clear()
                    break
                running.add(pool.submit(one, todo.pop(0)))
            if not running:
                break
            finished, running = wait(running, return_when=FIRST_COMPLETED)
            for fut in finished:
                unit, out = fut.result()
                if out is None:
                    run.failed.append(unit)
                    log(f"  clang-tidy {unit}: timed out")
                    continue
                run.done.append(unit)
                run.findings += parse_tidy(out, p, unit)
                n = len(run.done) + len(run.failed)
                if n % 25 == 0:
                    log(f"  clang-tidy: {n} of {len(units)} files, {len(run.findings):,} findings")
    return run
