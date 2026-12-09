#!/bin/bash
# Run legacy Perl tests. Paths are relative to legacy/.
#   scripts/legacy-test.sh t/agent/config.t
#   scripts/legacy-test.sh t/tasks/inventory/linux        a whole directory
#   scripts/legacy-test.sh -v t/agent/tools.t             verbose
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT/legacy"
[[ $# -gt 0 ]] || { echo "usage: scripts/legacy-test.sh [-v] <t/file.t | t/dir> ..." >&2; exit 2; }
exec prove -Ilib -It/lib -r "$@"
