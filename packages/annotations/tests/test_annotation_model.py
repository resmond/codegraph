"""Annotation files: validation, stable ids, and humans' fields are never overwritten."""

import pytest
import yaml
from codegraph_annotations.model import (
    AnnotationError,
    proposal_id,
    read_all,
    write_new_or_refresh,
)


def proposal(**kw):
    d = {
        "id": proposal_id("missing-override", "c:@S@A@F@f#"),
        "kind": "refactor-proposal",
        "proposal": "missing-override",
        "key": "c:@S@A@F@f#",
        "symbol": "A::f",
        "anchor": {"file": "src/Mod/X/A.h", "line": 10, "snippet_sha": "abc"},
        "rationale": "because",
        "status": "proposed",
        "reviewer": None,
        "review_note": None,
    }
    return d | kw


def test_ids_are_stable_and_per_kind():
    assert proposal_id("missing-override", "k") == proposal_id("missing-override", "k")
    assert proposal_id("missing-override", "k") != proposal_id("include-cleanup", "k")


def test_create_then_refresh_anchor_then_unchanged(tmp_path):
    assert write_new_or_refresh(tmp_path, proposal()) == "created"
    assert write_new_or_refresh(tmp_path, proposal()) == "unchanged"
    moved = proposal(anchor={"file": "src/Mod/X/A.h", "line": 12, "snippet_sha": "abc"})
    assert write_new_or_refresh(tmp_path, moved) == "refreshed"
    (a,) = read_all(tmp_path)
    assert a.data["anchor"]["line"] == 12


def test_reviewed_proposals_are_never_touched(tmp_path):
    write_new_or_refresh(tmp_path, proposal())
    path = tmp_path / f"{proposal()['id']}.yaml"
    reviewed = yaml.safe_load(path.read_text()) | {"status": "accepted", "reviewer": "a reviewer"}
    path.write_text(yaml.safe_dump(reviewed))
    moved = proposal(anchor={"file": "src/Mod/X/A.h", "line": 99, "snippet_sha": "x"})
    assert write_new_or_refresh(tmp_path, moved) == "kept"
    assert yaml.safe_load(path.read_text())["anchor"]["line"] == 10


def test_invalid_files_are_rejected(tmp_path):
    with pytest.raises(AnnotationError, match="status"):
        write_new_or_refresh(tmp_path, proposal(status="maybe"))
    (tmp_path / "wrong-name.yaml").write_text(yaml.safe_dump(proposal()))
    with pytest.raises(AnnotationError, match="file name"):
        read_all(tmp_path)
