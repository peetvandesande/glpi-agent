# Port progress

Work-package log. One entry per package: id, date, status, what was verified,
deviations and follow-ups. Output quoted here is real command output.

## WP-01 – workspace skeleton and equivalence harness – done (2026-12-09)

### What was built

- The Cargo workspace fixed by `docs/port/PLAN.md` §2: 16 members
  (`crates/glpi-*`), stub libs, `glpi-agent` with its nine binary stubs, and
  `packaging/README.md`. The dependency graph is the one the plan fixed; later
  packages only add code.
- `crates/glpi-test`, the equivalence harness every later package uses:
  - `workspace_root`, `scripts_dir`, `legacy_resources` – the Perl fixture tree
    is always used **in place** (`legacy/resources`), with the
    `GLPI_LEGACY_RESOURCES` environment override;
  - `legacy_agent` / `legacy_test` / `run_program` – wrappers around
    `scripts/legacy-agent.sh` and `scripts/legacy-test.sh` that capture status,
    stdout and stderr (`Run::assert_ok`, `Run::perl_missing_module`);
  - `GoldenStore` (bless / load / `assert_equals` with `diff_lines`) and the
    `glpi-golden` binary (`bless`, `compare`, `show`);
  - eight self-tests (nextest) plus one `#[ignore]`d live-shape test.
- The stored golden `goldens/local-inventory.json` (295 839 bytes), produced by
  the harness from a live `scripts/legacy-agent.sh --local <tmp> --json` run on
  the dev host (aarch64 macOS, 2026-12-09) – the WP-01 acceptance criterion.
  It is kept locally only: `goldens/local-*` is git-ignored because a live
  inventory identifies the machine (serial number, processes, environment).
  A fresh clone blesses its own with `glpi-golden bless`.

### What was verified (cargo 1.100.1, 2026-12-09)

- `scripts/check.sh quick` – **passed**: `cargo fmt --check` clean;
  `cargo clippy --workspace --all-targets -- -D warnings` clean;
  `cargo nextest run --workspace --no-tests=warn`:
  `8 tests run: 8 passed, 1 skipped`. On the dev host the Perl oracle is
  available, so the oracle smoke test ran strictly
  (`--version` → `GLPI Agent (1.22-dev)`) and the stored golden test validated
  `goldens/local-inventory.json` as well-formed inventory JSON
  (`action/content/deviceid/itemtype/partial`, `action == "inventory"`).
- `scripts/check.sh` – **passed**:
  `all checks passed (macOS tests, Linux tests if Docker was up, 4 cross
  builds).` Steps: fmt, clippy, nextest, then builds of
  `x86_64-unknown-linux-gnu` and `aarch64-unknown-linux-gnu` (cargo-zigbuild),
  `x86_64-pc-windows-gnu` (mingw-w64) and `x86_64-apple-darwin`, then
  `cargo test --workspace` in Docker `rust:1-bookworm` –
  `test result: ok. 8 passed; 0 failed; 1 ignored`.

### Deviations and notes

- The workspace skeleton was already present from an earlier, interrupted
  session. It was audited against plan §2 (members, edges, lints all match)
  and built upon rather than recreated.
- The Linux test container's minimal Perl lacks `Data::UUID` (the dev host
  provides it as an arm64 XS bundle under `.perl5`, not portable to the
  container). The oracle smoke test is therefore environment-aware: when Perl
  reports `Can't locate … in @INC` it is skipped with a printed note
  (`Run::perl_missing_module`, now available to every package); in a full
  environment it stays strict. In the container run it skipped and the suite
  still passed 8/8.
- Toolchain quirk: rustc 1.100.1 no longer accepts `std::sync::PoisonError`
  in patterns (`std::sync::poison` is unstable); the test uses
  `into_inner()` instead.
- Clippy rejected an inherent `GoldenStore::default()` (confusable with the
  trait method); `std::default::Default` is implemented instead, with
  `GoldenStore::store_root()` public for the path.
- cargo prints manifest warnings while the stub crates are empty
  (`cargo::unused_workspace_dependencies` for `glob`; `cargo::unused_dependencies`
  for the planned edges). They are cargo-level warnings, not denied by the
  `-D warnings` clippy step, and disappear as later packages use the edges.

### Follow-ups

- Byte-for-byte golden comparison of Rust output arrives with the first
  ported functionality (WP-02 onward); until then the stored golden is
  validated for well-formedness, and the `#[ignore]`d
  `local_inventory_live_shape` test re-checks the oracle document shape on
  demand.
- `goldens/local-inventory.json` is host-specific (deviceid, hardware,
  timestamps). Any package that diffs against it should either bless fresh on
  the same host or compare normalised content, not raw bytes.
