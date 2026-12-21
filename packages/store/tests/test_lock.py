"""The writer lock against a real database: one stamped or marked for tries (pipeline.sh try).

Skipped unless $TRY_NEO4J_URI and $TRY_NEO4J_AUTH_COMMAND name one; never the main database.
"""

import os
import subprocess
import sys
import threading
import time
import uuid

import pytest
from codegraph_store import lock as lk
from codegraph_store import settings
from neo4j import GraphDatabase

URI, AUTH = os.environ.get("TRY_NEO4J_URI"), os.environ.get("TRY_NEO4J_AUTH_COMMAND")
pytestmark = pytest.mark.skipif(not (URI and AUTH), reason="no try database given")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(lk.stamp, "check", lambda *a: None)  # the lock alone: test_stamp.py
    for name in ("NEO4J_PASSWORD", "NEO4J_USER", "NEO4J_DATABASE", lk.TOKEN):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NEO4J_URI", URI)
    monkeypatch.setenv("NEO4J_AUTH_COMMAND", AUTH)
    s = settings.resolve()
    with GraphDatabase.driver(
        s.uri, auth=s.credentials(), notifications_min_severity="OFF"
    ) as driver:
        q = (
            "RETURN EXISTS { MATCH (t:TryDatabase) } "
            "OR EXISTS { MATCH (t:StreamStamp {instance: 'try'}) } AS ok"
        )
        if not driver.execute_query(q, database_=s.database).records[0]["ok"]:
            pytest.fail("not marked as a try database")
        if lk.Lock(driver, s.database, "").holder():
            pytest.skip("a try run is using it")
        yield driver, s.database
        driver.execute_query("MATCH (l:WriterLock) REMOVE l.token, l.until", database_=s.database)


def new(db, **kw):
    return lk.Lock(*db, str(uuid.uuid4()), **kw)


def test_one_at_a_time_and_release(db):
    a, b = new(db), new(db)
    a.take("first")
    with pytest.raises(lk.Busy, match="first on "):
        b.take("second")
    assert not b.renew()
    b.release()  # not its own: changes nothing
    assert a.renew()
    a.release()
    assert a.holder() is None
    b.take("second")


def test_many_at_once_one_wins(db):
    won, locks = [], [new(db) for _ in range(12)]
    start = threading.Barrier(len(locks))

    def go(x):
        start.wait()
        try:
            x.take("race")
            won.append(x)
        except lk.Busy:
            pass

    threads = [threading.Thread(target=go, args=(x,)) for x in locks]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(won) == 1


def test_a_dead_holder_expires_and_cannot_come_back(db):
    dead, b = new(db, lease=1), new(db)
    dead.take("switched off")
    b.take("next", wait=10)
    assert not dead.renew()


def test_writer_uses_the_runs_token(db, monkeypatch):
    run = new(db)
    run.take("the run")
    with pytest.raises(SystemExit, match="not started"), lk.writer(*db, "outsider"):
        pass
    monkeypatch.setenv(lk.TOKEN, run.token)
    with lk.writer(*db, "a step"):
        pass
    assert run.renew()  # the step did not give the run's lock away
    run.release()
    with pytest.raises(SystemExit, match="lock is gone"), lk.writer(*db, "a step"):
        pass


def test_writer_stops_when_the_lock_is_lost(db, monkeypatch):
    monkeypatch.setattr(lk, "RENEW", 0.2)
    monkeypatch.setattr(lk.Renewer.__init__, "__defaults__", (0.2,))
    with pytest.raises(SystemExit, match="STOPPED"), lk.writer(*db, "load"):
        db[0].execute_query("MATCH (l:WriterLock) SET l.token = 'somebody else'", database_=db[1])
        time.sleep(5)


def test_hold_ends_with_its_stdin(db, tmp_path):
    ready = tmp_path / "ready"
    p = subprocess.Popen(
        [sys.executable, "-m", "codegraph_store.lock", "hold", "--token", "t1"]
        + ["--ready", str(ready), "--what", "held run"],
        stdin=subprocess.PIPE,
    )
    for _ in range(100):
        if ready.exists() and ready.read_text():
            break
        time.sleep(0.1)
    assert ready.read_text() == "held\n"
    assert new(db).holder().what == "held run"
    p.stdin.close()
    assert p.wait(20) == 0
    assert new(db).holder() is None
