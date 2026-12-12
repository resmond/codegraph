#!/usr/bin/env bash
# Run a command and keep the machine awake meanwhile, where that is allowed. A background session
# on a server may not ask for it (polkit refuses without a login at the screen): then say so and
# run the command anyway, instead of not running it.
#   scripts/no-sleep.sh COMMAND [ARG...]
set -uo pipefail
(( $# )) || { sed -n 2,5p "$0" >&2; exit 2; }
ask=(systemd-inhibit --what=sleep:idle --who=codegraph --why="codegraph run")
if "${ask[@]}" true 2>/dev/null; then exec "${ask[@]}" "$@"; fi
echo "note: cannot keep this machine awake from here; it must not be set to sleep by itself" >&2
exec "$@"
