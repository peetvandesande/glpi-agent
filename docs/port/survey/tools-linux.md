# Survey: `tools-linux` – Linux/Unix helper library

Scope: `legacy/lib/GLPI/Agent/Tools/Linux.pm` (923 lines, code 1–779, POD
780–923) and `legacy/lib/GLPI/Agent/Tools/Unix.pm` (619 lines, code 1–521,
POD 522–619). Both are pure Perl parsing layers over external commands,
`/proc` and `/sys`; no business logic of the inventory itself lives here.
Port target: Rust, both files.

Shared note: `Unix.pm` is also consumed by the macOS areas (in scope) and by
AIX/HP-UX/Solaris/BSD code (out of scope). The solaris/freebsd branches inside
the shared functions (e.g. `getProcesses` at
`legacy/lib/GLPI/Agent/Tools/Unix.pm:251-403`) are dropped; where the branches
are cheap to keep (a couple of regex alternations) they may stay, but no test
coverage is owed to them.

## Cross-cutting: the `root`/`file`/`dump`/`logger` params contract

Every function in both files follows the same call-convention, established by
`GLPI::Agent::Tools::getFirstLine/getAllLines/getFirstMatch`
(`legacy/lib/GLPI/Agent/Tools.pm:523-661`):

- `file` – read this fixture file instead of running the command (tests).
- `root` – prefix every filesystem path; also redirects command capture:
  the output of command `X` with arguments containing `$name` is written to
  `$root/<mangled-name>` (e.g. `$root/fdisk-v`, `$root/fdisk-$name`,
  `$root/lshal`, `$root/udisksctl-$name`, `$root/smartctl-<basename>`).
- `dump` – hash ref; when set and the source file exists, the raw content is
  collected into a tree (e.g. Linux.pm:44-48 for udev db files) so a test run
  can reproduce the fixtures.
- `logger` – errors logged via `GLPI::Agent::Logger` when the command fails.

This must be re-expressed in the port as an explicit abstraction, e.g. a
`DataSource { Path, Command }` parameter on every function (see the
tools-common survey). The Perl implementation of the command-with-root
redirection lives in the `getFirstLine`/`getAllLines`/`getFirstMatch`
helpers in `legacy/lib/GLPI/Agent/Tools.pm` (command dispatch at
Tools.pm:490-511); those belong to the tools-common area and are named here
only.

Remote inventory: when `$GLPI::Agent::Tools::remote` is set
(`legacy/lib/GLPI/Agent/Tools.pm:72`), `OSNAME`, `has_file/folder/link`,
`FileStat`, `ReadLink`, `canRun` and command execution are delegated to the
remote object (`Tools.pm:86-144, 459, 599-600`). Consequences in this area:

- `getInterfacesInfosFromIoctl` refuses to run remotely and returns
  `{ERROR => 'syscall not remotely supported'}` (Linux.pm:613-617).
- `getProcesses` uses `getFirstLine(command => 'which ps')` so the remote
  file handle is used (Unix.pm:252).

Rust equivalent: a trait (e.g. `LocalOrRemote`) injected into these
functions; the ioctl path is compiled out / short-circuited on the remote
side, same as Perl.

---

## Linux.pm, function by function

### `getDevicesFromUdev` (Linux.pm:35-~196)

- Globs `$root/dev/.udev/db/*` (Linux.pm:43).
- Skips entries whose `N:` line (first match `^N:(\S+)`, Linux.pm:49-52) does
  not end with `[hsv]d[a-z]+|sr\d+` (Linux.pm:54).
- Per-device udev properties: `SCSI_COID/SCSI_CHID/SCSI_UNID/SCSI_LUN` from
  `ID_SCSI_COID` etc. (keys `SCSI_COID`, `SCSI_CHID`, `SCSI_UNID`, `SCSI_LUN`),
  `MANUFACTURER` (`ID_VENDOR`), `MODEL` (`ID_MODEL`), `FIRMWARE`
  (`ID_REVISION`), `SERIALNUMBER` (`ID_SERIAL_SHORT`, fallback `ID_SERIAL`),
  `TYPE` (`ID_TYPE`), `DESCRIPTION` = `ID_BUS`. Entries with `TYPE` =
  `cd` are skipped.
- `DISKSIZE` filled by calling `getDeviceCapacity` (Unix.pm, below) when the
  udev entry lacks a size.
- The POD itself notes `/dev/.udev/db` "is not exported anymore with recent
  udev" (Linux.pm:795). Callers still gate on the folder existing:
  `legacy/lib/GLPI/Agent/Task/Inventory/Linux/Storages.pm:42`
  (`has_folder("$root/dev/.udev/db/")`), then overlay udev values onto the
  base devices only for missing keys (Storages.pm:47-56). Keep the function
  and the fallback chain; expect it to be a no-op on modern systems.

### `getCPUsFromProc` (Linux.pm, parses `/proc/cpuinfo`)

- Sections separated by blank lines; each section is `key : value` lines; a
  section is a valid CPU only if it has a `processor` or `cpu` key; keys are
  lowercased. Used by inventory CPU code (see
  `legacy/t/tasks/inventory/linux/cpu.t` for fixture-driven expectations).

### `getDevicesFromHal` (Linux.pm, `lshal`)

- Default command `lshal` (binary `/usr/bin/lshal` per inventory). Splits
  output into blocks on lines starting `udi =` and keeps blocks whose udi
  matches `'/org/freedesktop/Hal/devices/(storage|legacy_floppy|block)'`.
  Each `key = 'value'` line becomes a hash key (uppercased). Dead on modern
  systems; exists only as the third leg of the Storages fallback chain.

### `getDevicesFromProc` (Linux.pm:198-328)

The main storage-device enumerator on modern Linux:

1. Collect candidate names from `$root/sys/block/*` (names matching
   `[shv]d[a-z]+|fd\d`), `$root/sys/block/*/device`, and
   `$root/sys/class/scsi_generic/*` (kept only when its `device/type`
   file contains `0`, i.e. a disk), deduplicated.
2. Multipath filtering: `_filterMultipath` (Linux.pm:361-390) is called when
   `canRun('multipath')` (or a test file is supplied). It parses `multipath -l`
   output into groups matching `^\w+ \(\w+\) dm-\d+ \w+` and member lines
   containing ` (sd[a-z]+) `; per group it drops every member after the
   first, so only the first physical path per multipath set survives.
   Tested directly by `legacy/t/tasks/inventory/linux/multipath.t` via
   fixtures `resources/linux/multipath/multipath{1,2}`.
3. Removable detection: when `canRun('udisksctl')` (or
   `$root/udisksctl` exists as a file), runs `udisksctl info -b /dev/$name`
   (fixture: `$root/udisksctl-$name`) and sets `TYPE => 'removable'` when
   the output contains `HintAuto: true` (Linux.pm:260-322).
4. Per-field values via `_getValueFromSysProc` (Linux.pm:330-359), which
   searches, in order: `/sys/block/$d/<key>`,
   `/sys/block/$d/device/<key>`, `/proc/ide/$d/<key>`,
   `/sys/class/scsi_generic/$d/device/<key>`, taking the first match of
   `/([[:print:]]*[[:alnum:]]+)/`. Fields: MANUFACTURER (`vendor`), MODEL
   (`model`), FIRMWARE (`rev`/`revision`), SERIALNUMBER (`serial`), WWN
   (`wwid`, prefixed: `s/^naa\./wwn-/`), and the sector `size` used for
   `DISKSIZE = size × 512 / 1_000_000` (megabytes, decimal).
5. MANUFACTURER `ATA` ⇒ replaced by `getCanonicalManufacturer($model)`
   (tools-common, `legacy/lib/GLPI/Agent/Tools.pm:202`); DESCRIPTION is set
   to `SATA` for `sd*` names.
6. `DESCRIPTION` otherwise from `_readLinkFromSysFs` (Linux.pm:392-428):
   resolves the symlink chain `device/subsystem` then
   `device/device/subsystem` and reports the bus name from
   `/sys/bus/<name>` (SATA/SCSI special cases included).

### `getInfoFromSmartctl` (Linux.pm:430-517)

- Runs `smartctl -i $device [extra_args]` (fixture
  `$root/smartctl-<basename>`, Linux.pm uses `basename($device)`).
- Parses `key : value` lines, keys lowercased; a per-attribute mapping
  decides which source attribute feeds each output key: `DESCRIPTION`,
  `DISKSIZE` (via `getCanonicalSize`, tools-common
  `legacy/lib/GLPI/Agent/Tools.pm:305`), `FIRMWARE`, `INTERFACE`,
  `MANUFACTURER` (via `getCanonicalManufacturer`), `MODEL`, `SERIALNUMBER`,
  `TYPE`, `WWN` (whitespace stripped).
- Specific source attributes carry regex overrides for the captured group,
  e.g. `'lu wwn device id' => qr/((?:0x)?[[:xdigit:]\h]+)/`.
- Called from Storages.pm as the "other info" pass (Storages.pm:59 ff).

### `getInterfacesFromIfconfig` (Linux.pm:519-605)

- Default command `/sbin/ifconfig -a`; new-interface lines matched by
  `^([\w\d\.:-]+[\w\d]):?\s` (supports `if0:`, `eth0:1` style).
- Captures `MTU:`, `inet a netmask b broadcast c`,
  `ether MAC … ( Ethernet )` (⇒ `TYPE ethernet`; only `Ethernet` is mapped in
  `%types`), `inet6`, plus BSD-style `inet addr:` / `Mask:` /
  `inet6 addr:` / `hwaddr`; `STATUS => 'Up'` on `^\s+UP\s` or
  `flags=.*[<,]UP[>,]`; `Link encap:` noted; a blank line ends a section.
- IPv4 addresses go through `getNetworkMask`/`getSubnetAddress` (tools
  network area, `legacy/lib/GLPI/Agent/Tools/Network.pm:147, 78`).
- Used as a fallback when `ip` is unavailable (Linux Networks.pm).

### `getInterfacesInfosFromIoctl` (Linux.pm:607-651)

- Constants: `SIOCETHTOOL = 0x8946`, `ETHTOOL_GSET = 1`,
  `SPEED_UNKNOWN = 65535`, `SPEED_UNKNOWN_32 = 4294967295` (Linux.pm:8-11;
  POD Linux.pm:879 ff).
- Opens a raw `PF_INET`/`SOCK_DGRAM` socket bound to the interface and
  issues `ioctl(SIOCETHTOOL)` with an `ethtool_cmd` packed as
  `pack("L3SC6L2SC2L3")` (offset: magic, cmd, then fields); link speed is
  `$datas[3] | ($datas[12] << 16)` (32-bit speed). Unknown speed
  (`SPEED_UNKNOWN*`) ⇒ an `ERROR` key instead of `SPEED`.
- Returns `{ERROR => 'syscall not remotely supported'}` under remote
  inventory (Linux.pm:613-617).
- Only caller: `legacy/lib/GLPI/Agent/Task/Inventory/Linux/Networks.pm:188`
  (fallback when reading `/sys/class/net/<if>/speed` fails or speed is
  0/-1), which compares against the same constants at
  Networks.pm:164, 188 ff.
- Rust: `libc::ioctl` on an `AF_INET, SOCK_DGRAM` socket with a
  `#[repr(C)]` `ethtool_cmd` struct; or `nix::sys::socket`. No C++ involved.
  Open question: whether the modern `/sys/class/net/<if>/speed` read is
  kept as the primary source and the ioctl kept only as fallback,
  mirroring Networks.pm.

### `getInterfacesFromIp` (Linux.pm:653-749)

- Default command `ip addr show`. Interface header regex
  `^\d+:\s+(\S+): <([^>]+)>`; `STATUS => 'Up'` when flags contain `UP`;
  `MTU` from the same header.
- `link/… (MACADDR)` line gives the MAC; `inet6 addr/len …` uses
  `getNetworkMaskIPv6`/`getSubnetAddressIPv6`
  (`legacy/lib/GLPI/Agent/Tools/Network.pm:155, 90`);
  `inet addr[/len] … <ifname>` uses `getNetworkMask`/`getSubnetAddress`
  and the alias rule at Linux.pm:714-724: when the trailing `<ifname>`
  differs from the section interface, the address is attributed to that
  alias name (`$iname`).
- Returns a list: one hash per interface (DESCRIPTION/MTU/STATUS/MACADDR)
  plus one hash per address (IPADDRESS/IPMASK/IPSUBNET or
  IPADDRESS6/IPMASK6/IPSUBNET6, with STATUS/DESCRIPTION/MACADDR
  duplicated). Fixtures: `resources/linux/ip/ip_addr-1..5`,
  `ip_addr-el8` (see `legacy/t/agent/tools/linux.t:1401-1405`).

### `getDefaultGatewayFromIp` (Linux.pm:751-777)

- Default command `/sbin/ip -o route list default`. Per line,
  `^default\s+(.*)$`, then `via <gw>` and `metric <n>`; keeps the gateway
  with the lowest metric. Fixtures `default-gateway-1..3`
  (`legacy/t/agent/tools/linux.t:1407-1409`). Fallback in
  Networks.pm:25-29 is `getRoutingTable(command => 'netstat -nr')` with
  keys `'0.0.0.0'` or `'default'`.

---

## Unix.pm, function by function

### `getDeviceCapacity` (Unix.pm:26-66)

- Runs `/sbin/fdisk -v`; if the first line starts with `GNU` (fdisk 2.x
  syntax), uses `/sbin/fdisk -p -s $device`, else `/sbin/fdisk -s $device`.
  Fixtures: `$root/fdisk-v` and `$root/fdisk-<device-basename>`.
- Result is `int($capacity/1000)` – kilobytes reported, returned as
  megabytes (i.e. KB→MB).
- Used by `getDevicesFromUdev` (Linux.pm) and by
  `legacy/lib/GLPI/Agent/Task/Inventory/Linux/Drives.pm:41`.

### `getIpDhcp` (Unix.pm:68-164)

- Scans `/var/db`, `/var/lib/dhcp3`, `/var/lib/dhcp`,
  `/var/lib/dhclient` (all prefixed by `$root`) with patterns `*$if*.lease`,
  `*.lease`, `dhclient.leases.$if`, sorted by ctime (last file wins).
- Parses ISC `lease { … }` blocks: requires `interface "…"` equal to `$if`;
  `option dhcp-server-identifier <ip>`; `expire M/D/Y H:M:S` with a
  0-based month converted by `timelocal` (CPAN `Time::Local`).
- Returns the DHCP server IP only while `time() <= expiration`; else
  `undef`. Rust: `time` crate (or `chrono`) for `timelocal`.

### `getFilesystemsFromDf` (Unix.pm:166-217)

- Default command `df` (callers pass variants). Header-driven: if
  `$headers[1] eq 'Type'`, column mapping is 1,2,3,4,6; otherwise 0,1,2,3,5
  with a caller-supplied filesystem `type`.
- ZFS quirk: `$total = $used + $free` (df -k total is 0/1 for ZFS).
- Rows are dropped unless total and free are `^\d+$` and non-zero.
- Output keys: `VOLUMN` (sic – the misspelling is part of the inventory
  contract), `FILESYSTEM`, `TOTAL = int(total/1024)`,
  `FREE = int(free/1024)`, `TYPE`. Honours Perl's wantarray: list context
  returns a list, otherwise a hash ref.

### `getFilesystemsTypesFromMount` (Unix.pm:219-249)

- Default command `mount`. BSD form first: `^\S+ on \S+ \((\w+)`; then Linux
  form `^\S+ on \S+ type (\w+)`. Returns `uniq` (tools-common,
  `legacy/lib/GLPI/Agent/Tools.pm:662`).

### `getProcesses` (Unix.pm:251-403)

- BusyBox detection: `which ps` (via `getFirstLine`, so remote-capable,
  Unix.pm:252) then `has_link($ps) && ReadLink($ps) eq 'busybox'`.
  BusyBox path parses plain `ps` (4 columns).
- Normal path: `ps -A -o user,pid,pcpu,pmem,vsz, tty,etime[,cgroupns,]command`
  (the `,command` tail: the field list includes `cgroupns` when
  `namespace => 'same'` is requested); solaris variant uses `comm` (out of
  scope).
- `namespace => 'same'` mode: additionally runs
  `ps --no-headers -o cgroupns 1` to get the caller's namespace and marks
  each process `namespace` same/different by comparing (skip logic per
  the flag – see function body).
- Optional `filter` (Regexp on the command column) and `checkexe` (Regexp
  tested against `readlink -m -q /proc/$PID/exe` output).
- STARTED: `_getProcessStartTime` (Unix.pm:406-434) parses
  `[[dd-]hh:]mm:ss` (reverse split on `\D` = anything non-digit) into an
  epoch and formats `YYYY-MM-DD HH:MM` (no seconds – part of the output
  contract).
- Process keys: `USER`, `PID`, `CPUUSAGE`, `MEM`, `VIRTUALMEMORY`, `TTY`,
  `STARTED`, `CMD` (plus `namespace` when requested).
- Callers in scope: `legacy/lib/GLPI/Agent/Task/Inventory/Generic/Processes.pm:25`,
  `…/Generic/PCI/Videos.pm:74`, `…/Virtualization/{Qemu,Lxc,SystemdNspawn}.pm`.

### `getRoutingTable` (Unix.pm:436-479)

- Default command `netstat -nr -f inet`; Linux callers pass
  `netstat -nr` (Networks.pm:27). Skips lines until a header line
  starting `Destination`; maps each destination
  (`<ip> | <network> | default`) → gateway (`<ip> | <mac> | link#\d+`),
  first match per destination wins (documented in legacy/Changes,
  entry 1213). Output is a hash keyed by destination.

### `getRootFSBirth` (Unix.pm:481-491)

- Runs `stat /` and returns the first match of
  `^\s*Birth:\s+(\d+-\d+-\d+\s\d+:\d+:\d+)`. Fixtures
  `resources/generic/stat/*`.

### `getXAuthorityFile` (Unix.pm:493-521)

- Collects uids from `/tmp/.X11-unix/*` via `FileStat` (tools-common);
  pids from `/proc/*/environ` sorted numerically; for each (uid, pid) pair
  where the process uid (stat) matches, scans the NUL-separated
  `environ` for `XAUTHORITY=…` and returns the first value that is an
  existing file. Used for X11-aware tasks (anti-virus etc.).

---

## External commands (full list for this area)

| Command | Used by | Notes |
|---|---|---|
| `multipath -l` | Linux.pm `_filterMultipath` | gated by `canRun('multipath')` |
| `udisksctl info -b /dev/<n>` | Linux.pm `getDevicesFromProc` | gated by `canRun('udisksctl')` |
| `smartctl -i <dev> [extra]` | Linux.pm `getInfoFromSmartctl` | |
| `lshal` | Linux.pm `getDevicesFromHal` | dead on modern systems |
| `/sbin/ip addr show` | Linux.pm `getInterfacesFromIp` | |
| `/sbin/ip -o route list default` | Linux.pm `getDefaultGatewayFromIp` | |
| `/sbin/ifconfig -a` | Linux.pm `getInterfacesFromIfconfig` | fallback parser |
| `ioctl(SIOCETHTOOL)` on a raw socket | Linux.pm `getInterfacesInfosFromIoctl` | only syscall in the area |
| `/sbin/fdisk -v` / `-p -s` / `-s` | Unix.pm `getDeviceCapacity` | GNU vs old fdisk syntax |
| `ps` variants, `ps --no-headers -o cgroupns 1` | Unix.pm `getProcesses` | busybox fallback |
| `which ps` | Unix.pm `getProcesses` | remote-capable |
| `readlink -m -q /proc/$PID/exe` | Unix.pm `getProcesses` (`checkexe`) | |
| `netstat -nr [-f inet]` | Unix.pm `getRoutingTable` | |
| `df` | Unix.pm `getFilesystemsFromDf` | |
| `mount` | Unix.pm `getFilesystemsTypesFromMount` | |
| `stat /` | Unix.pm `getRootFSBirth` | |

## System paths read

`/dev/.udev/db/*`, `/proc/cpuinfo`, `/sys/block/*`,
`/sys/class/scsi_generic/*`, `/proc/ide/*`, `/sys/bus/<name>`,
`/sys/class/net/<if>/speed` (via Networks.pm caller, not here),
`/var/db`, `/var/lib/dhcp3`, `/var/lib/dhcp`, `/var/lib/dhclient`,
`/tmp/.X11-unix/*`, `/proc/*/environ`. All must honour `$root`.

## Testing contract

Three legacy tests, all fixture-driven with `file =>`:

1. `legacy/t/agent/tools/linux.t` (1410 lines) – `%udev_tests`,
   `%cpuinfo_tests`, `%hal_tests`, smartctl, `%ifconfig_tests` (generic
   fixtures `resources/generic/ifconfig/*`), `%ip_tests`, `%gateway_tests`;
   plan at lines 1359+, loop at 1369-1409. Fixtures under
   `resources/linux/{udev,proc/cpuinfo,hal,smartctl,ip}` and
   `resources/generic/ifconfig`.
2. `legacy/t/agent/tools/unix.t` (3007 lines) – df (`resources/generic/df`),
   ps (`resources/generic/ps`, both busybox and normal cases), dhcp
   (`resources/generic/dhcp`), netstat (`resources/generic/netstat`,
   including out-of-scope solaris/aix fixtures at ~2880-2940),
   mount (`resources/generic/mount`), stat (`resources/generic/stat`).
   Plan at 2955.
3. `legacy/t/tasks/inventory/linux/multipath.t` (46 lines) – calls the
   "private" `_filterMultipath` directly with `file =>` fixtures
   `resources/linux/multipath/multipath{1,2}`, asserts bag equality of
   surviving device names. In Rust, multipath filtering should be a public
   unit test (name it e.g. `filter_multipath`).

Also relevant: `legacy/t/tasks/inventory/linux/storages.t` drives
`$root` + `dump` through the Storages task (which orchestrates the
Linux.pm functions); the `--dump` CLI there regenerates
`resources/linux/storages/*.dump`. That test lives in the inventory-linux
area but defines behaviour this area must support (the root/dump params).

`scripts/legacy-test.sh t/agent/tools/linux.t` (and the others) runs them
against the Perl tree; the ported tests must reuse the same fixtures in
place (per AGENTS.md).

## Cross-area consumers (name only)

- `GLPI::Agent::Task::Inventory::Linux::Storages`
  (`legacy/lib/GLPI/Agent/Task/Inventory/Linux/Storages.pm:45, 60, 70,
  108, 159, 173`) – udev/proc/HAL device discovery + smartctl/hdparm
  passes; owns the fallback chain.
- `…/Linux::Networks` (`Networks.pm:25, 27, 80, 164, 188, 230`) –
  gateway, ioctl speed, `ip`/`ifconfig` interfaces, DHCP via
  `getIpDhcp` (Unix.pm).
- `…/Linux::OS` (`OS.pm:57` – `getRootFSBirth`),
  `…/Linux::Drives` (`Drives.pm:41` – `getDeviceCapacity`),
  `…/Linux::Videos` (`Videos.pm:49`), `…/Generic::Processes`
  (`Processes.pm:25` – `getProcesses`),
  `…/Generic::Drives::ASM` (`ASM.pm:13, 23`),
  `…/Generic::Databases::{Oracle,PostgreSQL}`,
  `…/Virtualization::{Qemu,Lxc,SystemdNspawn}`,
  `Task::WakeOnLan` (`WakeOnLan.pm:142`),
  `Task::Deploy::P2P` (`P2P.pm:78`).
- macOS tasks (Drives, Networks, AntiVirus) reuse the Unix.pm functions –
  they are in-scope consumers, so the Rust module must not be
  Linux-named in a way that blocks macOS use; `Unix` is the right module
  name (or split: shared `unix` + linux-only bits).
- tools-common helpers used here (belong to another survey):
  `getFirstLine`, `getAllLines`, `getFirstMatch`, `canRun`,
  `has_file/folder/link`, `FileStat`, `ReadLink`, `trimWhitespace`,
  `empty`, `uniq`, `OSNAME`, `getCanonicalManufacturer`,
  `getCanonicalSize`, `$remote` – all in
  `legacy/lib/GLPI/Agent/Tools.pm`.
- tools-network helpers: `getNetworkMask` (Network.pm:147),
  `getSubnetAddress` (Network.pm:78), `getNetworkMaskIPv6` (Network.pm:155),
  `getSubnetAddressIPv6` (Network.pm:90).

## Rust design recommendations

- One Rust crate module `tools::unix` (all of Unix.pm; used by Linux and
  macOS) and `tools::linux` (Linux.pm). Keep function names 1:1.
  Everything is pure text parsing over a pluggable data source: model each
  function as taking an owned `DataSource` (file path or command
  specification) so the `file`/`root`/`dump` test contract maps directly
  onto Rust tests. `dump` becomes a `Vec<(String, String)>` or `BTreeMap`
  output.
- Parsing: `regex` crate. All Perl regexes used here are simple (character
  classes, alternation, anchors, one `\h`); no lookarounds. Quirk to
  verify: Perl `\h` in `'lu wwn device id' =>
  qr/((?:0x)?[[:xdigit:]\h]+)/` (Linux.pm, smartctl overrides) – Rust's
  `regex` has no `\h`; use `[\x20\x09\x0b\x0c\x0d\x85\xa0]` or just `\s`
  after checking fixtures do not disambiguate. Also Perl's implicit
  whitespace-tolerant matching is NOT active here (no `/x`), good.
- CPAN dependencies map to: `File::Which` → `which` crate (or `std::env::current_dir`-based PATH walk; the `which` crate exists);
  `Time::Local` → `time` crate; `Socket` + `ioctl` → `libc` (or `nix`)
  for the single ethtool ioctl; `File::Basename` → `std::path::Path`
  methods.
- `getDeviceCapacity`: shell out to `fdisk` and parse – no Rust fdisk
  crate is needed; keep the two syntax branches (GNU vs old). `df`,
  `mount`, `netstat`, `ps`, `stat`, `ip`, `ifconfig`, `lshal`,
  `smartctl`, `udisksctl`, `multipath`, `which`, `readlink` are all
  "run command, parse text" – keep shell-outs, do not reimplement.
- The only direct syscall is the ethtool ioctl (Linux.pm:607-651): Rust
  `libc::socket` + `libc::ioctl` with a `#[repr(C)]` struct of
  `{magic: u32, cmd: u32, speed: u16, duplex: u8, port: u8, phyaddr: u16,
  transducer: u16, autoneg: u16, maxtxpause: u16, mintxpause: u16,
  maxrxpause: u16, minrxpause: u16, supports: u32, advertising: u32,
  speed_hi: u16}`; verify the struct layout against `linux/ethtool.h`
  `ethtool_cmd` and the Perl pack template `L3SC6L2SC2L3` (16 u32/u16
  words; note the trailing `L3` covers `maxtxpause_lo?` – see Open
  questions). C++: no justification – this is one ioctl; `libc` is
  sufficient.
- `getProcesses` busybox detection via `which ps` + `readlink` should be
  a test-injectable probe, not hard-coded.
- `STARTED` formatting `YYYY-MM-DD HH:MM` and the `VOLUMN` misspelling,
  and `DISKSIZE` in decimal MB (×512/1_000_000) are all wire/output
  contract – preserve exactly.
- The wantarray duality of `getFilesystemsFromDf` disappears in Rust
  (return `Vec<Map>`; callers that wanted a ref in Perl were only doing
  so for truthiness – verify against callers in the inventory task area).

## Open questions

1. `ethtool_cmd` exact field offsets for the Perl pack template
   `L3SC6L2SC2L3` – the Perl code reads `$datas[3]` (32-bit low word of
   speed) and `$datas[12]` (16-bit high word). Need to confirm these index
   into the *integer list from unpack* of the template, i.e. word 3 and
   word 12 of a 17-word template, and that this matches `ethtool_cmd.speed`
   (u32 at offset 8) and `speed_hi` (u16 at offset 52). Verify against a
   real `ip link`/ethtool before porting.
2. Perl `Glob("$root/dev/.udev/db/*")` with the `-s` style size ordering is
   NOT used here; but `getIpDhcp` sorts by ctime via the Glob `-s` argument
   (Unix.pm) – confirm whether ctime ordering is actually used or whether
   "last file wins" by name order is what the fixtures exercise.
3. Whether `/sys/class/net/<if>/speed` (read by Networks.pm, not by this
   area) is always preferred over the ioctl, or only when non-zero; the
   ioctl remains the fallback in Perl, so keep it.
4. `getDevicesFromHal`/`getDevicesFromUdev` – confirm with the human
   whether these dead paths should be kept at all in the port or whether
   the Storages fallback chain can drop them (they are exercised by tests
   and by fixtures, so default is: keep).
5. Crate name for `File::Which`: `which` (assumed to exist; flag for the
   plan if unsure). Alternative: roll our own PATH walk (small).
