"""A run folder written with other flow paths or schema is redone, not resumed."""

import json

from codegraph_extract_cpp.run import _settings_changed
from codegraph_schema import SCHEMA_VERSION


def test_settings_changed(tmp_path):
    assert not _settings_changed(tmp_path, ["src/"])  # a new folder
    rec = {"schema": SCHEMA_VERSION, "flow_paths": ["src/App/"]}
    (tmp_path / "runs.jsonl").write_text(json.dumps(rec) + "\n")
    assert not _settings_changed(tmp_path, ["src/App/"])
    assert _settings_changed(tmp_path, ["src/"])
    assert _settings_changed(tmp_path, [])
    old = {"schema": "0.1", "flow_paths": ["src/App/"]}
    (tmp_path / "runs.jsonl").write_text(json.dumps(old) + "\n")
    assert _settings_changed(tmp_path, ["src/App/"])
