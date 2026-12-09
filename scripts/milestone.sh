#!/bin/bash
# Record a milestone: check, commit everything, push. The porter runs this
# itself whenever a work package is done – no confirmation needed.
#   scripts/milestone.sh "WP-03: configuration loader"
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT"

msg="${1:-}"
if [[ -z "$msg" || $# -ne 1 ]]; then
  echo 'usage: scripts/milestone.sh "WP-nn: what was completed"' >&2
  exit 2
fi

# A milestone is a state that passes the host checks. (No-op before any code exists.)
if ! scripts/check.sh quick; then
  echo >&2
  echo "MILESTONE NOT RECORDED: scripts/check.sh quick fails. Fix it, then run this again." >&2
  exit 1
fi

git add -A
if git diff --cached --quiet; then
  echo "Nothing new to commit."
else
  git commit -q -m "$msg"
  echo "Committed: $(git log -1 --format='%h %s')"
fi

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "No remote named 'origin' – committed locally only. Tell the human; do not add a remote yourself."
  exit 0
fi

branch="$(git branch --show-current)"
if [[ "$branch" != "$PORT_BRANCH" ]]; then
  echo "On branch '$branch', not '$PORT_BRANCH' – committed locally, not pushed. Tell the human." >&2
  exit 3
fi
if git push -u origin "$branch" 2>&1; then
  echo "Pushed $branch to origin."
else
  echo >&2
  echo "PUSH FAILED (the commit is safe locally). Report this to the human and carry on;" >&2
  echo "do not force-push, rebase or change the remote. The next milestone retries the push." >&2
  exit 3
fi
