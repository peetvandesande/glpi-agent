#!/bin/bash
# Human-only step: approve docs/port/PLAN.md and unlock the porting phase.
# Checks the plan is structurally complete, asks for confirmation on a terminal,
# records the approval and installs the porter agent and its commands.
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT"
PLAN=docs/port/PLAN.md

[[ -t 0 && -t 1 ]] || { echo "approve-plan.sh must be run by a person in a terminal." >&2; exit 1; }
[[ -f "$PLAN" ]] || { echo "No $PLAN yet. Run /plan in scripts/oc first." >&2; exit 1; }

problems=0
for heading in "## 1. Scope" "## 2. Architecture" "## 3. Language decision" "## 4. Dependencies" \
               "## 5. Work packages" "## 6. Verification" "## 7. Risks" "## 8. Open questions"; do
  grep -qF "$heading" "$PLAN" || { echo "missing section: $heading"; problems=$((problems + 1)); }
done

# Section 3 must give a language verdict for every area in the inventory
decision="$(awk '/^## 3\. /{on=1; next} /^## 4\. /{on=0} on' "$PLAN")"
while IFS=$'\t' read -r area _; do
  grep -qE "^\|[[:space:]]*\`?${area}\`?[[:space:]]*\|" <<<"$decision" \
    || { echo "no language decision for area: $area"; problems=$((problems + 1)); }
done < docs/port/areas.tsv

grep -qE "^#+ .*WP-01" "$PLAN" || grep -qE "WP-01" "$PLAN" || { echo "no work packages (WP-01…) found"; problems=$((problems + 1)); }

if (( problems > 0 )); then
  echo
  echo "$problems problem(s). Ask the planner to fix the plan, then run this again."
  exit 1
fi

echo "Plan: $PLAN ($(wc -l < "$PLAN" | tr -d ' ') lines, $(grep -cE 'WP-[0-9]+' "$PLAN") work-package mentions)"
echo
echo "Language decision:"
grep -E "^\|" <<<"$decision" | head -40
echo
read -r -p "Have you read the plan and do you approve it? Type 'approve' to unlock porting: " answer
[[ "$answer" == "approve" ]] || { echo "Not approved."; exit 1; }

{
  echo "approved: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "plan-sha256: $(shasum -a 256 "$PLAN" | cut -d' ' -f1)"
} > docs/port/APPROVED

cp templates/porter.md .opencode/agents/porter.md
cp templates/port.md templates/verify.md .opencode/commands/

echo
echo "Approved. The porter agent and /port, /verify are now available."
echo "Next:  scripts/oc   then   /port WP-01"
