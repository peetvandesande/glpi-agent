# GLPI Agent port: Perl → Rust (and C++ only where justified)

You are porting the GLPI Agent, a multiplatform inventory and management agent,
from Perl to Rust, with C++ permitted where it is demonstrably the better tool.
You run on a local model with a limited context window. Work in small, verified
steps and write findings to files rather than keeping them in your head.

## Layout

| Path | What it is |
|---|---|
| `legacy/` | The Perl agent (its own git repo). **Reference only. Never edit.** |
| `docs/port/legacy-inventory.md` | Generated overview: the table of areas. Read this first. |
| `docs/port/inventory/<area>.md` | Generated facts for one area: files, dependencies, commands, tests. |
| `docs/port/survey/<area>.md` | One survey per area, written in the planning phase. |
| `docs/port/survey-digest.md` | Generated: a seven-line digest of every survey. The plan starts here. |
| `docs/port/PLAN.md` | The plan, including the Rust/C++ decision. |
| `docs/port/APPROVED` | Written by the human when the plan is approved. You cannot create it. |
| `docs/port/progress.md` | Work-package status log, kept by the porter. |
| `docs/port/notes/WP-nn.md` | The porter's working notes for one package: slices done/todo, decisions. |
| `Cargo.toml`, `crates/`, `cpp/` | The new code. Does not exist until the plan is approved. |

## The gate: plan first

No Rust or C++ is written until `docs/port/PLAN.md` exists **and** the human has
approved it (`docs/port/APPROVED` exists). Until then the only writable location
is `docs/port/`. If you are asked to implement something and `APPROVED` is
missing, say so and stop – do not look for a way round it.

Phases:

1. **Survey** – `/survey <area>` for every in-scope area in the inventory.
2. **Plan** – `/plan` synthesises the surveys into `PLAN.md`.
3. **Approval** – the human reviews and approves. Not your step.
4. **Port** – `/port <work package>`: one work package per session.

## Targets

Linux (x86_64, aarch64), Windows (x86_64), macOS (aarch64, x86_64). AIX, HP-UX,
Solaris and the BSDs are out of scope: record them as dropped, do not port them.

## Deciding between Rust and C++

Rust is the default for everything. The decision is yours to make in the plan,
per area, and "no C++ at all" is an acceptable outcome if the evidence supports
it. Choose C++ for a component only when you can name the concrete reason:

- a platform or vendor API that is only practical from C++ (a C++-only SDK, a
  COM interface with no usable Rust binding, an Objective-C++ framework), or
- an existing mature C++ library with no Rust equivalent of comparable quality,
  where binding it is cheaper and safer than rewriting it.

"C++ is faster" or "C++ is more familiar" are not reasons. For every C++
component the plan must state the API or library, the Rust alternatives you
checked (crate names) and why they fall short, and the FFI boundary (the `cxx`
crate; C++ built by `cc`/`cmake` from `build.rs`, so `cargo build` builds
everything). Every C++ component adds a cross-compilation burden on three
operating systems; weigh that cost explicitly.

You have no web access. If you are unsure whether a crate exists or is
maintained, write it under "Open questions" for the human rather than guessing.

## Compatibility contract

The port must stay a drop-in replacement unless the plan says otherwise:
command-line options, `agent.cfg` configuration keys, the inventory JSON/XML
sent to the GLPI server, the server protocol, and the embedded HTTP interface.
The Perl tests in `legacy/t` and fixtures in `legacy/resources` define expected
behaviour; port the tests alongside the code and reuse the fixtures in place.

## Working rules

- Read before you write. Use `rg`/`grep` to find things; read files in ranges.
  Do not read whole large files or whole directories into context.
- Cite Perl sources as `legacy/lib/...:LINE` in surveys, the plan and commits.
- When porting, write code early and in small slices – one function and its
  test at a time, checked and committed – and keep `docs/port/notes/WP-nn.md`
  up to date so nothing has to be worked out twice. Do not use subagents.
- Verify with the tools, not by inspection: `scripts/check.sh` must pass before
  a work package is called done. Report failures honestly, with the output.
- To see what the Perl code actually does, run it: `scripts/legacy-agent.sh`
  and `scripts/legacy-test.sh`.
- Never commit output captured from this machine (a live inventory, process
  lists, environment dumps): it identifies the host and the branch is public.
  Name such goldens `goldens/local-*` – that pattern is git-ignored – and make
  tests that need one skip when it is absent. Goldens built from the fixtures
  in `legacy/resources` are fine to commit.
- Keep `unsafe` out of Rust except at the FFI boundary, with a `// SAFETY:` note.
- Do not add dependencies the plan does not list without recording why in
  `docs/port/progress.md`.
- British English in prose; en-dashes, not em-dashes.
- Every completed work package is a milestone: run
  `scripts/milestone.sh "WP-nn: <summary>"`, which checks, commits and pushes.
  This needs no confirmation from the human. Never force-push, rewrite pushed
  history or change the git remote.
- Never touch `legacy/`, never edit `scripts/`, `.opencode/` or
  `opencode.jsonc`.

## What the shell will refuse

The shell is open for normal work: builds, tests, pipes, compound commands,
`rm -rf` of build output and scratch directories. A command is refused
("Permission denied: shell") only if it, or any part of a compound command,
is one of these – so if you are refused, find the part below and drop it
rather than retrying variations:

- `sudo …`
- `rm` aimed at `legacy/`, `.perl5/`, `.git`, `scripts/`, `.opencode/`,
  `templates/`, `docs/port` or the workspace itself
- `git clean …`, `git push --force/--delete/--mirror`, and
  `git remote add/set-url/remove/rename` (`git remote -v` is fine)
- `cargo publish`, and anything running `approve-plan`

`brew`, `cargo install` and `curl` to anything but localhost ask the human
first. Put scratch files under `target/tmp/` (git-ignored) rather than in a
system temp directory.

## Commands

| Command | Purpose |
|---|---|
| `scripts/legacy-agent.sh <args>` | Run the Perl agent (e.g. `--local /tmp/x --json`) |
| `scripts/legacy-test.sh <t/…​.t>` | Run legacy Perl tests |
| `scripts/check.sh` | fmt, clippy, tests, and cross-compile checks for all targets |
| `scripts/check.sh quick` | fmt, clippy and tests for the host only |
| `scripts/milestone.sh "WP-nn: …"` | Record a milestone: quick check, commit everything, push |
