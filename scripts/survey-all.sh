#!/bin/bash
# Survey every in-scope area that has no complete survey yet, then digest them.
# Safe to interrupt and re-run: an area whose session ran out of steps (or was
# interrupted) is continued in the same session, which still holds everything
# it read, with an instruction to write the survey up.
#   scripts/survey-all.sh              all areas without a complete survey
#   scripts/survey-all.sh core deploy  just these (a complete one is redone from scratch)
#   PORT_SKIP_DIGEST=1 …               skip the digest step at the end
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT"
mkdir -p docs/port/survey logs

# Complete = real content, closed by the "Open questions" section the survey
# prompt asks for, with no continuation marker left in it.
well_formed() {
  [[ -s "$1" ]] && [[ $(wc -l < "$1") -ge 40 ]] \
    && grep -qiE '^#+ .*open questions' "$1" && ! grep -q '<!--CONTINUE' "$1"
}

if pgrep -f 'opencode serve --service' >/dev/null 2>&1; then
  echo "The opencode background service is running and may be using the model for" >&2
  echo "another session. Stop it first: opencode service stop" >&2
  exit 1
fi

explicit=0
if [[ $# -gt 0 ]]; then
  areas=("$@"); explicit=1
else
  areas=()
  while IFS=$'\t' read -r area scope _; do
    [[ "$scope" == "out-of-scope" ]] && continue
    well_formed "docs/port/survey/$area.md" || areas+=("$area")
  done < docs/port/areas.tsv
fi
if (( ! ${#areas[@]} )); then
  echo "All in-scope areas already surveyed."
  [[ "${PORT_SKIP_DIGEST:-0}" == 1 ]] || scripts/survey-digest.py
  exit 0
fi

# Newest session for an area, by the title this script gives its sessions.
last_session() {
  opencode session list --standalone 2>/dev/null \
    | awk -F'\t' -v t="survey: $1" '$2 == t { print $1; exit }'
}

next_log() {
  local n=1
  while [[ -e "logs/survey-$1.$n.log" ]]; do n=$((n + 1)); done
  echo "logs/survey-$1.$n.log"
}

explore() {
  scripts/oc run --agent surveyor --auto --title "survey: $1" "/survey $1" \
    > "$(next_log "$1")" 2>&1 || true
}

write_up() {
  local area=$1 sid=$2
  scripts/oc run --agent surveyor --auto --session "$sid" \
"Your exploration budget for the area \`$area\` is used up. Do not read any more
source files. From what you have already gathered in this session, write the
complete survey to docs/port/survey/$area.md now, in one write call: every
section the original instructions list, ending with \`## Open questions\`.
If the file already exists but is unfinished, rewrite it whole. No placeholders
and no continuation markers – whatever you could not confirm goes under Open
questions. Then reply with a three-line summary and stop." \
    > "$(next_log "$area")" 2>&1 || true
}

echo "Surveying ${#areas[@]} area(s): ${areas[*]}"
failed=()
for area in "${areas[@]}"; do
  f="docs/port/survey/$area.md"
  start=$(date +%s)
  printf '\n=== %s (%s)\n' "$area" "$(date +%H:%M:%S)"

  sid="$(last_session "$area")"
  if well_formed "$f" && (( explicit )); then
    mv "$f" "logs/survey-$area.previous.md"; sid=""       # asked to redo it
  fi
  if [[ -z "$sid" ]]; then
    explore "$area"
  else
    echo "    unfinished session found – continuing it"
  fi
  for try in 1 2; do
    well_formed "$f" && break
    sid="$(last_session "$area")"
    [[ -n "$sid" ]] || break
    echo "    no complete survey yet – asking the session to write it up ($try/2)"
    write_up "$area" "$sid"
  done

  if well_formed "$f"; then
    echo "    done in $(( $(date +%s) - start ))s → $f ($(wc -l < "$f" | tr -d ' ') lines)"
  else
    echo "    FAILED (no complete survey) – see logs/survey-$area.*.log"
    failed+=("$area")
  fi
done

echo
if [[ "${PORT_SKIP_DIGEST:-0}" != 1 ]]; then
  scripts/survey-digest.py || failed+=("(digest)")
fi
if (( ${#failed[@]} )); then
  echo "Failed: ${failed[*]}. Re-run scripts/survey-all.sh to retry."
  exit 1
fi
echo "All surveys written. Next: scripts/oc, then /plan"
