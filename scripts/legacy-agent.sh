#!/bin/bash
# Run the legacy Perl agent from legacy/ with workspace-local CPAN modules.
#   scripts/legacy-agent.sh --version
#   scripts/legacy-agent.sh --local /tmp/inv --json     write a local inventory
# Other entry points: LEGACY_BIN=glpi-inventory scripts/legacy-agent.sh --help
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT/legacy"
exec perl -Ilib "bin/${LEGACY_BIN:-glpi-agent}" "$@"
