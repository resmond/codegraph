"""Read the class facts the lift needs, and write a Lift back - replacing the previous one."""

from __future__ import annotations

from neo4j import Driver

from .lift import ROOTS, ClassFact, FieldFact, InheritsFact, Lift

LABELS = tuple(ROOTS)  # DocumentObjectType, ViewProviderType, PropertyType, ExtensionType


def read_facts(driver: Driver, db: str) -> tuple[list, list, list]:
    with driver.session(database=db, default_access_mode="READ") as s:
        classes = [
            ClassFact(r["usr"], r["qname"], r["kind"] or "", bool(r["def"]))
            for r in s.run(
                "MATCH (c:Class {project: 'freecad'}) RETURN c.usr AS usr, c.qname AS qname, "
                "c.kind AS kind, c.def AS def"
            )
        ]
        inherits = [
            InheritsFact(r["sub"], r["busr"] if r["is_class"] else None, r["bname"] or "")
            for r in s.run(
                "MATCH (c:Class {project: 'freecad'})-[:INHERITS]->(b:Symbol) RETURN c.usr AS sub, "
                "b.usr AS busr, b:Class AS is_class, coalesce(b.qname, b.name) AS bname"
            )
        ]
        fields = [
            FieldFact(r["owner"], r["name"], r["type"] or "")
            for r in s.run(
                "MATCH (c:Class {project: 'freecad'})-[:CONTAINS]->(f:Field) "
                "RETURN c.usr AS owner, f.name AS name, f.type AS type"
            )
        ]
    return classes, inherits, fields


def ensure_schema(driver: Driver, db: str) -> None:
    # Same names cadcam-kg generates for these labels (<label>_<key>, lower case).
    for label in LABELS:
        driver.execute_query(
            f"CREATE CONSTRAINT {label.lower()}_type_name IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.type_name IS UNIQUE",
            database_=db,
        )


def lift_types(driver: Driver, db: str) -> dict[str, int]:
    """Read facts, build the lift and write it: the ``lift-types`` post-load step of cg-load."""
    from .lift import build_lift

    lift = build_lift(*read_facts(driver, db))
    written = write_lift(driver, db, lift)
    return {f"types {k}": v for k, v in lift.counts().items() if k in LABELS} | {
        k: v for k, v in written.items() if k != "replaced"
    }


def write_lift(driver: Driver, db: str, lift: Lift) -> dict[str, int]:
    """Replace all FreeCAD type nodes with ``lift`` in one transaction; return what was written."""
    ensure_schema(driver, db)
    written: dict[str, int] = {}
    any_label = " OR ".join(f"n:{label}" for label in LABELS)
    with driver.session(database=db) as s, s.begin_transaction() as tx:
        written["replaced"] = tx.run(
            f"MATCH (n) WHERE {any_label} DETACH DELETE n RETURN count(*) AS c"
        ).single()["c"]
        for label in LABELS:
            rows = list(lift.types[label].values())
            tx.run(f"UNWIND $rows AS r CREATE (n:{label}) SET n = r", rows=rows).consume()

        def edges(rel: str, rows: list[dict], la: str, lb: str, props: str = "") -> int:
            return tx.run(
                f"UNWIND $rows AS r MATCH (a:{la} {{type_name: r.a}}) "
                f"MATCH (b:{lb} {{type_name: r.b}}) CREATE (a)-[x:{rel}]->(b) {props} "
                "RETURN count(x) AS c",
                rows=rows,
            ).single()["c"]

        written["DERIVES_FROM"] = sum(
            edges(
                "DERIVES_FROM",
                [{"a": a, "b": b} for la, a, b in lift.derives if la == label],
                label,
                label,
            )
            for label in LABELS
        )
        written["HAS_EXTENSION"] = sum(
            edges(
                "HAS_EXTENSION",
                [{"a": a, "b": b} for la, a, b in lift.extensions if la == label],
                label,
                "ExtensionType",
            )
            for label in ("DocumentObjectType", "ViewProviderType")
        )
        written["DECLARES_PROPERTY"] = sum(
            edges(
                "DECLARES_PROPERTY",
                [{"a": o, "b": t, "name": n} for la, o, n, t in lift.properties if la == label],
                label,
                "PropertyType",
                "SET x.name = r.name, x.origin = 'cpp'",
            )
            for label in ("DocumentObjectType", "ExtensionType", "ViewProviderType")
        )
        written["IMPLEMENTED_BY"] = sum(
            tx.run(
                f"UNWIND $rows AS r MATCH (n:{label} {{type_name: r.name}}) "
                "MATCH (c:Symbol {project: 'freecad', usr: r.usr}) CREATE "
                "(n)-[x:IMPLEMENTED_BY]->(c) "
                "RETURN count(x) AS c",
                rows=[{"name": n, "usr": u} for (la, n), u in lift.usr_of.items() if la == label],
            ).single()["c"]
            for label in LABELS
        )
        expected = lift.counts()
        missing = {
            k: (expected[k], written[k])
            for k in ("DERIVES_FROM", "HAS_EXTENSION", "DECLARES_PROPERTY", "IMPLEMENTED_BY")
            if written[k] != expected[k]
        }
        if missing:
            tx.rollback()
            raise RuntimeError(f"rolled back: expected vs written differ {missing}")
        tx.commit()
    return written
