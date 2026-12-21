"""Dating facts that another machine loaded: which runs are fetched, and in what order."""

import types

import pytest
from codegraph_pipeline import cli

RUN = "2026-12-12-freecad-7b5a47867b"


@pytest.fixture
def calls(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEGRAPH_HISTORY", str(tmp_path / "history"))
    (tmp_path / "history").mkdir()
    (tmp_path / "history/freecad.sqlite").touch()
    (tmp_path / ".cache/codegraph/runs").mkdir(parents=True)
    monkeypatch.setenv("CODEGRAPH_RUNS", str(tmp_path / ".cache/codegraph/runs"))
    monkeypatch.setattr(cli, "_loaded", lambda: {"freecad": RUN, "other": "x"})
    done, fail = [], set()

    def run(cmd):
        done.append(cmd[:2] if cmd[0] == "cg-history" else cmd)
        if cmd[0] == "rsync" and "rsync" not in fail:
            (tmp_path / cmd[-1].rstrip("/")).mkdir()
        return types.SimpleNamespace(returncode=int(bool(fail & set(cmd))))

    monkeypatch.setattr(cli.subprocess, "run", run)
    return types.SimpleNamespace(done=done, fail=fail, runs=tmp_path / ".cache/codegraph/runs")


def test_fetches_then_adds_then_stamps(calls):
    assert cli._date("b") == 0
    assert [c[0] for c in calls.done] == ["rsync", "cg-history", "cg-history", "cg-check-answers"]
    assert calls.done[1:3] == [["cg-history", "add"], ["cg-history", "stamp"]]
    assert [d.name for d in calls.runs.iterdir()] == [RUN]


def test_a_failed_fetch_leaves_no_run_folder_and_dates_nothing(calls):
    calls.fail.add("rsync")
    assert cli._date("b") == 1
    assert len(calls.done) == 1 and not (calls.runs / RUN).exists()


def test_no_stamp_when_the_run_was_not_added(calls):
    (calls.runs / RUN).mkdir()
    calls.fail.add("add")
    assert cli._date(None) == 1
    assert calls.done == [["cg-history", "add"]]


def test_run_folder_missing_and_no_host(calls, capsys):
    assert cli._date(None) == 1
    assert "--from HOST" in capsys.readouterr().err and calls.done == []
