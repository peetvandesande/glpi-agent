# Survey: Deploy task

**Area:** `legacy/lib/GLPI/Agent/Task/Deploy.pm` and
`legacy/lib/GLPI/Agent/Task/Deploy/` (34 sub-modules).
**Inventory facts:** `docs/port/inventory/deploy.md` — 36 files, ~3967 lines,
6 tests under `legacy/t/tasks/deploy/` (~2190 lines), external dependencies
Net::IP, Net::Ping, Parallel::ForkManager, Digest::SHA, HTTP::Request,
Win32::TieRegistry (x6), Win32::GetFullPathName (x2); external commands `df`
(x2), `7z`; WMI class `Win32_LogicalDisk`.

## 1. Responsibilities

The deploy task is a server-driven deployment job runner. For each scheduled
deploy run it:

1. asks the server for deploy jobs for this machine,
2. downloads the declared file parts from HTTP mirrors and/or P2P peers
   (files are chunked into SHA-512-named parts),
3. runs per-job pre-checks and per-action checks,
4. prepares a working directory (assembles parts, optionally uncompresses),
5. applies the declared actions (`cmd`, `copy`, `delete`, `mkdir`, `move`),
6. reports job/action status and user-interaction events back to the server,
7. runs a storage maintenance cycle after the run.

It is **only enabled when a server is configured** (`isEnabled`,
`legacy/lib/GLPI/Agent/Task/Deploy.pm:25-34`).

## 2. Per-run lifecycle

`run` (`legacy/lib/GLPI/Agent/Task/Deploy.pm:423-515`):

- forces `LC_ALL`/`LANG` to `C` so command output is byte-stable for the
  server (`Deploy.pm:427-428`) — must be preserved in the port;
- opens a `GLPI::Agent::HTTP::Client::Fusion` client (cross-area: httpd/http
  client);
- if the run is the maintenance event, executes the storage maintenance branch
  (`Datastore/Maintenance.pm`, `run` branch in `Deploy.pm`);
- sends `getConfig` with `task => {Deploy => VERSION}`; VERSION is `"3.8"`
  (`Version.pm:6`, sent at `Deploy.pm:449`);
- the server `schedule` must be a non-empty array; each entry whose
  `task` field equals `"Deploy"` triggers `processRemote`
  (`Deploy.pm:423-515`);
- always emits a maintenance event with delay 120 ("storage maintenance",
  `newEvent`, `Deploy.pm:517-527`), plus an optional partial
  software-inventory event (delay 0).

`processRemote` (`Deploy.pm:97-421`) is the body of one deploy run:

1. `Datastore->cleanUp` before and after processing
   (`Datastore.pm:39`, one-minute retention frame, `Datastore.pm:53`);
2. sends `getJobs` with `machineid` and `version`; an empty hash answer means
   "nothing to do";
3. validates the answer (`_validateAnswer`, see §3);
4. builds one `File` object per declared SHA-512 (its `prolog` is the
   `maxDelay` from the job schedule);
5. iterates jobs and runs the per-job state machine (§4);
6. final `Datastore->cleanUp`.

## 3. Server protocol (Fusion deploy)

Protocol reference is cited in the module header
(`Deploy.pm:3-4`, FusionInventory deploy protocol spec URL).

### 3.1 Agent → server messages

All sent as JSON through the Fusion client to `$remoteUrl`:

| action    | part      | fields |
|-----------|-----------|--------|
| `getConfig` | –       | `task` = `{Deploy => "3.8"}` |
| `getJobs`   | –       | `machineid`, `version` |
| `setStatus` | `job` / `action` | `machineid`, `uuid`, `value` (`ok`/`ko`/`starting`/`downloading`/`done`...), `detail`, `currentStep` |
| `setUserEvent` | `job` | `machineid`, `uuid`, `type`, `behavior`, `event`, `user`, `currentStep` (only defined, non-empty of the four event fields are included — `Job.pm:214-237`) |

`Job->setUserEvent` builds the hash at `Job.pm:220-233` and sends it via the
client at `Job.pm:236-237`.

### 3.2 Job answer data model and validation

`_validateAnswer` (`Deploy.pm:36-95`) rejects answers that fail these rules
(every failure is a hard error that aborts the run):

- the answer must be a hash reference, and `jobs` a non-empty array of
  arrays;
- per job (hash): required `uuid` matching `^[0-9a-f-]+$/i`,
  `associatedFiles` (hash), `actions` (hash of arrays), `checks` (array);
- per associated file (keyed by its SHA-512): required `mirrors` (array),
  `multiparts` (array), `name`, `p2p-retention-duration`, `p2p`/`is_p2p`,
  `uncompress`; `name` must be a **bare filename** (no path separators).

Job object fields (`Job.pm:11-31`): `uuid`, `requires`, `checks`,
`userinteractions` (→ `userchecks`), `actions`, `associatedFiles`, plus
runtime `currentStep` starting at `init`. `requires` lists job uuids that
must be completed before this job.

## 4. Per-job state machine

Driven in `processRemote` (`Deploy.pm:97-421`); step transitions are
announced to the server via `setStatus` (part `job`, `value` = step name):

1. `starting` — job begins. The job-level `skip_on_check_failure` option
   (value matching `/^abort|error|ko|skip|startnow$/`) controls what check
   failure means for the job (`Job.pm`).
2. Pre-job checks via `CheckProcessor` (§6); on failure the
   `skip_on_check_failure` policy decides abort/skip.
3. User check `before` (§8).
4. `downloading` — each associated file is downloaded (§5). Up to **5
   attempts** per file (`redo FETCHFILE` loop); on final failure the
   `after_download_failure` user check runs, the job is set `ko` and the
   next job starts.
5. User check `after_download`.
6. Working-directory preparation via `Datastore/WorkDir.pm` (§9); on failure
   the `after_failure` user check runs and the job is `ko`.
7. A software-inventory flag is set so an inventory follows the deploy.
8. Action loop (§7): actions are taken one by one from
   `Job->getNextToProcess` (`Job.pm:33-39`). Per action: action-level checks,
   then `ActionProcessor->process`. Output logging: the last
   `logLineLimit` (default 10) non-empty output lines are reported, plus
   fixed header/analysis lines (7 more) unless `logLineLimit < 0` (no limit);
   `logLineLimit == 0` reports nothing on success (`Deploy.pm:354`
   vicinity, `Cmd.pm:139-152`). On action failure: `after_failure` user
   check, `setStatus` `ko` with `failure()` detail, job aborted.
9. `done` — user check `after`, then `cleanup_private` (private file parts
   of the job are removed), then final `ok`.

`usercheck` steps that exist: `before`, `after_download`,
`after_download_failure`, `after_failure`, `after` (dispatched by
`Job.pm`; `UserCheck` objects are constructed from the job's
`userinteractions` data).

## 5. File parts, datastore layout, download

### 5.1 Datastore

`Datastore.pm:32`: all deploy state lives under `<storage>/deploy`.
`cleanUp` (`Datastore.pm:39`) expires file parts whose on-disk retention
timestamp — stored in the directory name, on a one-minute frame
(`Datastore.pm:53`) — has passed.

### 5.2 Part paths

`File->normalizedPartFilePath` (`File.pm:52-74`):

```
<storage>/deploy/fileparts/shared/<retention-min>/<a>/<b>/<sha512>   (P2P files)
<storage>/deploy/fileparts/private/<retention-min>/<a>/<b>/<sha512> (non-P2P)
```

where `<a>/<b>` are the first two hex digits of the SHA-512 and
`<retention-min>` is `expiration - expiration % 60` with
`expiration = time + retention + 60` (`File.pm:71-74`). Retention for
non-P2P files: `p2p-retention-duration` (minutes) if set, else
`prolog_delay * 3`; P2P files fall back to a default of 3 days
(`60*24*3` minutes, `File.pm:34-43`).

The URL from which a part is fetched is
`<source>/<a>/<a><b>/<sha512>` (`File.pm:280-286`).

### 5.3 Download

`File->download` (`File.pm:151-259`):

- source port is `httpd-port` config or **62354** (`File.pm:160`);
- parallelism is `remote-workers` config, floored at **10**
  (`File.pm:163-164`), fed to `Parallel::ForkManager` via the P2P scanner
  for peer downloads;
- mirrors are tried first (plain HTTP GET with 180 s timeout), then P2P peers
  (`scan_timeout 1`, `max_scan 32`, `File.pm:172-178`);
- peer URL is `http://<peer>:<port>/deploy/getFile/` (`File.pm:267`); peer
  requests use a 1 s timeout to disqualify slow/busy peers
  (`File.pm:292-295`);
- the serving side of `/deploy/getFile/` lives in the HTTP server area
  (`legacy/lib/GLPI/Agent/HTTP/Server.pm:192`) — out of scope here;
- each downloaded part is verified by SHA-512 before being counted as
  present (`File.pm`); a `diskIsFull` guard aborts when less than ~2 GB
  remains on the datastore volume.

## 6. Checks

`CheckProcessor.pm:12-30` maps 17 check types to sub-modules (dispatch is a
re-bless at `CheckProcessor.pm:53-54`):

| type | module | predicate |
|------|--------|-----------|
| `directoryExists` | DirectoryExists | path is a directory |
| `directoryMissing` | DirectoryMissing | path does not exist |
| `fileExists` | FileExists | path is a file |
| `fileMissing` | FileMissing | path does not exist |
| `fileSizeEquals` / `Greater` / `Lower` | FileSize* | size comparison against `value` |
| `fileSHA512` | FileSHA512 | file SHA-512 equals `value` |
| `fileSHA512mismatch` | FileSHA512Mismatch | file SHA-512 differs from `value` |
| `freespaceGreater` | FreeSpaceGreater | free space on path's volume > `value` (via `DiskFree`) |
| `winkeyExists` / `Missing` / `Equals` / `NotEquals` | WinKey* | registry key presence / value compare |
| `winvalueExists` / `Missing` / `Type` | WinValue* | registry value presence / type |

The `win*` family uses `Win32::TieRegistry` (Windows only; other platforms
must treat them as "not applicable / passed" per the tests' mocking
conventions). `fileSHA512*` stream-hash the file with Digest::SHA.

Checks return a hash with `return` semantics from the job data
(`ok`/`error`/... — `return` key per check) and a message; the job-level
`skip_on_check_failure` decides the effect.

## 7. Actions

`ActionProcessor->process` (`ActionProcessor.pm:48-71`): dispatch on
`/^cmd|copy|delete|mkdir|move$/i`; a `checks` "action" is a no-op; anything
else returns `{status => 0, msg => "unknown action 'X'"}`.

Base `Action.pm` (50 lines) re-blesses to `Action::<Ucfirst(type)>` and
provides `sources()` — `File::DosGlob` on MSWin32, otherwise
`File::Glob::bsd_glob` — so action parameters support globs.

| action | implementation | notes |
|--------|----------------|-------|
| `cmd` | `Cmd.pm` (185) | Unix: backticks with `2>&1`, `\r\n` stripped; exit 127 when `$CHILD_ERROR < 0` else `>>8` (`Cmd.pm:63-80`). Windows: `Tools::Win32::runCommand`; exit code 293 reported as `"timeout"`, undef as 50 (`Cmd.pm:82-112`). `do` saves/restores `envs` parameters, keeps last N non-empty output lines, logs `Started cmd: ...` header (`Cmd.pm:115-183`). Result evaluation: `okCode`/`okPattern`/`errorCode`/`errorPattern` on exit code and output (`Cmd.pm:15-61`); "ok, no check to evaluate" when no checks are given. |
| `copy` | `Copy.pm` (71) | `File::Copy::Recursive::rcopy`; UTF-8 paths encoded to the local Windows codepage on MSWin32 (`Copy.pm:42-51`). |
| `move` | `Move.pm` (76) | implemented as `rcopy` + `remove_tree` — a work-around because `rmove` fails in the Windows service context (`Move.pm:55-68`). |
| `mkdir` | `Mkdir.pm` | `File::Path::make_path`; codepage handling on MSWin32. |
| `delete` | `Delete.pm` (54) | `DiskFree::remove_tree`; codepage handling on MSWin32. |

All actions return `{status => 0|1, msg => [lines]}`.

## 8. User interaction

`UserCheck.pm` (431 lines):

- platform key map: `win32`→MSWin32, `macos`→darwin, `linux`→linux,
  `any`→all, `none`→none (`UserCheck.pm:15-25`); only the **WTS**
  sub-class exists and only runs on MSWin32 (`UserCheck.pm:10-12`,
  `UserCheck/WTS.pm`); on unsupported platforms the constructor returns
  undef and the step is silently skipped (`UserCheck.pm:55-58`).
- default `on_<event>` behaviours (`UserCheck.pm:43-50`):
  `_on_error = stop:stop:agent_failure`, `_on_none = stop:stop:error_no_event`,
  `_on_nouser = continue:continue:`, `_on_multiusers = ask:continue:`;
  per-check `on_*` parameters override these (`UserCheck.pm:60-66`); the
  format is `behavior:ask_behavior:event` (to be confirmed in the event
  handling section).
- `stopped()` logs a contextual message depending on `on_timeout` and the
  triggering event (`UserCheck.pm:237-263`).

`UserCheck/WTS.pm` (97 lines) — Windows Terminal Services messaging:
enumerates WTS sessions via the Win32 API (cross-area
`Tools::Win32`), keeps sessions in state 0 or 1 (active/connected,
`WTS.pm:50-52`), handles `on_nouser` when none are active
(`WTS.pm:58`) and `on_multiusers` unless a single session or
`always_ask_users` (`WTS.pm:61-62`), then sends a WTS user message with
title/buttons to each session and waits for the answer
(`WTS.pm:64` onward). Events observed are recorded and reported to the
server via `Job->setUserEvent` (`Job.pm:201-208`).

## 9. WorkDir preparation

`Datastore/WorkDir.pm` (145 lines): for each associated file in the job:

- on MSWin32 the filename is encoded to the local codepage
  (`WorkDir.pm:52-56`);
- if `uncompress` is set the local name is shortened to
  `<first-6-of-sha512>.<tar.gz|tar|gz|7z|bz2>` to avoid extraction problems
  (`WorkDir.pm:60-66`);
- the final file is written under the work directory by concatenating all
  `multiparts` in order from their part paths (`WorkDir.pm:69` onward).

(The uncompress step itself runs `7z`/tar after assembly — see open
questions.)

## 10. DiskFree

`DiskFree.pm` (111 lines): `getFreeSpace` dispatches by platform
(`DiskFree.pm:18-25`):

- Windows: WMI `Win32_LogicalDisk` `Caption`/`FreeSpace` for the drive
  letter, matching `FreeSpace` with `/(\d+)\d{6}$/` to drop the six least
  significant digits (`DiskFree.pm:50-85`);
- Solaris: `df` (out-of-scope platform — drop in the port);
- other Unix: `df`/statvfs-based.

`remove_tree` (`DiskFree.pm:27-47`) deletes a tree using
`File::Find::finddepth`. `Win32::GetFullPathName` is used here to resolve
the drive letter of a path (inventory: 2 call sites).

## 11. Maintenance

`Datastore/Maintenance.pm` (78 lines): periodic storage maintenance —
cleanup of expired deploy file parts (delegates to `Datastore->cleanUp`) and
reporting. Triggered per `run` via the always-emitted maintenance event
(delay 120, `Deploy.pm:517-527`).

## 12. P2P peer discovery and scan

`P2P.pm` (322 lines):

- constructor: `max_workers` default 10 (`P2P.pm:23`), `cache_timeout`
  1200 s (`P2P.pm:24`); on MSWin32 `max_workers` is capped at 60
  (`P2P.pm:32-35`) — a Perl fork limit that has no Rust equivalent;
- local addresses come from `Tools::Linux::getInterfacesFromIfconfig`
  (Linux, `P2P.pm:78`) or `Tools::Win32::getInterfaces` (Windows,
  `P2P.pm:82`); only interfaces with both IP and mask and status `up` are
  used (`P2P.pm:90-100`);
- `_getPotentialPeers` per interface (`P2P.pm:113`, range math at
  `P2P.pm:200-230`): computes network/broadcast bounds from IP and netmask
  (`& mask` / `| ~mask`), drops the broadcast address (`P2P.pm:205`),
  builds before/after intervals around the local address with
  `Net::IP` (`P2P.pm:215-219`), splits the limit `limit/2` per side
  (`P2P.pm:221`), and rejects ranges larger than `max_size`
  (`P2P.pm:225-230`); the resulting candidate list is shuffled
  (Fisher-Yates) and truncated to the limit;
- the scan itself runs the candidates in parallel via
  `Parallel::ForkManager` (`P2P.pm:294`), testing each peer with
  Net::Ping (TCP on the agent's `httpd-port`) and an HTTP
  `deploy/getFile` availability check; results are cached per
  `cache_timeout`.
- up to 255 neighbours per interface (module POD, `Deploy.pm` POD :545).

## 13. Test coverage (6 tests, ~2190 lines)

| test | lines | what it pins |
|------|-------|--------------|
| `file.t` | 45 | `File` object creation, `getPartFilePath` shape, `filePartsExists`, part assembly with a real SHA-512 file (`t/tasks/deploy/file.t:18-45`) |
| `diskfree.t` | 50 | `getFreeSpace > 0` on a temp dir; `remove_tree` on a nested tree (`t/tasks/deploy/diskfree.t:26-50`) |
| `validate.t` | 65 | `_validateAnswer` accept/reject cases: missing `associatedFiles`, non-hash answer (`"Bad answer from server. Not a hash reference."`), valid job (`t/tasks/deploy/validate.t:16-26` onward) |
| `p2p.t` | 209 | `_getPotentialPeers` cases: loopback `/8` ignored, `10.0.0.10/8` range too large, `192.168.5.5/24` → 6 ordered neighbours, `10.5.6.200/22` case (`t/tasks/deploy/p2p.t:19-47` onward); uses `GLPI::Test::Server` fixtures |
| `actionprocessor.t` | 267 | 53+7 assertions: mkdir/copy/move/delete/cmd against a real temp tree; cmd exit-code handling (`t/tasks/deploy/actionprocessor.t:19-48` onward) |
| `checkprocessor.t` | 1554 | data-driven, one suite per check type with `__ctrl_cb` result callbacks; `Win32::TieRegistry` mocked on all platforms and `getFreeSpace` mocked (`t/tasks/deploy/checkprocessor.t:35-210`, `:1442-1510`) |

Fixtures and helpers live in `legacy/t/lib` (`GLPI::Test::Server`,
`GLPI::Test::Utils`) — reuse in place per the compatibility contract.

## 14. Rust porting notes

- **Structure:** a `deploy` module with `mod {run, datastore, file, p2p,
  job, check::{…17}, action::{…5}, usercheck::{…}, workdir, diskfree,
  maintenance, version}`. The Perl package-per-file layout maps 1:1.
- **No fork-based parallelism needed.** `Parallel::ForkManager`
  (peer scanning in `P2P.pm:294`, part downloads in `File.pm`) becomes
  ordinary Rust threads (or a `futures`/tokio task if the rest of the port
  is async). The MSWin32 60-worker cap (`P2P.pm:33-35`) and Perl-specific
  fork concerns disappear.
- **Net::IP** (interval math, `P2P.pm:215-219`) → the `ipnet` crate does
  subnet bounds; the before/after split and limit/2-per-side logic is plain
  integer math and trivial to reimplement against `ipnet` or raw u32s.
- **Net::Ping TCP** (peer liveness) → `std::net::TcpStream::connect` with a
  1 s connect timeout; no crate needed.
- **HTTP GETs** (mirrors/peers, 180 s / 1 s timeouts, custom port) →
  `reqwest` (or `ureq` if the port stays sync). This is also what the
  Fusion client (cross-area) needs, so the choice should be made once.
- **SHA-512** (part verification, `fileSHA512*` checks) → `sha2` crate,
  streaming to match `Digest::SHA->addfile`.
- **Glob sources** (`Action.pm` `sources()`) → the `glob` crate covers both
  Unix BSD glob and DOS glob semantics on Windows.
- **Registry checks** (`Win32::TieRegistry`, 6 call sites in
  `CheckProcessor/Win*`) → `winreg` crate (Windows-only dep).
- **Free space** (Windows WMI in `DiskFree.pm:50-85`) → `GetDiskFreeSpaceExW`
  via the `windows` crate is simpler and more accurate than querying WMI;
  the Perl code's `/(\d+)\d{6}$/` digit-truncation is an artefact of WMI's
  string size formatting and should not be replicated.
- **WTS user messaging** (`UserCheck/WTS.pm`) → `WTSQuerySessionInformation`
  / `WTSMessageSession` / `WTSWaitForConnection` via the `windows` crate.
  This is the one part of the area that touches session-admin Windows APIs;
  it is feasible in Rust (no C++ needed) but the least testable part — see
  open questions.
- **`cmd` action semantics to preserve verbatim:** `LC_ALL=LANG=C`
  environment (`Deploy.pm:427-428`), `2>&1` capture, exit 127 on spawn
  failure (Perl `$CHILD_ERROR < 0`, `Cmd.pm:63-80`), `envs` save/restore,
  last-N-lines output retention, okCode/okPattern/errorCode/errorPattern
  evaluation, `Started cmd: ...` log header, Windows 293→"timeout" and
  undef→50 conventions (`Cmd.pm:106-111`).
- **Codepage encoding on Windows** (`Copy.pm:42-51`, `Move.pm:44-53`,
  `Mkdir.pm`, `Delete.pm`, `WorkDir.pm:52-56`): the Perl code re-encodes
  UTF-8 names to the ANSI codepage because legacy APIs are byte-based. In
  Rust the wide-char WinAPI via the `windows` crate takes UTF-16 directly;
  prefer wide APIs and drop the codepage shims (verify no 8.3/path-length
  regressions against `actionprocessor.t`).
- **ForkManager + shared HTTP client:** in Perl the download fan-out forks
  before reusing `HTTP::Request`; in Rust an async client with concurrent
  tasks is the direct analogue, with `remote-workers` (min 10,
  `File.pm:163-164`) as the concurrency cap.
- **Log-line accounting** (`Deploy.pm` action loop, `Cmd.pm:139-152`):
  replicate the "last N non-empty lines + 7 fixed lines; N<0 unlimited;
  N==0 nothing on success" rule exactly — it is server-visible log output.
- **Dropped platforms:** Solaris `df` path (`DiskFree.pm:87` onward) and any
  AIX/HP-UX branches are dropped per the target list.
- **C++ assessment:** no C++ component is justified. Every Windows API used
  (registry, WTS, WMI-free-space replacement, codepage) has a maintained
  Rust binding story via the `windows` crate; the rest is pure logic.

## 15. Open questions

1. **WorkDir uncompress step** — need to confirm exactly which archive
   tools `WorkDir.pm` shells out to after part assembly (`7z` per
   inventory; tar? gzip?) and whether `uncompress` files are extracted in
   place in the workdir or to a destination; the read of `WorkDir.pm:69-145`
   was truncated. (Affects the `7z` external-dependency decision: keep
   shelling out vs. `flate2`/`bzip2`/`sevenz-rust`-style crates.)
2. **UserCheck event format** — confirm the exact
   `behavior:ask_behavior:event` triple format and the full `on_*` key set
   from the `UserCheck.pm` event-handling body (partially truncated); this
   is server-visible protocol via `setUserEvent`.
3. **WTS scope in the port** — is the Windows user-interaction dialog
   (buttons, timeout, multi-user handling) in scope for v1, or may it be
   degraded (log + `on_nouser`/`on_multiusers` default continue) behind the
   same config keys? The Perl behaviour on non-Windows platforms is
   "silently skip", which sets a precedent for degradation.
4. **HTTP client choice** (sync `ureq` vs async `reqwest`) must be decided
   in the http/client area survey; deploy just reuses it. Peer scan and
   part downloads are the main concurrency load.
5. **Crate availability check (no web access):** `ipnet`, `winreg`, `glob`,
   `sha2` are assumed known; `windows`-crate coverage of WTS session
   functions needs verification against the exact API version the port will
   pin.
6. **`diskIsFull` threshold** — confirm the exact 2 GB constant and where it
   is checked (`File.pm`), so the port fails identically on a nearly-full
   datastore.
7. **Inventory off-by-one** — inventory lists 36 files; the tree contains
   35 (34 under `Deploy/` + `Deploy.pm`). Immaterial to the port; noted for
   the inventory record.
