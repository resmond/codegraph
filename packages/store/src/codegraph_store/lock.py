"""One writer at a time: a lock kept in the database itself, so every machine sees it.

A load deletes a project's facts and writes the new ones in many transactions; two at once, or a
lift in the middle of a load, leave a mixture. Every command that writes facts takes the lock
(``writer``). A pipeline run takes it once for all its steps: ``cg-lock hold`` keeps it and the
steps get its token in ``$CODEGRAPH_WRITER``.

The lock is a lease: its holder renews it every minute, and it ends by itself ``LEASE`` after the
last renewal, so a crashed or switched-off machine blocks the others for minutes, not for ever. All
times are the database's. Before the lock, ``writer`` checks that the database is stamped for the
command's stream (stamp.py). The lock is an agreement: code that does not ask is not stopped.

    cg-lock status
    cg-lock hold --token T --ready FILE [--wait MINUTES] [--what TEXT]   until its stdin closes
"""

from __future__ import annotations

import _thread
import argparse
import os
import socket
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from neo4j import Driver, GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from . import settings, stamp

LEASE = 600  # seconds without a renewal until another writer may take over
RENEW = 60
TOKEN = "CODEGRAPH_WRITER"

# The SET before the WHERE takes the node's write lock, so two takers are served one by one.
_TAKE = """
MERGE (l:WriterLock {name: 'writer'}) SET l.asked = datetime()
WITH l WHERE l.token IS NULL OR l.until < datetime()
SET l.token = $token, l.host = $host, l.what = $what, l.since = datetime(),
    l.until = datetime() + duration({seconds: $lease})
RETURN l.token AS token
"""
_RENEW = """
MATCH (l:WriterLock {name: 'writer', token: $token})
SET l.asked = datetime()
WITH l WHERE l.token = $token
SET l.until = datetime() + duration({seconds: $lease})
RETURN l.token AS token
"""
_RELEASE = "MATCH (l:WriterLock {name: 'writer', token: $token}) REMOVE l.token, l.until"
_STATUS = """
MATCH (l:WriterLock {name: 'writer'}) WHERE l.token IS NOT NULL AND l.until >= datetime()
RETURN l.host AS host, l.what AS what, toString(l.since) AS since,
       duration.inSeconds(l.since, datetime()).seconds AS held
"""


class Busy(Exception):
    """Another writer has the lock (the message says who), or took it over."""


@dataclass(frozen=True)
class Holder:
    host: str
    what: str
    since: str
    held: int

    def __str__(self) -> str:
        return f"{self.what} on {self.host}, for {self.held // 60} min"


class Lock:
    def __init__(self, driver: Driver, db: str, token: str, lease: int = LEASE) -> None:
        self.driver, self.db, self.token, self.lease = driver, db, token, lease

    def _run(self, query: str, **kw: object) -> list:
        return self.driver.execute_query(
            query, token=self.token, lease=self.lease, database_=self.db, **kw
        ).records

    def holder(self) -> Holder | None:
        found = self._run(_STATUS)
        return Holder(**found[0].data()) if found else None

    def take(self, what: str, wait: float = 0) -> None:
        """Take the lock, trying for ``wait`` seconds; raises Busy."""
        self.driver.execute_query(
            "CREATE CONSTRAINT writerlock_name IF NOT EXISTS "
            "FOR (l:WriterLock) REQUIRE l.name IS UNIQUE",
            database_=self.db,
        )
        end = time.monotonic() + wait
        while not self._run(_TAKE, what=what, host=socket.gethostname()):
            if time.monotonic() >= end:
                raise Busy(f"the database is being written by {self.holder() or 'another run'}")
            time.sleep(min(15, max(0.1, end - time.monotonic())))

    def renew(self) -> bool:
        """False: the lock is no longer ours."""
        return bool(self._run(_RENEW))

    def release(self) -> None:
        self._run(_RELEASE)


class Renewer(threading.Thread):
    """Renews until stopped; calls ``lost`` once when the lock is not ours any more."""

    def __init__(self, lock: Lock, lost, every: float = RENEW) -> None:
        super().__init__(daemon=True)
        self.lock, self.lost, self.every = lock, lost, every
        self.done = threading.Event()

    def run(self) -> None:
        good = time.monotonic()
        while not self.done.wait(self.every):
            try:
                ours = self.lock.renew()
            except (DriverError, Neo4jError):  # unreachable: ours until the lease has run out
                ours = time.monotonic() - good < self.lock.lease
            else:
                good = time.monotonic()
            if not ours:
                self.lost()
                return

    def stop(self) -> None:
        self.done.set()


@contextmanager
def writer(driver: Driver, db: str, what: str) -> Iterator[None]:
    """Write inside this. Exits the program when the database is not stamped for this command's
    stream (stamp.py), when the lock is another's, or when it is lost on the way."""
    stamp.check(driver, db)
    given = os.environ.get(TOKEN)
    lock = Lock(driver, db, given or str(uuid.uuid4()))
    try:
        if not given:
            lock.take(what)
        elif not lock.renew():
            raise Busy(f"this run's lock is gone; now: {lock.holder() or 'nobody'}")
    except Busy as e:
        sys.exit(f"{what}: not started: {e}")
    lost = threading.Event()

    def stop() -> None:
        lost.set()
        _thread.interrupt_main()

    renewer = Renewer(lock, stop)
    renewer.start()
    try:
        yield
    except KeyboardInterrupt:
        if lost.is_set():
            sys.exit(f"{what}: STOPPED half-way: another writer took the lock; load again")
        raise
    finally:
        renewer.stop()
        if not given:
            lock.release()


def _hold(a: argparse.Namespace, driver: Driver, db: str) -> int:
    stamp.check(driver, db)
    lock = Lock(driver, db, a.token)
    try:
        lock.take(a.what, a.wait * 60)
    except Busy as e:
        a.ready.write_text(f"busy {e}\n")
        return 1
    a.ready.write_text("held\n")

    def lost() -> None:
        # the steps notice by themselves: each checks the token
        print("cg-lock: the lock is no longer ours", file=sys.stderr, flush=True)

    renewer = Renewer(lock, lost)
    renewer.start()
    try:
        sys.stdin.read()  # ends when the run that started this ends, however it ends
    finally:
        renewer.stop()
        lock.release()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-lock", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    settings.add_arguments(ap)
    sub = ap.add_subparsers(dest="do", required=True)
    sub.add_parser("status")
    p = sub.add_parser("hold")
    p.add_argument("--token", required=True)
    p.add_argument("--ready", required=True, type=Path)
    p.add_argument("--wait", type=float, default=0, help="minutes to wait for another writer")
    p.add_argument("--what", default="a pipeline run")
    a = ap.parse_args(argv)
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(
        conn.uri, auth=conn.credentials(), notifications_min_severity="OFF"
    ) as driver:
        if a.do == "hold":
            return _hold(a, driver, conn.database)
        print(f"writer: {Lock(driver, conn.database, '').holder() or 'nobody'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
