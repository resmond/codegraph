"""Decisions about remote and try runs; no I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

#: Commands that run in this checkout's code on the other machine; the others use its own checkout.
SHIPS_CODE = {"try"}
#: Commands that take long: run as a background unit there, followed from here.
LONG = {"try", "refresh", "sync", "publish"}
#: Commands after which the machine that keeps the history has to date the facts.
LOADS = {"refresh", "publish"}
#: Commands that may be sent to another machine at all (setup asks nothing, but is done on site).
REMOTE = LONG | {"status", "check"}

_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*")
_RUN = re.compile(r"(?P<day>\d{4}-\d{2}-\d{2})[b-z]?-(?P<project>.+)-[0-9a-f]{10}")


class Refused(Exception):
    """The run must not start; the message says why."""


@dataclass(frozen=True)
class RemoteRun:
    host: str
    args: tuple[str, ...]  # for pipeline.sh there
    ships_code: bool
    follow: bool  # wait here and show the steps
    background: bool  # a transient unit there
    loads: bool = False  # into the main database


def remote_run(host: str, args: list[str]) -> RemoteRun:
    if not _HOST.fullmatch(host):  # also keeps an option out of ssh's argument list
        raise Refused(f"not a host name: {host!r}")
    command = next((a for a in args if not a.startswith("-")), None)
    if command not in REMOTE:
        raise Refused(f"--on works with {', '.join(sorted(REMOTE))}; not with {command}")
    dry, asked_bg = "--dry-run" in args, "--bg" in args
    background = command in LONG and not dry
    rest = [a for a in args if a != "--bg"] + (["--bg"] if background else [])
    return RemoteRun(
        host,
        tuple(rest),
        command in SHIPS_CODE,
        background and not asked_bg,
        background,
        command in LOADS and not dry,
    )


def _address(uri: str) -> tuple[str, int]:
    u = urlsplit(uri)
    host = (u.hostname or "").lower()
    return ("localhost" if host in {"127.0.0.1", "::1"} else host, u.port or 7687)


def check_addresses(try_uri: str, main_uri: str | None) -> None:
    """First check, without connecting: the try database is set and is not the configured one."""
    if not try_uri:
        raise Refused("no try database: set TRY_NEO4J_URI (and TRY_NEO4J_AUTH_COMMAND)")
    if main_uri and _address(try_uri) == _address(main_uri):
        raise Refused(f"TRY_NEO4J_URI is the main database ({main_uri})")


TRY = "try"


def check_database(found: dict, stream: str) -> bool:
    """Second check, on what is in it (``stamp.read``). Returns whether to stamp it as the
    stream's try database (instance ``try``).

    Two addresses can lead to one database (a tunnel), so only the content decides: a database
    without a stamp is accepted only while it is empty, or marked as a try database the way it
    was before stamps (``:TryDatabase``)."""
    stamps = found["stamps"]
    if stamps:
        s = stamps[0]
        if len(stamps) == 1 and s["stream"] == stream and s["instance"] == TRY:
            return False
        raise Refused(
            f"that database is stamped for stream {s['stream']!r}, instance {s['instance']!r}, "
            f"not as stream {stream!r}'s try database: it may be a real one"
        )
    if found["content"] and not found["old_try"]:
        raise Refused(
            "that database holds data and has no stamp and no try mark: it may be the real one"
        )
    return True


def old_runs(names: list[str], keep: int) -> list[str]:
    """Run folders of earlier tries to delete: all but the newest ``keep`` of each project."""
    by_project: dict[str, list[str]] = {}
    for n in sorted(names, reverse=True):
        if m := _RUN.fullmatch(n):
            by_project.setdefault(m["project"], []).append(n)
    return sorted(n for runs in by_project.values() for n in runs[max(keep, 1) :])


def run_name(name: str, complete: set[str]) -> str:
    """Where to parse again what was parsed today: ``name``, or with a letter after the day.

    The C++ extractor keeps every file it finds, so a complete folder would stay as it is. An
    incomplete one is continued. ``2026-12-12b-...`` sorts after ``2026-12-12-...``.
    """
    if not (m := _RUN.fullmatch(name)):
        raise Refused(f"not a run folder's name: {name}")
    day, rest = m["day"], name[len(m["day"]) :]
    for letter in ("", *"bcdefghijklmnopqrstuvwxyz"):
        if (found := f"{day}{letter}{rest}") not in complete:
            return found
    raise Refused(f"{name}: parsed too often today")


def not_published(uncommitted: int, unpushed: int) -> str | None:
    """What a publish on another machine leaves out of this checkout, said before it starts."""
    parts = [f"{uncommitted} uncommitted file(s)"] if uncommitted else []
    parts += [f"{unpushed} commit(s) that are not on the main branch upstream"] if unpushed else []
    return f"not in it, from this checkout: {' and '.join(parts)}" if parts else None


def loaded_in(summary: str) -> list[str]:
    """The projects that a run's summary.txt says were loaded."""
    return re.findall(r" load-(\S+): rc=0 ", summary)


def outcome(summary: str) -> bool | None:
    """Of a run's summary.txt: True all fine, False something failed, None not finished."""
    lines = [x for x in summary.splitlines() if "night run done" in x]
    return None if not lines else "failed:" not in lines[-1]
