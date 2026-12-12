"""Where the Neo4j database is and how to log in to it.

Every codegraph command that talks to Neo4j (cg-load, cg-lift-types, cg-scan-types,
cg-annotations load, cg-propose, cg-check-queries, scripts/neo4j-mcp.sh) resolves its
connection here, in this order: command-line flag, environment, user config file. Nothing about
a particular machine lives in the repository.

Environment:
    NEO4J_URI            e.g. bolt://localhost:7687
    NEO4J_DATABASE       default "neo4j"
    NEO4J_USER           default "neo4j"
    NEO4J_PASSWORD       the password itself, or:
    NEO4J_AUTH_COMMAND   a shell command that prints the credentials
    CODEGRAPH_CONFIG     config file path (default ~/.config/codegraph/config.toml)

Config file (TOML, never in a repository)::

    [neo4j]
    uri = "bolt://localhost:7687"
    database = "neo4j"               # optional
    user = "neo4j"                   # optional; used when the command prints the password alone
    auth_command = "cat ~/.secrets/neo4j"   # prints user/password, NEO4J_AUTH=user/password,
                                            # or the password alone

The same file may hold per-project checkout roots (``[projects.<name>] root``, read by
codegraph_schema.projects). A password written into the config file is refused: point
auth_command at wherever it already lives. Credentials are held in memory only and never
printed, except by ``cg-config --mcp-env``, which exists to hand them to the MCP server's
environment.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path


def config_path() -> Path:
    return Path(os.environ.get("CODEGRAPH_CONFIG", "~/.config/codegraph/config.toml")).expanduser()


def _file_settings() -> dict:
    p = config_path()
    if not p.exists():
        return {}
    with p.open("rb") as f:
        data = tomllib.load(f).get("neo4j", {})
    if "password" in data:
        sys.exit(f"{p}: a password in the config file is refused; use auth_command")
    return data


def configured_uri() -> str | None:
    """The config file's database, whatever the environment says: this machine's main one."""
    return _file_settings().get("uri")


@dataclass(frozen=True)
class Neo4jSettings:
    uri: str
    database: str
    user: str
    auth_command: str | None

    def credentials(self) -> tuple[str, str]:
        """(user, password): $NEO4J_PASSWORD, else the output of the auth command."""
        if os.environ.get("NEO4J_PASSWORD"):
            return self.user, os.environ["NEO4J_PASSWORD"]
        if not self.auth_command:
            sys.exit(
                "no Neo4j credentials: set NEO4J_PASSWORD or NEO4J_AUTH_COMMAND, or auth_command "
                f"under [neo4j] in {config_path()}"
            )
        out = subprocess.run(self.auth_command, shell=True, capture_output=True, text=True)
        line = out.stdout.strip().splitlines()[0] if out.stdout.strip() else ""
        if out.returncode or not line:
            sys.exit(f"Neo4j auth command failed (exit {out.returncode}); nothing usable printed")
        return parse_credentials(line, self.user)


def parse_credentials(line: str, user: str) -> tuple[str, str]:
    """``NEO4J_AUTH=user/pw`` | ``user/pw`` | ``pw`` -> (user, pw)."""
    if line.startswith("NEO4J_AUTH="):
        line = line.split("=", 1)[1]
    if "/" in line:
        u, pw = line.split("/", 1)
        return u, pw
    return user, line


def resolve(uri: str | None = None, database: str | None = None) -> Neo4jSettings:
    """Flag, then environment, then the config file. Exits with a clear message if no URI."""
    f = _file_settings()
    uri = uri or os.environ.get("NEO4J_URI") or f.get("uri")
    if not uri:
        sys.exit(
            f"no Neo4j URI: pass --uri, set NEO4J_URI, or set uri under [neo4j] in {config_path()}"
        )
    return Neo4jSettings(
        uri=uri,
        database=database or os.environ.get("NEO4J_DATABASE") or f.get("database") or "neo4j",
        user=os.environ.get("NEO4J_USER") or f.get("user") or "neo4j",
        auth_command=os.environ.get("NEO4J_AUTH_COMMAND") or f.get("auth_command"),
    )


def add_arguments(ap: argparse.ArgumentParser, database_flag: str = "--database") -> None:
    """The shared connection flags; defaults come from resolve()."""
    ap.add_argument(
        "--uri", default=None, help="Neo4j bolt URI (default: $NEO4J_URI or the config file)"
    )
    ap.add_argument(database_flag, dest="database", default=None, help="database (default: neo4j)")


def main(argv: list[str] | None = None) -> int:
    """cg-config: show the resolved connection (never the password), or --mcp-env."""
    ap = argparse.ArgumentParser(prog="cg-config", description=main.__doc__)
    ap.add_argument(
        "--mcp-env", action="store_true", help="print shell exports for scripts/neo4j-mcp.sh"
    )
    a = ap.parse_args(argv)
    s = resolve()
    if a.mcp_env:
        user, pw = s.credentials()
        for k, v in (
            ("NEO4J_MCP_URI", s.uri),
            ("NEO4J_MCP_DATABASE", s.database),
            ("NEO4J_MCP_USERNAME", user),
            ("NEO4J_MCP_PASSWORD", pw),
        ):
            print(f"export {k}={shlex.quote(v)}")
        return 0
    print(f"config file  {config_path()} ({'found' if config_path().exists() else 'absent'})")
    print(f"uri          {s.uri}")
    print(f"database     {s.database}")
    print(f"user         {s.user}")
    if os.environ.get("NEO4J_PASSWORD"):
        source = "$NEO4J_PASSWORD"
    else:
        source = "auth command" if s.auth_command else "none"
    print(f"credentials  {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
