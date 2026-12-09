# Survey: `tools-win32` – Windows helper library

Scope (8 files, from `docs/port/inventory/tools-win32.md`):

| File | Lines |
|---|---|
| `legacy/lib/GLPI/Agent/Tools/Win32.pm` | 1333 |
| `legacy/lib/GLPI/Agent/Tools/Win32/KeyStore.pm` | 363 |
| `legacy/lib/GLPI/Agent/Tools/Win32/WTS.pm` | 267 |
| `legacy/lib/GLPI/Agent/Tools/Win32/NetAdapter.pm` | 242 |
| `legacy/lib/GLPI/Agent/Tools/Win32/TimeZone.pm` | 240 |
| `legacy/lib/GLPI/Agent/Tools/Win32/Users.pm` | 160 |
| `legacy/lib/GLPI/Agent/Tools/Win32/Bluetooth.pm` | 72 |
| `legacy/lib/GLPI/Agent/Tools/Win32/Constants.pm` | 22 |

Tests: `legacy/t/agent/tools/win32.t` (896), `legacy/t/agent/tools/win32/bluetooth.t`
(78). Port target: **Rust, all eight files.** No C++ is justified here (see
"Language decision" below).

Everything in this area is a Perl parsing/bridging layer over the Windows
APIs: Win32 registry, WMI (COM), WTS (Terminal Services), cfgmgr32 (device
manager), crypt32 (certificate stores), kernel32/psapi (process memory),
PowerShell, `cmd.exe`, and Windows time-zone names. The business logic that
uses it (assembling the inventory) lives in the `inventory-win32` area.

## Cross-cutting

### Remote dispatch

`Win32.pm` is the local half of a local/remote split. Several entry points
check `$GLPI::Agent::Tools::remote` and, when set, delegate to the remote
inventory object (WinRM-based, area `remoteinventory`):

- `getWMIObjects` → `getWMIObjects` on the remote object (remote dispatch at
  the top of the function, `legacy/lib/GLPI/Agent/Tools/Win32.pm:113-230`).
- Registry readers (`getRegistryValue`, `getRegistryKey`, `loadUserHive` …)
  → `getRemoteRegistryValue`, `getRemoteRegistryKey`, `loadRemoteUserHives` /
  `unloadRemoteLoadedUserHives` (`Win32.pm:232-452`).
- `runPowerShell` → remote `runPowerShell` (`Win32.pm:565-588`).

In the port, these must become an injected trait (e.g. `Win32Provider` with
local and remote implementations), matching the design already noted in the
tools-common and remoteinventory surveys. The Rust "local" implementation is
this area; the "remote" one is `remoteinventory`.

### Fake-Windows test support

`Win32.pm` fakes `Win32/Job.pm` and `Win32/TieRegistry.pm` on non-Windows
when `t/lib/fake/windows` is in `@INC` (`Win32.pm:27-39`). The tests push
that path (`legacy/t/agent/tools/win32.t:16-19`,
`legacy/t/agent/tools/win32/bluetooth.t:14-17`) and additionally mock
`Win32::API` with `Test::MockModule` (win32.t, and bluetooth.t:31-45 for
`CM_Locate_DevNodeW` etc.). Both test files skip entirely when Perl thread
support is unavailable (win32.t:22-27, bluetooth.t:20-23) because the OLE
worker and KeyStore use threads.

Consequence for the port: the ported functions must accept an injected data
source (WMI rows / registry values from fixtures, not live API calls) so the
Perl fixtures under `legacy/resources/win32` can be reused, per the
compatibility contract in `AGENTS.md`.

### Codepage handling

Several functions read/write strings in the Windows ANSI codepage, obtained
from `getLocalCodepage` (`Win32.pm:101-111`, registry
`HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage\ACP`, prefixed `cp`):
`getRegistryKeyValue` decodes REG_SZ/REG_EXPAND_SZ/REG_MULTI_SZ as UTF-16LE
(`Win32.pm:287-315`); `Users.pm` encodes/decodes profile paths and account
names (`legacy/lib/GLPI/Agent/Tools/Win32/Users.pm:31, 93, 110, 121`);
`WTS.pm` encodes message title/text for `WTSSendMessage`
(`legacy/lib/GLPI/Agent/Tools/Win32/WTS.pm:164-168`). The Rust port should
prefer the *W (wide) variants of the Win32 APIs where the Perl uses the A
variant with codepage mangling, and keep the codepath for output that the
GLPI payload must keep identical.

---

## `Win32.pm` (1333), function by function

Export list at `Win32.pm:59-79`; POD at `Win32.pm:1217-1333`.

### Module setup

- `BEGIN` (`Win32.pm:27-39`): off-Windows, load fakes from
  `t/lib/fake/windows` if present.
- Constants `KEY_WOW64_64=0x100`, `KEY_WOW64_32=0x200`, `KEY_READ=0x20019`
  (`Win32.pm:19-21`).

### `is64bit` (`Win32.pm:84-99`)

WMI `Win32_Processor.AddressWidth`; result cached, with an expiring
retry-on-failure (backoff ×2, capped at 3600 s). Called from the registry
helpers to pick the 64-bit view.

### `getLocalCodepage` (`Win32.pm:101-111`)

Registry value under `\Nls\CodePage\ACP`, returned as `cp<codepage>`; see
Cross-cutting.

### WMI: `getWMIObjects` / `_getWMIObjects` (`Win32.pm:113-230`)

- `getWMIObjects` is the public entry: remote dispatch, then
  `_getWMIObjects`.
- Moniker built as
  `winmgmts:{impersonationLevel=impersonate,(security)}!//./` plus an
  optional `altmoniker` (used, e.g., for `root/StandardCimv2` and
  `Root/Microsoft/Windows/RemoteAccess/Client`, see below).
- `ExecQuery` (WQL) or `InstancesOf` (class) depending on parameters.
- Per-instance timeout via `GLPI::Agent::Tools::getExpirationTime`
  (toolbox area), default timeout from `setupWorkerLogger`
  (`Win32.pm:944-959`).
- Optional OLE *method invoke* on a returned instance: parameters passed as
  `VT_BYREF|VT_BSTR` Variants, results bound via a `binds` array; callers in
  the users-inventory code (`GLPI::Agent::Task::Inventory::Win32::Users`,
  referenced at `Win32.pm:171`). This goes through the OLE worker below.
- Scalar string properties are `utf8::upgrade`d (`Win32.pm:115-124`).

Rust note: WMI access in the Perl is COM (`Win32::OLE`). The Rust equivalent
is COM `IWbemServices` via the `windows` crate (or the higher-level `wmi`
crate — see Open questions). The method-invoke + binds feature maps to
`IWbemClassObject::GetMethodQualifiers`/`InvokeMethod`.

### Registry (all Windows-registry reads used by the whole agent)

- `getRegistryValue` (`Win32.pm:232-285`): single value; supports `/**/`
  dynamic path segments (delegated to `_getRegistryDynamic`) and `*`
  wildcard; `required` sub-key list; remote dispatch.
- `getRegistryKeyValue` (`Win32.pm:287-315`): typed read via
  `Win32API::Registry::RegQueryValueExW` (the non-core `Win32API::Registry`
  Perl module); decodes `REG_SZ`, `REG_EXPAND_SZ`, `REG_MULTI_SZ` as UTF-16LE.
  The `required`/`root`/`file` fixture-redirect contract (toolbox pattern)
  applies: `file` supplies a fixture, `dump` records one.
- `_getRegistryValueFromWMI` (`Win32.pm:317-371`): reads registry values
  through the WMI registry classes (`EnumValues` …) with
  `VT_BYREF|VT_ARRAY|VT_VARIANT` parameters — the path used for remote
  inventory where the registry APIs are not directly reachable.
- `getRegistryKey` (`Win32.pm:373-401`): whole key → hash of
  `'/VALUE' => value`, honouring `required`.
- `_getRegistryRoot` (`Win32.pm:403-420`): maps `HKEY_*` names to numeric
  roots; adds `KEY_WOW64_64` when `is64bit` (see `Win32.pm:19-21`).
- `_getRegistryKey` (`Win32.pm:422-431`): opens a key as a
  `Win32API::Registry` object with `KEY_READ` access.
- `loadUserHive` (`Win32.pm:433-452`): for `HKU\<SID>`, skips when the key
  already opens (445), grants `SE_RESTORE_NAME`
  (`Win32API::Registry::AllowPriv`, 448), then
  `$rootKey->Load($file, $sid, { Access => KEY_READ })` (451) so profiles of
  non-logged-on users can be read; `cleanupPrivileges`
  (`Win32.pm:454-462`) drops the privilege again (remote:
  `unloadRemoteLoadedUserHives`).
- `_getRegistryDynamic` (`Win32.pm:464-514`): recursive `**` glob over key
  subtrees (used for e.g. `.../Tcpip/Parameters/Interfaces/**/VPNInterface`,
  see `getInterfaces`).

Rust note: all of this is `windows`-crate `reg`/`Advapi32` calls
(`RegOpenKeyExW`, `RegQueryValueExW`, `RegEnumKeyExW`,
`RegCreateKeyExW`/`RegLoadKey`/`RegUnloadKey`,
`AdjustTokenPrivileges`+`LookupPrivilegeValueW` for `SE_RESTORE_NAME`).
No C++ needed.

### `runCommand` (`Win32.pm:516-563`)

Runs a command under a `Win32::Job` job object; the actual launch is
`cmd.exe` wrapping a `.bat` written to `%TEMP%` in the form
`start /wait cmd /c <file>`; default timeout 7200 s. Returns
`(exitcode, output-file contents)`. Documented contract: **exit code 293 =
timed out** (POD, `Win32.pm:1314`). The job object kills the whole process
tree on timeout.
Rust note: `CreateJobObjectW`/`AssignProcessToJobObject` via the `windows`
crate (or job objects via `windows` + manual `TerminateJobObject`). 293 must
be preserved.

### `runPowerShell` (`Win32.pm:565-588`)

Writes the script to a temp `.ps1`, invokes
`powershell -NonInteractive -ExecutionPolicy Unrestricted -File`, decodes
output lines as UTF-8, returns the lines. Remote dispatch to WinRM
PowerShell.

### `getInterfaces` (`Win32.pm:590-711`)

Network adapter enumeration. Steps:

1. `Win32_NetworkAdapterConfiguration` → per-adapter "config" map (IP,
   DNS, gateway, MTU, MACADDR, DESCRIPTION, STATUS, IPDHCP, IPGATEWAY,
   DNSDomain, addresses, …).
2. Adapter objects from `MSFT_NetAdapter` (moniker
   `winmgmts://./root/StandardCimv2`, Windows 8+) falling back to
   `Win32_NetworkAdapter`.
3. Per adapter: `GLPI::Agent::Tools::Win32::NetAdapter->new(WMI => $obj,
   configurations => \@config)->getInterfaces` (submodule, below) —
   `Win32.pm:661-664` (MSFT_NetAdapter class at `Win32.pm:647`).
4. VPN extras: recursive registry scan of
   `HKLM\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces`
   for `VPNInterface`, `DhcpIPAddress`, `DhcpSubnetMask`
   (`Win32.pm:673-680`), plus `PS_VpnConnection` WMI (query at
   `Win32.pm:700`) in
   `Root/Microsoft/Windows/RemoteAccess/Client` (VPN type, status).

The output hash shape (keys `IPADDRESS`, `IPMASK`, `MACADDR`, `TYPE`,
`VIRTUALDEV`, `STATUS`, …) is part of the inventory JSON contract —
`legacy/resources/win32` fixtures and win32.t:33+ assert it.

### `getServices` (`Win32.pm:713-737`)

`Win32_Service` → `{ Name => { Name, DisplayName, Description, State,
PathName } }`.

### `FileTimeToSystemTime` (`Win32.pm:739-764`)

kernel32 via `Win32::API`; returns an 8-tuple
`(year, month, wday, day, hour, minute, second, msecond)`. Used for WMI
`LastBootUpTime`-style fields. Rust: `windows` crate `FILETIME` +
`FileTimeToSystemTimeW` (or the civil-date conversion directly).

### Process / service introspection

- `_getCurrentProcessId` (`Win32.pm:766-796`): current PID.
- `getCurrentService` (`Win32.pm:798-812`): WMI lookup of the service name
  by ProcessId.
- `getAgentMemorySize` (`Win32.pm:814-889`): `OpenProcess(0x400)` + psapi
  `GetProcessMemoryInfo` via `Win32::API::Struct`; returns
  `WorkingSetSize + PagefileUsage`; `-1` on failure.
- `FreeAgentMem` (`Win32.pm:891-913`): `SetProcessWorkingSetSize(h, -1, -1)`.

Rust note: all direct `windows`-crate calls (kernel32 + psapi);
`ProcessMemoryCounters` struct is in the `windows` crate.

### OLE worker thread (`Win32.pm:915-1153`)

`Win32::OLE` is not thread-safe in Perl; all OLE/WMI calls are serialised
through one worker thread:

- `start_Win32_OLE_Worker` (`Win32.pm:922-941`): spawns the worker thread
  and a `Thread::Semaphore`; `$SIG{KILL}` handler calls `threads->exit`.
- `setupWorkerLogger` (`Win32.pm:944-959`): reads `backend-collect-timeout`
  config → `$default_timeout` (default 180 s).
- `getLastError` (`Win32.pm:961-971`), `%known_ole_errors`
  (`Win32.pm:973-979`), `_keepOleLastError` (`Win32.pm:981-995`): HRESULT
  bookkeeping around calls.
- `_win32_OLE_Worker` (`Win32.pm:997-1054`): blocking loop over a shared
  queue, `Win32::OLE::in`/`APARTMENTSTATE` setup with `CP_UTF8`.
- `call_not_thread_safe_api_on_win32` (`Win32.pm:1056-1153`): public entry —
  enqueues the code, `cond_timedwait`s for the result; falls back to a
  single-thread (no-worker) mode when threads are unavailable; worker
  detach + retry on failure.
- `END` (`Win32.pm:1211-1214`): detaches the worker at interpreter exit.

Rust note: with proper COM initialisation (`CoInitializeEx` with the
apartment model chosen by the `windows`/`wmi` crate) this shim is **not**
required; the serialisation becomes a normal `Mutex`/single-threaded
collector if COM still demands STA. Flag in the plan as a likely *deletion*
of machinery, with the config key `backend-collect-timeout` kept (toolbox
area owns the key).

### Misc

- `newPoller`/`setPoller`/`getPoller` (`Win32.pm:1155-1167`):
  `Thread::Semaphore`-guarded shared poller object (used by the
  background-collect path; consumer in `core`/scheduler area).
- `getEventFile`/`readEventFile` (`Win32.pm:1169-1196`): create a temp
  `.evt` file path / read a temp `.evt` file then unlink it — scratch-file
  plumbing, not a real event-log parser.
- `getFormatedWMIDateTime` (`Win32.pm:1198-1209`): parses the CIM datetime
  string (`dddddd+dd-ddd`) via regex, delegates to
  `GLPI::Agent::Tools::getFormatedDate` (toolbox area); **ignores the
  timezone suffix** — the port must reproduce that.

---

## `KeyStore.pm` (363) – shared SSL CA keystore

Reads system certificate stores and keeps the parsed X.509 objects in a
process-wide shared cache for the HTTP/SSL consumers (http-server area).

- Imports (crypt32, via `Win32::API::More::Import`):
  `CertOpenSystemStoreA` (KeyStore.pm:35-42), `CertCloseStore` (44-51),
  `CertEnumCertificatesInStore` (53-55), `CertGetNameStringA` (57-59);
  typedefs `HCERTSTORE`/`HCRYPTPROV_LEGACY` (32-33); kernel32
  `GetCurrentThreadId` (355-357).
- `new` (88-106): process singleton. Supported stores, in order:
  `Mozilla::CA` (file-based), `ROOT`, `CA`, `TRUST`, `MY`
  (77-83); `Mozilla::CA` excluded from the default set (133-135).
- `loadKeyStore` (108-246): per requested store (comma-separated, legacy
  `User-/Service-/…` prefixes stripped, 120-132): open the system store,
  enumerate `CERT_CONTEXT`s; for each, read the first 48 bytes of the
  struct (`Win32::API::ReadMemory($pPrev, 3*16)`, 173), require
  `dwCertEncodingType == X509_ASN_ENCODING` (180), `ReadMemory` the DER
  `pbCertEncoded`/`cbCertEncoded` (186), parse with
  `Net::SSLeay::d2i_X509_bio` (201) into a shared array. Cache expires after
  `$params{expiration} // 3600` (241-242); certificates are only freed when
  the ref-count of lockers drops to zero (see below) or on reload (150-152).
- `loadDefaultCaFile` (248-283): loads PEM from a file into the
  `Mozilla::CA` pseudo-store (`PEM_read_bio_X509`, 271), replacing the
  previous set.
- `getCAs` (285-292): flattened list of all loaded certs.
- Locker protocol: `getNewClientUid` (294-309) → 8-hex-digit uid;
  `lockKeyStore`/`unlockKeyStore` (311-342) maintain a per-uid lock count
  and per-uid thread id (`kernel32 GetCurrentThreadId`); a store is only
  freed when `lock count == 0` **and** the cache is expired (335-341);
  `freeKeyStore` (344-353) frees everything.
- Threading: `:shared` hashes, `Thread::Semaphore` (62-68, 252),
  `shared_clone` (231, 282).

Rust note: the *shape* (process-global cache + refcounted unlock + 1 h
expiry) is what consumers rely on, not the Perl threading. In Rust this is
`OnceLock<Mutex<KeystoreState>>` and the crypt32 calls via the `windows`
crate (`CertOpenSystemStoreA` etc. — or better, `CertOpenSystemStoreW`).
Open question: whether the port even needs raw store enumeration, given
`rustls` can be backed by the Windows SChannel provider (see Open
questions); if the http-server area can use `schannel` directly, only
`loadDefaultCaFile` (explicit CA file) plus a thin compat wrapper survive.
Either way, `Mozilla::CA` from a PEM file maps to `rustls-pemfile`/
`rustls`'s `CertificateLoader` or the `openssl` crate.

## `WTS.pm` (267) – Terminal Services

- Exports `WTSEnumerateSessions`, `WTSSendMessage`, and the `ID*` result
  constants (WTS.pm:33-39); constants `IDOK..IDASYNC` (17-27),
  `WTSUserName => 5` (31), `WTS_CURRENT_SERVER_HANDLE` (13).
- `WTSEnumerateSessions` (69-115): `wtsapi32` `WTSEnumerateSessions` for
  all states (`1`), reads a `WTS_SESSION_INFO` array (struct typedef
  50-63), returns list of `{sid, name, state, user}` with `user` from
  `_WTSSessionUser` (220-224).
- `WTSSendMessage` (117-199): `wtsapi32` `WTSSendMessage`; maps
  `buttons`/`icon` option strings to `MB_*` style flags (141-157); encodes
  title/text in the local codepage (164-168); default timeout 60 s,
  default title `Notification`; returns the `ID*` response.
- `_WTSFreeMemory` (201-218), `_WTSQuerySessionInformation` (226-265):
  `WTSQuerySessionInformationW`-style call, reads the buffer, trims the
  trailing NUL (253), frees with `WTSFreeMemory`.

Consumer (out of area): the interactive-notification/UX code that warns a
logged-on user before an action (`inventory-win32`/`ux` areas call
`WTSSendMessage`). Rust: `windows` crate `wtsapi32` module
(`WTSEnumerateSessionsW`, `WTSSendMessageW`, `WTSQuerySessionInformationW`,
`WTSFreeMemory`) — use the W variants and drop the codepage step.

## `NetAdapter.pm` (242) – per-adapter interface hashing

One object per WMI adapter instance; state is the WMI hash itself plus the
matching `Win32_NetworkAdapterConfiguration` entry selected by
`InterfaceIndex`/`Index` (NetAdapter.pm:18-21, 142-146).

- `new` (10-24): requires `WMI` and `configurations`, matches the
  configuration by index, dies (returns undef) without a PnPDeviceID.
- `getInterfaces` (26-34): with addresses → one interface per address
  (`getInterfacesWithAddresses`, 75-105); otherwise only a bare interface if
  there is a MACADDR or a VPN-looking description (31) via
  `getBaseInterface` (36-73).
- `getBaseInterface` (36-73): base hash keys
  `PNPDEVICEID, MACADDR, DESCRIPTION, STATUS, dns, VIRTUALDEV`
  (39-46) plus optional `MANUFACTURER`, `MODEL`, `MTU`, `PCIID`, `GUID`,
  `DNSDomain`, `SPEED` (= `Speed / 1_000_000`, 54), `TYPE` mapped from
  IANA `InterfaceType` codes `{6,7,62,117,169 => ethernet, 56 =>
  fiberchannel, 71 => wifi}` (56-70).
- `getInterfacesWithAddresses` (75-105): per address pair, IPv4 →
  `IPADDRESS/IPMASK/IPSUBNET` (+ config `IPDHCP`, `IPGATEWAY`); IPv6 →
  `IPADDRESS6` (strip `%scope`, 94), `IPMASK6 = getNetworkMaskIPv6`,
  `IPSUBNET6 = getSubnetAddressIPv6`. IPv4/IPv6 helpers
  (`getSubnetAddress`, `getNetworkMaskIPv6`, `getSubnetAddressIPv6`,
  `$ip_address_pattern`) live in `GLPI::Agent::Tools::Network`
  (`legacy/lib/GLPI/Agent/Tools/Network.pm` — toolbox area; named here only).
- `_isVirtual` (113-132): `PnPDeviceID =~ /^ROOT/`, `MSFT_NetAdapter.Virtual`,
  `HardwareInterface`/`PhysicalAdapter`, or `RAS…Adapter` description
  (issue 1166).
- Dual-source getters, each preferring the Windows 8+ `MSFT_NetAdapter`
  property and falling back to `Win32_NetworkAdapter`:
  `_getPciid` (134-140, parses `VEN_/DEV_/SUBSYS_` from the PnPDeviceID),
  `_getManufacturer` (148-158), `_getModel` (160-170), `_getMtu`
  (174-184), `_getGUID` (186-190), `_getPNPDeviceID` (192-196),
  `_getHardwareDescription` (198-202), `_getConnectionName` (204-214),
  `_getDescription` (216-223), `_getStatus` (225-240:
  `MediaConnectState` 1 = Up else `NetConnectionStatus` 2 = Up else config
  STATUS).

Rust note: pure data mapping, no direct API calls; ports 1:1 as structs +
match arms. The two WMI property sets must both be handled (older clients
still run on Win 7, per the win32.t fixture keys).

## `TimeZone.pm` (240)

Static `%WinToIANA` table (~210 entries, TimeZone.pm:13-232) extracted from
`DateTime::TimeZone::Local::Win32 v2.05`, mapping Windows time-zone keys
(both legacy names like `Alaskan` and `… Standard Time` names) to IANA
names. `WindowsToIANA` (234-238) is a plain hash lookup with
pass-through on unknown input.

Rust note: inline the table (it is data, and the pass-through behaviour must
match byte-for-byte for the inventory payload). The IANA names are stable;
no library needed.

## `Users.pm` (160)

- `getSystemUserProfiles` (18-41): WMI `Win32_UserProfile` where
  `LocalPath IS NOT NULL AND Special=FALSE`; keeps SIDs matching
  `^S-\d+-(5-21|12-1)(-\d+)+$` with defined `Loaded` and `LocalPath`;
  normalises `\\` → `/` and **encodes the path in the local codepage**
  (Users.pm:30-31); returns `{SID, PATH, LOADED}` (LOADED normalised from
  WMI `1|true`).
- `getProfileUsername` (43-122): resolves a SID to a username in a fixed
  fallback order:
  1. `HKEY_USERS/<SID>/Volatile Environment/USERNAME` (47-53);
  2. PowerShell SID→NTAccount translate script (56-85), special-casing
     `IdentityNotMappedException` → literal `Domain deleted account` (76-79),
     other exceptions → `Unknown account` (80-81), else the part after the
     last `\` (83-84);
  3. Group Policy datastore
     `HKLM\...\Group Policy\DataStore/<SID>/0/szTargetName` (88-94);
  4. `HKLM\...\Authentication\LogonUI\SessionData` per-session
     `LoggedOnUserSID`/`LoggedOnUser` (97-112);
  5. WMI `getUsers(sid => …)` (114-116);
  6. last resort: last path segment of the profile path (118-121).
  The literals `Domain deleted account` / `Unknown account` and the
  codepage encoding of results are payload-relevant and must be preserved.
- `getUsers` (124-158): WMI `Win32_UserAccount` via moniker
  `winmgmts:\\\\.\root\CIMV2`, filtering `Disabled='False'
  Lockout='False'` plus optional `LocalAccount='True'`, `SID='<sid>'`,
  `Name='<login>'` (single quotes escaped 133-135); returns
  `{DOMAIN, NAME, ID}`. Comment warns of performance/timeout on large
  domains (142-143).

Consumer: `GLPI::Agent::Task::Inventory::Win32::Users` (inventory-win32
area). Rust note: registry steps via `windows` crate, PowerShell step via
the `runPowerShell` port, WMI via the WMI port; the fallback ladder is
plain control flow.

## `Bluetooth.pm` (72)

`getBluetoothParentInfo` (Bluetooth.pm:13-71, the whole public API):
given a Bluetooth radio's `PnPDeviceID`, walk up one level in the device
tree to report the parent (docking station / controller) manufacturer and
caption:

- Skip entirely on remote inventory (Bluetooth.pm:16-17).
- cfgmgr32 via `Win32::API`: `CM_Locate_DevNodeW`, `CM_Get_Parent`,
  `CM_Get_Device_ID_Size`, `CM_Get_Device_IDW` (Bluetooth.pm:26-33), with
  manual UTF-16LE pack/unpack of the string buffers (35-49); the parent
  DeviceID is passed through `getSanitizedString` (toolbox area) at
  Bluetooth.pm:50.
- Then a WMI `Win32_PnPEntity` query (WHERE on the escaped parent
  DeviceID, Bluetooth.pm:52-58) for `Manufacturer`/`Caption`, returned as
  `{MANUFACTURER, MODEL}` (60-63).

Rust note: `cfgmgr32` is in the `windows` crate (`CM_Locate_DevNode` etc.
— verify feature coverage, Open questions). The Perl's hand-rolled UTF-16
buffer management disappears behind `windows`-crate `PCWSTR`/`Vec<u16>`
parameters.

## `Constants.pm` (22)

`Exporter` of five update-category constants with string values
`system_component`, `application`, `update`, `security_update`, `hotfix`
(Constants.pm:8-12, export list 14-20). Pure data; port to Rust `const`s
with identical string values (consumed by the Windows update inventory,
inventory-win32 area).

---

## Test coverage (fixtures define the contract)

- `legacy/t/agent/tools/win32.t` (896): skips without Perl threads (22-27);
  pushes `t/lib/fake/windows` off-Windows (16-19); mocks `Win32::API`,
  `Win32::TieRegistry` values and WMI results with `Test::MockModule`;
  per-Windows-version fixture hashes (e.g. `7 => […]`, 33+) drive expected
  `getInterfaces` output (`dns`, `IPMASK`, `MACADDR`, `STATUS`, …), plus
  registry/WMI/PowerShell behaviour. The fixtures themselves live under
  `legacy/resources/win32` (170 files) and must be reused in place.
- `legacy/t/agent/tools/win32/bluetooth.t` (78): mocks
  `Win32::API::new`/`Call` to fake `CM_Locate_DevNodeW` and friends
  (31-45) and checks the parent-info result.
- Ported equivalents: keep the same expectations (hash shapes, exit code
  293, `Domain deleted account`, tz pass-through, interface key set) as Rust
  unit/integration tests reading the same fixture data through the injected
  data source.

## Language decision

**Rust for all eight files.** There is no Windows API in this area that is
only practical from C++:

- Registry, WTS, cfgmgr32, crypt32, kernel32, psapi, job objects, wide
  strings — all plain Win32 C-ABI, callable from Rust via the
  `windows` crate (Microsoft's own generated bindings) or `winreg`
  (registry only).
- WMI is COM; the `windows` crate covers `IWbemServices` and the
  `wmi` crate provides a higher-level wrapper — either way it is Rust, not
  C++.
- Certificate parsing (the one place OpenSSL shows up, `Net::SSLeay`) maps
  to Rust's `rustls`/`x509-cert`/`openssl`-crate ecosystem.

No C++ component is proposed; therefore no `cxx` boundary and no
cross-compilation toolchain beyond `x86_64-pc-windows-msvc`/
`x86_64-pc-windows-gnu` (already required for any Windows-targeted Rust).

## Open questions

1. **`windows` crate feature coverage** — whether the `windows` crate
   enables `wtsapi32`, `cfgmgr32`, `psapi`, `wmi` (COM) and crypt32
   functions needed here with acceptable surface area, and its current
   maintenance state. Human to confirm; I have no web access.
2. **`wmi` crate** — whether to depend on the higher-level `wmi` crate (COM
   wrapper, WQL) or drive `IWbemServices` through `windows` directly. The
   legacy code needs raw monikers (`impersonationLevel`, `altmoniker`) and
   `InvokeMethod` with `VT_BYREF`/`VT_ARRAY|VT_VARIANT` args
   (`Win32.pm:317-371`, `Win32.pm:171`), which a thin wrapper may not
   expose; if not, use `windows` COM directly.
3. **Keystore strategy** — whether the HTTP/SSL consumers (http-server
   area) can switch to `rustls` + the Windows SChannel provider, making
   most of `KeyStore.pm` unnecessary except `loadDefaultCaFile` (PEM file
   from config). Needs the http-server survey's answer; the locker/refcount
   protocol (KeyStore.pm:294-353) is only worth porting if raw
   `getCAs` consumers remain.
4. **OLE worker removal** — confirming no other area depends on
   `call_not_thread_safe_api_on_win32` being a *thread* (e.g. for
   cancellation semantics); the port can collapse it to synchronous COM
   calls, keeping only the `backend-collect-timeout` behaviour
   (`Win32.pm:944-959`).
5. **`Win32API::Registry`** is a special (non-core-Perl) module used for
   `RegQueryValueExW` and privileges; the port simply drops it in favour of
   the `windows` crate — noted so the plan does not attempt to preserve it.
6. PowerShell invocation: the Perl uses `powershell` (Windows PowerShell
   5.x), not `pwsh`. The port should keep invoking `powershell` with the
   same flags (`-NonInteractive -ExecutionPolicy Unrestricted -File`,
   `Win32.pm:565-588`) — confirm this is wanted unchanged.
