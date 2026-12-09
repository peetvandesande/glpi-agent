# Source this file (". scripts/env.sh") to get the porting toolchain on PATH.
# Every script in scripts/ sources it, so opencode and its shell tool inherit it
# when started through scripts/oc.
PORT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
export PORT_ROOT

# Rust (Homebrew rustup is keg-only) and cargo-installed tools
export PATH="/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:/opt/homebrew/opt/perl/bin:/opt/homebrew/bin:$PATH"

# Legacy Perl agent: Homebrew Perl (system Perl cannot build XS modules), with
# CPAN dependencies in the workspace rather than system-wide
export PERL5LIB="$PORT_ROOT/.perl5/lib/perl5${PERL5LIB:+:$PERL5LIB}"

# Local model endpoint (mlx_lm.server started by scripts/start-model.sh)
export PORT_MODEL="${PORT_MODEL:-lmstudio-community/Qwen3.8-27B-MLX-6bit}"
export PORT_MODEL_PORT="${PORT_MODEL_PORT:-8090}"
export PORT_MODEL_URL="http://127.0.0.1:${PORT_MODEL_PORT}/v1"

# Keep opencode on the local model only: no Claude Code rule files, no sharing
export OPENCODE_DISABLE_CLAUDE_CODE=1
# The only branch scripts/milestone.sh pushes (to the remote "origin")
export PORT_BRANCH="${PORT_BRANCH:-rust-port}"
