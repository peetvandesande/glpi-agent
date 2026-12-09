# Survey: `core` – Agent core: lifecycle, config, targets, storage, logging, events

Facts (sizes, CPAN dependencies, external commands, test list) come from
`docs/port/inventory/core.md`; everything below cites the Perl source.

## Overview

The `core` area is the skeleton every task runs inside. `bin/glpi-agent`
constructs a `GLPI::Agent` (or `GLPI::Agent::Daemon` for `--daemon`), calls
`init()` to build the configuration, logger, persistent storage and the list
of targets, then `run()` either executes one scheduling pass or loops forever.
Tasks, the HTTP interface and the protocol are separate areas; from `core`
they look like plugin modules resolved by name.

Scale (inventory): 33 files, 9105 lines. Largest: `Daemon.pm` (935),
`bin/glpi-agent` (917), `bin/glpi-remote` (894), `Agent.pm` (866),
`Target.pm` (534), `Config.pm` (527), `Daemon/Win32.pm` (455),
`bin/glpi-injector` (422).

Concurrency is the defining complexity: on Unix the daemon `fork()`s one
child per task with a 5-character fixed-width socket IPC
(`legacy/lib/GLPI/Agent/Daemon.pm:536-545`); on Windows it uses `threads`
(one thread per task, `legacy/lib/GLPI/Agent/Daemon/Win32.pm:420`), a
Win32 service control loop (L144-229) and per-task threads. A single Rust
port must cover both with one concurrency model.

## Control flow

1. `bin/glpi-agent` parses ~60 CLI options with `Getopt::Long`
   (`legacy/bin/glpi-agent:21-92`), selects `GLPI::Agent::Daemon` when
   `--daemon` is given (L132-152), then `init(options => $options)` and
   `run()` inside `eval` (L224-239).
2. `GLPI::Agent::init` builds `Config`, `Logger`, the persistent `Storage`,
   the device/agent identity and the targets
   (`legacy/lib/GLPI/Agent.pm:57-152`); `run()` performs one pass
   (`legacy/lib/GLPI/Agent.pm:154-191`) – the daemon overrides `run` with a
   loop (`legacy/lib/GLPI/Agent/Daemon.pm:98-234`).
3. Each target carries a `nextRunDate` (with jitter,
   `legacy/lib/GLPI/Agent/Target.pm:385-407`) and a queue of `Event` objects.
   A pass either executes a queued event (`addEvent`/`nextEvent`/`delEvent`,
   `Target.pm:223-329`) or, when due, runs all planned tasks
   (`runTarget`, `Agent.pm:415-492`).
4. Task execution: `runTaskReal` `require`s
   `GLPI::Agent::Task::<Task>::Version`, instantiates it, checks an `init`
   event, gates on `isEnabled($response)`, then `run`s it
   (`Agent.pm:494-551`).

## Module notes

### `GLPI::Agent` (`legacy/lib/GLPI/Agent.pm`, 866L)

- `init` (L57-152): creates `GLPI::Agent::Config` and `Logger`; targets come
  from `$config->getTargets` (L86); SIG INT/TERM are mapped to `terminate`
  and `exit 0` (L144-145).
- Persistent state `_handlePersistentState` (L671-740): `Storage` rooted at
  vardir with name `"$PROVIDER-Agent"`; on first run, `deviceid` is
  `<assetname>-<epoch-utc>` (L693-697) and `agentid` a UUID via
  `GLPI::Agent::Tools::UUID::create_uuid` (L706, tools area).
- `run` (L154-191): a foreground single pass – walks the targets, skips a
  target not yet due unless `--force` overrides `--lazy` (L169-181), runs
  `runTarget` in `eval` (L183-186) and resets the next run date (L189).
  `terminate` (L193-204) clears the target list and aborts the current
  task. The execution plan itself is built by
  `computeTaskExecutionPlan`/`_makeExecutionPlan` (L742, L763) with the
  `"..."` continue marker (L11).
- Server bootstrap: `getContact` (L206-354) builds a
  `GLPI::Agent::Protocol::Contact` message via `GLPI::Agent::HTTP::Client::GLPI`
  (protocol + httpd areas) carrying deviceid, installed/enabled tasks and
  status `error`/`pending`/`ok` (L274-280), with a legacy fallback format
  (L249-263) and per-task server/version overrides (L323, L298-347).
  `getProlog` (L356-413) does the OCS-style XML prolog exchange with
  `GLPI::Agent::HTTP::Client::OCS` and `XML::Query::Prolog`, detects a GLPI
  server (`isGlpiServer('true')`, L396-401) and converts `PROLOG_FREQ`
  (hours) into `setMaxDelay` (L406-408).
- `runTarget` (L415-492) reuses CONTACT/PROLOG responses cached on the
  target across the taskrun events of one pass (L431-470).
- `setStatus` renames the process by assigning to `$0` (L566-581):
  `glpi-agent`, plus any `tag` in parentheses and a `: <status>` suffix, so
  `ps` output reflects the agent state.
- `getAvailableTasks` (L589+) globs `$libdir/GLPI/Agent/Task/*/Version.pm`
  (L602) to discover plugins, honouring `no-task` (L595); `getAssetName`
  (L635-648) and
  `normalizeDeviceId` (L650-669) derive the device identity
  (hostname via `GLPI::Agent::Tools::Hostname`, tools area).

### `GLPI::Agent::Config` (`legacy/lib/GLPI/Agent/Config.pm`, 527L)

- `$default` (L15-70) is the complete `agent.cfg` key table: `delaytime` 3600,
  `httpd-port` 62354, `logger` 'Stderr', `timeout` 180,
  `backend-collect-timeout` 180, `full-inventory-postpone` 14,
  `remote-workers` 1, `snmp-retries` 0, `conf-reload-interval` 0, plus the
  target, SSL and OAuth keys. This is the compatibility surface for
  `agent.cfg`.
- Backends: file (directory `_confdir` from SYSCONFDIR or `conf-file`,
  L88-89) and, on Windows, the registry via `Win32::TieRegistry` +
  `Tools::Win32::getRegistryValue` (`_loadFromBackend`, L135-280; REG_SZ
  value trimming L204-208, REG_DWORD hex L210-212). File parsing supports
  an `include` directive (L289).
- `_checkContent` (L323-400) normalises: `logfile` switches logger to
  `File` (L333-338), `ca-cert-file`/`ca-cert-dir` are mutually exclusive,
  comma-split arrays (`logger`, `local`, `server`, `httpd-trust`, `no-task`,
  `no-category`, `required-category`, `tasks`, `ssl-fingerprint`,
  `oauth-client-id/secret`, L342-363), `features` into a hash (L365-376),
  relative paths made absolute (L379-388), `conf-reload-interval` minimum
  60s (L394-400).
- `reload` forces `delaytime` to 0 (L132). `getTargets` (L422-494) builds a
  `Target::Local` per `local` path (delaytime capped at 3600, L436), a
  `Target::Server` per `server` URL with paired OAuth credentials
  (L468-474), and a `Target::Listener` only when `listen` is set, no other
  target exists and `no-httpd` is not (L482-494).

### `GLPI::Agent::Target` (`legacy/lib/GLPI/Agent/Target.pm`, 534L)

- `_init` (L41-92): creates the per-target `Storage` (name `'target'`),
  reloads persistent state, resets `id` on reconfiguration (L57-58) and keeps
  `maxDelay` from config for non-server targets (L63-66).
- Scheduling: `computeNextRunDate` (L385-407) adds `maxDelay` minus a random
  reduction – up to `maxDelay/6` under 6h, `maxDelay/24` over 24h (L394-403);
  `setNextRunDateFromNow`/`resetNextRunDate` (L116-152); state keys
  `maxDelay`, `nextRunDate`, `baseRunDate`, `type`, `id`, `is_glpi_server`
  (`_loadState`/`_saveState`, L409-448).
- Events: `addEvent` (L223-308) validates (`runnow`/`taskrun` need `task`,
  L233-237; `partial` needs `category` and replaces any existing partial
  event, L241-249); `nextEvent`/`delEvent` (L310-329); `paused`/`pause`/
  `continue` (L331-347). `triggerTaskInitEvents`/`triggerRunTasksNow`
  (L163-221) build the events.
- `getTaskVersion` (L461-465) asks the task plugin (task area); `responses`
  (L467+) stores CONTACT/PROLOG results per pass.

### Target subclasses

- `Target/Local.pm` (141L): `path` (mandatory, a directory, file or `-` for
  stdout per the POD at L93-141), output `format` `json`/`html`/`xml` from
  options (L24), id `local<N>` from a package counter (L27), vardir
  `<basevardir>/__LOCAL__` (L28); `plannedTasks` keeps only
  `(Remote)?Inventory` (L78-87).
- `Target/Server.pm` (247L): id `server<N>` (L41), vardir derived from the
  canonical URL – userinfo stripped, `/` to `_`, `:` to `.` on MSWin32,
  trailing `_` stripped (L25-31); `_getCanonicalURL` (L53-78) accepts bare
  hostnames (assumed `http`) and rejects other schemes; old vardir is
  migrated when the URL changes (L34-38); `isGlpiServer` (L101-113),
  `doProlog` (L135-144), `getTaskServer`/`getTaskVersion` (L146-163) and
  `getOAuthCredentials`/`setOAuthCredentials` (L164-175) are documented in
  the POD (L229-247).
- `Target/Listener.pm` (247L): singleton per agent (L13-18), id
  `listener`, vardir `<basevardir>/__LISTENER__` (L22-25), `plannedTasks`
  empty (L42-44) – it exists only to serve the embedded HTTP interface
  (httpd area). `inventory_xml` keeps one full inventory in memory
  (L46-55); `session(%params)` (L57-84) looks up or creates a
  `GLPI::Agent::HTTP::Session` per `remoteid` (STORE_SESSION_TIMEOUT=10,
  L10), persisting via `_store_sessions`/`_restore_sessions`
  (L102-154) and exposing `sessions` (L171+).

### `GLPI::Agent::Storage` (`legacy/lib/GLPI/Agent/Storage.pm`, 299L)

- Binary Storable files `<vardir>/<name>.dump` (L101); `new` creates the
  directory and migrates files from `oldvardir` when given (L57-88:
  `File::Find`, file `rename`, then `rmdir` of the old tree); dies unless the
  directory is writable unless `read_only` (L40-42).
- `save` (L142-158) does a single `Storable::store` and caches the mtime;
  `restore` (L160-179) does `retrieve`, and on corruption logs and
  `unlink`s the file. `modified` compares mtime (L121-131); `has`, `remove`,
  `error` (L133-140). `$Storable::logcroak` is overridden (L18).

### `GLPI::Agent::Logger` (`legacy/lib/GLPI/Agent/Logger.pm`, 239L)

- Levels `LOG_DEBUG2=5` … `LOG_NONE=0` (L6-13). **Package-level shared
  config** `$config` (L19): the first `new` sets it, later instances merge
  params (L27-37) – effectively a process-global logger.
- Verbosity from `debug`: `>=2` → DEBUG2, `1` → DEBUG, else INFO (L42-44).
- Backends from the `logger` array, loaded dynamically as
  `GLPI::Agent::Logger::<Backend>`, defaulting to `Stderr` (L48-69).
- `register_event_cb` (L91-97) lets the daemon observe every message
  ({level, message}); `debug_level` returns 2 once an event callback is set
  (L121-127).

- Backends: `Backend.pm` (65L) is the abstract base (`test` hook, no-op
  `reload`); `File.pm` (78L) rotates by truncating at
  `logfile-maxsize` (MB, L16-17, L31-38) and spin-waits on
  `flock LOCK_EX|LOCK_NB` up to 60s (L45-56), format
  `"[<localtime>][<level>] <message>"` (L58-61); `Stderr.pm` (52L) colours
  only when `color` (L14-20); `Syslog.pm` (79L) uses `Sys::Syslog` with
  ident `lc($PROVIDER)."-agent"`, options `cons,pid`, facility
  `--logfacility` default LOG_USER (L20-30), level map incl. debug2 →
  LOG_DEBUG (L12-18), `reload` re-opens the log (L44-49).

### `GLPI::Agent::Event` (`legacy/lib/GLPI/Agent/Event.pm`, 163L)

- **Factory, not a plain constructor**: `new` scans sibling `Event/*.pm`
  once, sorts subclasses by `priority()` and the first whose `new` returns
  an object wins (L62-95). Priorities: init 10, runnow 20, taskrun 30,
  partial 40, maintenance 50, job 60 (from the subclass `priority()`
  definitions).
- Common attributes `name`, `task`, `target`, `params`, `delay`, `rundate`
  (L104-145); `category` defaults to `''`, `httpd_support` to 0 (L51-52).
- **Transport**: events travel between processes and over HTTP as flat
  hashes – `from_message` rebuilds params from a dumped hash (L88),
  `dump_for_message`/`dump_as_string` (L147-161). The daemon additionally
  encodes them as `TYPE,task,JSON` strings over its child IPC
  (`Daemon.pm:505-517`, see below).

Subclasses (`Event/*.pm`, all small): `Init` (`init` yes/1, optional
task/rundate), `RunNow` (task defaults to `task||tasks||"all"`, `delay`),
`TaskRun` (mandatory task, `reschedule` param; inventory full/partial
default `full` 1), `Partial` (mandatory category, stores extra params),
`Maintenance` (name default "maintenance", `delay`), `Job` (mandatory
`name` + `job`, httpd-only). Each constructor returns undef unless its
marker param matches `/^yes|1$/i`, which is what makes the factory work.
`httpd_support=1` for runnow/taskrun/partial.

### `GLPI::Agent::Task`, `Version`, `setup`

- `Task.pm` (214L): base class for task plugins. `new` requires `target` and
  stores `config`/`datadir`/`event`/`credentials`/`deviceid`/`agentid`
  (L12-33); `abort()` (L35-38); `getModules($task)` walks
  `Task/<Task>/*.pm` via `%INC` + `File::Find` (L40-68); `cachedata`
  deep-copies into the per-task cache (L84-99); `events()` returns
  `resetEvent` plus queued events (L117-127).
- `Version.pm` (35L): `$VERSION = "1.22-dev"`, `$PROVIDER = "GLPI"`,
  `$COMMENTS` (L6-8); packagers may override.
- `setup.pm` (48L): `%setup` with `datadir`/`libdir`/`vardir`; `libdir`
  resolved from the module's own location, the others rebased against
  libdir's parent when relative (L15-36); on MSWin32 it calls
  `SetDllDirectoryA(dirname($^X))` through `Win32::API` (L39-46).

### `GLPI::Agent::Daemon` (`legacy/lib/GLPI/Agent/Daemon.pm`, 935L)

- `init` (L43-73): `createDaemon`, registers itself as event handler,
  loads the HTTP interface (`loadHttpInterface`, L840+), triggers init
  events on all targets (L61), installs `$SIG{HUP}` → `reinit` and
  `$SIG{USR1}` → `runNow` (L64-66, not on MSWin32).
- `run` (L98-234): round-robins targets. Per target: reload config when due
  (`_reloadConfIfNeeded`, L246-256, `conf-reload-interval`); if a queued
  non-job event exists, remove it, fetch cached CONTACT/PROLOG responses
  when a taskrun needs them (L150-166), `runTargetEvent` (L258-316), and
  honour `reschedule` (L178-192); else when `nextRunDate` is due,
  `runTarget` and on a returned net error retry after 60s
  (`setNextRunDateFromNow(60)`, L204-209). Service optimisations run once
  after the last target (L221-229); `sleep()` (L593-627) polls the embedded
  server (`$self->{server}->handleRequests`, L616) with a 20000 µs tick
  (L619-625).
- `runNow` (L236-244): forces `nextRunDate` on every target – this is what
  the USR1 handler and the HTTP interface call.
- `createDaemon` (L381-484): `service` config skips forking entirely
  (L388-392); default pidfile `<vardir>/glpi-agent.pid` (L400); pidfile
  expiry when `conf-reload-interval` is set (mtime older than interval+60s,
  L408-414); `Proc::Daemon` used unless `no-fork` (L418-421), with manual
  pid liveness check via `kill(0,$pid)` in no-fork mode (L424-435);
  `$0` rename via `setStatus`.
- IPC protocol: parent/child connect via an `IO::Socket` pair (Unix) or
  `IO::Pipe` (Windows, with a `Tools::Win32::getPoller` poller, L701-708);
  messages are fixed 5-char headers – `IPC_LEAVE` ('LEAVE'), `IPC_EVENT`,
  `IPC_RNAME` ('RNAME' + u16 length + process name), plus ABORT/EFILE
  (constants at L21-25, read at L534-556 in `handleChildren`, L520-591);
  parent dispatches in `events_cb` (L500-518) decoding
  `AGENTCACHE,task,JSON` (task cache) and `TASKEVENT,task,JSON` (an event
  to `addEvent` to matching targets); `fork` (L629-735) sets both ends up,
  `forked_process_event` (L752-781) sends from the child; `abort_child`
  (L783-800), `fork_exit` (L802-821), `child_exit` (L823-838);
  `terminate` (L903-933) sends LEAVE, TERM-kills children, stops the HTTP
  server and removes the pidfile.
- Service optimisations: `ApplyServiceOptimizations` preloads the
  PCI/USB/EDID vendor DBs when an inventory is planned (L881-897);
  `RunningServiceOptimizations` on Unix is a no-op (L899-901).

### `GLPI::Agent::Daemon::Win32` (`legacy/lib/GLPI/Agent/Daemon/Win32.pm`, 455L)

- Loads `threads` with `exit => 'threads_only'` (L6-7) and
  `Win32::Daemon`; `SERVICE_NAME = lc($PROVIDER)."-agent"` (L27),
  `SERVICE_USLEEP_TIME` 200 ms (L13).
- `RegisterService`/`DeleteService` (L71-142) build the service entry with
  `Win32::Daemon::CreateService`/`DeleteService`, path `$^X` (perl) plus
  `-I` libdir arguments and the program; error codes 1060/1072/1073 are
  mapped to messages (L102-117, L125-138).
- `StartService` (L144-229) is the SCM state machine: it polls
  `Win32::Daemon::State()` every 200 ms and maps start/stop/pause/continue
  pending to `_start_agent`/`_stop_agent`/`Pause`/`Continue`; it reports
  `last_state` with a 10 s timeout (L219-222).
- `_start_agent` (L250-278) spawns **one thread** that starts the
  Win32 OLE worker thread (`Tools::Win32::start_Win32_OLE_Worker`, L259),
  sets `service => 1`, installs `$SIG{STOP}`/`$SIG{CONT}` and runs the
  daemon `run` loop. `_stop_agent` (L280-304) SIGINTs the agent thread,
  waiting up to 10 s before detaching.
- `Pause`/`Continue` (L306-340) kill the current `task_thread` (SIGINT +
  detach) and pause/continue every target; `ApplyServiceOptimizations`
  (L342-358) also preloads the `is64bit` result; `RunningServiceOptimization`
  (L360-394) calls `FreeAgentMem()` and, if page-file usage exceeds
  2× the first observed value and a 24 h safety time has passed, restarts
  itself via `net stop/net start` in a `cmd` (L385-390).
- `terminate` (L396-417) kills `task_thread` (SIGINT) then
  `worker_thread` (SIGKILL) and frees the keystore; `runTask` (L420-435+)
  runs each task in its own thread (the Unix equivalent forks,
  `Daemon.pm:629-735`).

### Bin scripts (`legacy/bin/`)

All follow the same pattern: `use lib './lib'; use setup;`, `Getopt::Long`
(case-sensitive), then build a task directly.

- `glpi-agent` (917L): the full agent. Options at L21-92 (see the POD
  SYNOPSIS L257-377 for the documented surface: `-s/--server`,
  `-l/--local`, `--delaytime`, `--lazy`, `--set-forcerun`, `--list-tasks`,
  `--no-task`, `--tasks`, `--partial`, `--html/--json`, `-f/--force`,
  SSL options, `--no-httpd`/`--httpd-*`, `--listen`, `--oauth-*`,
  `--logger/--logfile/--logfile-maxsize/--logfacility/--color`,
  `--config/--conf-file/--conf-reload-interval`, `-w/--wait`,
  `-d/--daemon`, `--no-fork`, `--setup`, `--vardir`, `--version`).
  Short-circuits: `--setup` (L108-118), `--list-tasks` (L154-178),
  `--list-categories` (L180-195), `--set-forcerun` (L202-205); `--partial`
  and `--credentials` refuse `--daemon` (L207-222). On Windows it starts
  the OLE worker before/after `init` unless
  `--no-win32-ole-workaround` (L224-236).
- `glpi-remote` (894L): standalone remote-inventory client – its own
  `GetOptions` (L38-71+), talks to the agent's HTTP interface or directly,
  drives `Task::RemoteInventory::Remote`; not an agent (no daemon, no
  storage beyond its own).
- `glpi-injector` (422L): standalone inventory injector – reads files
  (`--file`, `--directory`, `--stdin`, L62-70), optional OAuth
  (`--oauth-client-id/secret`, L50-51), uploads via LWP; used for
  injecting existing inventory files into a server.
- `glpi-inventory` (292L): standalone inventory task – builds
  `Task::Inventory` + `Target::Local` + `Config(config => 'none')`
  directly (L14-24); no agent lifecycle.
- `glpi-netdiscovery`, `glpi-netinventory`, `glpi-esx`: single-task
  entry points analogous to `glpi-inventory` (netdiscovery, netinventory,
  esx tasks).
- `glpi-wakeonlan`: one-shot WakeOnLan via `Task::WakeOnLan` +
  `Tools::Network` (L13-16), `--mac`, `--methods`.
- `glpi-win32-service`: service management – `--register/--delete`
  delegating to `Daemon::Win32::RegisterService`/`DeleteService`
  (L15, L25-37); also loads a sibling `.rc` file (L19).
- `glpi-win32-service.rc.sample`: sample service logging configuration.

### Tests (behaviour to pin)

- `t/agent/agent.t`, `config.t`, `daemon.t`, `event.t`, `logger.t`,
  `storage.t`, `target.t` and `t/apps/agent.t` (inventory lists 12).
- `t/agent/event.t` pins the factory contract per event type: bad params
  build nothing (`_invalid`, L17-21), each marker builds only its own type
  (init L22-37, runnow L38+), exclusive with the other markers.
- `t/agent/storage.t` pins error messages (`no directory parameter`,
  `Can't write in ...`, L17-35) and save/restore/has/modified/remove
  semantics.
- `t/agent/daemon.t` boots a real `Daemon` with `service => 1`,
  `no-httpd => 1` and a sample conf (L18-40) – i.e. the daemon must be
  constructible in-process for testing, without forking or the HTTP
  interface.
- Fixtures live in `legacy/resources` (e.g. `resources/config/sample1`,
  referenced by `daemon.t:31`).

## Porting notes (Rust)

- **One lifecycle object**: `Agent { config, logger, storage, targets,
  event }` mirrors `GLPI::Agent`; the daemon is a mode (`run()` once vs
  loop) rather than a subclass – the only real subclass behaviour is the
  fork/thread override and the service control loop, which is cleaner as
  separate functions.
- **Concurrency**: replace fork-per-task + custom IPC (Unix) and
  thread-per-task (Windows) with a single model – one OS thread (or async
  task) per task execution, cancellation via a shared flag/channel, and
  structured channels for the event/cache messages that currently travel
  over the 5-char socket protocol (`Daemon.pm:536-556`). `threads` +
  `Parallel::ForkManager` disappear entirely. This must also absorb the
  Win32-specific OLE-worker-thread workaround, whose Rust equivalent is
  decided in the tools-win32 area.
- **Events**: a Rust enum with six variants preserves the factory's
  exclusivity for free; the factory's priority scan (`Event.pm:62-95`) is
  then unnecessary. The transport form (flat hash, `k=v&` strings, and the
  `TYPE,task,JSON` IPC framing) is compatibility surface only for the
  embedded HTTP interface and needs to be preserved there.
- **Storage**: the Storable `.dump` files must be readable/writable by the
  new agent without migration (or the plan must accept migration). The API
  is tiny (`new`, `has`, `save`, `restore`, `modified`, `remove`) – a
  single-crate serialisation choice covers it (see Open questions).
- **Logger**: the package-global config (`Logger.pm:19-37`) becomes an
  explicit `Rc`/`Arc` handle or a `OnceLock` singleton; level/verbosity and
  the event-callback (used by the daemon and the Win32 service to observe
  logs) are preserved. The File backend's MB rotation + non-blocking flock,
  the Syslog backend (default facility `LOG_USER`, `--logfacility`) and the
  optional colours are each straightforward.
- **Config**: the `$default` table (Config.pm:15-70) and the normalisation
  rules in `_checkContent` are the spec for `agent.cfg`; the Windows
  registry backend is a named platform path. `reload`/`reinit`
  (SIGHUP, `conf-reload-interval`) is a loop-integrated check
  (`Daemon.pm:246-256`), not a file watcher.
- **Daemon**: pidfile handling (default path, expiry, `no-fork`),
  `Proc::Daemon` double-fork, and the `$0` process rename (Agent.pm:566)
  need Rust equivalents; the rename is cosmetic (service managers and
  `ps`) and can be dropped or reimplemented if cheap.
- **Windows service**: `Win32::Daemon` maps to the Win32 SCM APIs; the
  state machine (Win32.pm:144-229), pause/continue, self-restart
  (`net stop/net start`, L388-390) and `FreeAgentMem` (L374) are the
  behaviours to preserve. This is the one part where C++ could be
  argued for (raw SCM APIs) – see Open questions.
- **Discovery**: task discovery by globbing `Task/*/Version.pm`
  (Agent.pm:589-633) becomes a compile-time registry in Rust; the
  `--list-tasks` output format is compatibility surface.

## Open questions

1. **Persistence format**: Storable `.dump` files (Storage.pm:101) – which
   Rust serialisation (e.g. `bincode`, `serde` with a binary format) do we
   adopt, and does the plan accept one-time migration of existing
   `<vardir>/*.dump` state (agent identity, per-target `nextRunDate`)?
   Crate existence/version left for the human to confirm.
2. **`modified` semantics**: Storable mtime comparison
   (Storage.pm:121-131) – do we keep file mtime (cross-tool observable) or
   move to an embedded version counter?
3. **Windows service API**: bind the SCM APIs directly in Rust (raw Win32
   calls) or go through a library; `Win32::Daemon` has no obvious Rust
   equivalent – confirm whether a maintained crate exists or whether raw
   FFI is the plan. C++ is a candidate only if a named Rust path is ruled
   out.
4. **Process rename**: the `$0` assignment (Agent.pm:566) has no portable
   Rust equivalent; drop it or reimplement (Linux `prctl(PR_SET_NAME)` is
   15 chars max; Windows `GetModuleFileName` tricks are fragile).
5. **Syslog on Windows**: the Syslog backend (Logger/Syslog.pm) is
   effectively a Unix target; confirm it is dropped on Windows in the port.
6. **HTTP/IPC event framing**: confirm the exact `k=v&` / JSON wire formats
   used by the embedded HTTP interface (httpd area) for events, so the
   Rust event enum can implement them as compatibility codecs.
7. **`glpi-remote` / `glpi-injector` / standalone task wrappers**: confirm
   they stay in `core` scope for the port or move to the areas of the
   tasks they drive; they share only option-parsing and setup conventions
   with the agent proper.
