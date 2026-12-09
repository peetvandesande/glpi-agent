#!/usr/bin/env python3
"""Build docs/port/survey-digest.md, which is what /plan reads.

The surveys are long and free-form; all of them together do not fit in the
model's context. For each survey this asks the local model for a fixed
seven-line digest (docs/port/digest/<area>.md), checks its shape, and then
assembles the digests in inventory order.

  scripts/survey-digest.py             digest new or changed surveys, assemble
  scripts/survey-digest.py --assemble  assemble only (no model calls)
  scripts/survey-digest.py core esx    redo these areas
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = ROOT / "docs" / "port"
MODEL = os.environ.get("PORT_MODEL", "lmstudio-community/Qwen3.8-27B-MLX-6bit")
URL = os.environ.get("PORT_MODEL_URL", "http://127.0.0.1:8090/v1") + "/chat/completions"

LABELS = [
    "Language",
    "C++ components",
    "Key crates",
    "Depends on areas",
    "Work packages",
    "Top risks",
    "Open questions",
]
LANGUAGE = re.compile(r"^- Language: (Rust \+ C\+\+|Rust|C\+\+)( |$)")

PROMPT = """Below is a survey of one area ("{area}") of a Perl agent that is to be \
ported to Rust, with C++ only where justified. Condense it to exactly these seven \
lines, each a single line, nothing before or after them:

- Language: <Rust, C++ or Rust + C++> – <the reason, one sentence>
- C++ components: <none, or each component with the API or library that forces C++>
- Key crates: <comma-separated Rust crates the survey names; put ? after unverified ones>
- Depends on areas: <comma-separated areas from this list only: {areas}>
- Work packages: <name (S, M or L); name (S, M or L); …>
- Top risks: <at most three, separated by semicolons>
- Open questions: <at most three, separated by semicolons>

Take everything from the survey – add nothing of your own. If the survey gives no \
work packages, propose two to five from its structure. Write "none" where a line \
has no content.

--- SURVEY ---
{survey}
"""


def areas():
    rows = []
    for line in (PORT / "areas.tsv").read_text().splitlines():
        name, scope, loc = line.split("\t")[:3]
        rows.append((name, scope, loc))
    return rows


def ask(prompt):
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 3000,
        "temperature": 0.6,
        "chat_template_kwargs": {"reasoning_effort": "low"},
    }
    req = urllib.request.Request(
        URL, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=1800) as resp:
        return json.load(resp)["choices"][0]["message"].get("content") or ""


def clean(text):
    """Return the seven digest lines if the reply has the required shape."""
    lines = [l.strip() for l in text.splitlines() if l.strip().startswith("- ")]
    picked = []
    for label in LABELS:
        match = [l for l in lines if l.startswith(f"- {label}:")]
        if len(match) != 1 or len(match[0]) < len(label) + 6:
            return None
        picked.append(match[0])
    return picked if LANGUAGE.match(picked[0]) else None


def complete(path):
    """Same test as scripts/survey-all.sh: closed by Open questions, no marker."""
    if not path.is_file():
        return False
    text = path.read_text()
    return (
        text.count("\n") >= 40
        and re.search(r"(?im)^#+ .*open questions", text) is not None
        and "<!--CONTINUE" not in text
    )


def digest(area, names):
    survey = (PORT / "survey" / f"{area}.md").read_text()
    prompt = PROMPT.format(area=area, areas=", ".join(names), survey=survey)
    for attempt in (1, 2, 3):
        lines = clean(ask(prompt))
        if lines:
            (PORT / "digest").mkdir(exist_ok=True)
            (PORT / "digest" / f"{area}.md").write_text("\n".join(lines) + "\n")
            return True
        print(f"  {area}: reply {attempt} not in the digest format", file=sys.stderr)
    return False


def main():
    args = sys.argv[1:]
    assemble_only = "--assemble" in args
    wanted = [a for a in args if not a.startswith("-")]
    rows = areas()
    names = [name for name, _, _ in rows]

    failed = []
    if not assemble_only:
        for name, scope, _ in rows:
            survey = PORT / "survey" / f"{name}.md"
            out = PORT / "digest" / f"{name}.md"
            if scope == "out-of-scope" or not complete(survey):
                continue
            stale = not out.is_file() or out.stat().st_mtime < survey.stat().st_mtime
            if name in wanted or (not wanted and stale):
                print(f"digesting {name} …", flush=True)
                try:
                    ok = digest(name, names)
                except OSError as exc:
                    sys.exit(f"model not reachable at {URL}: {exc}")
                if not ok:
                    failed.append(name)

    done = missing = undigested = 0
    text = [
        "# Survey digests",
        "",
        "Generated by scripts/survey-digest.py – do not edit. One block per area, in",
        "inventory order. The full survey is docs/port/survey/<area>.md.",
    ]
    for name, scope, loc in rows:
        text += ["", f"## {name} ({scope}, {loc} lines of Perl)"]
        survey = PORT / "survey" / f"{name}.md"
        out = PORT / "digest" / f"{name}.md"
        if scope == "out-of-scope":
            text.append("- Language: Dropped – out of scope (AIX, HP-UX, Solaris, BSD)")
        elif not complete(survey):
            text.append("- NOT SURVEYED" + (" (survey unfinished)" if survey.is_file() else ""))
            missing += 1
        elif not out.is_file() or out.stat().st_mtime < survey.stat().st_mtime:
            text.append(f"- NO CURRENT DIGEST – run scripts/survey-digest.py, or read {survey.relative_to(ROOT)}")
            undigested += 1
        else:
            text.append(out.read_text().rstrip())
            done += 1
    (PORT / "survey-digest.md").write_text("\n".join(text) + "\n")
    print(
        f"docs/port/survey-digest.md: {done} digests, {undigested} surveys without "
        f"a current digest, {missing} areas not surveyed"
    )
    if failed:
        sys.exit(f"no usable digest for: {' '.join(failed)}")


if __name__ == "__main__":
    main()
