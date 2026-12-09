# Survey: inventory-win32 (Windows inventory modules)

Scope: `legacy/lib/GLPI/Agent/Task/Inventory/Win32/` (29 modules, ~5100 lines).
Pre-gathered facts (sizes, CPAN deps, external commands, 16 tests) are in
`docs/port/inventory/inventory-win32.md`; this survey records behaviour.

## How the modules fit together

Every module inherits `GLPI::Agent::Task::Inventory::Module` (the generic
module base, not the Win32 shell — each `Win32::*` file `use`s Module
directly, e.g. `legacy/lib/GLPI/Agent/Task/Inventory/Win32/OS.pm:14`).
The base interface:

- `doInventory(%params)` where `%params` carries at least
  `inventory` (the `GLPI::Agent::Inventory` object), `logger`, `datadir`,
  plus per-module options: `features` (hash of agent feature flags),
  `no_category` (skip this module's category), `registry` (user-configured
  registry items, see Registry.pm), `scan_profiles` (Softwares.pm).
- `isEnabled($params)` — most return true unless `no_category` lists their
  category.
- `use constant category => '…'` (some add `other_categories`).
- Data lands via `$inventory->addEntry(section => '…', entry => {…})` or
  `$inventory->setHardware(key => value)`.

Cross-module ordering hooks (defined in the base class, set here):

- `Win32.pm:12` — `$runAfter = ['Generic']` (the shell module for the area,
  name of this survey's shell file; it mostly just exists to order).
- `Bios.pm:17`, `Memory.pm:13` — `$runMeIfTheseChecksFailed =
  ['Generic::Dmidecode::…']`: Windows fallbacks that run when the Linux-style
  dmidecode modules found nothing (those modules are shared with the
  inventory-generic area — name and move on).
- `Batteries.pm:15` — `$runAfterIfEnabled =
  ['Generic::Dmidecode::Battery']`.

Key cross-area helpers used throughout (they live in `tools-win32` /
`tools-license`, surveyed elsewhere — cited here only as dependencies):

- `getWMIObjects(query|class, properties, method, …)` —
  `legacy/lib/GLPI/Agent/Tools/Win32.pm` (WMI via `Win32::OLE`).
- `getRegistryKey(path, required, maxdepth, is64bit, …)` and
  `getRegistryValue(path)` — same file.
- `runPowerShell(script => …, file => …)` — `Tools/Win32.pm:565-585`;
  invokes `powershell -NonInteractive -ExecutionPolicy Unrestricted -File
  $file` (`Tools/Win32.pm:581`).
- `getServices`, `getSystemUserProfiles`, `getUsers` —
  `Tools/Win32.pm` / `Tools/Win32/Users.pm` (the latter runs a PowerShell
  script at `Tools/Win32/Users.pm:56`).
- `decodeMicrosoftKey`, `getAdobeLicensesWithoutSqlite` —
  `Tools/License.pm`.
- `getInterfaces` (`Tools/Win32.pm:590`), `getBluetoothParentInfo`
  (`Tools/Win32/Bluetooth.pm`), `update_by_ids`, `dump` and friends on
  `GLPI::Agent::Tools::USB`.
- `getPCIDeviceVendor` (PCI ID database lookup, `Tools.pm` or generic area).
- `hex2dec`, `is64bit`, `canRun`, `getFormatedWMIDateTime`, `empty` —
  generic `Tools.pm` / `Tools/Generic.pm`.

## Module-by-module behaviour

### Win32.pm (shell, 26 lines)
`$runAfter = ['Generic']` (`:12`). Its `doInventory` is a no-op guard — the
module exists so the area has an ordering anchor and so `no_category` can
disable the whole family. Small: port as an empty module with the ordering
attribute.

### Hardware.pm
Computer identity. Reads `Win32_ComputerSystem` (NAME, USERDOMAIN via
`_getHardware`), then Windows ProductKey from the registry
`SOFTWARE\Microsoft\Windows NT\CurrentVersion` (`DigitalProductId` /
`DigitalProductId4`) and decodes it with cross-area
`Tools::License::decodeMicrosoftKey` (`Hardware.pm:41-55`). Supports a
WinRM-only registry method `GetBinaryValue` for the raw key bytes
(`:45-55`). Latent bug to decide on when porting: the guard
`!~ /^[0-]+$/` at `Hardware.pm:65` has an empty character class — it never
matches digits as intended; keep or fix only if the plan allows behaviour
change (prefer fix + note, since the guard is a no-op either way).
Hostname fallback: `Win32_ComputerSystem` Name → `Win32::GetComputerName`
(`:71`).

### OS.pm
`Win32_OperatingSystem` + `Win32_RestartManager`-ish extras. Notable:
- arch: `is64bit()` cross-checked against `OSArchitecture` (`OS.pm:41-44`).
- SERVICE_PACK from `BuildNumber`/`UBR` or `CSDVersion` (`:61-70`).
- VERSION / BUILD from `DisplayVersion` / `ReleaseId` (`:73-85`).
- install date: registry `InstallDate` (DWORD) → `hex2dec` →
  `getFormatedLocalTime` (`:94-104`).

### CPU.pm
Merges three sources: `Win32_Processor` (NAME, SPEED, CORES, THREADS,
ARCHITECTURE, L2/L3CACHESIZE), registry `HARDWARE\DESCRIPTION\System\CentralProcessor\<id>`
(VENDORID, FAMILY, MODEL, REV), and dmidecode entries if present. Skips
dmidecode on Win2003 and on remote inventory (`CPU.pm:59`). Non-integer
hyperthreading counts are rounded up (`:92`). QEMU/KVM detection via
VMSYSTEM (`:47-51`). Last-resort name from `$ENV{PROCESSOR_IDENTIFIER}`
(Win2000, no WMI) (`:117`).

### Bios.pm
Four WMI classes (`Win32_BIOS`, `Win32_BaseBoard`, `Win32_SystemEnclosure`
and date fallbacks). Date normalisation `YYYYMMDD` → `MM/DD/YYYY`
(`Bios.pm:24-32`); registry `BIOSReleaseDate` fallback (`:57-61`); array
values from WMI are unwrapped, whitespace-stripped, and entries failing
`isInvalidBiosValue` are deleted (`:107-112`).

### Chassis.pm
`Win32_SystemEnclosure` (+ `Win32_Chassis`). 25-entry
`%chassisType`/`@chassisType` table maps the numeric ChassisTypes to
strings (`Chassis.pm:12-38`), applied at `:59-68`. Multi-bit arrays: take
first.

### Memory.pm
`Win32_PhysicalMemory` merged with `Win32_MemoryArray` /
`Win32_MemoryArrayMappedAddress` / `Win32_PhysicalMemoryArray`; the
`__RELPATH`/`__PATH` association of a DIMM to its array/slot is done by
parsing the WMI object path with a regex (`Memory.pm:196-202`).
`MEMORYCORRECTION` is computed per array; the string "(correction)" is
appended when more than 3 correction bits (`:211-215`).

### Batteries.pm
`powercfg /batteryreport /xml /output <tmpfile>` (`Batteries.pm:66`), then
XML-parsed with `force_array => [qw(Battery)]` (`:76-80`). Entries are
merged through cross-area `GLPI::Agent::Tools::Batteries` (capacity math
lives there). On remote inventory the batteryreport XML is read from a file
(`:60-74`).

### Drives.pm
- `Win32_LogicalDisk` + `Win32_Volume`, deduplicated by deviceid
  (`Drives.pm:111-113`).
- BitLocker/TPM state from `Win32_EncryptableVolume` in the dedicated
  namespace, moniker
  `winmgmts://./root/CIMV2/Security/MicrosoftVolumeEncryption` (`:149-176`).
- DriveType 4 (RAM disk) has its filesystem forced to "ramfs" (`:73-81`).
- **Compatibility gotcha**: the volume key is misspelled `VOLUMN` in both
  logical and encrypted output (`:94`, `:134`). Preserve the typo.
- Serial number encoding: signed int32 → unsigned, `%08X`
  (`_encodeSerialNumber`, `:181-193`).

### Storages.pm
`MSFT_PhysicalDisk` (namespace `root/microsoft/windows/storage`, moniker
`winmgmts://./root/Microsoft/Windows/Storage`) with fallback to
`Win32_DiskDrive` when the MSFT class is absent (old Windows)
(`Storages.pm:26-35`). Optional SMART data via `hdparm -I /dev/hdX` —
yes, `hdparm` on Windows (from the Cygwin/MinGW bundle used to run the
agent); guarded by `canRun('hdparm')` (`:38-49`, `:61-72`). VirtualBox
serial decoding in `_getVirtualBoxSerial` (`:184-207`).

### Storages/HP.pm
Reads the HP Storage Controller "Active Support" uninstall entry from the
registry, extracts `hpacucli.exe` from the UninstallString, then defers to
cross-area `GLPI::Agent::Tools::Storages::HP` (`HpInventory`).

### Controllers.pm
Eight WMI classes for PCI/ISA/SCSI controllers. Prefers `PNPDeviceID` over
`DeviceID` when it starts with `PCI\` (`Controllers.pm:121-137`); parses
VEN_/DEV_ from the PNP ID; `PCISLOT` from
`SYSTEM\CurrentControlSet\Enum\<pnp_id>\LocationInformation` (`:65-74`).
QEMU controller entries only emitted when VMSYSTEM eq 'Physical'
(`:22`, `:33-37`).

### Registry.pm
User-configured registry items from `agent.cfg` (`registry` param).
`isEnabled` is `@{$params{registry}}` (`Registry.pm:24-28`). Six-hive table
(`:15-22`). Each item: `NAME`, `REGKEY`, `REGTREE`, `REGVALUE`
(content); backslashes in REGKEY converted to `/` (`:49`); a HASH value
becomes one entry per `KEY=VALUE` (`:55-69`). `doInventory` only fires for
items whose NAME is exactly `REGISTRY` (`:79`).

### USB.pm
Dedup key `vendorid-productid-serial` (`USB.pm:42-43`). Devices come from
WMI `CIM_LogicalDevice` with `DeviceID =~ /^USB\\VID_(\w+)&PID_(\w+)\\(.*)/`
(`:65-82`), including the `S/N:` iSerial fix (`:72`). Each device is a
`GLPI::Agent::Tools::USB` object; `update_by_ids()` (populates
VENDOR/PROD from PCI/USB ID DB) and `dump()` produce the entry — the USB ID
database lives in the tools area.

### Videos.pm
`Win32_VideoController`, deduped by NAME (`:27`). Skips Remote Display
Adapter (RDP) by `PNPDeviceID =~ /REMOTEDISPLAY/i` (`:52`). MEMORY from
AdapterRAM when > 0, RESOLUTION `HxV` (`:58-65`). PCI vendor enrichment
from the Enum registry key LocationInformation (`:67-90`).

### Sounds.pm
`Win32_SoundDevice` + name enrichment from `Win32_PnPEntity`
(`Sounds.pm:38-48`). PCI VEN_/DEV_/SUBSYS parsing; SUBSYS formatted as
`subsys:vendor` (`:64-71`); `getPCIDeviceVendor` for human names.

### Inputs.pm
`Win32_Keyboard` and `Win32_PointingDevice`, deduped by NAME.
`%mouseInterface` table (13 entries, `Inputs.pm:13-25`) maps numeric
DeviceInterface to PS/2, Infrared, USB, etc.

### Ports.pm
**Untested, legacy-only** (comment `Ports.pm:8`: "Had never been tested").
A 25-entry `@portType` table (`:14-45`, truncated listing continues past
`:46` up to ~99 entries). Maps `Win32_SerialPort` / `Win32_ParallelPort`
… the module is effectively dead weight; port only if the compatibility
contract keeps the `PORTS` section (recommend: port minimally as a table
lookup, no tests in `legacy/t` cover it).

### Firewall.pm
Profiles from registry
`HKLM\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy`
(`Firewall.pm:38`); subkeys `domain/public/standard` →
`DomainProfile/PublicProfile/StandardProfile` (`:40-44`); order
`@mappingFirewallProfiles = qw(public standard domain)` (`:16`).
`EnableFirewall` DWORD read via `GetDWORDValue` method for remote
inventory, `hex2dec` → STATUS_ON/STATUS_OFF (`:49-57`).
Profile↔connection association: NetworkList `Profiles`
(ProfileName, Category) and `Signatures` keys (`:63-110`). Uses
`Storable::dclone` on the params (cheap to drop in Rust).

### Processes.pm
`Win32_Process` (WHERE ProcessId>0) with `GetOwner` method call bound to
LOGIN/DOMAIN, `selector => 'Handle'` for WinRM compatibility
(`Processes.pm:54-66`). Skips idle process; user `user@DOMAIN` unless
DOMAIN is NT AUTHORITY or empty. CPU% per process is sampled across two
`Win32_PerfFormattedData_Procs_...`-style reads separated by
`Time::HiRes::usleep` (cross-area `getProcessCpu` helper in
`Tools/Win32.pm`); totals come from `Win32_Processor.NumberOfCores` summed
(`:38-44`) and `Win32_ComputerSystem` memory (`:46-51`).

### Users.pm
`other_categories => qw(local_user local_group)` (`Users.pm:14-15`).
Feature-gated: `WINDOWS_UPN_AS_LOGIN` from `$params{features}` (`:31`).
- LOCAL_GROUPS: WMI `Win32_Group WHERE LocalAccount='True'`, replacing
  U+2019 with ASCII apostrophe (`:97-103`).
- LOCAL_USERS: cross-area `getUsers(localusers=>1)` from
  `Tools/Win32/Users.pm` (PowerShell-backed SID enumeration).
- Logged-in users: `Win32_Process.GetOwner` filtered to
  `ExecutablePath LIKE '%\\Explorer.exe'`, `selector=>'Handle'` (`:115-137`).
- LASTLOGGEDUSER: obsolete `setHardware LASTLOGGEDUSER` block flagged
  "to be removed with 3.0" (`:68-77`).
- Last-user lookup order (feature-dependent, `:185-201`):
  `LogonUI/LastLoggedOnUser`, `LastLoggedOnSAMUser`,
  `Winlogon/DefaultUserName`, `LastUsedUsername`; Azure AD users resolved
  through `_getLastLoggedAzureADUserUPN` which walks
  `SOFTWARE\Microsoft\IdentityStore\Cache\<sid>\IdentityCache\<sid>\{SAMName,UserName}`
  (`:253-272`).
- Dedup key `lc(login).'@'.lc(domain)` (`:81-86`).

### Networks.pm
Uses cross-area `getInterfaces()` (`Tools/Win32.pm:590`) — the raw
interface data (MAC, IPs, MTU, …) is collected there; this module adds
GLPI-side stats and types.
- GLPI 12 stats gated by `supportsGlpiVersion('12.0.0')` (`:26`).
- Modern counters from `MSFT_NetAdapterStatisticsSettingData` (moniker
  `winmgmts://./root/StandardCimv2`, `:60-64`); legacy fallback
  `Win32_PerfRawData_Tcpip_NetworkInterface` — cumulative counters despite
  the "Persec"-sounding field names; the code comment at `:75-77` says the
  same (`:78-81`).
- Stats are deduped by MACADDR+DESCRIPTION because `getInterfaces`
  duplicates an interface per IP (`:129-139`).
- Same-model adapters are disambiguated with a `' _N'` suffix that must
  follow Windows enumeration order (`:117-127`).
- `TYPE` from registry
  `{4D36E972-E8F9-11D1-A756-0000F80535C1}\…\Connection` MediaSubType:
  0x1=ethernet, 0x2=wifi, 0x7=bluetooth (`:96-100`, `:147-174`).
- Bluetooth adapters (`PNPDEVICEID =~ /^BTH`) enriched with
  cross-area `getBluetoothParentInfo` (`:104-110`).
- DEFAULTGATEWAY/DNS joined with `/` after `uniq` (`:44-47`); transient
  keys `dns`/`DNSDomain`/`GUID` removed from entries (`:33-36`).

### Printers.pm
`Win32_Printer` (incl. ExtendedDetectedErrorState, PrintProcessor,
`:66-73`). Empty Name/PortName skipped (`:74`); dedup by PortName keeping
the entry whose NAME equals the port (`:78`). `@status` 0-7 and
`@errStatus` 0-16 tables (`:15-24`, `:26-43`). NETWORK/SHARED from
`$Shared`/`$Network` `^1|true$` (`:84-85`). RESOLUTION "HxV" (`:94-98`).
USB serial via `_getUSBPrinterSerial` (`:100-104`) correlating
`HKLM\SYSTEM\CurrentControlSet\Enum\USBPRINT` (PortName, ContainerID)
with `Enum\USB` (ParentIdPrefix, ContainerID) (`:125-151`); ContainerID
matched first (leading zeros stripped, `:139-144`), ParentIdPrefix as
fallback. Pseudo-serials containing `&` are rejected
(`_getUSBSerialFromPrefix`, `:228`). Output sorted by `lc(NAME)` (`:113`).

### License.pm
Category `licenseinfo`. Three sources:
1. **Office** — registry `SOFTWARE\Microsoft\Office` maxdepth 3,
   `skip_subkey ClickToRun`, with a `required` list for remote-inventory
   optimisation (`License.pm:41-47`); on 64-bit also the
   `Wow6432Node` copy (`:51-61`). Layout `x.y\Registration\<UUID>` with
   `/DigitalProductID`-family value keys; PRODUCTCODE + FULLNAME from
   ProductName, TRIAL when `ProductNameBrand =~ /trial/i` (`:139-172`).
   KEY decoded by cross-area `decodeMicrosoftKey` (`_getOfficeLicense`,
   `:200`). `_getOfficeLicense` also reads `/ProductID`, `/SPLevel`,
   `/OEM`, and collects COMPONENTS from `*NameVersion` value keys
   (`:201-221`).
2. **Adobe PCD** — `cache.db` via cross-area
   `getAdobeLicensesWithoutSqlite` (`Tools::License`); 64-bit path switch
   to `Program Files (x86)` (`:50-63`).
3. **ESET** — `_getESETLicense` reads `WebLicensePublicId, ProductName,
   ProductVersion, InstallDir` (`:226-233`).
4. **WMI `SoftwareLicensingProduct`** (moniker
   `winmgmts:\\\\.\\root\\CIMV2`, `:92-100`), OS entry skipped (`:104`),
   then merged with the registry Office data keyed by `lc(ID)` with
   PRODUCTCODE re-targeting and a 5-char partial-product-key suffix
   compare (`:106-131`); WMI KEY = `sprintf("XXXXX-XXXXX-XXXXX-XXXXX-%s",
   partial)` when the partial is 5 chars (`:181-183`); OEM from
   `ProductKeyChannel =~ /OEM/i` (`:188`).

### AntiVirus.pm
Vendor detection with layered fallbacks:
1. **WMI SecurityCenter** — iterate namespaces `SecurityCenter` then
   `SecurityCenter2` (Win7 needs SC2; comment `:29-30`), moniker
   `winmgmts:{impersonationLevel=impersonate,(security)}!//./root/<ns>`,
   class `AntiVirusProduct` (`:31-41`). `productState` (a hex string) is
   decoded byte-wise: low byte `^1.$` → ENABLED, byte 2 `^00$` → UPTODATE
   (`:53-63`). Defender version fallback (`:70-73`).
2. **Uninstall registry** — VERSION/COMPANY from
   `_getAntivirusUninstall` (cross-helper in the same file).
3. **Service-scan fallback** — if nothing is enabled, scan
   `getServices` for vendor service names (`WinDefend`, `cyserver`,
   `EPSecurityService`, `masvc` (Trellix), `SentinelAgent`,
   `CSFalconService`) and extract PATHNAME with a regex (`:129-189`).
4. **Vendor commands** (dispatch by name regex, `:94-116`):
   - McAfee/Trellix: `"$command" /i` (`:288`); command located at
     `:144` (cytool = Cortex), `:151` (product.console = Bitdefender),
     `:161` (CmdAgent = McAfee).
   - Bitdefender: `product.console.exe /c GetVersion|GetUpdateStatus
     product|antivirus`; UPTODATE when `lastAttemptedTime` ==
     `lastSucceededTime` for both product and antivirus (`:537-553`);
     install path from Wow6432Node GUID uninstall subkeys (`:517-532`);
     registry fallback `BitDefender/About` ProductVersion plus scan of
     `Antivirus_(\d+)_(\d+)/Plugins/update.txt` "Signature number"
     (`:559-589`).
   - ESET: expiry date formatted `%02d/%02d/%04d` (`:507-508`).
   - Cortex: `cytool.exe info` / `info query`, pattern
     `^Content Version:\s+(\S+)$` (`:687-698`).
   - SentinelOne: `SentinelCtl.exe status`, parses `Monitor Build id:`
     and `Disable State: Agent disabled`; UPTODATE=ENABLED assumption
     (`:706-715`).
   - CrowdStrike: `CSSensorSettings.exe --version`, pattern
     `^CsSensorSettings Version: ([0-9.]+)$` (`:723-727`).
   - `_getSoftwareRegistryKeys` tries Wow6432Node then the 64-bit path,
     with an optional name-filter callback (`:735-761`).
Dedup NAME+VERSION (`:91`).

### Softwares.pm
Module-level state: `%seen` (dedup) and `$remoteInventory`
(`Softwares.pm:14-15`), set from `$inventory->getRemote()` (`:27`).
Flow:
1. `_loadUserSoftware` per user profile when `scan_profiles` is set, via
   cross-area `GLPI::Agent::Tools::Win32::Users::getSystemUserProfiles`
   (`:42-56`); per-profile HKCU `Software\Microsoft\Windows\CurrentVersion\Uninstall`
   in 32-bit view.
2. On 64-bit: 32-bit HKLM view
   `SOFTWARE\Wow6432Node\…\Uninstall` with `is64bit => 0` (`:58-66`), then
   `_processMSIE(is64bit=>0)`, then user software 32-bit.
3. 64-bit HKLM `SOFTWARE\…\Uninstall` (`_getSoftwaresList`, `:195-208`)
   with the same `required` value list (remote-inventory optimisation)
   and `%mapping` NAME/COMMENTS/HEPLINK/… (`:214-223`).
4. `_processMSIE` (`:345-…`): reads `svcVersion`/`Version` from
   `SOFTWARE[\<Wow6432Node>]\Microsoft\Internet Explorer` maxdepth 0;
   key last-write date used as INSTALLDATE locally only.
5. Hotfixes from `SOFTWARE\Microsoft\Windows NT\CurrentVersion\HotFixes`
   (`_getHotfixesList`, `:296`).
6. `_getSqlEdition` / `_getSqlInstancesVersions` (`:381`, `:408`) patch SQL
   Server entries with edition/instance info from their own registry keys.
7. **UWP / AppX packages**: `_getAppxPackages` (`:441`) runs a PowerShell
   script embedded in `__DATA__` (`:428-430`; the script is truncated to an
   ~8000-char limit — comment there), gated by `canRun('powershell')`
   (`:444`), via cross-area `runPowerShell(script => …, file =>
   $params{file} # for tests)` (`:447-451`). Output format: `KEY: value`
   blocks separated by blank lines; entries get `FROM => 'uwp'`; packages
   without NAME are dropped with debug2 (`:460-471`); INSTALLDATE
   truncated to `^([0-9/]+)` then `_dateFormat` (`:479-483`); publisher
   PUBID→PUBLISHER map with a hardcoded `tf1gferkr813w => AutoDesk`
   (`:516-533`). The script itself embeds C# `SHLoadIndirectString`
   (shlwapi.dll via Add-Type) to resolve localised indirect strings and
   sets UTF-8 console encoding (`:537-563`).
Dedup: NAME+ARCH+VERSION (`_addSoftware`, `:340`), skipping empty NAME.

## Data sources summary (porting checklist)

| Source | Where |
|---|---|
| WMI, `root\CIMV2` default | Hardware, OS, CPU, Bios, Chassis, Memory, Drives, Storages, Controllers, Processes, Users, Networks, Printers, License |
| WMI `root/Microsoft/Windows/Storage` (MSFT_PhysicalDisk) | Storages.pm:26-35 |
| WMI `root/CIMV2/Security/MicrosoftVolumeEncryption` | Drives.pm:149-176 |
| WMI `root/SecurityCenter{,2}` with `(security)` moniker | AntiVirus.pm:31-41 |
| WMI `root/StandardCimv2` (MSFT_NetAdapterStatisticsSettingData) | Networks.pm:60-64 |
| WMI method call `GetOwner` (processes, users) | Processes.pm:54-66, Users.pm:115-137 |
| Registry HKLM (both 32/64 views, `is64bit` option) | everywhere |
| Registry HKCU per user profile (software) | Softwares.pm `_loadUserSoftware` :113 |
| `powercfg /batteryreport /xml` | Batteries.pm:66 |
| `hdparm -I /dev/hdX` (guarded by canRun) | Storages.pm:38-72 |
| `hpacucli.exe` (path from UninstallString) | Storages/HP.pm |
| Vendor CLI: cytool.exe, product.console.exe, CmdAgent.exe, SentinelCtl.exe, CSSensorSettings.exe | AntiVirus.pm:144-174 |
| `powershell -NonInteractive -ExecutionPolicy Unrestricted -File <tmpfile>` | via `runPowerShell` (Tools/Win32.pm:565-585), used by Softwares.pm:447, Users tooling |

## Ordering / scheduling hooks to port

- `$runAfter` (Win32.pm:12), `$runMeIfTheseChecksFailed` (Bios.pm:17,
  Memory.pm:13), `$runAfterIfEnabled` (Batteries.pm:15) — the generic
  module scheduler resolves these; the Rust port's scheduler must
  replicate the semantics (fallback-on-empty, after-when-enabled).
- Module order within a run is otherwise alphabetical by module name in
  the base scheduler (see inventory-generic survey).

## Compatibility gotchas (must preserve unless plan says otherwise)

1. Misspelled `VOLUMN` key in Drives.pm (`:94`, `:134`).
2. `productState` hex-string byte hacks in AntiVirus.pm (`:53-63`).
3. `Win32_PerfRawData` counters are cumulative despite field-name
   suggestions — Networks.pm comment `:75-77`.
4. AppX PowerShell script truncated to ~8000 chars (Softwares.pm:430).
5. `' _N'` adapter suffix ordering (Networks.pm:117-127).
6. Office registry↔WMI merge keyed by `lc(ID)` + 5-char key suffix
   (License.pm:106-131).
7. `selector => 'Handle'` on GetOwner calls — required for WinRM.
8. Last `doInventory` guard `NAME eq 'REGISTRY'` in Registry.pm:79.
9. Ports.pm is untested legacy; keep or drop per plan.
10. Obsolete LASTLOGGEDUSER hardware key (Users.pm:68-77) — "to be removed
    with 3.0"; the port is post-3.0, plan decides.

## Rust porting recommendations

**All Rust. No C++ component found in this area.**

- WMI: everything goes through the existing cross-area WMI helper
  (`getWMIObjects`). That helper is a `tools-win32` decision — this area
  only needs a `WmiQuery` abstraction (query/class, properties, optional
  method call with binds, namespace/moniker). Rust `wmi` crate or raw
  COM via `windows` crate + `com` are the candidates; the decision belongs
  to the tools-win32 survey. See "Open questions".
- Registry: same — one cross-area helper with `is64bit` view selection,
  `required`-value projection (for remote inventory), `maxdepth`, and
  binary/DWORD/REG_SZ/multi-STRING read. Rust: `winreg` crate is the
  obvious fit (covers 32/64 views); remote-inventory reads go over the
  server-side Perl agent's `getRegistryKey`-equivalent methods, which is a
  protocol concern, not a local one.
- PowerShell: one cross-area `runPowerShell` equivalent (spawn
  `powershell.exe -NonInteractive -ExecutionPolicy Unrestricted -File`);
  the only in-area scripts are the AppX one (Softwares.pm) and the user
  enumeration (Users tooling). No Rust-alternative problem — this is
  literally "write a .ps1, run it, parse text".
- External commands (powercfg, hdparm, hpacucli, vendor CLIs): plain
  `std::process::Command`. Vendor output parsing is regex work — Rust
  `regex` crate.
- The `%seen`-style dedups, status tables, merge algorithms are all plain
  data structures.
- Testing: the 16 tests in `legacy/t/tasks/inventory/windows/` plus
  fixtures in `legacy/resources/win32/` define expected entries; they
  inject WMI/registry data through mock objects (see the `file`/`registry`
  params used e.g. by Softwares.pm:447, AntiVirus registry `required`
  lists). The Rust port needs an equivalent injection seam (a trait or
  feature flag returning canned WMI/registry fixtures) — this is the
  single biggest cross-cutting engineering decision in the area.

## Open questions

1. **WMI from Rust — which crate?** Candidates as of writing: the `wmi`
   crate (stable, COM-based), and the `windows`/`com` stack doing
   `IWbemServices::ExecQuery` by hand. I have not verified current
   maintenance status of either (no web access). The tools-win32 survey
   should settle this since the WMI helper is shared; this area's
   requirement list (monikers incl. `(security)` impersonation, method
   invocation with out-params, multi-namespace iteration) is the spec.
2. **`winreg` crate suitability** for the `getRegistryKey` projection
   semantics (recursive, `required` value list, 32/64-bit views, binary
   values). Likely fine; verify API coverage when planning.
3. Does the compatibility contract require keeping the `PORTS` section
   (Ports.pm, untested) and the obsolete `LASTLOGGEDUSER` hardware key?
4. `hdparm` on Windows only works when a Cygwin/MinGW environment is
   present (it is on the standard agent install). Should the Rust port
   keep SMART collection at all, or replace with `wmic`/WMI storage SMART?
   Preserving output byte-for-byte argues for keeping `hdparm`
   invocation.
5. The ~8000-char PowerShell truncation (Softwares.pm:430): is that a
   hard limitation (e.g. WinRM command length) or an artefact? Must be
   understood before porting the AppX script, or it should be preserved
   verbatim as a data file.
6. SentinelOne `UPTODATE = ENABLED` assumption (AntiVirus.pm:714-715) —
   deliberate; confirm it stays.
