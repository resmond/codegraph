"""Where a run may happen and what a try may write to; the snapshot of a checkout."""

import subprocess

import pytest
from codegraph_pipeline import rules
from codegraph_pipeline.remote import snapshot
from codegraph_pipeline.rules import Refused


def test_try_ships_code_and_is_followed():
    r = rules.remote_run("builder", ["try", "freecad", "--stage", "extract"])
    assert (r.ships_code, r.background, r.follow) == (True, True, True)
    assert r.args == ("try", "freecad", "--stage", "extract", "--bg")


def test_bg_returns_at_once_and_dry_run_stays_in_front():
    assert not rules.remote_run("b", ["refresh", "full", "--bg"]).follow
    dry = rules.remote_run("b", ["try", "freecad", "--dry-run"])
    assert (dry.background, dry.follow) == (False, False)
    assert "--bg" not in dry.args
    assert not rules.remote_run("b", ["status"]).ships_code


@pytest.mark.parametrize("host", ["", "-oProxyCommand=x", "a b", "a;b"])
def test_host_names(host):
    with pytest.raises(Refused):
        rules.remote_run(host, ["status"])


def test_setup_is_not_remote():
    with pytest.raises(Refused):
        rules.remote_run("b", ["setup"])


def test_main_database_is_refused_by_address():
    with pytest.raises(Refused):
        rules.check_addresses("", None)
    with pytest.raises(Refused):
        rules.check_addresses("bolt://127.0.0.1", "bolt://localhost:7687")
    rules.check_addresses("bolt://localhost:27687", "bolt://localhost:17687")


def test_main_database_is_refused_by_content():
    def db(*stamps, content=False, old_try=False):
        s = [{"stream": x, "instance": i} for x, i in stamps]
        return {"stamps": s, "content": content, "old_try": old_try}

    with pytest.raises(Refused, match="no stamp"):
        rules.check_database(db(content=True), "cadcam")
    for other in (("cadcam", "main"), ("cadcam", None), ("acme", "try")):
        with pytest.raises(Refused, match="may be a real one"):
            rules.check_database(db(other, content=True), "cadcam")
    assert rules.check_database(db(), "cadcam") is True  # empty: stamp it
    assert rules.check_database(db(content=True, old_try=True), "cadcam") is True  # marked before
    assert rules.check_database(db(("cadcam", "try"), content=True), "cadcam") is False


def test_old_runs_keeps_the_newest_of_each_project():
    names = [f"2026-12-{d:02d}-freecad-0123456789" for d in (9, 10, 11)]
    names += ["2026-12-01-openscad-0123456789", "keep-me"]
    assert rules.old_runs(names, 2) == ["2026-12-09-freecad-0123456789"]


def test_outcome():
    assert rules.outcome("x night run start\n") is None
    assert rules.outcome("x night run done; all steps ok or skipped") is True
    assert rules.outcome("x night run done; failed: load-freecad") is False


def test_snapshot_has_the_uncommitted_work_and_leaves_the_checkout_alone(tmp_path):
    def git(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    git("init", "-q")
    git("config", "user.name", "t")
    git("config", "user.email", "t@t")
    (tmp_path / ".gitignore").write_text("secret\n")
    (tmp_path / "a").write_text("1")
    (tmp_path / "gone").write_text("1")
    git("add", "-A")
    git("commit", "-qm", "one")
    head = git("rev-parse", "HEAD").strip()
    assert snapshot(tmp_path)[0] == head

    (tmp_path / "a").write_text("2")
    (tmp_path / "new").write_text("n")
    (tmp_path / "secret").write_text("s")
    (tmp_path / "gone").unlink()
    before = git("status", "--porcelain")
    commit, text = snapshot(tmp_path)
    assert git("show", f"{commit}:a") == "2"
    assert git("ls-tree", "--name-only", commit).split() == [".gitignore", "a", "new"]
    assert git("status", "--porcelain") == before
    assert git("rev-parse", "HEAD").strip() == head
    assert "3 uncommitted" in text


def test_publish_runs_there_with_its_own_code_and_is_dated_afterwards():
    r = rules.remote_run("b", ["publish", "all"])
    assert (r.ships_code, r.follow, r.loads) == (False, True, True)
    assert not rules.remote_run("b", ["publish", "all", "--dry-run"]).loads
    assert not rules.remote_run("b", ["try", "all"]).loads


def test_what_a_publish_leaves_out():
    assert rules.not_published(0, 0) is None
    assert "2 uncommitted" in rules.not_published(2, 0)
    assert "1 commit" in rules.not_published(0, 1)


def test_loaded_in():
    text = (
        "d t load-freecad: start\nd t load-freecad: rc=0 (4 min); last: x\n"
        "d t load-openscad: rc=1; not started\nd t load-nodegraphqt: skipped - nothing new\n"
    )
    assert rules.loaded_in(text) == ["freecad"]


def test_a_second_parse_on_one_day_gets_its_own_folder():
    name = "2026-12-12-freecad-7b5a47867b"
    second = "2026-12-12b-freecad-7b5a47867b"
    assert rules.run_name(name, set()) == name
    assert rules.run_name(name, {name}) == second
    assert rules.run_name(name, {name, second}).startswith("2026-12-12c-")
    assert sorted([second, name, "2026-12-13-freecad-7b5a47867b"])[1] == second
    assert rules.old_runs([name, second], 1) == [name]
    with pytest.raises(rules.Refused):
        rules.run_name("notes", set())


def test_check_runs_in_front_and_loads_nothing():
    r = rules.remote_run("b", ["check", "all"])
    assert (r.background, r.follow, r.loads, r.ships_code) == (False, False, False, False)
