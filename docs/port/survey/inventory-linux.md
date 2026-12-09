# Survey: inventory-linux

Area: `legacy/lib/GLPI/Agent/Task/Inventory/Linux/` (52 files). The Linux
implementation of the inventory task: every fact about the machine is gathered
here and pushed into the shared inventory object (`addEntry(section => …)`,
`setHardware(…)`, `setBios(…)`) that the protocol layer serialises.

## Overview

The area is a tree of inventory modules, each a subclass of
`GLPI::Agent::Task::Inventory::Module` (`legacy/lib/GLPI/Agent/Task/Inventory/Module.pm`)
which requires two methods, `isEnabled` and `doInventory(%params)` (params seen
in the wild: `inventory`, `logger`, plus `test_path`/`root`/`dump` used by the
test harness for fixture injection). Modules self-declare a `category` constant
(values seen: `os`, `hardware`, `bios`, `memory`, `drive`, `network`, `storage`,
`lvm`, `video`, `input`, `antivirus`, `licenseinfo`, `cpu`) e.g.
`legacy/lib/GLPI/Agent/Task/Inventory/Linux/LVM.pm:12`. Modules are ordered by
the class variables `$runAfter`, `$runAfterIfEnabled` and
`$runMeIfTheseChecksFailed`, consumed by the orchestrator in
`legacy/lib/GLPI/Agent/Task/Inventory.pm:440-522`.

The top-level dispatcher, `Linux.pm`, enables itself on `OSNAME eq 'linux'` and
declares `runAfter` on the `Generic` module (whose own `Generic.pm` is a
14-line placeholder); arch dispatchers (`i386.pm`, `ARM.pm`, `PowerPC.pm`,
`MIPS.pm`, `SPARC.pm`, `Alpha.pm`, `m68k.pm`) are 22-line empty modules whose
`isEnabled` matches `$Config{archname}` locally or `Uname("-m")` remotely,
e.g. `i386.pm:12-17` (`/^(i\d86|x86_64)/`), `ARM.pm:12-17`
(`/^(arm|aarch64)/`).

A recurring pattern in this area, central to the port: every helper that shells
out or reads a file accepts `command`/`file`/`root`/`dump` parameters. In
production `command` is executed and `root`/`dump` are empty; in tests the
harness points `root` at a fixture directory (e.g. `legacy/resources/linux/`)
and replaces `command` with `file => "$root/<name>"`, optionally recording
output in `dump` (`legacy/lib/GLPI/Agent/Task/Inventory/Linux/Storages.pm:225-229`
and `:250-276` are good exemplars). The Rust port must preserve this injection
point or the 27 fixture-based tests cannot be ported.

## Per-module behaviour

### OS / distribution

- `OS.pm` – sets hardware facts: `HOSTID` from the `hostid` command,
  `KERNEL_VERSION` from `Uname("-r")` (the `Uname` helper lives in
  `legacy/lib/GLPI/Agent/Tools.pm:89`), and `INSTALL_DATE` via package-manager
  probing (rpm `basesystem` package, Debian `stat -c %w` on `/`, or
  `getRootFSBirth`, `legacy/lib/GLPI/Agent/Tools/Unix.pm`). Uses CPAN
  `DateTime` with a fallback path for date formatting.
- `Distro.pm` – placeholder (category `os`), empty `doInventory`.
- `Distro/OSRelease.pm` – primary distro source: parses `/etc/os-release`
  (and `/usr/lib/os-release`), with per-distro fixes for Debian, Astra and
  CentOS (file-level citation; read in full in a previous pass).
- `Distro/NonLSB.pm` – fallback for distros with no `/etc/os-release`:
  `isEnabled` is false when `/etc/os-release` is readable; otherwise a
  15-entry table of distro name files (`/etc/redhat-release`,
  `/etc/SuSE-release`, …) is consulted, with special cases for SUSE service
  packs and Scientific Linux (file-level citation; `-e` used directly at
  `NonLSB.pm:119`). Note: a comment at `NonLSB.pm:63` references a
  `Linux::Distro::LSB` module that does not exist anywhere in `legacy/lib`
  (grep-confirmed) – see Open questions.

### Hardware / BIOS / memory / uptime

- `Hardware.pm` – RHN systemid: if `/etc/sysconfig/rhn/systemid` exists it is
  parsed as XML (`GLPI::Agent::XML`, imported at `Hardware.pm:89`) to fill in
  serial/UUID; otherwise DMI `uuid` and `chassis_type` are read from sysfs,
  `chassis_type` mapped through a 37-entry `chassis_types` table. Quirk:
  `Hardware.pm:101-102` checks `has_folder` and then `has_file` on the same
  sysfs path – in the port this is just a plain read.
- `Bios.pm` – Linux replacement for `Generic::Dmidecode::Bios`: maps
  DMF/DMI field names to sysfs paths under `/sys/devices/virtual/dmi/id/`
  (and `/proc`), with special cases for Lenovo and VirtualBox machines;
  uses `canRead` before reading (`Bios.pm:24-25`); falls back to
  `Generic::Dmidecode::Bios` (generic area) when that is available.
- `Memory.pm` – sums `/proc/meminfo` into `MEMORY`/`SWAP` (MB) hardware
  fields; `Generic/Dmidecode/Memory.pm:18` declares
  `runAfterIfEnabled` on `Linux::Memory`.
- `Uptime.pm` – parses `/proc/uptime` into the `BOOT_TIME` hardware field.

### Drives

- `Drives.pm` (category `drive`) – filesystems from `df` via
  `getFilesystemsFromDf` (`legacy/lib/GLPI/Agent/Tools/Unix.pm:166`, exported
  at `:18`); per-filesystem `FSLABEL`/`FSUUID` via `blkid`, plus
  `dumpe2fs` (ext), `xfs_db` (xfs) and `fatlabel` (vfat) fallbacks; devices
  are completed from the `lshal` parser when present; LUKS/dm-crypt volumes
  are detected with `dmsetup`/`cryptsetup` (`Drives.pm`, file-level citation).

### Networks

- `Networks.pm` (category `network`, always enabled, `Networks.pm:15-17`):
  - Default gateway: `getDefaultGatewayFromIp`
    (`legacy/lib/GLPI/Agent/Tools/Linux.pm:751`), else parsed from
    `netstat -nr` via `getRoutingTable` (`Networks.pm:25-29`); stored with
    `setHardware({DEFAULTGATEWAY})` (`Networks.pm:48-50`). Per-interface
    `IPGATEWAY` is set when the interface's address/mask is on the default
    gateway's subnet (`Networks.pm:35-40`, `isSameNetwork`).
  - Base list: `getInterfacesFromIp` (Tools/Linux.pm:653) if `/sbin/ip`
    runs, else `getInterfacesFromIfconfig` (Tools/Linux.pm:519)
    (`Networks.pm:223-258`).
  - GLPI 12 feature gate: `supportsGlpiVersion('12.0.0')`
    (`Networks.pm:33`) enables counter collection from `/proc/net/dev`
    (`Networks.pm:61-72`) into `IFINBYTES`/`IFOUTBYTES`/`IFINERRORS`/
    `IFOUTERRORS` (`Networks.pm:211-217`).
  - Per-interface enrichment (`Networks.pm:74-218`): `IPSUBNET` from
    address+mask (`getSubnetAddress`), `IPDHCP` (`getIpDhcp`,
    Tools/Unix.pm); physical detection via
    `/sys/class/net/<if>/device` present and
    `/sys/devices/virtual/net/<if>` absent (`Networks.pm:86-87`); physical
    interfaces get `DRIVER`/`PCISLOT`/`PCIID` from the device `uevent` file
    (`_getUevent`, `Networks.pm:270-284`), type `wifi`
    (`/sys/class/net/<if>/wireless` + `iwconfig` parse, `_parseIwconfig`
    `Networks.pm:286-309`), `infiniband` (`/sys/class/net/<if>/mode` file)
    or `ethernet` (`Networks.pm:100-111`). Virtual interfaces
    (`VIRTUALDEV=1`) are typed `loopback` (`lo`), `dialup` (`ppp*`),
    `alias` (regex `^([\w\d]+)[:.]\d+$` fills `BASE`), `bridge`
    (`<if>/brif` + `_getSlaves`, `Networks.pm:260-268`) or `aggregate`
    (`<if>/bonding`) (`Networks.pm:113-140`).
  - Bonding slaves: `MACADDR` from `ethtool -P <if>`
    (`Networks.pm:143-149`).
  - `MTU` from sysfs when missing (`Networks.pm:151-157`); `SPEED` only when
    `STATUS eq 'Up'`: sysfs `speed` (rejecting the 65535/4294967295
    "unknown" sentinel constants defined in Tools/Linux.pm:10-11,
    checked at `Networks.pm:164`), then `iwconfig` `Bit Rate=`
    (`Networks.pm:168-174`), then `nmcli … dev wifi list`
    (`Networks.pm:175-181`), then the raw ioctl path
    `getInterfacesInfosFromIoctl` (Tools/Linux.pm:607) for non-virtual
    interfaces (`Networks.pm:186-204`); interface down ⇒ `SPEED = 0`
    (`Networks.pm:206-208`).
- `Networks/DockerMacvlan.pm` – enabled when `docker` runs (`:12-14`); lists
  macvlan networks with `docker network ls --filter driver=macvlan -q`
  (`:37`), inspects each (`_getInterfaces`, `:44-81`, JSON via
  `Cpanel::JSON::XS`, imported at `:8`) and adds `NETWORKS` entries
  (`:27-30`).
- `Networks/FibreChannel.pm` – enabled when `systool` runs (`:10-12`); parses
  `systool -c fc_host -v` (`:32`), one `NETWORKS` entry per
  `Class Device = "…"` line with `TYPE => 'fibrechannel'` (`:42-46`).

### Storages

- `Storages.pm` (category `storage`, always enabled) – base list from
  `/sys/block` via `getDevicesFromProc` (Tools/Linux.pm:198) when available,
  else the `lshal` parser via `getDevicesFromHal` (Tools/Linux.pm:147)
  (`Storages.pm:150-187`). Missing fields are filled from udev DB
  (`$root/dev/.udev/db/`, `:42-57`, `getDevicesFromUdev`
  Tools/Linux.pm:35). Then per-device enrichment for the fields
  `DESCRIPTION DISKSIZE FIRMWARE INTERFACE MANUFACTURER MODEL WWN`
  (`:64-86`) trying `getInfoFromSmartctl` (Tools/Linux.pm:430) first, then
  `getHdparmInfo` (Tools/Generic.pm:209) – except `MANUFACTURER`, where
  smartctl is the only source and only when the current value is `ATA`
  (`:67-70`), and `MODEL`, which is always overwritten (`:71-72`).
  `DESCRIPTION` is normalised by `_fixDescription` (`:189-215`): USB if
  description matches, `sd*` ⇒ SCSI or SATA depending on
  manufacturer/serial/description containing `ATA`, `sg*` ⇒ SCSI, `vd*` or
  `VIRTIO` description ⇒ Virtual, else the raw description or `IDE`.
  `MANUFACTURER` canonicalised with `getCanonicalManufacturer`
  (`Tools.pm:202`) (`:97-105`); a `0x<id>` manufacturer is resolved via
  `getPCIDeviceVendor` (Tools/Generic.pm:297) (`:101-104`). Missing
  `DISKSIZE` on non-CD devices from `getDeviceCapacity`
  (Tools/Unix.pm:26, i.e. `fdisk -v`/`fdisk -l`) (`:107-112`). `nvme*`
  devices get `INTERFACE => 'NVME'` (`:114-116`). Missing `SERIALNUMBER`
  from `_getDiskIdentifier` (`fdisk -l`, `Disk identifier:` line,
  `:247-284`) else `_getPVUUID` (`lvm pvdisplay`, `:286-311`)
  (`:121-125`), skipped for empty removable media. Devices are sorted by
  `NAME` for stable output (`:128-130`). `hdparm` is only trusted at
  version ≥ 9.15 (`_correctHdparmAvailable`, `:220-245`).
- `Storages/MegacliWithSmartctl.pm` – LSI MegaRAID: enabled when both
  `megacli` and `smartctl` run (`:14-16`). Controller count from
  `megacli -adpCount` (`:23-27`); per controller: PD list from
  `megacli -pdlist` (`_getPDlist`, `:60-85`), LD info from
  `megacli -ldinfo -lAll` (`_getLDinfo`, `:87-107`), and the controller's
  block device resolved by building a PCI id from `megacli -AdpGetPciInfo`
  (`:109-133`) and globbing
  `/sys/bus/pci/devices/<pciid>/host*/target*/*/block/*` (`:129`). Each PD
  is inventoried with `smartctl -d megaraid,<n>` (`:48-50`); JBOD firmware
  states and single-drive `Non-RAID` logical drives are skipped because the
  parent module covers them (`:35-46`).
- `Storages/Megacli.pm` – fallback when the above check failed:
  `our $runMeIfTheseChecksFailed = […::MegacliWithSmartctl]` (`:10`). Parses
  `megacli -EncInfo` (`_getAdpEnclosure`, `:118-139`), `-ShowSummary`
  (`_getSummary`, `:141-186`, dropping `SAS2 EXP BP` expander entries
  `:180-183`) and `-PDlist` (`_getPDlist`, `:188-206`), then cross-references
  the two by enclosure/slot to reconstruct model and serial by subtracting
  firmware/vendor/model substrings from the `Inquiry Data` string
  (`_getStorages`, `:44-116`). `DISKSIZE` from `Raw Size` via
  `getCanonicalSize` (Tools.pm:305) (`:52-54`).
- `Storages/Adaptec.pm` – enabled on `/proc/scsi/scsi` (`:15-17`);
  `$runMeIfTheseChecksFailed = […::Storages]` (`:13`). Filters udev devices
  with manufacturer `Adaptec`/`Sun`/`ServeRA` (`:27-32`), maps them to
  `/dev/sgN` through `Host:`/`Model:`/`Rev:` lines in `/proc/scsi/scsi`
  (`_getDisksFromProc`, `:51-98`, skipping `raid|virtual` controller entries
  `:86`), then merges `getInfoFromSmartctl` per disk (`:40-45`).
- `Storages/Lsilogic.pm` – enabled when `mpt-status` runs (`:13-15`);
  `$runMeIfTheseChecksFailed = […::Storages]` (`:11`). Per udev device runs
  `mpt-status -n -i <SCSI_UNID>` (`:26-30`), parses
  `phys_id/scsi_id/vendor/product_id/revision/size(GB)` lines (`:51-58`,
  `DISKSIZE` in MB: `$4 * 1024` `:66`), merges smartctl for
  `SERIALNUMBER`/`DESCRIPTION`/`TYPE` (`:32-35`).
- `Storages/Megaraid.pm`, `Storages/ServeRaid.pm` – further RAID vendor
  fallbacks in the same pattern (file-level citation only; contents not
  re-verified in this session – see Open questions).

### LVM / videos / inputs

- `LVM.pm` (category `lvm`) – enabled when `lvs` runs (`:14-16`); adds
  `LOGICAL_VOLUMES`, `PHYSICAL_VOLUMES` and `VOLUME_GROUPS` entries
  (`:24-34`); logical volumes from `lvs -a --noheading --nosuffix --units M
  -o lv_name,vg_uuid,lv_attr,lv_size,lv_uuid,seg_count` (`:39`), the two
  companion helpers parsing pvs/vgs output in the same style
  (`LVM.pm:37-125`).
- `Videos.pm` (category `video`) – bails out early when the `VIDEOS`
  section is already populated by the PCI scan (`:23-25`); otherwise runs
  `ddcprobe` when available (`:30-38`) and parses the probe output into
  VIDEOS entries (parser body `:44-183`).
- `Inputs.pm` (category `input`) – enabled on readable
  `/proc/bus/input/devices` (`:12-14`); parses the `I: Bus=… Vendor=…`
  records (`:32-43`), emitting entries with `DESCRIPTION`/`CAPTION`/`TYPE`
  for devices whose `phys` path contains `input` (`:38-42`); remainder of
  the parse/`addEntry` in `:44-77`.

### AntiVirus

- `AntiVirus.pm` – 17-line placeholder (always enabled, empty
  `doInventory`, `:10-15`).
- Ten vendor modules, all adding to section `ANTIVIRUS`, each gated by
  `canRun` on the vendor's control binary; each builds an
  `{NAME, COMPANY, ENABLED, UPTODATE?, EXPIRATION?, VERSION}` record:
  - `AntiVirus/ClamAV.pm` – `/usr/bin/clamscan` (`:10`, `:13-15`);
    version/active state via `clamscan --version` and
    `/usr/bin/systemctl` (`:11`); test params documented `:40-42`.
  - `AntiVirus/Bitdefender.pm` –
    `/opt/bitdefender-security-tools/bin/bduitool get ps` (`:13`, `:36`).
  - `AntiVirus/Cortex.pm` – Palo Alto Networks Cortex XDR via
    `/opt/traps/bin/cytool` (`:10`, `:37-41`).
  - `AntiVirus/CrowdStrike.pm` – `/opt/CrowdStrike/falconctl` (`:12`,
    `:40`); version via `getFirstMatch`.
  - `AntiVirus/Defender.pm` – `mdatp health --output json` (`:14`, `:37`),
    JSON parsed with `Cpanel::JSON::XS` (`:9`); NAME "Microsoft Defender"
    (`:41-46`).
  - `AntiVirus/DrWeb.pm` – `drweb-ctl` (`:10`); NAME 'Dr.Web'
    (`:37-40`).
  - `AntiVirus/EEA.pm` – ESET Endpoint Antivirus, both
    `/opt/eset/eea/bin/upd` and `/opt/eset/eea/sbin/lic` required
    (`:12-17`); uses `POSIX::mktime` (`:8`).
  - `AntiVirus/KESL.pm` – `kesl-control` (`:10`);
    'Kaspersky Endpoint Security for Linux' (`:38`), logs an `EXPIRATION`
    (`:29`).
  - `AntiVirus/Sentinelone.pm` – `/opt/sentinelone/bin/sentinelctl` with a
    `version && engines status && control status && management status`
    command chain (`:13`, `:40`).
  - `AntiVirus/Wazuh.pm` – `/var/ossec/bin/wazuh-control` (`:11`); test
    params documented `:40-42`.

### License

- `License.pm` – placeholder (category `licenseinfo`, always enabled,
  `:8-15`).
- `License/EEA.pm` – enabled on `/opt/eset/eea/sbin/lic` (`:10-14`); parses
  `lic --status` for `Product name:`/`Public ID:` (`:37-49`) and adds a
  `LICENSEINFOS` entry with `NAME`/`FULLNAME`/`PRODUCTID` (`:52-59`).

### Architecture modules

Every arch parent is an empty 22-line dispatcher (`i386.pm:12-17`,
`ARM.pm:12-17`, `PowerPC.pm:12-17`, `MIPS.pm:12-17`, `SPARC.pm:12-17`,
`Alpha.pm:12-17`, `m68k.pm:12-17`). Children:

- `i386/CPU.pm` (category `cpu`) – enabled on readable `/proc/cpuinfo`
  (`:14-16`); per-physical-CPU records (dedup by `physical id`, `:44-47`)
  merging `getCPUsFromProc` (Tools/Linux.pm, the shared `/proc/cpuinfo`
  parser) with `getCpusFromDmidecode` fallbacks (`:35-37`, `:76-78`);
  CORE/THREAD computed as `siblings / cores` with an explicit
  round-up for non-integer (P/E-core) ratios (`:49-52`); fields
  `ARCH/MANUFACTURER/STEPPING/FAMILYNUMBER/MODEL/NAME/CORE/THREAD`
  (`:61-73`); `SPEED` parsed from the `GHz`/`MHz` figure in `NAME`
  (`:80-85`).
- `ARM/CPU.pm` – single-CPU path parses `/proc/cpuinfo`
  (`_getCPUsFromProc`, `:46-58`, `ARCH` = `aarch64` when
  `cpu architecture` major ≥ 8, `:52`); when more than one CPU is found it
  switches to parsing `lscpu` (`:31-36`), with a field-pattern table
  (`:60-69`) and per-CPU records split on the `Flags:` line
  (`_getCPUsFromLscpu`, `:72-117`, defaults at `:80-85`).
- `ARM/Board.pm` (category `bios`) – sets BIOS facts from
  `/proc/cpuinfo`: `MMODEL` from `hardware`/`model`, `MSN` from
  `revision`, `SSN` from `serial` (`:36-40`), via `_getBoardFromProc`
  (`:57-81`), applied with `setBios` (`:21-23`). Referenced by
  `Vmsystem.pm:27-30` (vmsystem area).
- `PowerPC/CPU.pm` – `ARCH => 'powerpc'`, `NAME` from `cpu`, `SPEED` from
  the `clock` field, `MANUFACTURER` = `IBM` when `machine` says so
  (`:32-60`).
- `PowerPC/Bios.pm` (category `bios`, unconditionally enabled `:12-14`) –
  reads `/proc/device-tree/serial-number`, `-model`, `-color-code` (hex
  dump via `unpack "h7"`, `:29-31`), `-openprom/model` and `-copyright`
  (`:23-38`); sets `Apple Computer, Inc.` as BIOS/system manufacturer when
  the copyright mentions Apple (`:37-42`); `setBios` at `:44`. Also
  referenced from `Vmsystem.pm:27-30`.
- `MIPS/CPU.pm` – `ARCH => 'mips'`, `NAME` from `cpu model`
  (`MIPS/CPU.pm:33-44`); enabled via `has_file('/proc/cpuinfo')` (`:13-15`).
- `SPARC/CPU.pm` – reads `ncpus probed` from the first cpuinfo record and
  emits one `ARCH => 'sparc'` entry per probed CPU (`:34-48`).
- `Alpha/CPU.pm` – `ARCH => 'alpha'`, `SERIAL` from `cpu serial number`,
  `SPEED` from `cycle frequency [hz]` (`:33-54`).
- `m68k/CPU.pm` – `ARCH => 'm68k'`, `NAME` from `cpu`, `SPEED` from
  `clocking` (`:33-45`).

Only `i386`/x86_64 and `ARM`/aarch64 correspond to the port's Linux
targets (see AGENTS.md). The `PowerPC`, `MIPS`, `SPARC`, `Alpha` and `m68k`
trees are candidates for dropping; `PowerPC/Bios.pm` is the one complication
because `Vmsystem` references it (vmsystem area decides whether the Apple
heuristic is still needed – see Open questions).

## External commands (shelled out)

`hostid`, `netstat -nr`, `/sbin/ip`, `/sbin/ifconfig`, `ethtool -P`,
`iwconfig`, `nmcli`, `docker (network ls|inspect)`, `systool -c fc_host -v`,
`smartctl` (plain and `-d megaraid,N`), `hdparm` (`-V`, serial/firmware),
`fdisk` (`-v`, `-l [-p]`), `lvm pvdisplay`, `megacli`
(`-adpCount`, `-EncInfo`, `-ShowSummary`, `-PDlist`, `-ldinfo`,
`-AdpGetPciInfo`), `mpt-status -n -i`, `lvs`/`vgs`/`pvs`, `ddcprobe`,
`blkid`, `dumpe2fs`, `xfs_db`, `fatlabel`, `dmsetup`/`cryptsetup`, `lshal`,
plus vendor anti-virus binaries (`clamscan`, `systemctl`, `bduitool`,
`cytool`, `falconctl`, `mdatp`, `drweb-ctl`, `upd`+`lic`, `kesl-control`,
`sentinelctl`, `wazuh-control`). In addition a raw ioctl
(`getInterfacesInfosFromIoctl`, Tools/Linux.pm:607) is used as a last-resort
speed probe.

Files read directly: `/proc/cpuinfo`, `/proc/meminfo`, `/proc/uptime`,
`/proc/net/dev`, `/proc/bus/input/devices`, `/proc/scsi/scsi`,
`/proc/device-tree/*`, `/etc/os-release`, `/etc/sysconfig/rhn/systemid`,
`/sys/block/*`, `/sys/class/net/**` (device, wireless, mode, brif, bonding,
bonding_slave, uevent, mtu, speed, lower_*), `/sys/devices/virtual/**`,
`/sys/devices/virtual/dmi/id/*`, `/sys/bus/pci/devices/*/host*/target*/*/block/*`,
`/dev/.udev/db/*`.

## Cross-area dependencies (name only)

- `legacy/lib/GLPI/Agent/Tools.pm` – `OSNAME:84`, `Uname:89`,
  `has_folder:106`, `has_file:112`, `canRead:118`, `getFirstLine:523`,
  `getFirstMatch:552`, `getCanonicalManufacturer:202`,
  `getCanonicalSize:305`, `compareVersion:364`, `trimWhitespace:424`, plus
  `canRun`/`getAllLines` (exported from the same file; used e.g.
  `LVM.pm:15`, `Networks.pm:35`).
- `legacy/lib/GLPI/Agent/Tools/Unix.pm` – `getFilesystemsFromDf:166`,
  `getDeviceCapacity:26`, `getIpDhcp`, `getRoutingTable`,
  `getRootFSBirth` (export list `:15-24`).
- `legacy/lib/GLPI/Agent/Tools/Linux.pm` – `getDevicesFromUdev:35`,
  `getDevicesFromHal:147`, `getDevicesFromProc:198`,
  `getInfoFromSmartctl:430`, `getInterfacesFromIfconfig:519`,
  `getInterfacesInfosFromIoctl:607`, `getInterfacesFromIp:653`,
  `getDefaultGatewayFromIp:751`, `SPEED_UNKNOWN:10-11`, `getCPUsFromProc`,
  `getSubnetAddress`/`isSameNetwork`, `getCpusFromDmidecode`.
- `legacy/lib/GLPI/Agent/Tools/Generic.pm` – `getHdparmInfo:209`,
  `getPCIDeviceVendor:297`.
- `legacy/lib/GLPI/Agent/Tools/Network.pm` – `$mac_address_pattern:39`
  (and friends) used in `Networks.pm:146,305`.
- `legacy/lib/GLPI/Agent/Task/Inventory/Module.pm` – module contract.
- `legacy/lib/GLPI/Agent/Task/Inventory.pm:440-522` – orchestration
  (`runAfter`/`runAfterIfEnabled`/`runMeIfTheseChecksFailed`).
- Consumed elsewhere: `Vmsystem.pm:27-30` (Linux::Bios, Linux::PowerPC::Bios,
  Linux::Hardware, Linux::ARM::Board); `Generic/Dmidecode/Memory.pm:18`
  (runAfterIfEnabled → Linux::Memory); `GLPI::Agent::XML` used by
  `Hardware.pm:89`.

## Test strategy

27 Perl tests under `legacy/t/tasks/inventory/linux/`
(drives, networks, networks/fibrechannel, networks/dockermacvlan, storages
plus one per RAID vendor, lvm, cpu, distro, os, rhn-systemid, multipath,
video, softwares, antivirus/*, license-eea, arm/board) with 174 fixtures in
`legacy/resources/linux/`. The tests drive the modules through the
`root`/`dump`/`file` injection described above: each test sets
`test_path` to a fixture directory and asserts on the resulting inventory
entries. Porting note: keep the per-module private helpers
(`_getXxx`) re-entrant and fixture-addressable – the Rust design should give
every command/file access a trait or `root` parameter with the same
semantics, and the fixtures are reused in place (AGENTS.md compatibility
contract).

## Rust / C++ recommendation

**Rust for the entire area; no C++.** Rationale:

- The area is text parsing (`/proc`, `/sys`, `/etc`, CLI output) plus
  spawning external commands. There is no platform or vendor C/C++ API:
  DMI data is read from sysfs (`Bios.pm`), RAID data from vendor CLIs
  (`megacli`, `mpt-status`), and the only raw syscall in the area is the
  ioctl speed probe, which belongs to the tools area
  (`Tools/Linux.pm:607`) and can be implemented with `nix`-style ioctls or
  simply by preferring `ethtool`/sysfs.
- No mature C++ library is involved that would justify a `cxx` FFI boundary
  and the cross-compilation cost on three operating systems.
- Suggested Rust shape: one trait per module (`fn is_enabled(&ctx) -> bool;
  fn run(&self, ctx) -> Result<…>`) mirroring the Perl contract; a single
  `CommandRunner` abstraction that carries the `root`/`dump` test-injection
  semantics (fixture replay) so all 27 legacy tests translate; `regex` for
  the output parsers; `serde`/`serde_json` for the two JSON paths (Docker
  macvlan, `mdatp`); inventory writes through the same typed entries the
  protocol area defines, so `addEntry`/`setHardware`/`setBios` keep their
  semantics.
- Scope reduction for the arch trees: implement `i386` and `ARM` (plus
  `ARM::Board`); drop `MIPS`, `SPARC`, `Alpha`, `m68k` (none are build
  targets); decide `PowerPC` together with the vmsystem survey.

## Open questions

1. `NonLSB.pm:63` comment references
   `GLPI::Agent::Task::Inventory::Linux::Distro::LSB`, which does not exist
   anywhere in `legacy/lib` (grep-confirmed). Dead comment, or evidence of a
   removed module – either way, nothing to port.
2. How arch-scoped children are gated: the `*/CPU.pm` modules declare no
   `runAfter`/`runAfterIfEnabled` in the files I read (e.g.
   `i386/CPU.pm:14-16` enables on `/proc/cpuinfo` alone), yet they must only
   run under their arch dispatcher. Confirm the exact sub-module discovery /
   gating mechanism in `Module.pm` / `Inventory.pm:440-522` before porting
   the framework.
3. `Storages/Megaraid.pm` and `Storages/ServeRaid.pm` were not re-read in
   this pass; assume the same udev + vendor-CLI + smartctl pattern as
   `Adaptec.pm`/`Lsilogic.pm` and confirm line-by-line during the port.
4. `PowerPC/Bios.pm` is unconditionally enabled (`:12-14`) and is referenced
   from `Vmsystem.pm:27-30` – confirm whether vmsystem needs its Apple
   copyright heuristic if the PowerPC arch itself is dropped.
5. Fine detail beyond the lines cited here that needs re-verification during
   the port: the `ddcprobe` output parser in `Videos.pm:44-183`, the tail of
   the `Inputs.pm` parse and its `addEntry` section
   (`Inputs.pm:44-77`), the `pvs`/`vgs` command strings in `LVM.pm:43-125`,
   `ClamAV.pm:43-114` (systemctl active-state + definition-date logic), and
   the per-vendor ENABLED/UPTODATE/EXPIRATION extraction in the AntiVirus
   modules (only the header lines are cited above).
6. Rust crate candidates for `canRun`-equivalent binary lookup
   (`File::Which` in the Perl, `Tools/Unix.pm:8`) and for the ioctl speed
   probe: names not asserted here; to be pinned down in the plan.
