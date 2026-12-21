"""Which stream a database belongs to: a stamp node in it, checked before every write.

One database can have two addresses (a tunnel), so the address proves nothing: the stamp in the
database decides. ``(:StreamStamp {stream, instance, stamped, by})``, one per database:

- ``stream``: the stream whose facts it holds; ``instance``: optional, e.g. ``main`` or ``try``;
- ``stamped``: when; ``by``: the codegraph revision that stamped it.

Every writing command goes through ``lock.writer``, which calls ``check`` first: a database
stamped for another stream is refused, and so is one with no stamp (empty or not). Stamping is a
command of its own (``cg-stream stamp``), never a side effect of a load:

    cg-stream show                       the stream, its folders, and its database's stamp
    cg-stream path runs|work|history|findings     a state folder, for shell scripts
    cg-stream path hooks|queue           the night run's hooks folder and queue file
    cg-stream projects                   the night run's projects, in order
    cg-stream stamp [--instance NAME]    stamp an empty database for the stream
    cg-stream stamp --adopt [--instance NAME]     stamp one that already holds this stream's facts
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from codegraph_schema import streams
from neo4j import Driver, GraphDatabase

from . import settings

LABEL = "StreamStamp"
# nodes that are not content: the stamp, the writer lock, and the mark of a try database from
# before stamps (pipeline.sh try turns it into a stamp)
NOT_CONTENT = (LABEL, "WriterLock", "TryDatabase")
# dynamic labels and properties(): no "unknown label / property" notices before the first stamp
_READ = """
OPTIONAL MATCH (s:$($stamp))
WITH collect(properties(s)) AS stamps
RETURN stamps, EXISTS { MATCH (n) WHERE none(l IN labels(n) WHERE l IN $skip) } AS content,
       EXISTS { MATCH (t:$($old)) } AS old_try
"""
_STAMP = f"""
CREATE (s:{LABEL} {{stream: $stream, instance: $instance, stamped: datetime(), by: $by}})
"""


class Refused(SystemExit):
    pass


def read(driver: Driver, db: str) -> dict:
    """``stamps`` (a list, normally one), ``content`` (anything else in it), ``old_try``."""
    r = driver.execute_query(
        _READ, stamp=LABEL, old="TryDatabase", skip=list(NOT_CONTENT), database_=db
    ).records[0]
    found = r.data()
    for st in found["stamps"]:
        st.setdefault("instance", None)
        st["stamped"] = str(st.get("stamped", ""))
    return found


def problem(found: dict, stream: str) -> str | None:
    """Why a writer of ``stream`` must not write here, or None."""
    stamps = found["stamps"]
    if len(stamps) > 1:
        return f"it has {len(stamps)} stream stamps; it must have one"
    if not stamps:
        what = "holds data" if found["content"] else "is empty"
        return f"it {what} and has no stream stamp (cg-stream stamp, after checking what it is)"
    if stamps[0]["stream"] != stream:
        return f"it is stamped for stream {stamps[0]['stream']!r}, not {stream!r}"
    return None


def check(driver: Driver, db: str, stream: str | None = None) -> None:
    """Exits unless the database is stamped for the stream this command works for."""
    stream = streams.name(stream)
    if why := problem(read(driver, db), stream):
        raise Refused(f"stream {stream}: will not write to database {db!r}: {why}")


def may_stamp(found: dict, adopt: bool) -> str | None:
    """Why the database must not be stamped, or None."""
    if found["stamps"]:
        s = found["stamps"][0]
        return f"it is already stamped: stream {s['stream']!r}, instance {s['instance']!r}"
    if found["content"] and not adopt:
        return "it holds data: give --adopt if it is this stream's own graph"
    return None


def revision() -> str:
    repo = Path(__file__).resolve().parents[4]
    out = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--short=10", "HEAD"], capture_output=True, text=True
    )
    return out.stdout.strip() or "unknown"


def stamp(driver: Driver, db: str, stream: str, instance: str | None, adopt: bool = False) -> None:
    if why := may_stamp(read(driver, db), adopt):
        raise Refused(f"will not stamp database {db!r}: {why}")
    driver.execute_query(_STAMP, stream=stream, instance=instance, by=revision(), database_=db)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cg-stream", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    settings.add_arguments(ap, "--db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    p = sub.add_parser("path")
    p.add_argument("folder", choices=(*streams.FOLDERS, "hooks", "queue"))
    sub.add_parser("projects")
    p = sub.add_parser("stamp")
    p.add_argument("--instance", default=None, help="e.g. main, try")
    p.add_argument("--adopt", action="store_true", help="the database already holds its facts")
    a = ap.parse_args(argv)
    s = streams.load()
    if a.cmd == "path":
        print(s.night[a.folder] if a.folder in s.night else streams.state(a.folder)[0])
        return 0
    if a.cmd == "projects":
        from codegraph_schema import projects

        print(" ".join(s.night["projects"] or projects.names()))
        return 0
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        if a.cmd == "stamp":
            stamp(driver, conn.database, s.name, a.instance, a.adopt)
        found = read(driver, conn.database)
    if a.cmd == "show":
        print(f"stream       {s.name} ({s.file})")
        print(f"profiles     {s.profiles or 'inside codegraph'}")
        for k in streams.FOLDERS:
            print(f"{k:<12} {streams.state(k)[0]}")
    print(f"database     {conn.uri} {conn.database}")
    for st in found["stamps"] or [{}]:
        print("stamp        " + (", ".join(f"{k} {v}" for k, v in st.items()) or "none"))
    why = problem(found, s.name)
    print(f"writers      {'may write' if not why else 'refused: ' + why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
