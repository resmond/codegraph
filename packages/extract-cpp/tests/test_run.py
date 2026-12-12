"""A run folder written with other flow paths, schema or extractor code is redone, not resumed."""

import json

from codegraph_extract_cpp.run import _settings_changed
from codegraph_schema import SCHEMA_VERSION


def test_settings_changed(tmp_path):
    assert not _settings_changed(tmp_path, ["src/"], "r1")  # a new folder
    rec = {"schema": SCHEMA_VERSION, "flow_paths": ["src/App/"], "rules": "r1"}
    (tmp_path / "runs.jsonl").write_text(json.dumps(rec) + "\n")
    assert not _settings_changed(tmp_path, ["src/App/"], "r1")
    assert _settings_changed(tmp_path, ["src/"], "r1")
    assert _settings_changed(tmp_path, [], "r1")
    assert _settings_changed(tmp_path, ["src/App/"], "r2")  # the extractor was changed
    old = {"schema": "0.1", "flow_paths": ["src/App/"], "rules": "r1"}
    (tmp_path / "runs.jsonl").write_text(json.dumps(old) + "\n")
    assert _settings_changed(tmp_path, ["src/App/"], "r1")
