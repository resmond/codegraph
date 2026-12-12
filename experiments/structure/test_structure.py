"""The trial's PageRank. Needs scipy (see run.py), else skipped; the rules' own tests are in
``packages/structure/tests``."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("scipy")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from structure import Structure  # noqa: E402


def test_rank_follows_what_others_rest_on():
    s = Structure({}, {u: {"module": "M"} for u in "abc"})
    s.links = {("a", "b"): 2.0, ("a", "c"): 2.0, ("b", "c"): 2.0}
    rank = s.rank("M")
    assert max(rank, key=rank.get) == "c"
