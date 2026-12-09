# GLPI Agent port workspace

A local environment for porting the Perl GLPI Agent (`legacy/`) to Rust and C++
with a local model. The model must plan first – including which parts are Rust
and which, if any, are C++ – and cannot write code until you approve that plan.

## Quick start

```sh
scripts/start-model.sh        # terminal 1: Qwen3.8-27B on http://127.0.0.1:8090
scripts/status.sh             # where things stand
scripts/survey-all.sh         # phase 1: survey all 22 areas, unattended
scripts/oc                    # phase 2: interactive; run /plan
scripts/approve-plan.sh       # phase 3: you review PLAN.md and approve
scripts/oc                    # phase 4: Tab to "porter", then /port WP-01
```

## The phases

| Phase | Who | Command | Output |
|---|---|---|---|
| 0. Inventory | script | `scripts/legacy-inventory.py` (already run) | `docs/port/legacy-inventory.md`, `docs/port/inventory/*.md` |
| 1. Survey | surveyor | `/survey <area>` or `scripts/survey-all.sh` | `docs/port/survey/<area>.md`, `docs/port/survey-digest.md` |
| 2. Plan | planner | `/plan` | `docs/port/PLAN.md` with the Rust/C++ decision per area |
| 3. Approve | **you** | `scripts/approve-plan.sh` | `docs/port/APPROVED`; installs the porter |
| 4. Port | porter | `/port WP-nn`, `/verify <area>` | `Cargo.toml`, `crates/`, `cpp/`, `docs/port/progress.md` |

Surveys exist because the Perl code (613 modules, 91,571 lines) is far larger
than the model's context. Each survey runs in a fresh session, capped at 30
turns, and condenses one area into a free-form report of a few hundred lines.
All of those together would not fit in context either, so
`scripts/survey-digest.py` then asks the model for a fixed seven-line digest of
each survey (language, C++ components, crates, dependencies, work packages,
risks, questions), checks its shape, and collects them in
`docs/port/survey-digest.md`. The plan is written from the digests, opening a
full survey only where a decision needs the detail.

A session's tools are switched off after 29 turns. On the larger areas the
model often explores right up to that limit without writing anything, so
`survey-all.sh` then continues the same session – which still holds everything
it read – with an instruction to write the survey up. The same happens for
sessions left unfinished by an interrupted run. A survey counts as complete
when it ends with an `## Open questions` section.

Expect this to be slow: about an hour per area on this machine, so all 22 areas
take roughly a day. `survey-all.sh` skips areas already done, so it can be
stopped and restarted.

## How the plan-first rule is enforced

- Until approval the only agents are `surveyor` and `planner`. opencode denies
  them every file write outside `docs/port/` (`docs/port/survey/` for the
  surveyor) and every shell command except read-only ones and the two legacy
  runners. The stock `build` and `plan` agents are disabled.
- The `porter` agent and the `/port` and `/verify` commands live in
  `templates/` and are not installed until `scripts/approve-plan.sh` runs.
- `approve-plan.sh` refuses to run without a terminal, checks that the plan has
  all eight sections, a language decision for every area and work packages, and
  asks you to type `approve`. The model is denied permission to run it or to
  write `docs/port/APPROVED`.
- No agent may edit `legacy/`, `scripts/`, `templates/`, `.opencode/` or
  `opencode.jsonc`, use the web, force-push or change the git remote.
- Each completed work package is committed and pushed by the porter itself via
  `scripts/milestone.sh` (quick check → `git add -A` → commit → push to
  `origin`). `origin` is the fork, and only the branch `rust-port` is pushed – a
  separate history that leaves the Perl branches alone.

This is a guard-rail, not a sandbox: the porter has a normal shell. The few
commands it is refused are listed in `AGENTS.md` ("What the shell will
refuse") and defined at the end of `opencode.jsonc`; opencode rejects a whole
compound command if any part of it matches, without saying which.

**Always start opencode through `scripts/oc`.** Plain `opencode` starts a
background service that can resume unfinished sessions on its own and compete
for the model; if that happens, `opencode service stop`.

## The model

| | |
|---|---|
| Model | `lmstudio-community/Qwen3.8-27B-MLX-6bit` (21 GB, Apache-2.0) |
| Server | `mlx_lm.server` 0.32.2 on `127.0.0.1:8090`, via `scripts/mlx_server_shim.py` |
| Sampling | Qwen's thinking-mode settings: temperature 1.0, top-p 0.95, top-k 20 |
| Speed (measured, M5 Pro 48 GB) | about 12 tokens/s decode, about 370 tokens/s prompt processing |
| Context given to opencode | 65,536 tokens, 16,384 of them for output |

Everything stays on this machine: `opencode.jsonc` enables only the `mlx`
provider and disables session sharing.

**Faster alternative.** A 4-bit 27B model measured 16.8 tokens/s here (1.4×
faster) at some cost in accuracy. To try it: `hf download mlx-community/Qwen3.8-27B-4bit`,
start with `PORT_MODEL=mlx-community/Qwen3.8-27B-4bit scripts/start-model.sh`,
and set the same id as `modelID` in `opencode.jsonc`.

**Context window.** The model supports 262k natively; 65k is a conservative
figure for 21 GB of weights in 48 GB. If memory pressure stays low in long
sessions, raise `limit.context` in `opencode.jsonc`.

**Prompt cache.** This model's cache cannot be rewound, and `mlx_lm.server`
only checkpoints it after user messages – so in a tool loop it re-read the whole
conversation on every tool call (a minute or more per call). The shim adds a
checkpoint after tool results; turns now process only what is new. Keep
`compaction.prune` off in `opencode.jsonc`: pruning rewrites old messages and
invalidates the cache. `PORT_MLX_TOOL_CHECKPOINT=0` turns the fix off.

**Wired memory.** The shim also stops `mlx_lm.server` raising the Metal wired-memory
limit, because of third-party reports (not reproduced here) of kernel panics in
long sessions. Measured cost: about 3%. `PORT_MLX_WIRED_LIMIT=1` restores it.

## Toolchain

| Tool | Purpose |
|---|---|
| Rust 1.100 (rustup, Homebrew) + clippy, rustfmt, rust-analyzer | the port |
| Apple clang, CMake, Ninja | C++ parts, built from `build.rs` |
| `cxx` crate (added by the port when needed) | Rust ↔ C++ bridge |
| cargo-zigbuild + Zig | Linux x86_64/aarch64 cross builds, C++ included |
| mingw-w64 | Windows x86_64 cross build (`x86_64-pc-windows-gnu`) |
| cargo-nextest | test runner |
| Docker (`rust:1-bookworm`) | runs the tests on real Linux |
| Homebrew Perl 5.44 + CPAN modules in `.perl5/` | runs the legacy agent and its tests |

`scripts/check.sh` runs fmt, clippy, macOS tests, the four cross builds and the
Linux test run. It was verified end to end on a throwaway Rust + C++ workspace.

Limits to know about:

- Windows binaries are built and linked but never executed here; Windows-only
  code needs a Windows machine or CI for testing. The MSVC target is not set up.
- `x86_64` Linux and macOS binaries are built, not run.
- Rust tools are not on your shell's `PATH` by default (Homebrew's rustup is
  keg-only). Use the scripts, or `. scripts/env.sh` in a shell.

## Files

```
legacy/                    the Perl fork (own git repo, git-ignored here)
AGENTS.md                  rules every agent session reads
opencode.jsonc             provider, limits, permissions
.opencode/agents/          surveyor.md, planner.md (+ porter.md after approval)
.opencode/commands/        survey.md, plan.md (+ port.md, verify.md after approval)
templates/                 porter agent and commands, installed on approval
docs/port/                 inventory, surveys, digests, PLAN.md, APPROVED, progress.md
scripts/                   start-model, oc, survey-all, survey-digest.py, approve-plan, milestone, check, status, legacy-*
.cargo/config.toml         cross-compile linkers
.ignore                    lets the search tools see legacy/ although git ignores it
```

Re-run `scripts/legacy-inventory.py` after pulling changes into `legacy/`.
