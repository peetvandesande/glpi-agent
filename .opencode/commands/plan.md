---
description: Synthesise the surveys into docs/port/PLAN.md, including the Rust/C++ decision
agent: planner
---
Write the porting plan. $ARGUMENTS

Surveys present: !`ls docs/port/survey/ 2>/dev/null | tr '\n' ' '`
Digest:          !`scripts/survey-digest.py --assemble`
In-scope areas:  !`awk -F'\t' '$2!="out-of-scope"{printf "%s ", $1}' docs/port/areas.tsv`

1. If the digest line above reports areas not surveyed or surveys without a
   current digest, name them and stop – the plan needs all of them. (The human
   runs `scripts/survey-all.sh`, which surveys and digests whatever is missing.)
2. Read `docs/port/legacy-inventory.md` (the table of areas), then
   `docs/port/survey-digest.md` – a seven-line digest of every survey. Plan from the digests. They are summaries: open a full survey
   (`docs/port/survey/<area>.md`) only when you need a detail to settle a
   decision – a C++ justification, a dependency between areas, the legacy tests
   for a work package – and read just the section you need. Do not read all the
   surveys in full: they do not fit in your context together.
3. Write `docs/port/PLAN.md` with exactly these top-level sections. Write it in
   stages rather than in one go: create the file with sections 1–4, then append
   section 5 a few work packages at a time, then sections 6–8.

   - `# Porting plan: GLPI Agent to Rust and C++`
   - `## 1. Scope` – targets, what is ported, what is dropped (with reasons),
     and the compatibility contract.
   - `## 2. Architecture` – the Cargo workspace: each crate, its responsibility,
     and the dependency direction between crates; where C++ sources live and how
     they are built; how per-OS code is separated (`cfg(target_os)` modules or
     per-OS crates); how the inventory-module plug-in pattern of the Perl code
     is expressed in Rust.
   - `## 3. Language decision` – a table with **one row per area from the
     inventory** (every area, including dropped ones): `Area | Language | Reason`
     where Language is `Rust`, `C++`, `Rust + C++` or `Dropped`. Follow it with
     `### C++ components`: for each one the API or library, the Rust
     alternatives ruled out and why, the FFI boundary, and the cross-compile
     impact on Linux, Windows and macOS. If there are none, say so and explain
     why Rust suffices everywhere.
   - `## 4. Dependencies` – the Rust crates and C/C++ libraries the port relies
     on, each with the Perl module it replaces. Mark any you are unsure exists
     as `unverified`.
   - `## 5. Work packages` – an ordered list `WP-01`, `WP-02`, …. Each has:
     area, language, goal, the Perl sources it replaces, what it depends on, and
     acceptance criteria naming the legacy tests/fixtures that must pass in
     ported form. Order them so that every package builds and tests on its own:
     foundations first (config, logging, command runner, inventory document),
     then one thin end-to-end slice (a minimal local inventory on one OS),
     then breadth.
   - `## 6. Verification` – how equivalence with the Perl agent is shown: ported
     unit tests on shared fixtures, and golden comparison of inventory output
     from `scripts/legacy-agent.sh` against the new binary.
   - `## 7. Risks` – the main technical risks and what mitigates each.
   - `## 8. Open questions for the human` – decisions you need before or during
     the port.

4. Re-read the finished plan once against this checklist: every inventory area
   has a row in section 3; every C++ choice has a named justification; every
   work package has acceptance criteria; nothing in scope is silently missing.
   Fix what fails.

Do not write any code. Finish with a ten-line summary of the plan and the
language split, and tell the human to review it and run
`scripts/approve-plan.sh`.
