"""Streams as configuration: naming, the file, the state folders (no database)."""

import pytest
from codegraph_schema import projects, streams


@pytest.fixture
def where(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEGRAPH_STREAMS", str(tmp_path))
    monkeypatch.delenv("CODEGRAPH_STATE_ROOT", raising=False)

    def write(name, text):
        (tmp_path / f"{name}.toml").write_text(text)

    return write


def test_a_command_refuses_without_a_stream(where, monkeypatch):
    monkeypatch.delenv("CODEGRAPH_STREAM")
    where("acme", '[stream]\nprofiles = "package"\n')
    with pytest.raises(streams.StreamError, match=r"name the stream.*configured: acme"):
        streams.load()
    with pytest.raises(streams.StreamError, match="name the stream"):
        projects.load_project("freecad")
    assert streams.load("acme").name == "acme"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "profiles is needed"),
        ('[stream]\nprofiles = "p"\n', "record is needed"),
        ('[stream]\nprofiles = "package"\n[neo4j]\npassword = "x"\n', "password"),
        ('[stream]\nprofiles = "package"\n[state]\nrun = "x"\n', "unknown keys"),
        ('[stream]\nprofiles = "package"\n[graph]\n', "unknown section"),
    ],
)
def test_a_broken_file_is_refused(where, text, message):
    where("acme", text)
    with pytest.raises(streams.StreamError, match=message):
        streams.load("acme")


def test_unknown_and_badly_named_streams_are_refused(where):
    with pytest.raises(streams.StreamError, match="no configuration"):
        streams.load("acme")
    with pytest.raises(streams.StreamError, match="not a stream name"):
        streams.load("../etc")


def test_state_folders_default_under_the_root_and_can_point_elsewhere(where, tmp_path, monkeypatch):
    where(
        "acme", '[stream]\nprofiles = "package"\n[state]\nroot = "/s/acme"\nhistory = "/keep/h"\n'
    )
    s = streams.load("acme")
    assert s.path("runs") == streams.Path("/s/acme/runs")
    assert s.path("history") == streams.Path("/keep/h")
    monkeypatch.setenv("CODEGRAPH_STATE_ROOT", str(tmp_path / "try"))
    s = streams.load("acme")
    assert {s.path(k) for k in streams.FOLDERS} == {tmp_path / "try" / k for k in streams.FOLDERS}


def test_profiles_come_from_the_streams_own_folder(where, tmp_path, monkeypatch):
    profiles = tmp_path / "acme-profiles"
    profiles.mkdir()
    (profiles / "widget.toml").write_text('name = "widget"\nroot = "~/src/widget"\n')
    where(
        "acme",
        f'[stream]\nprofiles = "{profiles}"\nrecord = "acme.yaml"\n'
        '[projects.widget]\nroot = "/co/widget"\n',
    )
    monkeypatch.setenv("CODEGRAPH_STREAM", "acme")
    assert projects.names() == ["widget"]
    assert str(projects.load_project("widget").root) == "/co/widget"
    with pytest.raises(KeyError, match="no project profile 'freecad'"):
        projects.load_project("freecad")
    assert streams.load().record == tmp_path / "acme.yaml"  # relative to the stream's file


def test_the_old_variables_still_move_one_folder(where, monkeypatch):
    where("acme", '[stream]\nprofiles = "package"\n[state]\nroot = "/s/acme"\n')
    monkeypatch.setenv("CODEGRAPH_STREAM", "acme")
    monkeypatch.delenv("CODEGRAPH_RUNS", raising=False)
    assert streams.state("runs") == [streams.Path("/s/acme/runs")]
    monkeypatch.setenv("CODEGRAPH_RUNS", "/try/runs:/s/acme/runs")
    assert streams.state("runs") == [streams.Path("/try/runs"), streams.Path("/s/acme/runs")]
    assert streams.state("work") == [streams.Path("/s/acme/work")]


def test_the_night_runs_settings(where, tmp_path):
    where("acme", '[stream]\nprofiles = "package"\n')
    n = streams.load("acme").night
    assert n == {"projects": [], "hooks": tmp_path / "acme/nightly.d",
                 "queue": tmp_path / "acme/nightly.queue"}  # fmt: skip
    where("acme", '[stream]\nprofiles = "package"\n[night]\nprojects = ["b", "a"]\nhooks = "/h"\n')
    n = streams.load("acme").night
    assert n["projects"] == ["b", "a"] and str(n["hooks"]) == "/h"
