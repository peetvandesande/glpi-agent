---
description: Survey one area of the Perl agent and write docs/port/survey/<area>.md
agent: surveyor
---
Survey the area `$ARGUMENTS` of the legacy Perl agent. You have 30 turns in
total, so batch several tool calls into each turn.

1. Read `docs/port/legacy-inventory.md` (the table of areas) and
   `docs/port/inventory/$ARGUMENTS.md` (the facts for this area).
2. Read the area's central files in ranges – entry-point module first, then the
   largest. For areas made of many similar modules, read three or four
   representative ones and confirm the pattern with grep across the rest. Skim
   one or two of the listed tests and note which fixtures they load.
   Stay inside this area: when it calls into another one (helpers in `Tools`,
   the task base class, the daemon), name the function and where it lives and
   move on – that code has its own survey.
3. **Write `docs/port/survey/$ARGUMENTS.md` as soon as you have read the
   central files – roughly ten tool calls in, and by turn 15 at the latest.**
   Write the whole survey in one write call, with every section below; no
   placeholders and no "to be continued" markers. You may refine it afterwards
   with small edits. A session that ends with no file has produced nothing, and
   after turn 29 your tools are switched off.

The survey must cover, each under its own `##` heading:

- **Purpose** – what the area does, in a few sentences.
- **Structure** – modules, entry points, which other areas it depends on.
- **Platform interfaces** – per OS (Linux, Windows, macOS): external commands,
  files read, OS APIs, network protocols.
- **Perl dependencies and equivalents** – a table: CPAN module → used for →
  Rust crate or C/C++ library (`unknown` rather than an invented crate name).
- **Concurrency and state** – threads, forks, timers, persistent storage.
- **Tests and fixtures** – what exists and how reusable it is.
- **Porting risks** – Perl idioms that do not map cleanly; quirks to preserve.
- **Language recommendation** – Rust, C++ or a split, with the reason, applying
  the criteria in `AGENTS.md`.
- **Suggested work packages** – two to six, each small enough for one session:
  name, size (S/M/L), the legacy tests that would prove it.
- **Open questions** – what needs a human decision or outside knowledge. This
  must be the last section, headed exactly `## Open questions`: the scripts use
  it to tell that the survey is finished.

Aim for 150 to 250 lines; prefer tables and short bullets to prose. Cite
`legacy/…:LINE` for factual claims. Anything you could not settle goes under
"Open questions" – that is a complete answer, not a failure. Finish by replying
with a three-line summary; the detail belongs in the file.
