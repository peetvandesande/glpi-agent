# Survey: RemoteInventory

## Purpose

Collect an inventory of *remote* machines (Linux/Unix hosts over SSH, Windows
hosts over WinRM) on behalf of this agent, and store the results against a
target. Remote hosts are declared in configuration or via the `glpi-remote`
CLI, persisted in a per-target `remotes` storage file, scheduled by
expiration, and inventoried by forking one worker per remote. Each worker
re-runs the normal Inventory task, but with the `GLPI::Agent::Tools` API
transparently redirected to remote calls (files, globbing, registry, WMI,
time zone, printers, users) so the collectors themselves are unchanged.

## Files and responsibilities

| File | Lines | Responsibility |
|---|---|---|
| `legacy/lib/GLPI/Agent/Task/RemoteInventory.pm` | 173 | Task: enablement, forking workers, per-remote retry/expiration |
| `legacy/lib/GLPI/Agent/Task/RemoteInventory/Remote.pm` | 291 | Remote base class: URL parsing, protocol dispatch, deviceid, dump |
| `legacy/lib/GLPI/Agent/Task/RemoteInventory/Remotes.pm` | 179 | Remote store: load/add/del/sort/schedule, persistence |
| `legacy/lib/GLPI/Agent/Task/RemoteInventory/Remote/Ssh.pm` | 715 | SSH/libssh2/SFTP remote implementation (plus `perl` mode) |
| `legacy/lib/GLPI/Agent/Task/RemoteInventory/Remote/Winrm.pm` | 520 | WinRM (WS-Management SOAP) remote implementation |
| `legacy/lib/GLPI/Agent/Task/RemoteInventory/Version.pm` | 8 | Module version 1.11 |
| `legacy/bin/glpi-remote` | 894 | CLI: list/add/del stored remotes; pull inventory from a running agent |

`Version.pm:1-8` declares `VERSION "1.11"`. The only Perl test for the area
is `legacy/t/tasks/remoteinventory.t` (136 lines).

## Task lifecycle (RemoteInventory.pm)

- The task subclasses `GLPI::Agent::Task::Inventory` and is enabled when the
  target type is `server` or `local` (`RemoteInventory.pm:18`), or on a
  maintenance event, or when `config->{remote}` is set
  (`RemoteInventory.pm:27`).
- Maintenance path: build `GLPI::Agent::Inventory->new(...)` with the statedir
  and a default itemtype `Computer` (`RemoteInventory.pm:54-59`) and call
  `canCleanupOldRemoteStateFile()` — that method lives in the inventory area
  (`legacy/lib/GLPI/Agent/Inventory.pm:812-854`): it expires remote state
  files older than 30 days, throttled to once per hour per process
  (`Inventory.pm:816-822`), and also runs after any remote inventory run
  (`Inventory.pm:808`). A `newEvent` named `"remoteinventory maintenance"`
  with a 3600 s delay re-plans it (`RemoteInventory.pm:161-171`).
- Concurrency: `Parallel::ForkManager` is used when more than one remote is
  due; the worker count is `config->{remote-workers}` (default 1,
  `legacy/lib/GLPI/Agent/Config.pm:55`) and is capped at 60 on MSWin32
  (`RemoteInventory.pm:77-88`).
- Each forked child runs, in order: `prepare` → `checking_error` → `deviceid`
  → `setRemote` → `setRemoteForTools($remote)` → `SUPER::run` (the normal
  Inventory task) → `disconnect` → `resetRemoteForTools`
  (`RemoteInventory.pm:119-153`).
- Parent-side `run_on_finish` (`RemoteInventory.pm:100-116`): on failure,
  `remotes->retry(remote, target->getMaxDelay())`; on success,
  `remote->expiration(target->computeNextRunDate())`; then `remotes->store()`.

## Remote base class (Remote.pm)

- `new()` (`Remote.pm:20-87`): default credentials from `$ENV{USERNAME}` /
  `$ENV{PASSWORD}` (`Remote.pm:30-31`); URL parsed with `URI`
  (`Remote.pm:39`); a bare hostname is treated as `ssh://`
  (`Remote.pm:41-47`). The protocol subclass `Remote::<ucfirst(scheme)>` is
  loaded with `UNIVERSAL::require` (`Remote.pm:49-56`) — an unknown scheme
  logs an error and returns the base object. Query-string parameters
  `mode=` (`Remote.pm:62`) and `deviceid=` (`Remote.pm:65-66`) are honoured;
  `mode` is split on `_` and validated against `supported_modes()`
  (`Remote.pm:72-82`). `handle_url()` (`Remote.pm:89-100`) extracts host,
  port and percent-decoded userinfo.
- `deviceid()` (`Remote.pm:167-194`): if the host is an IP, reverse-resolve
  with `getaddrinfo`/`getnameinfo` (`Remote.pm:177-182`); strip the domain
  part (`Remote.pm:185`); format with
  `sprintf("$hostname-%02d-%02d-%02d-%02d-%02d-%02d", ...)` from `localtime`
  (`Remote.pm:187-190`) — i.e. `hostname-YYYY-MM-DD-HH-MM-SS`. This format
  and the remote-side persistence (below) are part of the compatibility
  contract.
- `timeout()` defaults to `config->{'backend-collect-timeout'} // 60`
  (`Remote.pm:208-213`; config default 180, `Config.pm:18`).
- `retry()` sets a retry flag and an expiration of `time + delay`
  (`Remote.pm:156-165`). `expiration()` is a plain set/get
  (`Remote.pm:216-219`+).
- `dump()` serialises `{deviceid, url, protocol, expiration}` and requires a
  deviceid (`Remote.pm:224-238`; protocol stored at `Remote.pm:233`).
- `safe_url()` masks the password as `:****` unless the config key
  `show-passwords` is true (`Remote.pm:246-258`).
- `getRemoteFirstLine()` / `getRemoteAllLines()` (`Remote.pm:260`,
  `Remote.pm:273`) are convenience readers over `getRemoteFileHandle`.
- `checking_error` is the hook where a remote proves it is usable
  (subclass-implemented); `prepare`, `disconnect` are no-ops in the base
  (`Remote.pm:102-106`).

## Remote store (Remotes.pm)

- `new()` (`Remotes.pm:8-66`) merges the `config->{remote}` list (comma
  split) with the `remotes` storage restored from the target
  (`Remotes.pm:22-63`); each entry becomes a `Remote` object, so a remote
  known only from storage survives without config and vice versa.
- `next()` (`Remotes.pm:101-123`) sorts by expiration ascending
  (`Remotes.pm:91-99` is `sort`) and skips remotes whose expiration is in
  the future when `config->{'remote-scheduling'}` is set or the remote is in
  retry, unless forced (`Remotes.pm:118-120`).
- `retry()` (`Remotes.pm:125-142`) backs off +3600 s per failure and gives
  up once the target's `maxdelay` is exceeded.
- `store()` (`Remotes.pm:144-160`) saves the `remotes` storage around
  `umask 0007` (`Remotes.pm:157-159`), so the stored file (which contains
  URLs with credentials) is private.
- `add` / `del` (`Remotes.pm:162-178`) are used by `glpi-remote`.

## SSH remote (Ssh.pm)

- `supported_modes qw(ssh libssh2 perl)` (`Ssh.pm:15`). A package-level
  `%cache` keyed by host:port (`Ssh.pm:17`) is cleared on `disconnect`
  (`Ssh.pm:31-43`, `_reset_cache` at `Ssh.pm:364-378`).
- Two transports, tried per mode:
  - `ssh` binary fallback `_ssh()` (`Ssh.pm:19-29`):
    `ssh -q -o BatchMode=yes [-p] [-l] [-o ConnectTimeout=] [-o opts] host`,
    commands always prefixed `LANG=C`.
  - `Net::SSH2` (libssh2), lazy-loaded (`Ssh.pm:82,119,180`), with a
    60 s no-retry backoff guard (`Ssh.pm:49-59`); `_connect` at
    `Ssh.pm:45-183`, `_ssh2_exec_status` at `Ssh.pm:185-203`.
- MSWin32: `$ENV{HOME}` is pointed at the vardir and a
  `$dotssh/known_hosts` file is created (`Ssh.pm:88-100`).
- Host-key policy: default is TOFU; the `StrictHostKeyChecking=` ssh option
  maps to STRICT/TOFU/ASK/ADVISORY (`Ssh.pm:101-113`). `options()` at
  `Ssh.pm:205-211` carries extra options (set by `glpi-remote add`,
  `glpi-remote:228-229`).
- Authentication (`Ssh.pm:148-174`): password first (user falls back to
  `$ENV{USER}`), then public keys found by scanning `$HOME/.ssh/*` for
  `-----BEGIN (.*) PRIVATE KEY-----`, rescanned every 60 s.
- `checking_error` (`Ssh.pm:222-270`): runs `id -u` to prove the session;
  warns when not root; in `perl` mode requires the remote to be able to run
  `perl` (`remoteCanRun("perl")`); persists the deviceid on the remote host
  in `.glpi-agent-deviceid` (libssh2 exec, or `ssh sh -c` fallback)
  (`Ssh.pm:240-267`) and re-reads it next time.
- `getRemoteFileHandle` (`Ssh.pm:272-344`): file access via SFTP (with
  `SSH_FX_NO_SUCH_FILE` = 2 and `SSH_FX_PERMISSION_DENIED` = 3 mapped to
  open failures, `Ssh.pm:281-303`), or a remote command whose stdout is
  returned as an in-memory scalar handle.
- Predicate/stat helpers: `remoteTestFolder` (`Ssh.pm:436-449`),
  `remoteTestFile` (`Ssh.pm:450-500`), `remoteTestLink`
  (`Ssh.pm:501-519`), `remoteFileStat` (`Ssh.pm:520-572` — SFTP stat,
  falling back to parsing `stat -t`), `remoteReadLink`
  (`Ssh.pm:573-578`, `readlink` on the remote).
- `remoteCanRun` (`Ssh.pm:346-363`) checks for a binary on the remote;
  `OSName` (`Ssh.pm:380-392`), `remoteGlob` (`Ssh.pm:393-405`, a `sh -c`
  for-loop), `getRemoteHostname` (`Ssh.pm:406-417`), `getRemoteFQDN`
  (`Ssh.pm:418-426`), `getRemoteHostDomain` (`Ssh.pm:427-435`).
- `remoteGetNextUser` (`Ssh.pm:579-595`) returns users — note it reads
  `/etc/passwd` through the *local* `getAllLines` helper; whether that is
  intended or a latent bug is an open question.
- `remoteTimeZone` (`Ssh.pm:596-661`): tries `date +"%Z ; %z"`, `$TZ`,
  `/etc/timezone`, the `/etc/localtime` symlink, `/etc/TIMEZONE`,
  `/etc/sysconfig/clock`, `/etc/default/init`; a numeric offset
  (`^[+-]?\d{4}$`) is emitted as `+NNNN`; returns `{NAME, OFFSET}`.
- `perl` mode only: `remotePerlModule` (`Ssh.pm:662-679`, runs
  `perl -M<module> -e 'print <module>::VERSION'` remotely) and
  `remoteGetPrinters` (`Ssh.pm:680-714`), which runs a remote
  `perl -MNet::CUPS` one-liner and parses `uri`/`name`/`driver`/
  `description`, with the printer SERIAL taken from the `serial=` or `uuid=`
  query parameter of the URI.

## WinRM remote (Winrm.pm)

- `supported_modes qw(ssl)` (`Winrm.pm:22`). `handle_url`
  (`Winrm.pm:24-48`) canonicalises the URL: scheme http/https by mode, port
  443→5986 and 80→5985, path forced to `/wsman/`, query and userinfo
  stripped; the canonical URL is kept (`winrm_url`, `Winrm.pm:306-310`).
- `prepare` (`Winrm.pm:50-62`) builds `GLPI::Agent::SOAP::WsMan->new(...,
  winrm => 1)`. The WsMan client is a cross-area dependency (esx area,
  `legacy/lib/GLPI/Agent/SOAP/WsMan.pm`, 938 lines; API surface: `new`
  `WsMan.pm:48`, `identify` `WsMan.pm:143`, `enumerate` `WsMan.pm:180`,
  `runmethod` `WsMan.pm:359`, `shell` `WsMan.pm:503`, `receive`
  `WsMan.pm:683`, `signal` `WsMan.pm:778`, `delete` `WsMan.pm:836`, `end`
  `WsMan.pm:890`, `url` `WsMan.pm:916`).
- `checking_error` (`Winrm.pm:73-103`): calls WsMan `identify()` and
  requires `ProductVendor` to match `/microsoft/i`; the deviceid is read
  from registry `HKEY_LOCAL_MACHINE\Software\GLPI-Agent\Remote\deviceid`,
  else derived from `Win32_ComputerSystem` `DNSHostName`/`Name` and stored
  back with `remoteStoreDeviceid`.
- `getRemoteFileHandle` (`Winrm.pm:105-127`) reads files with `type` and
  runs arbitrary commands via WsMan `shell("$cmd 2>nul")`; both return
  in-memory scalar handles. `remoteCanRun` (`Winrm.pm:129-144`) uses
  `where /q`; `OSName` returns `MSWin32` (`Winrm.pm:146-148`);
  `remoteGlob` (`Winrm.pm:150-160`) uses `dir /b`.
- Host identity: `_getComputerSystem` (`Winrm.pm:162-175`),
  `getRemoteHostname` (`Winrm.pm:176-188`), `getRemoteFQDN`
  (`Winrm.pm:189-214` — TCPIP registry `/Hostname` plus `/Domain` or
  `/NV Domain` (`Winrm.pm:201-203`), falling back to
  `Win32_ComputerSystem.DNSHostName || Name` (`Winrm.pm:209-211`)),
  `getRemoteHostDomain` (`Winrm.pm:216-227`).
- Predicates: `remoteTestFolder` (`Winrm.pm:229-240`) and
  `remoteTestFile` (`Winrm.pm:242-252`) via `if exist "..." echo yes`;
  `remoteTestLink`, `remoteFileStat`, `remoteReadLink`,
  `remoteGetNextUser` are unsupported no-ops (not used by the MSWin32
  inventory, `Winrm.pm:254-268`).
- `remoteTimeZone` (`Winrm.pm:270-290`): PowerShell
  `(Get-TimeZone).Id;(Get-TimeZone).BaseUtcOffset.TotalSeconds`
  (`Winrm.pm:277-279`) via `runPowerShell`
  (`Winrm.pm:292-304`: `powershell -NonInteractive -ExecutionPolicy
  Unrestricted -encodedCommand <base64 UTF-16LE>`); the zone name is mapped
  with `WindowsToIANA` (cross-area,
  `legacy/lib/GLPI/Agent/Tools/Win32/TimeZone.pm:234`) and the offset
  formatted as `±HH:MM` (`Winrm.pm:283-286`).
- `remoteStoreDeviceid` (`Winrm.pm:312-324`): `reg add <path> /t REG_SZ /f
  /v <name> /d <deviceid>`.
- Registry: `%REGMETHODVALUENAME` (`Winrm.pm:326-333`) and `%METHODBYTYPE`
  (`Winrm.pm:335-342`, type 1/2/3/4/7/11 → `GetStringValue`/
  `GetExpandedStringValue`/`GetBinaryValue`/`GetDWORDValue`/
  `GetMultiStringValue`/`GetQWORDValue`). `getRemoteRegistryValue`
  (`Winrm.pm:344-368`) and `getRemoteRegistryKey` (`Winrm.pm:370-467`) call
  `StdRegProv` methods (`EnumValues`, `EnumKey`, and the per-type getters)
  on the `root/default` moniker via WsMan `runmethod`; the key walker
  defaults to `maxdepth` 10 (`Winrm.pm:376`), supports a `required` value
  filter (`Winrm.pm:396-423`) and a `skip_subkey` filter
  (`Winrm.pm:445-463`) to cut down SOAP round-trips.
- `getWMIObjects` (`Winrm.pm:469-483`): WsMan `enumerate` with an
  alternate-moniker retry.
- Per-user registry hives: `loadRemoteUserHive`
  (`Winrm.pm:485-506`, `reg load HKEY_USERS\<sid> <file>` after checking
  the hive is not already present) and `unloadRemoteLoadedUserHives`
  (`Winrm.pm:508-518`, `reg unload`).

## Redirecting the Tools API to the remote (cross-area seam)

`GLPI::Agent::Tools` (core area) keeps a package variable `$remote`
(`legacy/lib/GLPI/Agent/Tools.pm:72`) set by `setRemoteForTools` /
`resetRemoteForTools` (`Tools.pm:74-82`); the per-task handle is carried by
`Task::setRemote`/`getRemote` (`legacy/lib/GLPI/Agent/Task.pm:70-82`) and
forwarded to the inventory object by
`GLPI::Agent::Task::Inventory` (`legacy/lib/GLPI/Agent/Task/Inventory.pm:140`,
`Inventory.pm:223-241`, used at `Task/Inventory.pm:454`).

While `$remote` is set, the Tools API redirects (all in
`legacy/lib/GLPI/Agent/Tools.pm`):

| Tools function | Remote method |
|---|---|
| `OSNAME` (`Tools.pm:84-87`) | `OSName` |
| `Glob` (`Tools.pm:93-104`) | `remoteGlob` |
| `has_folder` (`Tools.pm:106-110`) | `remoteTestFolder` |
| `has_file` (`Tools.pm:112-115`) | `remoteTestFile` |
| readable (`Tools.pm:118-121`) | `remoteTestFile($f, 'r')` |
| `has_link` (`Tools.pm:124-127`) | `remoteTestLink` |
| `FileStat` (`Tools.pm:130-134`) | `remoteFileStat` (wrapped in `File::stat::populate`) |
| `ReadLink` (`Tools.pm:137-140`) | `remoteReadLink` |
| `GetNextUser` (`Tools.pm:142-145`) | `remoteGetNextUser` |
| `getFileHandle` (`Tools.pm:452-461`, unless `local`) | `getRemoteFileHandle` |
| `canRun` (`Tools.pm:599`) | `remoteCanRun` |

Direct readers of `$GLPI::Agent::Tools::remote` in other areas:
`Tools/Hostname.pm:35,97,102`; `Task/Inventory/Generic/Timezone.pm:33`
(`remoteTimeZone`); `Task/Inventory/Generic/Printers.pm:26,32,38,75`
(`mode('perl')`, `remotePerlModule`, `remoteGetPrinters`);
`Tools/Win32.pm:113-116` (`getWMIObjects`) and `Tools/Win32.pm:242-243`
(`getRemoteRegistryValue`); `Tools/Win32/Bluetooth.pm:17` (skipped when
remote); `Tools/Linux.pm:617`.

The snmp-core area also constructs objects from this one:
`GLPI::Agent::Task::NetDiscovery.pm:1045-1056` builds
`Remote` objects for probed hosts with an `http://` URL
(`NetDiscovery.pm:1048`).

## glpi-remote CLI (legacy/bin/glpi-remote)

Options (`glpi-remote:38-71`): `-U` user-agent (default
`GLPI-Remote/1.0`, `glpi-remote:33-36`), `-t` timeout (default 10),
`-p` port list (default `22,5985,5986`, `glpi-remote:585`), `-i`
inventory, `--target/--server/--local`, `-T` threads, `-u/-P` credentials,
`-X` show-passwords, `-c` credentials file, `-b` baseurl, `-K` token,
`-d` output directory, `-I` request id, `--no-compression`, `-A` add,
`--ssh`, `--ssl`, `--ca-cert-file/-dir`, `--ssl-cert-file/-key-file/
-fingerprint`, `--stricthostkeychecking` (default accept-new),
`--no-ssl-check`, `--no-check`, `--no-header`, `--vardir`.

Command dispatch (`glpi-remote:82-107`): `agent`, `list`, `help`, `add`,
`del`/`delete`, and `scan` — `scan` is a stub that dies "TODO"
(`glpi-remote:97,122-124`) even though the POD documents a full
IP-range scan feature (`glpi-remote:629,652-656,860`).

- `list [targets]` (`glpi-remote:126-172`): tables of targets (id, type,
  url/path, maxdelay, next run) or of stored remotes (index, deviceid,
  `safe_url`, target, expiration — `glpi-remote:149-170`).
- `add` (`glpi-remote:174-270`): picks target storage(s) (default: the
  single `server` target, `glpi-remote:181-185`); per URL it builds a
  `Remote` (`glpi-remote:217-223`, filtering on `supported()`), runs
  `prepare` and `checking_error` unless `--no-check`
  (`glpi-remote:225-237`), optionally sets the `StrictHostKeyChecking` ssh
  option (`glpi-remote:228-229`), then de-duplicates by deviceid or — for
  winrm — by canonical `winrm_url()` (`glpi-remote:240-259`) and saves the
  `remotes` storage under `umask 0007` (`glpi-remote:215,260-261`).
- `delete` (`glpi-remote:272-301`): by list index or deviceid; removes the
  storage entry entirely when it becomes empty (`glpi-remote:293-297`).
- `get_remotes` / `get_targets` (`glpi-remote:303-390`): walk every
  target's storage `restore(name => 'remotes')`.
- `agent` (`glpi-remote:391-561`): pulls an inventory from a *running*
  agent's embedded HTTP interface (default port 62354, path `/inventory`,
  `glpi-remote:440-442`): `GET <url>/session` with an `X-Request-ID`
  header, read the `X-Auth-Nonce` response header, compute
  `base64(SHA-256(nonce . "++" . token))` as the `X-Auth-Payload` header
  (`glpi-remote:468-478`), then `GET <url>/get` with
  `Accept: application/xml[, application/x-compress-zlib[,
  application/x-compress-gzip]]` (`glpi-remote:481-489`); zlib is
  decompressed in-process, gzip via external `zcat`
  (`glpi-remote:511-534`); the deviceid is extracted from
  `REQUEST/DEVICEID` in the XML and the result written to
  `<dir>/<deviceid>.xml` or stdout (`glpi-remote:536-559`). This client is
  part of the compatibility contract for the embedded HTTP interface.
- `_id` (`glpi-remote:564-570`): 8-hex-digit request id from two
  `gettimeofday` digests (SHA-1).

## Configuration keys

| Key | Default | Where |
|---|---|---|
| `remote` | `undef` (comma-separated remote URLs) | `Config.pm:53`, read at `RemoteInventory.pm:27`, `Remotes.pm:22-63` |
| `remote-scheduling` | `0` | `Config.pm:54`, read at `Remotes.pm:118-120` |
| `remote-workers` | `1` | `Config.pm:55`, read at `RemoteInventory.pm:77-88` |
| `backend-collect-timeout` | `180` | `Config.pm:18`, read at `Remote.pm:213` |
| `show-passwords` | no default in `Config.pm` | read at `Remote.pm:249`; CLI flag `-X` (`glpi-remote:51`) |

## External commands and CPAN modules

External commands invoked by this area (with citations):

- `ssh` (`Ssh.pm:19-29`), `sh -c` glob loop (`Ssh.pm:393-405`),
  `stat -t` (`Ssh.pm:520-572`), `readlink` (`Ssh.pm:573-578`),
  `date +"%Z ; %z"` and the config-file time-zone probes
  (`Ssh.pm:596-661`), `id -u` (`Ssh.pm:222-270`), remote `perl -M…`
  (`Ssh.pm:662-679`), `zcat` (`glpi-remote:527`).
- Windows: `reg add/load/unload`, `where /q`, `dir /b`, `if exist`, `type`,
  `powershell -NonInteractive -ExecutionPolicy Unrestricted`
  (`Winrm.pm:235,247,292-304,319,499,514`; `remoteCanRun` at
  `Winrm.pm:129-144`).

CPAN modules relied on (usage sites): `URI` (`Remote.pm:39`), `Net::SSH2`
(`Ssh.pm:82,119,180`), `Parallel::ForkManager` (`RemoteInventory.pm:77-88`),
`UNIVERSAL::require` (`Remote.pm:49-56`), `Socket`
`getaddrinfo`/`getnameinfo` (`Remote.pm:178-180`), `File::stat`
(`Tools.pm:134`, cross-area), `Encode`/`MIME::Base64` for the PowerShell
`-encodedCommand` (`Winrm.pm:298`), `LWP::UserAgent`/`HTTP::Request`/
`Digest::SHA`/`Compress::Zlib`/`File::Temp`/`File::Which`/`File::Find`/
`Getopt::Long`/`Pod::Usage`/`Time::HiRes` in `glpi-remote`
(`glpi-remote:12-18,33-36,418-423,471-474,515,521-522,565-569`).

## Storage format and compatibility contract

- The per-target `remotes` storage file: deviceid → `{deviceid, url,
  protocol, expiration}` (`Remote.pm:224-238`), saved as `remotes.dump`
  under the target's vardir (test expectation:
  `$vardir/__LOCAL__/remotes.dump`, `remoteinventory.t:135`), written with
  `umask 0007` (`Remotes.pm:157-159`, `glpi-remote:215`). The URL keeps
  credentials; `safe_url` only masks them for display (`Remote.pm:246-258`).
- Deviceid format `hostname-YYYY-MM-DD-HH-MM-SS`
  (`Remote.pm:187-190`) and remote-side persistence: `.glpi-agent-deviceid`
  on SSH hosts (`Ssh.pm:240-267`), registry
  `HKLM\Software\GLPI-Agent\Remote\deviceid` on WinRM hosts
  (`Winrm.pm:73-103,312-324`).
- `LANG=C` prefixing of remote Unix commands (`Ssh.pm:19-29`), stderr
  suppression on Windows (`"$cmd 2>nul"`, `Winrm.pm:105-127`).
- Time-zone result shape `{NAME, OFFSET}` with `+NNNN` / `±HH:MM` offsets
  (`Ssh.pm:596-661`, `Winrm.pm:270-290`).
- Embedded HTTP protocol consumed by `glpi-remote agent` (port 62354,
  `/session` + `X-Request-ID` + `X-Auth-Nonce`, `X-Auth-Payload` =
  base64 SHA-256 of `nonce++token`, `/get`, `application/xml` plus
  zlib/gzip content types) — see `glpi-remote:440-534`.
- Scheduler semantics: expiration-driven `next()`, +3600 s retry backoff up
  to the target `maxdelay` (`Remotes.pm:101-142`), maintenance event every
  3600 s (`RemoteInventory.pm:161-171`), remote state files expired after
  30 days (`Inventory.pm:821-822`, cross-area).

## Tests

- `legacy/t/tasks/remoteinventory.t` (run via
  `scripts/legacy-test.sh legacy/t/tasks/remoteinventory.t`): mocks
  `Task::Inventory::run`, `Remotes::store` (a counter) and
  `Ssh::checking_error` (`remoteinventory.t:50-59`). Four cases
  (`remoteinventory.t:61-94`): no target → task disabled, 0 runs; one remote
  in config → enabled, 1 run; 4 remotes → 4 runs; 20 remotes with
  `remote-workers=5` → 20 runs (exercises the `Parallel::ForkManager`
  path). Final assertion: no `remotes.dump` is created for a local target
  (`remoteinventory.t:134-136`).
- There are no dedicated tests for Ssh.pm, Winrm.pm or `glpi-remote` in the
  area; behaviour of those is pinned only by the real-protocol contract
  above.

## Rust / C++ assessment

Rust for the whole area; no C++ component is justified here — no
platform/vendor C++-only API is involved, and every capability has a Rust
path:

- **Forking → threads.** `Parallel::ForkManager`
  (`RemoteInventory.pm:77-88`) becomes a bounded worker pool (std threads or
  `tokio`). The 60-worker MSWin32 cap is a Windows-per-fork-process artifact
  and does not transfer. Critically, the Perl design threads a *package
  global* (`$GLPI::Agent::Tools::remote`, `Tools.pm:72`) through
  `setRemoteForTools`/`resetRemoteForTools`; the Rust port must not reproduce
  a process-global — the remote handle should be an explicit `Arc<dyn
  RemoteOps>` (or equivalent trait object) passed into the collectors, with
  the local implementation as the default. This is the single biggest
  structural change for the inventory area and must be coordinated in the
  plan.
- **SSH.** `Net::SSH2` (libssh2) + SFTP + `ssh` binary fallback → Rust
  candidates: the `russh` crate (pure-Rust SSH client) or bindings to
  libssh2 (`libssh2-sys` / `libssh2` crates). Both must provide: password and
  multiple-private-key authentication from `~/.ssh/*`
  (`Ssh.pm:148-174`), exec with a connect timeout (`Ssh.pm:19-29,101-113`),
  and SFTP open/stat with `SSH_FX_*` error mapping (`Ssh.pm:281-303`).
  Crate maturity and feature coverage could not be verified offline — see
  Open questions. The `ssh` binary fallback and the
  `StrictHostKeyChecking` STRICT/TOFU/ASK/ADVISORY semantics
  (`Ssh.pm:101-113`) should be preserved.
- **WinRM.** No C++ WinRM SDK is needed: the legacy already speaks raw
  WS-Management SOAP (`WsMan.pm`, esx area) over HTTPS, so the plan should
  port `WsMan.pm` once (shared with the esx area) and make `Winrm.pm` a
  thin adapter over it — `runmethod` for `StdRegProv` registry access
  (`Winrm.pm:344-467`), `enumerate` for WMI (`Winrm.pm:469-483`), `shell`
  for command/file access (`Winrm.pm:105-127`). HTTPS + SOAP over Rust
  (`reqwest` + an XML crate) is straightforward.
- **glpi-remote.** Plain HTTP client against port 62354 — `reqwest` with the
  exact header/nonce/payload scheme (`glpi-remote:440-534`); gzip via the
  `flate2` crate instead of shelling out to `zcat`.
- **Persistence.** The `remotes` storage keeps its shape, key name and
  `umask 0007` (`Remotes.pm:144-160`); deviceid format and remote-side
  persistence (`.glpi-agent-deviceid`, registry key) stay byte-identical.

## Open questions

1. `supported()` — `glpi-remote` calls `$remote->supported()`
   (`glpi-remote:222,325`) but no `sub supported` exists in `Remote.pm`
   (method list at `Remote.pm:20-291`). Is it generated, inherited, or
   autoloaded? Needed before porting the CLI de-duplication logic.
2. `remoteGetNextUser` in `Ssh.pm:579-595` reads `/etc/passwd` through the
   *local* `getAllLines` helper rather than the remote. Is that intended
   (e.g. only ever called locally) or a latent bug? Affects parity scope.
3. `NetDiscovery` builds `Remote` objects from `http://` URLs
   (`NetDiscovery.pm:1045-1056`). No `Remote::Http` subclass was found in
   this area — does the dispatch silently fail via the `$EVAL_ERROR`
   branch (`Remote.pm:52-56`), or does the snmp-core area provide one?
   Determines whether an `http` scheme handler is in scope for the port.
4. SSH crate choice: `russh` vs libssh2 bindings — maintenance status,
   private-key type coverage (RSA/ECDSA/ED25519) and SFTP `SSH_FX_*` error
   fidelity could not be confirmed offline. Plan must verify before
   committing.
5. `perl` mode (`Ssh.pm:15`, `remotePerlModule` `Ssh.pm:662-679`,
   `remoteGetPrinters` `Ssh.pm:680-714`): should the port keep the ability
   to run remote Perl (`Net::CUPS`) as a printer-collection backend, or can
   the plan drop it as a legacy bridge (changing what remote Linux printers
   are collected)? Compatibility-contract decision.
6. `glpi-remote scan` is a documented-but-unimplemented stub
   (`glpi-remote:97,122-124` vs POD `glpi-remote:629,652-656,860`). Port it
   as a stub (drop-in parity) or implement the scan described in the POD?
7. `Winrm.pm:64` defines a `timeout` override whose body was not examined;
   assumed to mirror the base-class default (`Remote.pm:208-213`). Confirm
   when porting.
8. `worker` accessor in `Remote.pm:148` — purpose (presumably a worker id
   for logging) unverified; low risk, confirm when porting.
