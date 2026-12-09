#!/bin/bash
# Verify the port: formatting, lints, tests, and builds for every target.
#   scripts/check.sh          everything, including cross-compiles
#   scripts/check.sh quick    host only: fmt, clippy, tests
#   scripts/check.sh linux    only the Linux test run (in a container)
# Exits non-zero on the first failing step. C++ sources are built by the
# crates' build scripts, so cargo covers them as well.
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd "$PORT_ROOT"

if [[ ! -f Cargo.toml ]]; then
  echo "No Cargo.toml yet – nothing to check. (Code starts after the plan is approved.)"
  exit 0
fi

step() { printf '\n==> %s\n' "$*"; }

# Run the test suite on real Linux (aarch64, in Docker) so Linux-only code is
# executed, not merely compiled. Skipped with a notice when Docker is not up.
linux_tests() {
  step "cargo test on Linux (docker, rust:1-bookworm)"
  if ! docker info >/dev/null 2>&1; then
    echo "SKIPPED: Docker is not running – Linux-only tests were NOT executed."
    return 0
  fi
  docker run --rm \
    -v "$PORT_ROOT":/work -w /work \
    -v glpi-port-cargo-registry:/usr/local/cargo/registry \
    -e CARGO_TARGET_DIR=/work/target/linux-container \
    rust:1-bookworm cargo test --workspace
}

[[ "${1:-}" == "linux" ]] && { linux_tests; exit 0; }

step "cargo fmt --check"
cargo fmt --all -- --check

step "cargo clippy (host)"
cargo clippy --workspace --all-targets -- -D warnings

step "cargo nextest (host)"
cargo nextest run --workspace --no-tests=warn

[[ "${1:-}" == "quick" ]] && { echo; echo "quick check passed"; exit 0; }

# Linux: zig provides the C/C++ cross toolchain and sysroot
for target in x86_64-unknown-linux-gnu aarch64-unknown-linux-gnu; do
  step "build $target (cargo-zigbuild)"
  cargo zigbuild --workspace --target "$target"
done

# Windows: MinGW-w64 (linker configured in .cargo/config.toml)
step "build x86_64-pc-windows-gnu (mingw-w64)"
cargo build --workspace --target x86_64-pc-windows-gnu

# macOS Intel: Apple clang cross-compiles natively
step "build x86_64-apple-darwin"
cargo build --workspace --target x86_64-apple-darwin

linux_tests

echo
echo "all checks passed (macOS tests, Linux tests if Docker was up, 4 cross builds)."
echo "Windows and x86_64 binaries are built but not executed on this machine."
