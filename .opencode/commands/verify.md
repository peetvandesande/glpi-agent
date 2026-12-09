---
description: Compare the port against the Perl agent for one area or work package
agent: porter
---
Verify `$ARGUMENTS` against the legacy agent.

1. Run `scripts/check.sh` and report its real output.
2. Find the legacy tests for `$ARGUMENTS` (see `docs/port/inventory/<area>.md`)
   and list which have a ported equivalent and which do not.
3. Where the new code can produce the same artefact as the Perl code (parsed
   structures from a fixture, an inventory section), produce both – the Perl
   side with `scripts/legacy-agent.sh` or `scripts/legacy-test.sh` – and diff
   them. Report every difference; do not explain differences away.
4. Record the result in `docs/port/progress.md`.
