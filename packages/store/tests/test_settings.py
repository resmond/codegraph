"""Connection settings: flag > environment > the stream's file; credentials from env or command."""

import pytest
from codegraph_store import settings

ENV = ("NEO4J_URI", "NEO4J_DATABASE", "NEO4J_USER", "NEO4J_PASSWORD", "NEO4J_AUTH_COMMAND")


@pytest.fixture
def clean(monkeypatch, tmp_path):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CODEGRAPH_STREAMS", str(tmp_path))
    cfg = tmp_path / "cadcam.toml"
    cfg.write_text(HEAD)

    class File:
        def write_text(self, text):
            cfg.write_text(HEAD + text)

    return File()


HEAD = '[stream]\nprofiles = "package"\n'


def test_no_uri_anywhere_exits_with_hint(clean):
    with pytest.raises(SystemExit, match="no Neo4j URI"):
        settings.resolve()


def test_precedence_flag_env_file(clean, monkeypatch):
    clean.write_text('[neo4j]\nuri = "bolt://file:7687"\ndatabase = "filedb"\n')
    assert settings.resolve().uri == "bolt://file:7687"
    assert settings.resolve().database == "filedb"
    monkeypatch.setenv("NEO4J_URI", "bolt://env:7687")
    assert settings.resolve().uri == "bolt://env:7687"
    assert settings.resolve("bolt://flag:7687").uri == "bolt://flag:7687"


def test_password_in_file_is_refused(clean):
    clean.write_text('[neo4j]\nuri = "bolt://x:7687"\npassword = "secret"\n')
    with pytest.raises(SystemExit, match="refused"):
        settings.resolve()


def test_credentials_from_env_password(clean, monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "bolt://x:7687")
    monkeypatch.setenv("NEO4J_PASSWORD", "pw")
    assert settings.resolve().credentials() == ("neo4j", "pw")


def test_credentials_from_auth_command(clean):
    clean.write_text(
        '[neo4j]\nuri = "bolt://x:7687"\nauth_command = "echo NEO4J_AUTH=alice/s3cret"\n'
    )
    assert settings.resolve().credentials() == ("alice", "s3cret")


def test_no_credentials_exits(clean, monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "bolt://x:7687")
    with pytest.raises(SystemExit, match="no Neo4j credentials"):
        settings.resolve().credentials()


@pytest.mark.parametrize(
    ("line", "expected"),
    [("NEO4J_AUTH=u/p", ("u", "p")), ("u/p/q", ("u", "p/q")), ("onlypw", ("neo4j", "onlypw"))],
)
def test_parse_credentials(line, expected):
    assert settings.parse_credentials(line, "neo4j") == expected
