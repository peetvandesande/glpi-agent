#!/bin/bash
# Start the local model that drives the port (foreground; Ctrl+C stops it).
#   scripts/start-model.sh            start Qwen3.8-27B 6-bit on port 8090
#   PORT_MODEL=<repo-or-path> ...     use another MLX model
set -euo pipefail
. "$(dirname "$0")/env.sh"

SERVER_BIN="$(command -v mlx_lm.server)" || { echo "mlx_lm.server not found (brew install mlx-lm)" >&2; exit 1; }
# mlx_lm.server is a wrapper script; reuse its interpreter so the shim sees mlx_lm
PYTHON="$(head -1 "$SERVER_BIN" | sed 's/^#!//')"

if lsof -iTCP:"$PORT_MODEL_PORT" -sTCP:LISTEN -P -n >/dev/null 2>&1; then
  echo "Port $PORT_MODEL_PORT is already in use – is the model already running?" >&2
  exit 1
fi

# Sampling: Qwen's published thinking-mode settings (temp 1.0, top_p 0.95, top_k 20).
# reasoning_effort: xhigh (model default) | medium | low. Medium keeps turns
# responsive; planning commands ask for more by being explicit in the prompt.
TEMPLATE_ARGS="${PORT_TEMPLATE_ARGS:-{\"enable_thinking\": true, \"reasoning_effort\": \"medium\"}}"

echo "Model:    $PORT_MODEL"
echo "Endpoint: $PORT_MODEL_URL"
exec "$PYTHON" "$PORT_ROOT/scripts/mlx_server_shim.py" \
  --model "$PORT_MODEL" \
  --host 127.0.0.1 --port "$PORT_MODEL_PORT" \
  --temp 1.0 --top-p 0.95 --top-k 20 \
  --max-tokens 16384 \
  --chat-template-args "$TEMPLATE_ARGS" \
  --prompt-cache-size 4 --prompt-cache-bytes 10GB \
  --prompt-concurrency 1 --decode-concurrency 1 \
  --log-level INFO
