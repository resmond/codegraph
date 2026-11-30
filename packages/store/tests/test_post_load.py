"""cg-load's post-load steps are found by entry-point name, never imported directly."""

import pytest
from codegraph_store.cli import _post_load_step, main


def test_unknown_step_exits_with_a_clear_message():
    with pytest.raises(SystemExit, match="not installed"):
        _post_load_step("no-such-step")


def test_dry_run_skips_post_load_steps(tmp_path, capsys):
    (tmp_path / "runs.jsonl").write_text('{"t": "run", "freecad_rev": "x"}\n')
    (tmp_path / "tus").mkdir()
    assert main(["--run", str(tmp_path), "--dry-run", "--lift-types"]) == 0
    out = capsys.readouterr().out
    assert "post-load steps are skipped in a dry run" in out
    assert "database not touched" in out
