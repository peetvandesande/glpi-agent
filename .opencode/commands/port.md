---
description: Implement one work package from the approved plan (e.g. /port WP-01)
agent: porter
---
Implement work package `$ARGUMENTS` from `docs/port/PLAN.md`.

Gate: !`test -f docs/port/APPROVED && echo "plan approved" || echo "PLAN NOT APPROVED – stop now"`
Progress so far: !`tail -20 docs/port/progress.md 2>/dev/null || echo "none yet"`
Notes for this package: !`ls docs/port/notes/ 2>/dev/null | tr '\n' ' ' || true`
Uncommitted work: !`git status --short | head -20`

1. If the gate line says the plan is not approved, stop.
2. Read the `$ARGUMENTS` entry in section 5 of the plan, sections 2–4 of the
   plan for the architecture and dependencies it relies on, and the survey for
   its area. Check that the packages it depends on are marked done in
   `docs/port/progress.md`; if not, stop and say which are missing.
3. If `docs/port/notes/$ARGUMENTS.md` exists, read it and continue from where
   it stops. Otherwise create it now with the list of slices you intend to
   build (one function or small group each, in dependency order), from the
   plan entry and a skim of the legacy tests named in its acceptance criteria.
   Do not read all the Perl sources up front.
4. For each slice in turn: read its Perl source in ranges and its legacy test;
   write the Rust and the ported test (reuse fixtures from `legacy/resources`
   by path); run `scripts/check.sh quick` until clean; commit
   (`git commit -am "$ARGUMENTS: <slice>"`, after `git add` for new files);
   tick it off in the notes file with anything you learned. Then the next.
5. When every slice is done, run the full `scripts/check.sh`.
6. Append to `docs/port/progress.md`: package id, date, status (done/partial),
   the check output summary, deviations from the plan, and follow-ups.
7. If the status is done, record the milestone – do not ask first:
   `scripts/milestone.sh "$ARGUMENTS: <one-line summary>"`. It re-runs the quick
   check, commits everything and pushes. If it reports a failed push, say so in
   your final message and leave it; if it reports failing checks, the package
   is not done – go back to step 5.

Finish with what was built, the real test results, and what remains.
