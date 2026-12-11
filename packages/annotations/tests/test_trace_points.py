"""Trace-point annotations (schema 0.6): validation, stable ids, overlay rows."""

import pytest
import yaml
from codegraph_annotations.model import AnnotationError, read_all, trace_point_id
from codegraph_annotations.overlay import overlay_rows, trace_rows

KEY = "graphkit_core.store.save"


def trace_point(**kw):
    d = {
        "id": trace_point_id("graphkit-core", KEY, "before-check"),
        "kind": "trace-point",
        "name": "before-check",
        "key": KEY,
        "project": "graphkit-core",
        "anchor": {"file": "src/graphkit_core/store.py", "line": 17, "quote": "check(path)"},
        "note": "the path is known here",
        "watch": ["path"],
        "status": "active",
    }
    return d | kw


def _write(root, d):
    sub = root / "trace-points"
    sub.mkdir(parents=True, exist_ok=True)
    (sub / f"{d['id']}.yaml").write_text(yaml.safe_dump(d))


def test_id_comes_from_project_key_and_name():
    a = trace_point_id("graphkit-core", KEY, "x")
    assert a == trace_point_id("graphkit-core", KEY, "x") and a.startswith("tp-")
    assert a != trace_point_id("graphkit-core", KEY, "y")
    assert a != trace_point_id("freecad", KEY, "x")


def test_validation(tmp_path):
    _write(tmp_path, trace_point())
    (a,) = read_all(tmp_path)
    assert a.data["name"] == "before-check"
    for bad in (
        trace_point(status="proposed"),
        trace_point(id="tp-00000000"),
        trace_point(watch="path"),
        trace_point(anchor={"file": "x.py"}),
    ):
        d = tmp_path / "bad"
        _write(d, bad)
        with pytest.raises(AnnotationError):
            read_all(d)
        for p in d.rglob("*.yaml"):
            p.unlink()


def test_rows_are_split_by_kind(tmp_path):
    _write(tmp_path, trace_point(note=None))
    assert overlay_rows(tmp_path) == []
    (row,) = trace_rows(tmp_path)
    assert row["address"] == f"{KEY}#before-check"
    assert row["anchor_line"] == 17 and row["anchor_quote"] == "check(path)"
    assert row["watch"] == ["path"]
    assert "note" not in row  # nulls are not written as properties
