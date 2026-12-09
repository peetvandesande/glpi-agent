# Survey: inventory-macos

Area: macOS-specific inventory modules,
`legacy/lib/GLPI/Agent/Task/Inventory/MacOS/` (20 module files) and
`legacy/lib/GLPI/Agent/Task/Inventory/MacOS/AntiVirus/` (6 vendor files),
plus the container `legacy/lib/GLPI/Agent/Task/Inventory/MacOS.pm`. Facts
(file count, sizes, external commands, test list) are taken from
`docs/port/inventory/inventory-macos.md`.

## Purpose and scope

The area implements the inventory task modules that run only on macOS. The
container module `GLPI::Agent::Task::Inventory::MacOS`
(`legacy/lib/GLPI/Agent/Task/Inventory/MacOS.pm:1`) enables itself when
`OSNAME eq 'darwin'` (`:13`) and declares
`$runAfter = ["GLPI::Agent::Task::Inventory::Generic"]` (`:10`), so the
generic (Linux-oriented) modules run first and the macOS modules fill in or
override values afterwards.

Every module inherits from `GLPI::Agent::Task::Inventory::Module` (base
class; other area), exposes a `category` constant, an `isEnabled` gate (most
modules gate on `canRun('/usr/sbin/system_profiler')` or on a vendor binary),
and a `doInventory(%params)` that receives `$params{inventory}` (API:
`addEntry(section, entry)`, `setHardware(hashref)`, `setOperatingSystem`,
`setBios`, `getSection`, `supportsGlpiVersion`) and `$params{logger}`, plus
arbitrary test-injection parameters.

GLPI inventory sections produced by this area: `CPUS`, `MEMORIES`, hardware
keys (`NAME`, `UUID`, `MEMORY`, `DEFAULTGATEWAY`, `DESCRIPTION`), BIOS
(`SMANUFACTURER`, `SMODEL`, `SSN`, `BVERSION`), `NETWORKS`, `STORAGES`,
`DRIVES`, `USBDEVICES`, `VIDEOS`, `SOUNDS`, `PRINTERS`, `BATTERIES`,
`POWERSUPPLIES`, `SOFTWARES`, `LICENSEINFOS`, `ANTIVIRUS`, `FIREWALL`,
operating-system fields.

## Module inventory

| Module file | `category` | Section(s) / target | Main data source |
|---|---|---|---|
| `Hardware.pm` | hardware | `NAME`, `UUID` via `setHardware` | `SPSoftwareDataType`, `SPHardwareDataType`, `ioreg IOPlatformExpertDevice` |
| `Bios.pm` | bios | `setBios` (SMANUFACTURER/SMODEL/SSN/BVERSION) | `SPHardwareDataType`, `ioreg IOPlatformExpertDevice` |
| `CPU.pm` | cpu | `CPUS` | `sysctl -a machdep.cpu` |
| `Memory.pm` | memory | `MEMORIES`, hardware `MEMORY` | `SPMemoryDataType`, `SPHardwareDataType` |
| `Networks.pm` | network | `NETWORKS`, `DEFAULTGATEWAY` | `ifconfig -a`, `networksetup -listallhardwareports`, `netstat -ib`, `wdutil info`, routing table |
| `Storages.pm` | storage | `STORAGES` | 6 `system_profiler` data types |
| `Drives.pm` | drive | `DRIVES` | `df -P -k -t <type>`, `diskutil list`/`info`, `fdesetup status` |
| `USB.pm` | usb | `USBDEVICES` | `ioreg IOUSBDevice`, `SPThunderboltDataType` (json) |
| `Videos.pm` | video | `VIDEOS` | `SPDisplaysDataType` |
| `Sound.pm` | sound | `SOUNDS` | `SPAudioDataType` |
| `Printers.pm` | printer | `PRINTERS` | `SPPrintersDataType` |
| `Batteries.pm` | battery | `BATTERIES` | `SPPowerDataType` (text) |
| `Psu.pm` | psu | `POWERSUPPLIES` | `SPPowerDataType` (text) |
| `Softwares.pm` | software | `SOFTWARES` | `SPApplicationsDataType` |
| `OS.pm` | os | operating-system fields | `uname -r/-m`, boot time, `SPSoftwareDataType`, `stat -f %m` |
| `Hostname.pm` | hardware | hostname | `SPSoftwareDataType` ("Computer Name") |
| `Uptime.pm` | hardware | hardware `DESCRIPTION` | `uname -m`, boot time |
| `Firewall.pm` | firewall | `FIREWALL` | `defaults read`, `launchctl list`, `sudo launchctl procinfo` |
| `License.pm` | license | `LICENSEINFOS` | `sqlite3`, `plutil`, `license-*` files |
| `AntiVirus.pm` | antivirus | `ANTIVIRUS` (container) | dispatches to the six vendor modules |
| `AntiVirus/{ESET,Cortex,CrowdStrike,Defender,SentinelOne,WithSecure}.pm` | antivirus | `ANTIVIRUS` | vendor CLIs |

## Module behaviour (with citations)

### Hardware
`legacy/lib/GLPI/Agent/Task/Inventory/MacOS/Hardware.pm`: builds
`NAME => "Mac OS X"` (`:24`), gets a display name from
`getSystemProfilerInfos` (`:27-33`), then `SPHardwareDataType`
(`:36-42`) for `Hardware UUID` (`:43-44`); falls back to
`getIODevices(class => 'IOPlatformExpertDevice', ...)` and its
`IOPlatformUUID` property (`:46-51`); ends with
`$inventory->setHardware($hardware)` (`:54`).

### Bios
`Bios.pm:33-45`: `setBios` with `SMANUFACTURER` from the
`IOPlatformExpertDevice` `manufacturer` (fallback literal `'Apple Inc'`,
`:34`), `SMODEL` from `Model Identifier` / `Machine Model` / ioreg `model`
(`:35-37`), `SSN` from `Serial Number` / `Serial Number (system)` (macOS
10.5.7 rename, comment at `:38-40`) / ioreg `IOPlatformSerialNumber`
(`:41-43`), `BVERSION` from `Boot ROM Version` (`:44`). Sources:
`SPHardwareDataType` (`:23`) and `getIODevices` (`:26-30`).

### CPU
`CPU.pm`: first `CPUS` entry built from a text source at `:24`, then
`sysctl -a machdep.cpu` (`:46`, injectable via `$params{sysctl}`) parsed into
a flat hash (`:51-54`). Fields: brand/`machdep.cpu.*` fallbacks for NAME
(`:57`), `stepping`/`family`/`model` (`:66-68`), `machdep.cpu.thread_count`
(`:69`), core count (`:83`); entry keys `CORE` (`:93`), `MANUFACTURER`
(`:94`), `THREAD` (`:96`), optional `FAMILYNUMBER`/`MODEL`/`STEPPING`/`SPEED`
(`:100-103`). SPEED is normalised to MHz (fixture: `SPEED => '2260'` in
`legacy/t/tasks/inventory/macos/cpu.t:25`). The inventory's "threads (2)"
concurrency note is a false positive: grep matched `thread_count`
(`CPU.pm:69,96`); no Perl threads are used.

### Memory
`Memory.pm:13`: `our $runMeIfTheseChecksFailed = [
'GLPI::Agent::Task::Inventory::Generic::Dmidecode']` — a base-class hook
(inventory-generic area) that makes this module run as a fallback when the
generic dmidecode memory check fails. Per-slot entries `MEMORIES` from
`SPMemoryDataType` (`:44`, `addEntry` at `:27`), with the slot data read
from the `Memory Slots` node if present else the `Memory` node itself
(`:52-55`); `CAPACITY` via `getCanonicalSize($info->{'Size'}, 1024)` (`:78`);
a synthetic slot is emitted when only total memory is known
(`:86-91`). Total memory for the hardware `MEMORY` key
(`setHardware` at `:34-35`) from `SPMemoryDataType` (`:102`) or the
`Hardware Overview` `Memory` field (`:107-108`).

### Networks
`Networks.pm`: `isEnabled` = `canRun('ifconfig')` (`:17`). Default gateway
from `getRoutingTable` (`:26`, tools-network area); a GLPI-12-only flag
`glpi12_support => $inventory->supportsGlpiVersion('12.0.0')` (`:31`) gates
the `IFINBYTES`/`IFOUTBYTES` (and error) counters filled from `netstat -ib`
(`:60-82`, injectable via `$params{netstat_file}` `:62-64`). Per-interface
`IPGATEWAY` only when `isSameNetwork` (tools-network area) (`:36-38`).
`addEntry` `NETWORKS` (`:40`), `setHardware({DEFAULTGATEWAY => ...})`
(`:46-47`). Interfaces parsed from `/sbin/ifconfig -a` (`:55`); interface
names/types from `networksetup -listallhardwareports` (`:129`), with wifi
detected (`TYPE = 'wifi'`, `:184`) and speed from wired `Media` line
(`getCanonicalInterfaceSpeed`, `:218-219`). Wifi speed comes from
`wdutil info` (`:91-93`, injectable via `$params{wdutil_file}`): current
interface name then `Tx Rate ... Mbps` per interface, applied as `SPEED` in
Mbps when not already set (`:94-106`).

### Storages
`Storages.pm`: one `addEntry` per device into `STORAGES` (`:31-32`); six
`system_profiler` data types — NVMe (`SPNVMeDataType`, `:42`, serial/model
`:57-58`), SerialATA (`:79`, `:94-95`), DiscBurning
(`SPDiscBurningDataType` — note the actual data-type name is
`SPDiscBurningDataType`, `:112-117`), CardReader (`:150`,
`spcardreader_serialnumber` `:166-167`), USB (`SPUSBDataType`, `:189`,
model/serial extracted `:214-215`), FireWire (`:253`, product_id/serial
`:273-274`). SATA vs ATAPI interface heuristic on `interconnect`
(`:129`). Manufacturer text is stripped from `MODEL` by regex
(`:66-67, 103-104, 137-138`). `DISKSIZE` via `getCanonicalSize` (`:231`).

### Drives
`Drives.pm`: filesystems per type via `df -P -k -t <type>` (`:33`);
partition details via `diskutil info <partition>` (`:44`); FileVault 2:
when `canRun('fdesetup')` (`:62`), `fdesetup status` (`:63`) and, if the
root filesystem `TYPE` is `/` (`:66-68`), sets `ENCRYPTED` and a hardcoded
`ENCRYPT_ALGO => 'XTS_AES_128'` (`:70`) — the algorithm is not read from the
system. `addEntry` `DRIVES` (`:81`); partitions enumerated from
`diskutil list` (`:90`).

### USB
`USB.pm`: `isEnabled` always true (`:14`). USB devices from
`getIODevices(class => 'IOUSBDevice', options => '-r -l -w0 -d1')`
(`:57-61`), mapped to `VENDORID`/`PRODUCTID` via `dec2hex` of `idVendor`/
`idProduct` (`:50-51`), plus `SERIAL`/`NAME`/`CLASS`/`SUBCLASS`
(`:44-62`). Thunderbolt devices from `SPThunderboltDataType` with
`format => 'json'` (`:67-71`), the JSON `receptacle_upstream_ambiguous_tag`
-> `cm_asn_key` used as `SERIAL` (`:84-87`); devices without that field are
skipped. Duplicate elimination across both sources by `SERIAL` in a `%seen`
hash (`:23-41`).

### Videos
`Videos.pm`: `SPDisplaysDataType` (`:34-38`); per GPU: `CHIPSET` (
`Chipset Model`), `MEMORY` from `VRAM (Total)` or `VRAM (Dynamic, Max)` via
`getCanonicalSize(..., 1024)` with the unit suffix stripped (`:45-47`),
first found display `RESOLUTION` reduced to `WxH` (`:60-68`), `PCISLOT`
from `Bus` then `Slot` (`:71-74`) (`:40-80`).

### Sound
`Sound.pm`: `SPAudioDataType` (`:23`), section key `Audio (Built In)`
(`:24`); one entry per device with `NAME` = `MANUFACTURER` = `DESCRIPTION` =
the device name (`:26-35`).

### Printers
`Printers.pm`: `SPPrintersDataType` (`:24`); entries `NAME` = key, `DRIVER`
= `PPD`, `PORT` = `URI` (`:27-38`). Note: the ref-guard at `:28` tests
`ref($info->{printer})` (literal key `printer`) instead of
`ref($info->{$printer})` — a pre-existing bug; a printer is emitted for
every key of the section.

### Batteries
`Batteries.pm`: `SPPowerDataType` requested with `format => 'text'`
(`:35-39`), `Battery Information` node (`:41`); `SERIAL` from
`Model Information` -> `Serial Number` (`:44`); `addEntry` `BATTERIES`
(`:26-29`).

### Psu
`Psu.pm`: `runAfterIfEnabled` includes
`GLPI::Agent::Task::Inventory::Generic::Dmidecode::Psu` (`:14-16`), so it
augments generic PSU data. Charger from `SPPowerDataType` text,
`AC Charger Information` node (`:53-61`): `SERIALNUMBER`, `NAME`,
`MANUFACTURER`, `STATUS` (`Charging` yes/no), `PLUGGED`, `POWER_MAX` (W)
(`:64-71`, `_getCharger` `:50-74`). It then copies the existing
`POWERSUPPLIES` section into an `Inventory::PowerSupplies` object
(`GLPI::Agent::Tools::PowerSupplies`, other area; `:32-37`), `merge`s the
charger in (`:39`) and re-adds the list (`:42-47`).

### Softwares
`Softwares.pm`: `addEntry` `SOFTWARES` (`:27`); calls
`detectLocalTimeOffset()` (`:39`) and passes `localTimeOffset` into
`getSystemProfilerInfos(type => 'SPApplicationsDataType', ...)` (`:41-42`)
— the offset lets the parser rebase installation dates to local time
(behaviour lives in the tools-macos area). Publisher heuristics (notably a
copyright-symbol cleanup for `©`/replacement-character bytes) and a filter
for Windows applications seen through Parallels, issue #716,
(`:53-56`).

### OS
`OS.pm`: `KERNEL_VERSION` = `Uname("-r")` (`:23`), arch `Uname("-m")`
(`:24`), boot time via `getBootTime()` (`:26`); OS name and `VERSION`
parsed from `SPSoftwareDataType` (`:42`); install date from
`stat -f %m /var/db/.AppleSetupDone` when the file exists (`:46-48`) and
formatted only when `DateTime->require()` succeeds (`:64-66`). Ends with
`setOperatingSystem($os)` (`:55`).

### Hostname
`Hostname.pm`: reads the "Computer Name" field from
`SPSoftwareDataType` and sets the inventory hostname (base-class API).

### Uptime
`Uptime.pm`: hardware `DESCRIPTION` = `"$arch/$uptime"` where arch is
`Uname("-m")` and uptime is `time - getBootTime()`; module is skipped when
boot time is unavailable (`:23-29`).

### Firewall
`Firewall.pm`: `isEnabled` = `canRun('defaults') && canRun('launchctl')`
(`:14`). Firewall state from
`defaults read /Library/Preferences/com.apple.alf globalstate` (`:41`);
`launchctl list` (`:72`) to find the firewall-related PID; process details
via `sudo launchctl procinfo <pid>` (`:83`) — note the `sudo` requirement,
a privilege concern for the port. `addEntry` `FIREWALL` (`:26`).

### License
`License.pm`: Adobe via
`sqlite3 -separator " <> " <db> "SELECT * FROM domain_data"` (`:27-28`),
falling back to `getAdobeLicensesWithoutSqlite` when that yields nothing
(`:31`, tools-license area); Transmit via Glob of
`com.panic.Transmit.plist` locations (`:35-38`) and
`plutil -convert xml1 -o -` (`:47-48`, parsed by `_getTransmitLicenses`
`:91`, entry `NAME`/`FULLNAME` at `:113-114`); VMware Fusion
`license-*` files under `/Library/Application Support/VMware Fusion/`
(`:56`). `addEntry` `LICENSEINFOS` (`:87`).

### AntiVirus (container + vendors)
`AntiVirus.pm`: container for the six vendor modules, each enabled by the
presence of its vendor binary (container `isEnabled` at
`AntiVirus.pm:10`). Each vendor module adds an `ANTIVIRUS` entry with at
least `COMPANY`, `NAME`, `ENABLED` and, where known, `VERSION`,
`BASE_VERSION`, `UPTODATE`, `EXPIRATION`, `BASE_CREATION`.

- **ESET** (`AntiVirus/ESET.pm`): version and content (base) version from
  the vendor `upd` binary, detected modules from its module listing; daemon
  presence from `launchctl list` and the EES daemon plist (parsed through
  `GLPI::Agent::XML` with `is_plist => 1`, other area); the daemon's start
  command is extracted from the plist `ProgramArguments`
  (`:110-116`, fallback `<basepath>/startd` `:116`) and checked against
  `getProcesses` (tools-unix area, `:118-128`, injectable via
  `$params{ps_status}`). Real-time protection is read from ESET's
  `settings.json` (`:132-133`), slurped in scalar context by
  `getAllLines` (`:134-137`; scalar mode of `getAllLines` slurps the whole
  file, `legacy/lib/GLPI/Agent/Tools.pm:579-583`) and decoded with
  `decode_json` inside an `eval` (`:139-144`). `ENABLED =
  startd_running && rtp_enabled` (`:148`). `UPTODATE` = detection-engine
  date (trailing `(YYYYMMDD)` in the base version) within 2 days, computed
  with `mktime` and injectable via `$params{test_date}` (`:150-159`).
- **Cortex** (`AntiVirus/Cortex.pm`): `cytool` at
  `/Library/Application Support/PaloAltoNetworks/Traps/bin/cytool` (`:10`);
  `VERSION` from `cytool info` regex `^Cortex XDR .* ([0-9.]+)$` (`:49-53`);
  `BASE_VERSION` from `cytool info query` (`Content Version:`)
  (`:61-65`); `ENABLED` when `cytool runtime query` shows `pmd ... Running`
  (`:73-77`). Fixtures use a `basefile`-suffixed file convention
  (`<basefile>-info`, `-info-query`, `-runtime-query`, `:43-72`).
- **CrowdStrike** (`AntiVirus/CrowdStrike.pm`): `falconctl` under
  `/Applications/Falcon.app/...` (`:10`); `falconctl stats agent_info`
  (`:43-46`), `VERSION` from a `version:` line, `ENABLED` when
  `Sensor operational: true` (`:47-51`).
- **Defender** (`AntiVirus/Defender.pm`): `mdatp health --output json`
  (`:36`), parsed with `Cpanel::JSON::XS` (`:8`); only used when
  `healthy` (`:55`); `VERSION` = `appVersion` (`:57-58`), `BASE_VERSION` =
  `definitionsVersion` (`:59-60`), `UPTODATE` from
  `definitionsStatus.$type eq 'upToDate'` (`:61-62`), `ENABLED` from
  `realTimeProtectionEnabled.value` compared to `JSON::XS::true()`
  (`:63-64`); `EXPIRATION`/`BASE_CREATION` formatted `YYYY-MM-DD` from
  epoch-milliseconds via `localtime` (`:65-72`).
- **SentinelOne** (`AntiVirus/SentinelOne.pm`): `sentinelctl` under
  `/Library/Sentinel/...` (`:10`); `VERSION` from `sentinelctl version`
  regex `^SentinelOne.* ([0-9.]+)$` (`:49-53`); `ENABLED` from
  `sentinelctl status` line `Protection: enabled` (`:61-62`).
- **WithSecure** (`AntiVirus/WithSecure.pm`): `wsav --version`
  (`:45-48`); `VERSION` from `ClientSecurity version X.Y` (`:57-59`),
  `BASE_VERSION` from `Database version:` (`:64-66`); `ENABLED` from a
  `getProcesses(filter => qr/wsavd/)` match (`:70-74`).

## Data sources (commands and formats)

- `system_profiler` via `getSystemProfilerInfos` (tools-macos area) in
  `xml` (default), `json` (`USB.pm:70`) and `text` (`Batteries.pm:38`,
  `Psu.pm:55`) formats, across the data types listed in the table above.
- `sysctl -a machdep.cpu` (`CPU.pm:46`), `ioreg` through `getIODevices`
  (tools-macos area), `ifconfig -a`, `networksetup
  -listallhardwareports`, `netstat -ib`, `wdutil info`
  (`Networks.pm:55,64,93,129`), `df -P -k -t <type>`, `diskutil
  list`/`info`, `fdesetup status` (`Drives.pm:33,44,63,90`), `uname -r/-m`
  (`OS.pm:23-24`, `Uptime.pm:23`), `stat -f %m /var/db/.AppleSetupDone`
  (`OS.pm:48`), `defaults read ... com.apple.alf globalstate`,
  `launchctl list`, `sudo launchctl procinfo <pid>`
  (`Firewall.pm:41,72,83`), `sqlite3`, `plutil` (`License.pm:27-28,48`),
  and vendor binaries (`cytool`, `falconctl`, `mdatp`, `sentinelctl`,
  `wsav`, ESET `upd`/`lic`).

## Tests and fixtures

16 test files in `legacy/t/tasks/inventory/macos/` (17 counting the
`antivirus/eset.t` subdirectory): `antivirus.t`, `antivirus/eset.t`,
`batteries.t`, `cpu.t`, `firewall.t`, `hostname.t`, `license-eset.t`,
`memory.t`, `networks.t`, `os.t`, `psu.t`, `softwares.t`, `storages.t`,
`uptime.t`, `usb.t`, `videos.t`. They use the `GLPI::Test::Inventory`
harness (e.g. `legacy/t/tasks/inventory/macos/cpu.t:12,40`) and compare
whole sections with `Test::Deep`. Expected values, e.g. for CPU, are fixture
keyed by machine (`10.6-macmini`, `11.0-apple-M1`,
`legacy/t/tasks/inventory/macos/cpu.t:16-36`). Fixtures live in
`legacy/resources/macos/` (97 files) in subdirectories `antivirus`,
`firewall`, `ifconfig`, `ioreg`, `license`, `storages`, `sysctl`, `SysProfile`
and `system_profiler`; for example
`resources/macos/sysctl/10.6-macmini` (`cpu.t:43`) and antivirus fixtures
such as `eset-ees-upd-version`, `eset-ees-lic-status`,
`eset-ees-daemon.plist`, `eset-ees-settings.json`,
`cortex-xdr-8.2.1.47908-{info,info-query,runtime-query}`,
`defender-101.98.30.json`, `sentinelone-epp-24.1.2.7444-{status,version}`.
The `t/agent/tools/macos.t` test (1114 lines) exercises
`getSystemProfilerInfos` itself and belongs to the tools-macos survey.

Test-injection parameters used by this area: `file` / `basefile` (generic
and vendor-file suffix conventions), `sysctl` (`CPU.pm:47`),
`netstat_file` and `wdutil_file` (`Networks.pm:62,91`), `ps_status`
(`ESET.pm:122`), `settings_file` (`ESET.pm:132`), `test_date`
(`ESET.pm:153`), `pid` (`Firewall.pm:83`). Ported Rust tests should reuse
these same parameter names and the fixtures in place.

## Cross-area boundary (name only, not surveyed)

- `getSystemProfilerInfos`, `getIODevices` — `legacy/lib/GLPI/Agent/Tools/MacOS.pm`
  (tools-macos area; owns running `system_profiler`, parsing XML/JSON/text
  output, ioreg parsing, plist reading, local-time-offset handling).
- `getRoutingTable`, `isSameNetwork`, `getCanonicalInterfaceSpeed` —
  `legacy/lib/GLPI/Agent/Tools/Network.pm` (tools-network).
- `getProcesses` — `legacy/lib/GLPI/Agent/Tools/Unix.pm` (tools-unix).
- `getAdobeLicenses`, `getAdobeLicensesWithoutSqlite` —
  `legacy/lib/GLPI/Agent/Tools/License.pm` (tools-license).
- `getBootTime`, `Uname`, `getFirstLine`/`getAllLines`/`getFirstMatch`,
  `canRun`, `has_file`, `empty`, `dec2hex`, `Glob`, `getCanonicalSize` —
  `legacy/lib/GLPI/Agent/Tools.pm` (shared tools; `getAllLines` scalar
  context slurps, `Tools.pm:569-585`).
- `Inventory::PowerSupplies` — `legacy/lib/GLPI/Agent/Tools/PowerSupplies.pm`
  (merge/dedupe of PSU entries, `Psu.pm:32-39`).
- `GLPI::Agent::XML` (plist parsing via `is_plist`) —
  `legacy/lib/GLPI/Agent/XML.pm` (xml area).
- Base class `GLPI::Agent::Task::Inventory::Module` — `legacy/lib/GLPI/Agent/Task/Inventory/Module.pm`
  (module registry, `runAfter`/`runAfterIfEnabled`/
  `runMeIfTheseChecksFailed` machinery, inventory object API) —
  inventory-generic/inventory area.

## Rust translation notes

- Default language: **Rust for the whole area**. No C++ candidate: none of
  the data sources needs a C/C++-only API (everything is a CLI, a plist/
  XML/JSON/SQLite file, or a property list), and the C++ cross-compilation
  cost on Linux/Windows/macOS would not be justified.
- The heavy lifting is parsing `system_profiler` output. Three formats are
  in play: XML (the default for most data types; nested arbitrary key/value
  tree where leaf nodes become hashrefs), JSON (`USB.pm:70`) and plain text
  (`Batteries.pm:38`, `Psu.pm:55`). The Rust port should therefore keep
  `getSystemProfilerInfos` (tools-macos) as a single component returning a
  generic tree (e.g. `serde_json::Value` for JSON and a small custom tree
  type from an XML parser) so all of these modules reuse it exactly as the
  Perl code does. Candidate crates: `quick-xml` or `xml-rs` for XML, `json`
  or `serde_json` for JSON — final choice belongs to the tools-macos survey
  and the plan.
- Text-output parsers (`sysctl`, `ifconfig`, `netstat -ib`, `wdutil info`,
  `diskutil`, `df -P`, `launchctl`, vendor CLIs) are regular-expression
  line parsers; the `regex` crate covers them. Keep the exact regexes from
  the Perl code and the fixtures as the acceptance criteria.
- Date handling: `OS.pm:64-66` only formats when `DateTime` is available;
  the Rust equivalent should always work (`chrono`), but must reproduce the
  same output format. Defender epoch-milliseconds conversion
  (`Defender.pm:65-72`) and the ESET 2-day heuristic (`ESET.pm:150-159`)
  need a fixed "now" injection point for tests (the Perl `test_date`
  parameter) — model it as an injectable clock, not a global.
- `sudo launchctl procinfo` (`Firewall.pm:83`): the Perl agent shells out
  with `sudo`; decide in the plan whether the Rust port keeps that (needs
  passwordless sudo for the agent user, as today) or degrades gracefully.
- The Printers ref-guard bug (`Printers.pm:28`) and the hardcoded
  `XTS_AES_128` (`Drives.pm:70`) are behaviours the tests may encode;
  replicate-as-is unless the plan says otherwise (compatibility contract).
- GLPI-version gating: `Networks.pm:31` gates the
  `IFINBYTES`/`IFOUTBYTES`/error counters on `supportsGlpiVersion('12.0.0')`;
  the port must keep the same gate to stay a drop-in replacement.
- No concurrency is required: the area is a sequence of command runs and
  parses; Perl threads are not used (the "threads (2)" inventory note is a
  grep false positive on `machdep.cpu.thread_count`).

## Open questions

1. ESET vendor binary paths and exact `upd`/`lic` invocation flags were
   catalogued from the first half of `ESET.pm` in an earlier session pass;
   the exact `legacy/.../AntiVirus/ESET.pm:LINE` for the `upd --version` /
   `--list-modules` calls was not re-verified this pass. Verify against
   `legacy/resources/macos/antivirus/eset-ees-upd-version` /
   `eset-ees-upd-list-modules` / `eset-ees-lic-status` fixtures when
   porting.
2. Does the Perl XML path for plists parse natively or shell out (the
   `is_plist` option in `GLPI::Agent::XML` was not read in this area)?
   Affects whether the Rust tools-macos component needs a native plist
   reader (e.g. the `plist` crate) or can reuse `plutil` output. Owned by
   the xml / tools-macos surveys.
3. `sudo launchctl procinfo` privilege: what is the documented
   deployment expectation (sudoers entry) so the Rust port can decide
   keep-vs-degrade. Check `legacy/` docs and the inventory area, not this
   code.
4. `format => 'json'` for `SPThunderboltDataType` (`USB.pm:70`) — which
   macOS versions emit that natively vs. need conversion by
   `getSystemProfilerInfos`; the parsing contract is owned by tools-macos.
5. Crate choices for XML (quick-xml vs xml-rs) and for plists, and whether
   `Cpanel::JSON::XS`'s laxness (e.g. `JSON::XS::true()` comparison,
   `Defender.pm:63`) needs a strictness flag in the Rust JSON crate. To be
   settled in the plan with named crates only.
6. `detectLocalTimeOffset` semantics (`Softwares.pm:39`) — whether it is a
   pure function of `TZ`/`tzfile` and how the offset is applied to
   application dates; owned by the tools-macos survey, listed here because
   `SOFTWARES` output depends on it.
