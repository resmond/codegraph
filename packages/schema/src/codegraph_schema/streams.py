"""Streams: which programme's projects a command works for, and where that stream keeps everything.

A **stream** is one programme's set of projects, loaded into a graph of its own. codegraph can
serve several on one machine; each is configured outside codegraph's package, in
``~/.config/codegraph/streams/<stream>.toml`` (folder: ``$CODEGRAPH_STREAMS``). Every command
names its stream, with ``--stream`` or ``$CODEGRAPH_STREAM``, and refuses without one: nothing
falls back to a shared default.

A stream's file::

    [stream]
    profiles = "~/work/acme/codegraph/profiles"   # its project profiles (<project>.toml), or
                                                  # "package": the ones inside codegraph
    record = "~/work/acme/codegraph/stream.yaml"  # its stream record (scan-sources); with
                                                  # profiles = "package", scan-sources' own

    [state]
    root = "~/.local/state/codegraph/acme"        # default: ~/.local/state/codegraph/<stream>
    # each folder defaults to <root>/<name>; any of them can point elsewhere:
    # runs, work (night state, logs, the lock), history (ledgers: cannot be rebuilt), findings

    [neo4j]                                       # the stream's own graph
    uri = "bolt://localhost:7688"
    database = "neo4j"
    user = "neo4j"
    auth_command = "pass show acme/neo4j"         # never the password itself

    [projects.<name>]
    root = "~/src/<name>"                         # this machine's checkout of a project

    [night]                                       # scripts/nightly.sh
    projects = ["widget", "gadget"]               # in this order (default: every profile)
    hooks = "acme/nightly.d"                      # post-run hooks (default <stream>/nightly.d)
    queue = "acme/nightly.queue"                  # queued tasks (default <stream>/nightly.queue)

``$CODEGRAPH_RUNS``, ``$CODEGRAPH_HISTORY`` and ``$CODEGRAPH_FINDINGS`` still move one folder.
``$CODEGRAPH_STATE_ROOT`` puts every folder of the stream under another root, whatever the file
says (``pipeline.sh try``: a try keeps nothing in the stream's own folders).
"""

from __future__ import annotations

import argparse
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

STREAM_ENV = "CODEGRAPH_STREAM"
FOLDER_ENV = "CODEGRAPH_STREAMS"
STATE_ENV = "CODEGRAPH_STATE_ROOT"
FOLDERS = ("runs", "work", "history", "findings")
PACKAGE = "package"
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SECTIONS = {"stream": {"profiles", "record"}, "state": {"root", *FOLDERS}, "neo4j": None,
            "projects": None, "night": {"projects", "hooks", "queue"}}  # fmt: skip


class StreamError(SystemExit):
    """A missing or broken stream: the command stops with this message."""


def folder() -> Path:
    return Path(os.environ.get(FOLDER_ENV, "~/.config/codegraph/streams")).expanduser()


def configured() -> list[str]:
    return sorted(p.stem for p in folder().glob("*.toml"))


@dataclass(frozen=True)
class Stream:
    name: str
    file: Path
    profiles: Path | None  # None: the profiles inside codegraph's package
    record: Path | None  # None: scan-sources' own record for this stream
    state: dict[str, Path]  # runs, work, history, findings
    neo4j: dict = field(default_factory=dict)
    roots: dict[str, str] = field(default_factory=dict)  # project -> checkout
    night: dict = field(default_factory=dict)  # projects (list), hooks, queue (paths)

    def path(self, name: str) -> Path:
        """One of the stream's state folders (``runs``, ``work``, ``history``, ``findings``)."""
        return self.state[name]


# the variables that moved one folder before streams (pipeline.sh try still sets them)
OLD_ENV = {
    "runs": "CODEGRAPH_RUNS",
    "history": "CODEGRAPH_HISTORY",
    "findings": "CODEGRAPH_FINDINGS",
}


def state(name: str) -> list[Path]:
    """The current stream's folder ``name``. For runs, every folder searched, in order: a list
    like ``$CODEGRAPH_RUNS`` (``a:b``) when that is set, which wins over the stream's file."""
    old = os.environ.get(OLD_ENV.get(name, ""))
    if old:
        return [Path(p).expanduser() for p in old.split(os.pathsep) if p]
    return [load().path(name)]


def name(given: str | None = None) -> str:
    """The stream named by the argument, else ``$CODEGRAPH_STREAM``; refuses without one."""
    s = given or os.environ.get(STREAM_ENV)
    if not s:
        known = ", ".join(configured()) or f"none yet in {folder()}"
        raise StreamError(f"name the stream: --stream or ${STREAM_ENV} (configured: {known})")
    if not NAME.match(s):
        raise StreamError(f"not a stream name: {s!r}")
    return s


class _Named(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        os.environ[STREAM_ENV] = name(values)  # read by everything the command loads later
        setattr(namespace, self.dest, values)


def add_argument(ap: argparse.ArgumentParser) -> None:
    """``--stream NAME``, the same as ``$CODEGRAPH_STREAM`` for this command."""
    ap.add_argument(
        "--stream", action=_Named, default=None, help=f"the stream (default: ${STREAM_ENV})"
    )


def _path(v: str, base: Path) -> Path:
    p = Path(v).expanduser()
    return p if p.is_absolute() else base / p


def load(given: str | None = None) -> Stream:
    """The stream's configuration, checked: an unknown key is an error, not ignored."""
    s = name(given)
    f = folder() / f"{s}.toml"
    if not f.is_file():
        raise StreamError(f"stream {s}: no configuration at {f}")
    raw = tomllib.loads(f.read_text())
    for sec, v in raw.items():
        if sec not in SECTIONS:
            raise StreamError(f"{f}: unknown section [{sec}]")
        if SECTIONS[sec] and (extra := set(v) - SECTIONS[sec]):
            raise StreamError(f"{f}: unknown keys in [{sec}]: {sorted(extra)}")
    if "password" in raw.get("neo4j", {}):
        raise StreamError(f"{f}: a password in the file is refused; use auth_command")
    head, state = raw.get("stream", {}), raw.get("state", {})
    if "profiles" not in head:
        raise StreamError(f'{f}: [stream] profiles is needed (a folder, or "{PACKAGE}")')
    base = f.parent
    profiles = None if head["profiles"] == PACKAGE else _path(head["profiles"], base)
    record = _path(head["record"], base) if head.get("record") else None
    if profiles is not None and record is None:
        raise StreamError(f"{f}: [stream] record is needed when the profiles are your own")
    override = os.environ.get(STATE_ENV)
    root = Path(override or state.get("root") or f"~/.local/state/codegraph/{s}").expanduser()
    folders = {
        k: root / k if override or k not in state else _path(state[k], base) for k in FOLDERS
    }
    roots = {p: v["root"] for p, v in raw.get("projects", {}).items() if v.get("root")}
    n = raw.get("night", {})
    night = {
        "projects": list(n.get("projects", [])),
        "hooks": _path(n.get("hooks", f"{s}/nightly.d"), base),
        "queue": _path(n.get("queue", f"{s}/nightly.queue"), base),
    }
    return Stream(s, f, profiles, record, folders, dict(raw.get("neo4j", {})), roots, night)
