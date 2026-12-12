"""The written counts: links whose source is not in the graph are reported for every project."""

from types import SimpleNamespace

from codegraph_boundaries import io, rules


class _Tx:
    """Creates a relationship for each row whose source is not called ``gone``."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    begin_transaction = __enter__

    def commit(self):
        pass

    def run(self, q, rows=(), **kw):
        n = sum(not r["a"].endswith(":gone") for r in rows) if "CREATE (a)-" in q else 0
        c = SimpleNamespace(
            nodes_created=0, relationships_created=n, nodes_deleted=0, relationships_deleted=0
        )
        return SimpleNamespace(consume=lambda: SimpleNamespace(counters=c))


def test_links_not_found_add_up_over_projects():
    lifts = {}
    for project, sources in {"freecad": ["a", "gone", "gone"], "linuxcnc": ["b"]}.items():
        lift = lifts[project] = rules.Lift()
        for s in sources:
            lift.link("IMPLEMENTS", "Symbol", s, "ep:py:x")
    got = io.write(SimpleNamespace(session=lambda database: _Tx()), "neo4j", lifts)
    assert got["IMPLEMENTS from Symbol"] == 2
    assert got["IMPLEMENTS from Symbol (not found)"] == 2
    assert got["IMPLEMENTS from Symbol (not found), freecad"] == 2
    assert "IMPLEMENTS from Symbol (not found), linuxcnc" not in got
