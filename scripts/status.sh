#!/bin/bash
# Where the port stands: model, surveys, plan, approval, progress.
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT"

if curl -s --max-time 3 "$PORT_MODEL_URL/models" >/dev/null 2>&1; then
  echo "Model:     up at $PORT_MODEL_URL ($PORT_MODEL)"
else
  echo "Model:     DOWN – run scripts/start-model.sh"
fi

total=0; done_n=0; missing=()
while IFS=$'\t' read -r area scope _; do
  [[ "$scope" == "out-of-scope" ]] && continue
  total=$((total + 1))
  f="docs/port/survey/$area.md"
  if [[ -s "$f" ]] && grep -qiE '^#+ .*open questions' "$f" && ! grep -q '<!--CONTINUE' "$f"; then done_n=$((done_n + 1)); else missing+=("$area"); fi
done < docs/port/areas.tsv
echo "Surveys:   $done_n/$total${missing:+ – missing: ${missing[*]}}"
echo "Digests:   $(ls docs/port/digest/*.md 2>/dev/null | wc -l | tr -d ' ')/$total (scripts/survey-digest.py)"

if [[ -f docs/port/PLAN.md ]]; then echo "Plan:      written ($(wc -l < docs/port/PLAN.md | tr -d ' ') lines)"; else echo "Plan:      not written – /plan"; fi
if [[ -f docs/port/APPROVED ]]; then echo "Approval:  $(head -1 docs/port/APPROVED)"; else echo "Approval:  pending – scripts/approve-plan.sh (porting is locked)"; fi
if [[ -f docs/port/progress.md ]]; then echo "Progress:  $(grep -cE 'WP-[0-9]+' docs/port/progress.md) work-package entries in docs/port/progress.md"; fi
