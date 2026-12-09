# Survey: `collect` – Collect task: registry, WMI, file and command collection

Status: done

Inventory facts (see `docs/port/inventory/collect.md`): 8 files, 967 lines, scope
`all`. Files: `Collect.pm` (276), `Collect/File.pm` (237), `Collect/Registry.pm`
(189), `Collect/Common.pm` (124), `Collect/Osquery.pm` (46), `Collect/Command.pm`
(44), `Collect/WMI.pm` (43), `Collect/Version.pm` (8). Legacy test:
`t/agent/task.t` (collect-relevant assertions at
`legacy/t/agent/task.t:52-56`).

## Purpose

The Collect task implements the GLPI Inventory plugin's "Collect" feature. The
GLPI server pushes small collection jobs to the agent: find files under a
directory, dump a registry key, run a WMI class query, or run an osquery
SELECT. The agent executes each job locally and posts the results back to the
server job endpoint, value by value, with CSRF token handling. Everything is
server-driven: the job list, function names and even the job schema come from
the server response.

Supported functions (protocol identifiers, see module registry at
`legacy/lib/GLPI/Agent/Task/Collect.pm:28-47`):

| Function   | Module              | Platform    | Job payload                                                        |
|------------|---------------------|-------------|--------------------------------------------------------------------|
| `findFile`         | `Collect/File.pm`     | all       | `dir`, `limit`, `recursive`, `filter` (regex, sizes, checksums…)   |
| `getFromRegistry`  | `Collect/Registry.pm` | Windows¹  | `path`, optional `exists` / `defined` / `depth`                    |
| `getFromWMI`       | `Collect/WMI.pm`      | Windows¹  | `class`, `properties` (array)                                      |
| `runOsquery`       | `Collect/Osquery.pm`  | all²      | `query` (must start with `select`)                                 |
| `runCommand`       | `Collect/Command.pm`  | –         | **disabled** (`legacy/lib/GLPI/Agent/Task/Collect/Command.pm:13`)  |

¹ On non-Windows platforms the modules are still *registered* (module discovery
is not platform-filtered, `legacy/lib/GLPI/Agent/Task/Collect.pm:34-44`) but
`results()` returns undef once `GLPI::Agent::Tools::Win32->require()` fails
(`legacy/lib/GLPI/Agent/Task/Collect/WMI.pm:24`,
`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:62`), so an empty answer
(`_cpt=0`, see below) is sent back. The port must preserve this behaviour.
² Only where the `osqueryi` binary exists; the job simply yields no results if
the command fails (output does not parse as a JSON array).

## How it is triggered

- Task dispatch is generic: `GLPI::Agent::runTaskReal` builds
  `GLPI::Agent::Task::Collect` from the task name in the target's task list
  (`legacy/lib/GLPI/Agent.pm:505-542`).
- `isEnabled` requires a `server` target type; for local targets the task is
  skipped with a debug log (`legacy/lib/GLPI/Agent/Task/Collect.pm:49-58`).
- Execution is fully server-driven in two round-trips:
  1. `action=getConfig` to the target URL, reporting `task => { Collect =>
     "3.1" }` (`legacy/lib/GLPI/Agent/Task/Collect.pm:72-79`; version string
     from `legacy/lib/GLPI/Agent/Task/Collect/Version.pm:6`). The response must
     contain a non-empty `schedule` array, else the task exits
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:86-97`).
  2. For every schedule entry with `task eq "Collect"`, `_processRemote` is
     called with that entry's `remote` URL
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:100-105`).

## Data flow

All HTTP goes through `GLPI::Agent::HTTP::Client::Fusion` (protocol area):
cookie jar kept across calls, OAuth from the target
(`legacy/lib/GLPI/Agent/Task/Collect.pm:66-70`), URL-encoded GET/POST of the
`args` hash with `action` as a named parameter
(`legacy/lib/GLPI/Agent/HTTP/Client/Fusion.pm:47-101`). Note `_prepareVal`
truncates individual GET argument values longer than 1500 chars to `…`
(`legacy/lib/GLPI/Agent/HTTP/Client/Fusion.pm:32-45`); POST values are not
truncated. This matters for the port: the `postmethod` chosen by the server
affects how long a value can be submitted.

`_processRemote` (`legacy/lib/GLPI/Agent/Task/Collect.pm:115-274`):

1. `action=getJobs` against the remote URL
   (`legacy/lib/GLPI/Agent/Task/Collect.pm:122-128`). An empty hash answer
   means "nothing to do" (`legacy/lib/GLPI/Agent/Task/Collect.pm:130-133`).
2. Answer validated by `Common->validateAnswer`
   (`legacy/lib/GLPI/Agent/Task/Collect/Common.pm:66-122`): answer must be a
   hash with a `jobs` array; each job needs `uuid` and `function`; `function`
   must be a registered module; then per-function JSON spec validation
   (`_validateSpec`, `legacy/lib/GLPI/Agent/Task/Collect/Common.pm:35-64`):
   spec values are `MANDATORY` (1), `OPTIONAL` (0), nested HASH (recurses, and
   a missing key fails), or `OPTIONAL_EXCLUSIVE` (2 – defined at
   `legacy/lib/GLPI/Agent/Task/Collect/Common.pm:12` but **never used**).
   Validation failure logs a `Bad JSON: …` debug message and aborts the whole
   batch.
3. Per-job processing
   (`legacy/lib/GLPI/Agent/Task/Collect.pm:150-257`):
   - missing `uuid` or `function` → error log, skip job
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:155-166`).
   - unknown `function` → error log, skip
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:168-171`).
   - collector constructed with `plugin =>
     $self->{target}->getTaskVersion("collect") // "1.0.0"`
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:174-178`; `getTaskVersion` lives
     in core at `legacy/lib/GLPI/Agent/Target.pm:461`).
   - timeout clamp: `timeout = clamp($self->{timeout} or
     $config->{'backend-collect-timeout'}, MIN_TIMEOUT=10,
     maxtimeout=20*backend-collect-timeout or MAX_DEFAULT_TIMEOUT=3600)`
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:19-21,180-186`). In the current
     flow `$self->{timeout}` is never set (`GLPI::Agent::Task::new` takes no
     timeout parameter, `legacy/lib/GLPI/Agent/Task.pm:12-33`; nothing in
     `GLPI/Agent.pm` sets it), so the effective value is always
     `backend-collect-timeout` (default 180,
     `legacy/lib/GLPI/Agent/Config.pm:18`, `legacy/etc/agent.cfg:56`, CLI
     `--backend-collect-timeout` at `legacy/bin/glpi-agent:25,287`).
   - `results` is executed under `runFunction`
     (`legacy/lib/GLPI/Agent/Tools.pm:681-726`), which wraps the call in
     `eval` with `alarm($timeout)` and sets a global expiration time via
     `setExpirationTime` (`legacy/lib/GLPI/Agent/Tools/Expiration.pm:15`). On
     timeout the result is undef → treated as an empty array
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:196`).
4. Results are submitted one hash at a time to the remote URL
   (`legacy/lib/GLPI/Agent/Task/Collect.pm:208-253`):
   - if there are zero results, one empty hash is pushed so an answer with
     `_cpt=0` is sent (`legacy/lib/GLPI/Agent/Task/Collect.pm:205-206`).
   - each result gains `uuid`, `action="setAnswer"`, `_cpt` (1-based,
     descending), `_count` only on the last result and only when the server
     plugin supports ≥ 1.6.9 (`pluginSupport("1.6.9")`,
     `legacy/lib/GLPI/Agent/Task/Collect.pm:201-215`), `_glpi_csrf_token`
     when a token is in play, and `_sid` when the job carries one
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:216-219`).
   - the `postmethod` (`POST` or `GET`, default `GET`) and the CSRF token come
     from the `getJobs` answer
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:145-147`); the token is rotated
     from each subsequent answer (`legacy/lib/GLPI/Agent/Task/Collect.pm:226`).
   - a non-empty token that comes back empty means CSRF denial: the agent
     sends an empty `setAnswer` plus a `setAnswer` with `csrf_failure=1`, and
     skips the `jobsDone` for that job
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:229-252`).
   - the `filename => sprintf('collect_%s_%s.js', $uuid, $cpt)` argument
     (`legacy/lib/GLPI/Agent/Task/Collect.pm:223`) is **ignored** by
     `Fusion->send`, which only reads `url`, `method` and `args`
     (`legacy/lib/GLPI/Agent/HTTP/Client/Fusion.pm:47-101`). It is a dead
     parameter; do not reproduce it.
5. After all jobs, `action=jobsDone` with the `uuid` is sent for every job
   that completed
   (`legacy/lib/GLPI/Agent/Task/Collect.pm:259-271`); a missing response is a
   debug2 log only.

Other oddities worth preserving (or consciously dropping):

- `my @jobs = @{$answer->{jobs}} or die "no jobs provided, aborting";`
  (`legacy/lib/GLPI/Agent/Task/Collect.pm:142-143`) – effectively unreachable
  because `validateAnswer` guarantees `jobs`, but a `die` here propagates to
  the agent's per-task eval
  (`legacy/lib/GLPI/Agent.pm:480-483`).
- `resetEvent()` is called at the start of `run` so an event-triggered collect
  does not re-trigger itself
  (`legacy/lib/GLPI/Agent/Task/Collect.pm:63-64`; `resetEvent` at
  `legacy/lib/GLPI/Agent/Task.pm:129-137`).
- module registry built once at load time by globbing `*.pm` next to
  `Collect.pm`, skipping `Version` and `Common`, requiring each module, and
  skipping modules with `disabled` or an empty `function`
  (`legacy/lib/GLPI/Agent/Task/Collect.pm:28-47`). The `function` and
  `json_validation` constants are inherited from `Common`
  (`legacy/lib/GLPI/Agent/Task/Collect/Common.pm:6-8`).

## Per-module notes

### `Collect/Common.pm` (124 lines)

Base class and answer validator. `new` blesses the **job hash itself**
(`$self = $params{job} // {}`), adding `logger` and `plugin` (numeric form via
`glpiVersion`, `legacy/lib/GLPI/Agent/Tools.pm:383-389`)
(`legacy/lib/GLPI/Agent/Task/Collect/Common.pm:16-27`). `pluginSupport($v)`
compares numerically (`legacy/lib/GLPI/Agent/Task/Collect/Common.pm:29-33`).
`validateAnswer` + `_validateSpec` documented above. Consequence of the
design: every job field (`uuid`, `function`, `dir`, `path`, …) is a direct key
on the collector object.

### `Collect/File.pm` (237 lines) – `findFile`

Job schema (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:21-38`): `dir`,
`limit`, `recursive` MANDATORY; `timeout` OPTIONAL (see Open questions);
`filter` MANDATORY as a nested spec with `is_file` and `is_dir` MANDATORY and
optional `regex`, `sizeEquals`, `sizeGreater`, `sizeLower`, `checkSumSHA512`,
`checkSumSHA2` (historically *SHA-256*), `name`, `iname`.

`results` (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:140-235`):

- `limit` defaults to 50 when falsy
  (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:143`).
- `dir` must exist and be a directory, else no results
  (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:153`).
- walk via `File::Find::find` with `no_chdir`; when `recursive` is false the
  first-level entries are pruned
  (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:159-165`).
- filters applied in order: `is_dir` (only honoured when no checksum filter is
  set), `is_file`, `name` (exact), `iname` (case-insensitive exact), `regex`
  (against the full path), `sizeEquals`/`sizeGreater`/`sizeLower`, SHA-512,
  SHA-256 (`checkSumSHA256` || `checkSumSHA2`)
  (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:166-217`). Checksums are
  computed per candidate (no caching).
- result items are `{ size => N, path => "..." }`
  (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:221-224`), stop after `limit`
  items.

Regex handling: `_compiled_regex`
(`legacy/lib/GLPI/Agent/Task/Collect/File.pm:100-138`) rejects a regex over
255 chars (server stores it in VARCHAR(255)), runs `_normalized_regex`
(`legacy/lib/GLPI/Agent/Task/Collect/File.pm:41-98`) which rewrites the
pattern to inline/remove nested capture groups (DoS / backtracking mitigation
for user-supplied server-side regex), then compiles once; a compile error
aborts the whole job (logged, returns a non-Regexp truthy value). The
normalizer is intricate Perl regex surgery; see Open questions on whether the
port can drop it.

### `Collect/Registry.pm` (189 lines) – `getFromRegistry`

Windows only at run time
(`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:62`). Job schema: `path`
MANDATORY; `exists`, `defined`, `depth` OPTIONAL
(`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:17-23`).

- `exists` → `[ { _exists => 0|1 } ]` via
  `GLPI::Agent::Tools::Win32::getRegistryKey`
  (`legacy/lib/GLPI/Agent/Tools/Win32.pm:373`)
  (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:115-125`).
- `defined` → `[ { _defined => 0|1 } ]` via
  `GLPI::Agent::Tools::Win32::getRegistryValue`
  (`legacy/lib/GLPI/Agent/Tools/Win32.pm:232`)
  (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:127-137`).
- `depth` (digits only, clamped to `MAX_DEPTH` = 10) → recursive value dump:
  each value becomes `{ _path => "key/sub/name", _value => ... }`; keys whose
  TieRegistry-style name ends in `/` are subkeys
  (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:139-187`).
- default → all values of the key via `getRegistryValue(path, withtype => 1)`
  (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:70-75`):
  - server plugin ≥ 1.6.9: array of `{ _path, _value }`
    (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:89-99`);
  - older plugin: single hash `name => value`
    (`legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:96-99,112`).
- value encoding (`_encodeRegistryValueForCollect`,
  `legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:29-42`): REG_BINARY (3),
  REG_RESOURCE_LIST (8) and above → space-separated lowercase hex bytes;
  REG_MULTI_SZ (7) → comma-joined; otherwise the value as-is. The type→name
  table is at `legacy/lib/GLPI/Agent/Task/Collect/Registry.pm:44-57` (used
  for debug logs only).
- the `**` wildcard path support lives in `getRegistryValue` itself
  (`legacy/lib/GLPI/Agent/Tools/Win32.pm:257-265`), tools-win32 territory.

### `Collect/WMI.pm` (43 lines) – `getFromWMI`

Windows only at run time (`legacy/lib/GLPI/Agent/Task/Collect/WMI.pm:24`).
Job schema: `class`, `properties` MANDATORY, `timeout` OPTIONAL
(`legacy/lib/GLPI/Agent/Task/Collect/WMI.pm:15-19`). `results` delegates the
whole job hash to `GLPI::Agent::Tools::Win32::getWMIObjects`
(`legacy/lib/GLPI/Agent/Tools/Win32.pm:113`), which on Win32 runs through the
not-thread-safe API worker
(`legacy/lib/GLPI/Agent/Tools/Win32.pm:1056`; default timeout sourced from
`backend-collect-timeout` at
`legacy/lib/GLPI/Agent/Tools/Win32.pm:947-949`) and calls Win32::OLE
`InstancesOf` per class, returning one hash per instance with only the
requested properties
(`legacy/lib/GLPI/Agent/Tools/Win32.pm:127-230`; global expiration time
checked between instances at
`legacy/lib/GLPI/Agent/Tools/Win32.pm:138,165-168`). If `properties[0]`
contains commas/spaces it is split into a list
(`legacy/lib/GLPI/Agent/Task/Collect/WMI.pm:29-31`). Result: array of
`{ property => value, … }`.

### `Collect/Osquery.pm` (46 lines) – `runOsquery`

Any OS with `osqueryi` on PATH. Job schema: `query` MANDATORY, `timeout`
OPTIONAL (`legacy/lib/GLPI/Agent/Task/Collect/Osquery.pm:17-20`). `results`:
query must match `/^select\s/i` (case-insensitive) or nothing is returned
(`legacy/lib/GLPI/Agent/Task/Collect/Osquery.pm:25`); runs
`osqueryi --json --query <q>` through `getAllLines` (raw exec pipe, no shell,
`legacy/lib/GLPI/Agent/Tools.pm:569-585`) and `decode_json`s the whole output;
returns the array only when it parses to an ARRAY ref, else `[]`
(`legacy/lib/GLPI/Agent/Task/Collect/Osquery.pm:27-43`).

### `Collect/Command.pm` (44 lines) – `runCommand`

**Disabled**: `use constant disabled => 1` with a comment that the developers
team disabled it (`legacy/lib/GLPI/Agent/Task/Collect/Command.pm:12-13`). The
module is therefore never registered
(`legacy/lib/GLPI/Agent/Task/Collect.pm:42`) and `_runCommand`
(`legacy/lib/GLPI/Agent/Task/Collect/Command.pm:15-41`, filters `firstMatch` /
`firstLine` / `lineCount` / all lines via
`legacy/lib/GLPI/Agent/Tools.pm:552,523,587,569`) is dead code. Recommend
recording it as *dropped* rather than porting it.

### `Collect/Version.pm` (8 lines)

Protocol version constant `"3.1"` sent in the `getConfig` call
(`legacy/lib/GLPI/Agent/Task/Collect/Version.pm:6`). Compatibility: keep the
value; bumping it is a protocol decision, not the port's.

## Compatibility contract (what the port must reproduce)

- Actions and payloads on the wire: `getConfig` (with `task.Collect="3.1"`,
  `machineid`), `getJobs`, `setAnswer` (per result, plus `csrf_failure=1`
  variant), `jobsDone`; `postmethod` GET/GET-or-POST handling; CSRF token
  rotation; `_cpt`/`_count`/`_sid`/`_glpi_csrf_token` semantics; empty-answer
  `_cpt=0` for zero results.
- Result JSON shapes: file `{size, path}`; registry `{_path,_value}` or
  `{name=>value}` (old plugin), `{_exists}`, `{_defined}`; WMI
  `{property=>value}`; osquery rows as returned by `osqueryi --json`.
- Registry value encodings (hex bytes space-joined for binary, comma-joined
  multi-sz), `MAX_DEPTH=10`, subkey convention (trailing `/`).
- File search: `limit` default 50, non-recursive prune at first level,
  `iname` case-insensitivity, SHA-256 for `checkSumSHA2`/`checkSumSHA256`,
  regex ≤ 255 chars with abort-on-compile-error, regex matched against the
  full path.
- Platform behaviour: registry/WMI jobs on non-Windows return an empty
  answer; `runCommand` is not offered.
- Timeout clamp (10 s floor, 20×`backend-collect-timeout` cap, 3600 default
  cap) and `backend-collect-timeout` config key / CLI flag / `agent.cfg`
  default 180.
- Plugin version gate at 1.6.9 for `_count` and per-value registry submission.
- GET argument truncation at 1500 chars per value (inherited from the Fusion
  client, protocol area).

## Porting recommendations

**Language: Rust for the whole area.** No C++ case arises here: the only
platform API surface (WMI/registry) is consumed from the tools-win32 area
whose binding strategy is decided in that survey; filesystem, hashing, regex,
process spawning and JSON are all mature in Rust. The alternative C++ route
(Windows SDK) would add a third-OS cross-compilation burden with no benefit.

Sketch:

- `task_collect` module in the core agent crate (or its own crate if the plan
  prefers one-crate-per-area):
  - `CollectTask` implementing the Task trait with the two-step `run` flow;
    HTTP via the ported Fusion client (protocol area).
  - an `enum CollectFunction { FindFile, GetFromRegistry, GetFromWMI,
    RunOsquery }` carrying the static `function` name and the JSON validation
    spec; a static registry table replacing the Perl file-glob discovery
    (`legacy/lib/GLPI/Agent/Task/Collect.pm:28-47`) – discovery-by-glob has no
    meaning in a compiled binary.
  - `Common` becomes a plain struct `Collector { job: Value, logger, plugin:
    u64 }` with `plugin_support(v)` and the `validate_answer`/`validate_spec`
    functions (MANDATORY/OPTIONAL/nested; drop `OPTIONAL_EXCLUSIVE`).
  - per-function `results(&Collector) -> Vec<Value>` returning `Ok(vec![])`
    for unsupported platforms instead of Perl's undef.
- Crates to consider (existence/maintenance to be confirmed at plan time per
  AGENTS.md): `serde_json` (jobs/results, replaces `Cpanel::JSON::XS`),
  `sha2` (replaces `Digest::SHA`), `walkdir` (replaces `File::Find`),
  `regex` (replaces Perl `qr//` + the `_normalized_regex` step – the `regex`
  crate is linear-time so the normalization exists mainly to defeat backtracking
  in the Perl/PCRE-style engine; keep the 255-char limit and the
  abort-on-compile-error behaviour), and `std::process::Command` for
  `osqueryi`.
- Timeout: replace `alarm()`+`eval` (`legacy/lib/GLPI/Agent/Tools.pm:696-716`)
  with a bounded thread or `tokio::time::timeout` + cancellation around the
  `results` call, plus a deadline the long loops can check (the Perl global
  `setExpirationTime`, `legacy/lib/GLPI/Agent/Tools/Expiration.pm:15`, is what
  the Win32 API worker polls). Keep the same clamp math.
- Tests: the only legacy test is the module-list smoke test
  (`legacy/t/agent/task.t:52-56`); there are **no** fixtures for collect jobs.
  The port should add its own unit tests for: answer validation (each spec
  case), the file filter matrix (including `iname`, size bounds, checksums,
  limit, non-recursive), registry value encoding, the timeout clamp, and the
  empty-answer `_cpt=0` path – reusing the fake-`Win32` mock pattern from
  `legacy/t/lib/fake/windows/` (8 mock modules) for registry/WMI on non-Windows
  CI.

## Open questions

1. **`alarm()` on Windows**: `runFunction` relies on `alarm`
   (`legacy/lib/GLPI/Agent/Tools.pm:698-704`), which Windows Perl treats
   differently; `legacy/Changes:82` says the Win32 API worker timeout is
   synchronised with `backend-collect-timeout` for this reason. Does the
   legacy agent actually enforce the collect timeout on Windows, or only via
   the API worker / expiration time? The port will enforce it properly
   regardless, but the answer affects whether we document a behaviour change.
2. **Job-level `timeout` key**: `timeout` is OPTIONAL in every function's
   `json_validation`, yet I found no code path that uses `$self->{timeout}`
   inside a collect module (File.pm and Osquery.pm ignore it; the Win32
   `_getWMIObjects` reads `getExpirationTime()`, not `timeout`,
   `legacy/lib/GLPI/Agent/Tools/Win32.pm:138`). I did not read the body of
   `call_not_thread_safe_api_on_win32`
   (`legacy/lib/GLPI/Agent/Tools/Win32.pm:1056`) – confirm in the tools-win32
   survey whether a job `timeout` reaches the API worker. Likely the key is
   accepted-but-ignored server-compatibility fodder; the port should accept
   and ignore it the same way.
3. **`_normalized_regex` equivalence**: the normalizer rewrites user regexes
   (backreference-aware, non-capturing-group handling,
   `legacy/lib/GLPI/Agent/Task/Collect/File.pm:41-98`). With a linear-time
   Rust `regex` engine, is dropping the normalization acceptable? It changes
   which regexes compile (the normalized form can differ in accepted patterns,
   e.g. nested groups), so either way needs a test harness over a corpus of
   sample regexes. No legacy fixtures exist for this.
4. **`getTaskVersion("collect")`**: where does the server advertisement of the
   *collect* plugin version come from (CONTACT/config exchange)? Confirmed in
   `legacy/lib/GLPI/Agent/Target.pm:461`, but the surrounding protocol is core
   area – the core/protocol surveys must cover it since `pluginSupport("1.6.9")`
   gates the result shape.
5. **Dead `filename` argument**: confirm with the GLPI server side (out of
   our tree) that the `filename=collect_<uuid>_<cpt>.js` argument
   (`legacy/lib/GLPI/Agent/Task/Collect.pm:223`) really is unused by the
   plugin before dropping it in the port. The agent itself ignores it, so this
   is low risk.
6. **`checkSumSHA2` naming**: the job key `checkSumSHA2` means SHA-256
   (`legacy/lib/GLPI/Agent/Task/Collect/File.pm:210-211`). The server may send
   either `checkSumSHA2` or `checkSumSHA256`; both must be honoured. Confirm
   the server never sends `checkSumSHA512` alongside a SHA-2 key (code applies
   both independently, `legacy/lib/GLPI/Agent/Task/Collect/File.pm:203-217`).
