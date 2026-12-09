# Survey: `inventory-generic` – Generic inventory framework and modules

Status: surveyed (planning phase). Language recommendation: **Rust** (no C++ candidate found).

The area is the inventory framework itself: the `Inventory.pm` orchestrator that
discovers, gates, orders and runs inventory modules, plus the `Generic/` tree of
platform-neutral modules (67 files, ~7,750 lines) that feed the inventory JSON/XML
sent to GLPI. It is the largest single area of the port (9,370 lines with the
framework files) and its module-discovery machinery is the load-bearing structure
every other inventory area (`AIX/`, `BSD/`, `HPUX/`, `Solaris/`, `Linux/`,
`Win32/`, `MacOS/`, `Virtualization/`) plugs into.

## 1. What the area does

Two distinct roles:

1. **Framework** – discovers all `GLPI::Agent::Task::Inventory::*` modules on
   `@INC`, evaluates each module's `isEnabled` gate, resolves ordering
   dependencies, runs the enabled modules, and collects their results into the
   inventory object. Also owns the submission path (partial vs full inventory,
   server events).
2. **Generic modules** – inventory of hardware (DMI/IPMI), OS facts, networks,
   drives, storage, monitors (EDID), users, processes, printers, USB, remote
   management agents, six database families, and the virtualization/container
   detection module.

Framework files:

| File | Lines | Role |
|---|---|---|
| `legacy/lib/GLPI/Agent/Task/Inventory.pm` | 640 | Orchestrator: enable gate, module discovery, ordering, run loop, submission. |
| `legacy/lib/GLPI/Agent/Task/Inventory/Module.pm` | 82 | Base class: `$runAfter`, `$runAfterIfEnabled`, `$runMeIfTheseChecksFailed` (`Module.pm:6-8`), `category` constant (default `""`, `Module.pm:10`), `isEnabled`/`doInventory` stubs (`Module.pm:12`, `:16`). |
| `legacy/lib/GLPI/Agent/Task/Inventory/Generic.pm` | 14 | Parent stub for the whole `Generic/` tree: `isEnabled` = 1 (`Generic.pm:8`), empty `doInventory` (`Generic.pm:12`). |
| `legacy/lib/GLPI/Agent/Task/Inventory/Version.pm` | 8 | Task version constant `1.28` (`Version.pm:6`). |
| `legacy/lib/GLPI/Agent/Task/Inventory/Provider.pm` | 91 | Category `provider` (`Provider.pm:16`): detects the package provider from the install path; needs `$PROGRAM` (`Provider.pm:19`). |
| `legacy/lib/GLPI/Agent/Task/Inventory/AccessLog.pm` | 28 | Category `accesslog` (`AccessLog.pm:10`): last-login info. |
| `legacy/lib/GLPI/Agent/Task/Inventory/Vmsystem.pm` | 402 | No category – deliberately excluded from partial-inventory categories (`Vmsystem.pm:14`); sets `VMSYSTEM` and, for VMs/containers, rewrites `HARDWARE`/`BIOS` UUIDs. |

Generic modules (67 files, grouped; line counts from `wc -l`):

| Family | Files (lines) | Category |
|---|---|---|
| DMI | `Generic/Dmidecode.pm` (30) + `Dmidecode/{Bios,Hardware,Memory,Battery,Psu,Slots,Ports}.pm` (83/44/175/104/… , 8 files) | `bios`, `hardware`, `memory`, `battery`, `psu`, `slot`, `port` |
| IPMI | `Ipmi.pm` (28) + `Ipmi/{Fru,Lan}.pm` + `Fru/{Controllers,Memory,Psu}.pm` | `controller`, `memory`, `psu`, `network` |
| Databases | `Databases.pm` (124) + `Databases/{Oracle,PostgreSQL,DB2,MongoDB,MSSQL,MySQL}.pm` (525/335/388/278/266/218) | `database` |
| Monitors | `Screen.pm` (394) | `monitor` |
| Users | `Users.pm` (286) | `user` |
| Softwares | `Softwares.pm` (14) + 9 package managers: `RPM`, `Deb`, `Pacman`, `Flatpak`, `Snap`, `Gentoo`, `Nix`, `Slackware`, `APK` | `software` |
| Remote mgmt | `Remote_Mgmt.pm` (14) + 11 modules: `AnyDesk`, `DWService` (212), `LiteManager`, `MeshCentral`, `RMS`, `RuDesktop`, `RustDesk`, `SimpleHelp`, `SupRemo`, `TacticalRMM` (128), `TeamViewer` (148) | `remote_mgmt` |
| OS facts | `OS.pm` (39), `SSH.pm`, `Timezone.pm`, `Arch.pm`, `Hostname.pm`, `Domains.pm`, `Environment.pm`, `Rudder.pm` (156) | `os`, `remote_mgmt`, `rudder` |
| Hardware lists | `PCI.pm` + `PCI/{Videos,Videos/Nvidia,Modems,Controllers,Sounds}.pm`, `Batteries.pm` + `Batteries/{SysClass,Upower,Acpiconf}.pm`, `Firewall.pm` + `Firewall/{Systemd,Ufw}.pm`, `Networks.pm` + `Networks/iLO.pm` | `video`, `modem`, `controller`, `sound`, `battery`, `firewall`, `network` |
| Drives / storage | `Drives.pm` + `Drives/ASM.pm`; `Storages.pm` + `Storages/{3ware,HpWithSmartctl,HP}.pm` (176/…/… ) | `drive`, `storage` |
| Misc | `Processes.pm`, `Printers.pm`, `USB.pm` | `process`, `printer`, `usb` |

## 2. The framework: module discovery, ordering, run loop

### 2.1 Module discovery and two-pass enablement (`Inventory.pm:383-505`)

`_initModulesList` discovers modules by scanning `@INC` for files under
`GLPI/Agent/Task/Inventory/`, deriving each module's package name from its path.
Key semantics, verified in the source:

- **Abort support**: `$SIG{TERM}` sets `$self->{aborted} = 1`
  (`Inventory.pm:393`), checked in every loop.
- **Parent derivation**: the parent module is the package name with the last
  `::` component removed, but only when the module has more than five name
  components (`Inventory.pm:400-402`) – so `GLPI::Agent::Task::Inventory::Generic::X`
  has parent `...::Generic`, while top-level modules like `Vmsystem` have none.
- **Non-modules are disabled**: `Version` and `Module` packages are found by the
  same scan and explicitly disabled (`Inventory.pm:406-409`).
- **Parent gating**: a module is skipped if its parent was not allowed
  (`Inventory.pm:411-412`). This is how the Dmidecode family works as a unit:
  the parent `Generic::Dmidecode` gate (`Dmidecode.pm:14-26`) vetoes all seven
  children whose own `isEnabled` returns 1 (e.g. `Dmidecode/Bios.pm:13-15`,
  `Dmidecode/Hardware.pm:13-15`). The same pattern is used by the parent stubs
  `Drives.pm`, `Storages.pm`, `Batteries.pm`, `Softwares.pm`, `Firewall.pm`,
  `Remote_Mgmt.pm`, `Networks.pm` (all `isEnabled` = 1, empty `doInventory`).
- **Two passes**: pass 1 records enabled/disabled for every module; pass 2
  resolves the fallback modules (`$runMeIfTheseChecksFailed`) – a fallback is
  only enabled when all the modules it substitutes for were disabled. Fallbacks
  used in this area: `Firewall/Systemd.pm:11` (fallback if `Firewall::Ufw`
  fails) and `Storages/HP.pm:11` (fallback if `Storages::HpWithSmartctl` fails).

### 2.2 Ordering dependencies (`Module.pm:6-8`)

- `$runAfter` – hard ordering: the module runs after the listed modules.
- `$runAfterIfEnabled` – soft: ordering only if the listed module is enabled.
  Used by `Vmsystem.pm:17-33+` to run after every platform module that can set
  BIOS or HARDWARE (AIX/BSD/Dmidecode/HPUX/Linux modules – those live in other
  survey areas; Vmsystem only sets the `VMSYSTEM` field and rewrites the UUID).
  Also used by the battery/IPMI children: `Ipmi/Fru/Memory.pm:14`,
  `Ipmi/Fru/Psu.pm:15`, `Batteries/SysClass.pm:12`, `Batteries/Upower.pm:12`,
  `Batteries/Acpiconf.pm:12`, `Dmidecode/Memory.pm:15`.
- `$runMeIfTheseChecksFailed` – see 2.1.

### 2.3 The run loop and result collection (`Inventory.pm:507-629`)

`_runModule` (recursive, with cycle detection), `_feedInventory`
(`Inventory.pm:561-588`) applies each module's results to the inventory object,
and `_injectContent` (`Inventory.pm:590-629`) handles `_inject` content from
modules. Submission (`submit`, `Inventory.pm:263-348`) splits into partial
inventory (only the categories present in `getCategories`, `Inventory.pm:350-381`)
and full inventory, and `setupEvent` (`Inventory.pm:201-261`) prepares the
server message. The orchestrator's own enable gate is `Inventory.pm:24-106`.

### 2.4 The module contract

Each module package provides:

- `category` constant (`Module.pm:10`) – inventory section key; `""` means the
  module is mandatory and not part of a selectable category (Vmsystem,
  Provider, AccessLog – `AccessLog.pm:10`, `Provider.pm:16`).
- `isEnabled(%params)` – pure-environment gate returning 0/1; receives
  `remote`, `config`, `logger`, `format`, `datadir` etc.
- `doInventory(%params)` – does the work, writing into the inventory object via
  `setBios`, `setHardware`, `setOperatingSystem`, `addEntry(section => …)`, etc.

## 3. Module gates (`isEnabled` per module)

Verified gates (all `canRun`/`canRead` from `GLPI::Agent::Tools::Generic`):

| Module | Gate |
|---|---|
| `Dmidecode.pm:14-25` | 0 on `MSWin32` with `remote`; 0 on Win2003 (`Win32::GetOSName`, `Dmidecode.pm:21-22`); else `canRun('dmidecode') && getDmidecodeInfos()`. |
| `Ipmi.pm:10-12` / `Ipmi/Fru.pm:10-12` | `canRun('ipmitool')`. |
| `PCI.pm:10-12` | `canRun('lspci')`. |
| `USB.pm:13-15` | `canRun('lsusb')`. |
| `Processes.pm:13-17` | `canRun('ps')`, not `MSWin32`. |
| `Users.pm:17-25` | `canRun('who') || canRun('last') || canRead('/etc/passwd')`. |
| `SSH.pm:14-26` | `canRun('ssh-keyscan')` plus an `sshd_config` path probe per OS. |
| `Domains.pm:13-15` | `canRead('/etc/resolv.conf')`. |
| `Drives/ASM.pm:11-14` | `pgrep asm_pmon`. |
| `Storages/HpWithSmartctl.pm:15-20` | `canRun('hpacucli') && canRun('smartctl')` and a `vpd_pg80` glob. |
| `Printers.pm:15-27` | skip `darwin`/`MSWin32`; remote only via `Net::CUPS` (CPAN). |
| `Arch.pm:12-13` | `canRun('arch')`. |
| `OS.pm:16-18` | always 1. |
| `Screen.pm:20-22`, `Ipmi/Lan.pm:28-30` | always 1 (Screen does its per-OS detection in `doInventory`). |
| `Databases.pm:15-20` | 0 when `remote`, else 1 – "Database inventory can be done remotely by using appropriate credentials" (`Databases.pm:18`); the remote credential path still runs per-DB below. |
| DB children | `psql` (PostgreSQL.pm:16-17), `mysql` (MySQL.pm:13-14), `sqlcmd` or `/opt/mssql-tools/bin/sqlcmd` (MSSQL.pm:15-17), `mongo` or `mongosh` (MongoDB.pm:19-20), `db2ls` (DB2.pm:15-17), `sqlplus` on PATH, or a `<ORACLE_HOME>/[bin/]sqlplus` found via `_oracleHome` (Oracle.pm:17-23, home discovery at Oracle.pm:25+ from `/etc/oraInst.loc`). |
| `Rudder.pm:14-20` | reads a per-OS uuid file path (`getUuidFile`, cross-area tool). |
| `Remote_Mgmt/*` | per-tool probes (package files, `teamviewer` command, etc. – see §5). |

## 4. Behaviour of the main module families

### 4.1 Dmidecode family

`Dmidecode.pm:25` calls `getDmidecodeInfos()` (from
`GLPI::Agent::Tools::Generic`, cross-area), which runs `dmidecode` once and
caches a hash keyed by DMI type number. Children read slices of that cache:
`Dmidecode/Bios.pm:28-41` reads types 0 (BIOS), 1 (System), 2 (Baseboard),
3 (Chassis) and writes `BMANUFACTURER`, `BDATE`, `BVERSION`, `ASSETTAG` via
`setBios`; `Dmidecode/Hardware.pm:28-41` reads types 1 and 3 and writes
`UUID` and `CHASSIS_TYPE` via `setHardware`. `Memory.pm` (175 lines) parses
type 17 DIMMs into a `MEMORIES` entry list; `Battery.pm`, `Psu.pm`, `Slots.pm`,
`Ports.pm` follow the same read-slice-write-entry pattern. **Port note:** the
"run dmidecode once, share the parsed output" caching behaviour must be
preserved – children must not re-run the binary.

### 4.2 Vmsystem (`Vmsystem.pm:91-212`)

Runs after all BIOS/HARDWARE-capable modules (`$runAfterIfEnabled`,
`Vmsystem.pm:17-33+`). `_getType` (`Vmsystem.pm:214+`) classifies the
environment: container probes first (BSD jail via
`/sbin/sysctl -n security.jail.jailed`, `Vmsystem.pm:220-226`; systemd
containers via `/proc/1/environ`, `Vmsystem.pm:229-231`), then host
fingerprinting: `_assemblePatterns` (`Vmsystem.pm:386`) / `_matchPatterns`
(`Vmsystem.pm:393`) match BIOS fields (SMANUFACTURER `:272`, SMODEL `:273`,
BMANUFACTURER `:280`, BVERSION `:291`, MMODEL `:295`, VERSION `:299`,
BIOSSERIAL `:304`) against a table of known hypervisors. `doInventory`
(`Vmsystem.pm:95-212`) then:

- Xen + missing SMANUFACTURER → synthesises BIOS fields (`:104-113`);
- VMs: composes `UUID = hostID-guestID` from hardware UUID + a guest id
  (`:114-119`);
- containers: `UUID = containerid`, clears BIOS `SSN` (`:139-140`);
- LXC / any unidentifed VM without a UUID: falls back to
  `getVirtualUUID($machineid, $hostname)` from `/etc/machine-id`
  (`Vmsystem.pm:188-200`, `GLPI::Agent::Tools::UUID`, cross-area);
- VirtualBox: sets BIOS `SSN = lc(UUID)` if empty (`:202-207`);
- always sets `HARDWARE.VMSYSTEM = $type` (`:209-211`).

### 4.3 Databases family

`Databases.pm` (124 lines) is the shared base: category `database`, and
`_credentials` (`Databases.pm:38-124`) fetches connection credentials from the
GLPI server in remote mode: it filters the inventory params by
`params_id` + `use` + `category eq 'database'`, then sends a
`GLPI::Agent::Protocol::GetParams` message per
`_glpi_url` (`Databases.pm:38-52`) and collects the `credentials` arrays from
the answers (`:53-61`). Each DB module:

- enumerates local instances (Oracle.pm: `sqlplus` with
  `ORACLE_HOME` discovery via `/etc/oraInst.loc`; DB2.pm: `db2ls` /
  `db2ilist`; MySQL.pm: server listing SQL; PostgreSQL.pm: `psql` +
  `pg_hba`-aware handling, optional `sudo` at `PostgreSQL.pm:95`);
- runs a version/version-number SQL per instance via a `_runSql`/`_runJs`
  helper (Oracle.pm's `_runSql` handles `ORA-`/`SP2-` error prefixes;
  PostgreSQL.pm:221, MySQL.pm:137, MSSQL.pm:172, MongoDB.pm:178);
- records `DatabaseService` entries (cross-area inventory data-model class)
  with size/update date where available, and `_resetEnv` between instances
  (Oracle.pm) so each instance gets clean environment variables.
- Credentials file support per DB: `_psqlPgpassFile` (PostgreSQL.pm:295),
  `_mysqlOptionsFile` (MySQL.pm:184), `_mssqlOptions` (MSSQL.pm:237),
  `_mongoRcFile` (MongoDB.pm:251); sanitized hostnames for socket connections
  (`PostgreSQL.pm:281`, `MSSQL.pm:223`).

**Port note:** this is the only family where the agent executes arbitrary
SQL/JS against live databases as an unprivileged user and must keep quoting/
sanitising behaviour byte-compatible (`uri_escape_utf8` in
`MongoDB.pm:138` is a live-injection-adjacent detail).

### 4.4 Screen / monitors (`Screen.pm`)

`isEnabled` = 1; all OS-specific logic is in `doInventory`
(`Screen.pm:24-41`), which collects screens from `_getScreens`
(`Screen.pm:336`) and adds them as `MONITORS` entries (`:35-40`). The
per-OS sources: `_getScreensFromWindows` (`:77`, WMI
`Win32_DesktopMonitor`), `_getScreensFromUnix` (`:177`, trying
`monitor-get-edid-using-vbe` `:230`, `monitor-get-edid` `:244`, `get-edid`
`:258`), `_getScreensFromMacOS` (`:279`). Raw EDID bytes are decoded by
`_getEdidInfo` (`:43-74`) using the CPAN module `Parse::EDID`
(`Screen.pm:46-55`) and the cross-area helper
`GLPI::Agent::Tools::Screen` (`Screen.pm:62-72`) which produces `CAPTION`,
`DESCRIPTION` (week/year manufacture), `MANUFACTURER`, `SERIAL`, `ALTSERIAL`.
`Screen.pm` (394 lines) and `Tools/Screen.pm` (in the tools area) contain the
EDID→fields mapping; fixtures for EDID bytes live under
`legacy/resources/generic/edid/`.

### 4.5 Users (`Users.pm`)

`doInventory` (`:27-71`) records logged-in and last users; helpers:
`_getLocalUsers` (`:72`, `/etc/passwd`), `_getLocalGroups` (`:102`),
`_getLoggedUsers` (`:131`, preferring `loginctl` when present, `:138`),
`_legacyGetLoggedUsers` (`:227`, `who`/`last` parsing), `_getLastUser`
(`:248`).

### 4.6 Softwares family

Parent `Softwares.pm` (14 lines, category `software`, `isEnabled` = 1). Nine
package-manager children, each gated on its tool: `rpm`
(Softwares/RPM.pm:12-14) is representative; `Snap.pm:13-21` shows the richer
gating – skip on AIX (out of scope), require `snap`, and additionally
cross-check `snapd` is active via `pgrep -g 1 -x systemd` +
`systemctl is-active snapd` (note the `canRun('systemcl')` typo at
`Snap.pm:19` – the intended command `systemctl` is never
re-validated, a latent behaviour to preserve or pin as a bug). Each child
produces `SOFTWARS` entries from `runCommand` output parsing.
`Flatpak.pm` (124) and `Snap.pm` (165) are the largest.

### 4.7 Remote management family

Parent `Remote_Mgmt.pm` (14 lines, category `remote_mgmt`). Eleven modules
(AnyDesk, DWService 212, LiteManager, MeshCentral, RMS, RuDesktop, RustDesk,
SimpleHelp, SupRemo, TacticalRMM 128, TeamViewer 148), each detecting the
vendor agent via a mix of installed binaries (e.g. `teamviewer`, `supremo`),
OS-specific file/registry probes and, where possible, a version sub-command.
Representative gate: `TeamViewer.pm:12-20` – on MSWin32 it reads the
TeamViewer registry key in two possible locations via
`GLPI::Agent::Tools::Win32` (cross-area Windows tooling); each module writes
`NAME`/`VERSION`-style entries to `REMOTE_MGMT`.
(DWService also has a dedicated fixture set, `legacy/resources/generic/dwservice/`.)

### 4.8 Smaller single-file modules

- `OS.pm:20-39` – `setOperatingSystem` with `KERNEL_NAME`, `FQDN`,
  `DNS_DOMAIN`; remote mode uses `getRemoteFqdn`/`getRemoteHostdomain`,
  local uses `hostfqdn()`/`hostdomain()` (`OS.pm:25-37`).
- `Timezone.pm:24` – per-OS timezone; Windows path via `tzutil`
  (`Timezone.pm:75`); otherwise the CPAN `DateTime::TimeZone` stack.
- `Arch.pm:16` – `arch` command.
- `Ipmi/Lan.pm:28-30` – always enabled; parses `ipmitool lan print` into
  `NETWORKS` entries (fixture `legacy/resources/generic/ipmitool_lan_print/`).
- `Networks/iLO.pm:13` – `$runAfterIfEnabled` on `Ipmi::Lan` (ordering into
  another family – a cross-boundary dependency).
- `Rudder.pm:22-40` – Rudder agent UUID from `getUuidFile()` plus agent
  process detection via `pgrep`; hostname via `hostname --fqdn`.

## 5. Cross-area boundaries

Things this area calls that are owned by other survey areas (name + location;
not re-surveyed here):

- `GLPI::Agent::Tools::Generic` – `canRun`, `canRead`, `getFirstLine`,
  `getAllLines`, `runCommand`, `getDmidecodeInfos` (dmidecode execution and
  caching), `has_file`.
- `GLPI::Agent::Tools::UUID` – `getVirtualUUID` (used by `Vmsystem.pm:200`).
- `GLPI::Agent::Tools::Virtualization` – used by `Vmsystem.pm:12`.
- `GLPI::Agent::Tools::Screen` – EDID→monitor-fields mapping
  (`Screen.pm:15,62`).
- `GLPI::Agent::Protocol::GetParams` – credential fetch
  (`Databases.pm:38-52`).
- Inventory data model (setters/entries: `setBios`, `setHardware`,
  `setOperatingSystem`, `addEntry`, `DatabaseService`, `getDeviceId`) –
  inventory data-model area.
- `GLPI::Agent::Inventory` (the inventory object passed as
  `$params{inventory}`) – data-model area.
- Platform module trees `AIX/`, `BSD/`, `HPUX/`, `Solaris/`, `Linux/`,
  `Win32/`, `MacOS/`, `Virtualization/` – their modules plug into this
  framework and are listed in `Vmsystem.pm:17-33+`.
- WMI access for `Screen.pm`'s Windows path and `Dmidecode.pm`'s Win2003
  check (`Win32` module) – Windows tooling area.

External commands and CPAN modules this area shells out to or requires (full
list per `docs/port/inventory/inventory-generic.md`): `dmidecode`,
`ipmitool`, `lspci`, `lsusb`, `ps`, `who`, `last`, `loginctl`, `pgrep`,
`hostname`, `arch`, `tzutil`, `sysctl`, `ssh-keyscan`, `sqlplus`, `psql`,
`mysql`, `sqlcmd`, `mongo`/`mongosh`, `db2ls`/`db2ilist`, `hpacucli`,
`smartctl`, `rpm`, `dpkg`, `pacman`, `flatpak`, `snap`, `xrandr`, `xdpyinfo`,
`equery`, `systemctl`, `ufw`, `dmesg`, `nvidia-settings`, `teamviewer`,
`supremo`, `monitor-get-edid`, `monitor-get-edid-using-vbe`, `get-edid`,
`tw_cli`; CPAN: `Parse::EDID`, `Net::CUPS`, `DateTime::TimeZone*`,
`Win32::Storages::HP`, `Win32` (WMI class `Win32_DesktopMonitor`).

## 6. Rust port design (recommendation)

**Rust.** No C++ candidate: every external interaction is either a CLI tool
(spawn + parse), a flat file read, a socket/SQL round-trip through the vendor
CLI, or WMI (a COM concern handled by the Windows tooling area, not here).
EDID parsing (the one non-trivial binary format) is a pure-data parser –
the natural approach is a Rust crate; no Rust candidate verified yet, so see
Open questions.

Sketch:

1. **Framework crate** (e.g. `glpi-agent-inventory`):
   - A `Module` trait: `category()`, `is_enabled(&ctx)`, `run(&ctx)`; context
     carries `logger`, `config`, `inventory`, `remote`, `datadir`, `format`.
   - Registration: in the Perl code modules are discovered at runtime by
     scanning `@INC`; in Rust the module list should be a static registry
     (one entry per module struct), which preserves ordering/dependency
     semantics without file-system discovery. The two-pass enablement,
     parent gating, `$runAfter`/`$runAfterIfEnabled` ordering,
     `runMeIfTheseChecksFailed` fallbacks and cycle detection map directly to
     a dependency-resolution step over the registry
     (topological sort; the Perl `split('::')` parent rule becomes an
     explicit parent link in the registry).
   - SIGTERM abort (`Inventory.pm:393`) → a `CancellationToken`-style flag
     checked between modules.
   - Per-module "environment gate" helpers: `can_run(cmd)`,
     `can_read(path)` – one shared utility mirroring
     `GLPI::Agent::Tools::Generic`.
2. **dmidecode cache**: a `DmidecodeData` handle fetched once and shared by
   the seven Dmidecode children (matches the Perl `getDmidecodeInfos` caching,
   `Dmidecode.pm:25`).
3. **Databases**: one common `credentials()` implementing the GetParams
   protocol fetch (`Databases.pm:38-124`) plus six DB backends; keep the
   per-DB command-line construction and output parsing as testable pure
   functions (fixtures make this directly testable).
4. **Screen/EDID**: parser + per-OS collectors; keep `MONITORS` entry field
   names byte-compatible (`CAPTION`, `DESCRIPTION`, `MANUFACTURER`, `SERIAL`,
   `ALTSERIAL` – `Screen.pm:64-72`).
5. All inventory section names and entry keys are wire-format and must be
   preserved exactly (compatibility contract).

Effort drivers: the database family (6 modules, ~2,000 lines, lots of
CLI-quirk handling), EDID (`Screen.pm` 394 + tools), the 22 small remote-mgmt
probes (small individually), and Vmsystem's pattern tables.

## 7. Legacy tests

- `legacy/t/tasks/inventory/generic/` – 34 test files:
  `batteries/{acpiconf,upower}.t`,
  `databases/{db2,mongodb,mssql,mysql,oracle,postgresql}.t`,
  `dmidecode/{battery,bios,hardware,memory,ports,psu,slots}.t`,
  `drives/asm.t`, `firewall.t`,
  `ipmi/{fru,fru_controllers,fru_memories,lan}.t`, `networks/ilo.t`,
  `pci/{controllers,modems,sounds,videos}.t`, `pci/videos/nvidia.t`,
  `remote_mgmt/{dwservice,rms,teamviewer}.t`, `screen.t`,
  `storages/{3ware,hp_w_smartctl}.t`, `usb.t`.
- `legacy/t/apps/inventory.t` – app-level test.
- Fixtures: `legacy/resources/generic/` with per-command output directories
  (`arp`, `asmcmd`, `batteries`, `databases`, `df`, `dhcp`, `dmidecode`,
  `dwservice`, `edid`, `hdparm`, `hpacucli`, `ifconfig`, `ipmitool`,
  `ipmitool_lan_print`, `license`, `lspci`, `lsusb`, `mount`, `netstat`,
  `powersupplies`, …).

Note: the inventory doc lists 37 tests for this area; 35 are accounted for
above. See Open questions.

## 8. Open questions

1. The inventory doc counts 37 legacy tests; I find 34 under
   `legacy/t/tasks/inventory/generic/` plus `t/apps/inventory.t` = 35. Where
   are the other two? (Possibly counted from `t/tasks/inventory/` root or
   `t/apps/` – needs a recount before the plan fixes the test budget.)
2. EDID parsing in Rust: which crate or in-house parser? The Perl stack uses
   CPAN `Parse::EDID` (a port of a C EDID parser). No specific Rust crate
   verified – candidates to check with the human (e.g. an `edid`-style crate)
   or reimplement the ~300-line V1 mapping against the
   `legacy/resources/generic/edid/` fixtures.
3. Perl `@INC` module discovery: confirm that no distribution-specific
   modules are expected to be *added* by packagers (which would make a static
   registry insufficient and require a plugin/`dlopen`-like mechanism).
4. Remote-mode behaviour of the database family: is the
   `GetParams` credential fetch (remote) still exercised by the GLPI server
   in current deployments, or is local-only acceptable for the port (the
   compatibility contract says keep it; flagging effort).
5. Resolved: `Win32::Storages::HP` (CPAN, WMI-backed) is pulled in by
   `GLPI::Agent::Tools::Storages::HP` (tools area), used from
   `Generic/Storages/HP.pm:9`; `Storages/HP.pm:14` notes MSWin32 uses the
   dedicated WMI module. In-scope (Windows is in scope) – the Rust port needs
   a WMI query of the equivalent `Win32_*` storage class or an `msstorage`
   CLI; open only for the Windows build of the tools area, not for this
   survey beyond naming it.
6. BSDs/AIX/HP-UX/Solaris are out of scope, but `Vmsystem.pm:17-33+` lists
   modules from those trees in `$runAfterIfEnabled`; those references simply
   disappear in the port (the registry holds no such modules) – confirm this
   is acceptable and that `VMSYSTEM` detection still works for the in-scope
   platforms.
