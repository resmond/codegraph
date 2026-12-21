#!/usr/bin/env bash
# Start the official Neo4j MCP server (github.com/neo4j/mcp, GPL-3.0) for codegraph's Neo4j,
# READ-ONLY and with telemetry off. Used by .mcp.json (Claude Code, stdio transport).
# The connection comes from codegraph's settings for the stream in $CODEGRAPH_STREAM
# (`uv run cg-config`: $NEO4J_URI or the stream's [neo4j], docs/streams.md; credentials from
# $NEO4J_PASSWORD or the auth command); the
# password is held only in this process's environment, never printed or written. Requires APOC
# on the server. Docs: docs/explore-and-refactor.md.
# Manual check:  scripts/neo4j-mcp.sh --check   (handshake + tool list, then exits)
set -euo pipefail
VERSION="2.1.2"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

env_exports=$(uv run --quiet --project "$REPO" cg-config --mcp-env) \
  || { echo "neo4j-mcp.sh: no Neo4j connection settings (uv run cg-config)" >&2; exit 1; }
eval "$env_exports"
export NEO4J_MCP_READ_ONLY="true"       # no write-cypher tool at all
export NEO4J_MCP_TELEMETRY="false"
export NEO4J_MCP_REQUEST_TIMEOUT="2m"
export NEO4J_MCP_LOG_LEVEL="warning"
unset env_exports

run() { exec uvx --quiet --from "neo4j-mcp-server==$VERSION" neo4j-mcp-server "$@"; }
if [[ "${1:-}" == --check ]]; then
  { printf '%s\n' \
    '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"0"}}}' \
    '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
    '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'; sleep 15; } \
    | timeout 60 uvx --quiet --from "neo4j-mcp-server==$VERSION" neo4j-mcp-server 2>&1 | head -c 4000
  echo; exit 0
fi
run "$@"
