"""Launch mlx_lm.server with two adjustments for long agent sessions.

1. Wired memory

mlx_lm.server raises the wired limit to the device's recommended working-set
size at start-up. Several write-ups report that, on long agent sessions, this
leads to unreclaimable wired memory and in the worst case a kernel panic
(ml-explore/mlx#3186). That report is third-party and unverified here, but a
panic costs far more than the ~3% throughput the limit buys, so the limit is
left alone unless PORT_MLX_WIRED_LIMIT=1.

2. Prompt-cache checkpoints in tool loops – see _checkpoint_tool_turns below.
"""

import os
import sys

if os.environ.get("PORT_MLX_WIRED_LIMIT") != "1":
    import mlx.core as mx

    mx.set_wired_limit = lambda *_args, **_kwargs: 0
    print("[shim] wired limit left at system default", file=sys.stderr)

import mlx_lm.server as _server
from mlx_lm.server import main


def _checkpoint_tool_turns():
    """Make the server keep a reusable prompt cache during tool loops.

    mlx_lm.server only checkpoints its prompt cache when the last message is
    from the user. In an agent tool loop the last message is a tool result, so
    the only cache kept is the one taken after generation – which includes the
    thinking tokens. The client does not send those back, and this model's
    cache cannot be trimmed (its linear-attention layers keep running state),
    so that cache never matches and every turn re-reads the whole prompt.

    This splits such prompts into "everything up to the generation prompt" and
    the short thinking tail, which is what the server already does for user
    turns. The first part is checkpointed and is a true prefix of the next
    request. Set PORT_MLX_TOOL_CHECKPOINT=0 to turn it off.
    """
    original = _server.ResponseGenerator._tokenize

    def _tokenize(self, tokenizer, request, args):
        prompt, segments, segment_types, state, vision = original(
            self, tokenizer, request, args
        )
        try:
            if (
                vision is None
                and request.request_type == "chat"
                and segment_types == ["assistant"]
                and request.messages
                and request.messages[-1].get("role") == "tool"
                and tokenizer.has_thinking
            ):
                tail = tokenizer.rfind_think_start(prompt, start=len(prompt) - 11)
                if 0 < tail < len(prompt):
                    segments = [prompt[:tail], prompt[tail:]]
                    segment_types = ["user", "assistant"]
        except Exception as exc:  # never let the optimisation break a request
            print(f"[shim] tool checkpoint skipped: {exc}", file=sys.stderr)
        return prompt, segments, segment_types, state, vision

    _server.ResponseGenerator._tokenize = _tokenize
    print("[shim] prompt cache checkpoints after tool results", file=sys.stderr)


def _trace_prompt_divergence():
    """PORT_MLX_TRACE=1: report when a prompt stops being an extension of the
    previous one from the same conversation – that is what forces a full
    re-read – and show the text on both sides of the first difference."""
    inner = _server.ResponseGenerator._tokenize
    last = {}

    def _tokenize(self, tokenizer, request, args):
        result = inner(self, tokenizer, request, args)
        try:
            prompt = result[0]
            key = tuple(prompt[:64])
            prev = last.get(key)
            last[key] = list(prompt)
            if prev is not None:
                n = 0
                for a, b in zip(prev, prompt):
                    if a != b:
                        break
                    n += 1
                if n < len(prev) - 16:
                    print(
                        f"[trace] prompt diverges at token {n}: previous had "
                        f"{len(prev)}, this one {len(prompt)}\n"
                        f"[trace]   common tail: {tokenizer.decode(prompt[max(0, n - 60):n])!r}\n"
                        f"[trace]   before:      {tokenizer.decode(prev[n:n + 80])!r}\n"
                        f"[trace]   now:         {tokenizer.decode(prompt[n:n + 80])!r}",
                        file=sys.stderr,
                        flush=True,
                    )
        except Exception as exc:
            print(f"[trace] failed: {exc}", file=sys.stderr)
        return result

    _server.ResponseGenerator._tokenize = _tokenize
    print("[shim] tracing prompt divergence", file=sys.stderr)


if os.environ.get("PORT_MLX_TOOL_CHECKPOINT") != "0":
    _checkpoint_tool_turns()
if os.environ.get("PORT_MLX_TRACE") == "1":
    _trace_prompt_divergence()

if __name__ == "__main__":
    sys.argv[0] = "mlx_lm.server"
    main()
