# Survey: tools-common

## Purpose

`tools-common` is the platform-neutral toolbox shared by every other area of the
GLPI Agent: the command/file runner, string and hardware-value canonicalizers,
device "smart objects" (USB devices, screens, batteries, power supplies,
part numbers), lazily loaded hardware identifier databases, a vendored archive
extractor, and small miscellaneous helpers (UUID, hostname, IPMI FRU, mobile
country codes, expiration time). It contains no inventory logic of its own; it
is consumed by the Linux/Win32/macOS tool modules, the inventory task, the SNMP
agent and the deploy task. The whole area is 36 files / 5,548 lines (per
`docs/port/inventory/tools-common.md`).

## File inventory

Top level (15 files), `legacy/lib/GLPI/Agent/Tools/`:

| File | Lines | Role |
|---|---|---|
| `Tools.pm` | 996 | Exporter base of the area: command/file runner, canonicalizers, version/hex/list/time helpers, `runFunction`, `$remote` indirection |
| `Archive.pm` | 1203 | Vendored copy of CPAN `Archive::Extract` v0.88 (stated at `legacy/lib/GLPI/Agent/Tools/Archive.pm:3-5`) with GLPI cleanup |
| `Generic.pm` | 583 | dmidecode/lspci/hdparm parsers + lazily loaded `pci.ids`/`usb.ids`/EDID-vendor databases |
| `Batteries.pm` | 261 | Battery canonicalizers plus `Battery`/`Inventory::Batteries` merge-and-dump objects |
| `License.pm` | 214 | Adobe license parsers and Microsoft product-key decoder |
| `USB.pm` | 214 | USB device object with self-registering manufacturer subclasses |
| `PartNumber.pm` | 194 | PartNumber base class with self-registering manufacturer subclasses |
| `PowerSupplies.pm` | 178 | Mirror of `Batteries.pm` for `POWERSUPPLIES` sections |
| `Screen.pm` | 171 | Screen object wrapping a parsed EDID, manufacturer subclass map |
| `IpmiFru.pm` | 161 | `ipmitool fru print` parser and FRU→inventory field mapper |
| `Hostname.pm` | 121 | `getHostname` plus remote FQDN/domain helpers; Win32 DLL pinning |
| `Expiration.pm` | 54 | Global soft-expiration time used with `runFunction` timeouts |
| `UUID.pm` | 43 | Thin wrapper over `Data::UUID` (v4 + v5-DNS) |
| `Virtualization.pm` | 36 | VM status constants + `getVirtualUUID` (sha1) |
| `Constants.pm` | 16 | `STATUS_ON`/`STATUS_OFF` (`legacy/lib/GLPI/Agent/Tools/Constants.pm:8-9`) |

Subdirectories (21 files):

- `Standards/MobileCountryCode.pm` (272): ITU E.218 MCC→country table
  (`legacy/lib/GLPI/Agent/Tools/Standards/MobileCountryCode.pm:8-10`, table at
  `:16-258`, `getCountryMCC` at `:260-270`).
- `Screen/{Acer,BenQ,Eizo,Goldstar,Neovo,Philips,Samsung}.pm` (7): per-brand
  serial/EISA overrides of `Screen` (e.g. `Screen/Samsung.pm:9-13`).
- `USB/{Dell,Gertec,HP}.pm` (3): per-brand USB `supported()`/`update()` overrides.
- `Storages/HP.pm` (119): `hpacucli` RAID controller parser, exported as an
  inventory-module entry point `HpInventory`.
- `PartNumber/{Dell,Elpida,Hynix,KingMax,Micron,Patriot,Positivo,Samsung,Timetec}.pm` (9):
  RAM part-number regex decoders (speed/type/revision).

## Key abstractions

### 1. The command/file runner (`Tools.pm`)

`getFileHandle` (`legacy/lib/GLPI/Agent/Tools.pm:452`) is the area's core I/O
primitive. It accepts `file`, `command` or a bare string, honours a `local`
flag, and:

- branches to the remote host when `$remote` is set and `local` is not
  (`:458-459`, `$remote->getRemoteFileHandle`);
- runs commands via a one-way pipe (`open($handle,'-|',...)` at `:497`/`:501`);
- forces `LC_ALL=C`/`LANG=C` (`:484-485`) so downstream parsers see stable
  output;
- strips `LD_LIBRARY_PATH`/`LD_PRELOAD` when running under AppImage
  (`:488-489`);
- enforces timeouts by installing `$SIG{ALRM}` (`:510`);
- appends `2>/dev/null` (or `2>nul` on `MSWin32`) unless `nostderr`
  (flag documented at `:451`).

On top of it sit `getAllLines`, `getFirstLine`-style readers used by every
parser in the area (e.g. `Generic.pm:38`, `IpmiFru.pm:67`, `Storages/HP.pm:43`),
and `canRun` (`Tools.pm:596`, remote variant `remoteCanRun` at `:599`).

`runFunction` (`Tools.pm:681-716`) is a dynamic dispatcher: it optionally
`require()`s a module (`:688`), arms `alarm` + `setExpirationTime` (`:701-703`),
and calls `&{ $module . '::' . $function }` with hash/array/scalar params
(`:706-711`). External callers (other areas): `Task::Inventory.pm:443` and
`:539`, `Task::Collect.pm:188`, `SNMP/Hardware.pm:533`.

### 2. The `$remote` indirection

`our $remote` (`Tools.pm:72`), set through a setter (`:77`) and cleared
(`:81`), switches every filesystem/execution helper between local and
remote-inventory mode: `OSNAME`→`$remote->OSName` (`:84-86`), `Glob`→
`remoteGlob` (`:93-103`), folder/file/link tests→`remoteTestFolder/File/Link`
(`:106-127`), `stat`→`remoteFileStat` (`:132-134`), `readlink`→
`remoteReadLink` (`:139-140`), user enumeration→`remoteGetNextUser`
(`:144`), `canRun` (`:599`), and the runner itself (`:458-459`). The remote
object belongs to the `remoteinventory` area; this area only defines the shape
of the interface it needs.

### 3. Canonicalizers

Pure string/number normalisers, all in `Tools.pm` unless noted:
`getCanonicalManufacturer` (`:202`), `getCanonicalSpeed` (`:261`),
`getCanonicalInterfaceSpeed` (`:285`), `getCanonicalSize` (`:305`, output is
an integer megabyte string, cf. `DISKSIZE => '74300'` expected in
`legacy/t/agent/tools/storages/hp.t:30`), `getCanonicalPower` (`:345`), plus
`compareVersion` (`:364`), `glpiVersion` (`:383`), `getUtf8String` (`:391`),
`getSanitizedString` (`:413`), `trimWhitespace` (`:424`), `hex2char`/
`hex2dec`/`dec2hex` (`:606-635`), and List::MoreUtils-style `any`/`all`/
`none`/`uniq`/`first` (`:159`, `:638-665`). `Batteries.pm` adds
`sanitizeBatterySerial` (`:31-49`), `getCanonicalVoltage` (`:51-62`, mV) and
`getCanonicalCapacity` (`:64-88`, mWh; mAh/Ah need the voltage). These
functions define the values that end up in the inventory JSON, so their output
format is part of the compatibility contract.

### 4. Self-registering "smart objects"

Three object families use the same pattern: a base class discovers
manufacturer subclasses by globbing `*.pm` in its own directory, `require`s
each one, and re-blesses instances when a subclass claims the device:

- `USB.pm`: discovery at `legacy/lib/GLPI/Agent/Tools/USB.pm:27-54`, hooks
  `enabled()` (`:62-64`), `supported()` (`:67`), `update()` (`:70`);
  `update_by_ids` fills caption/manufacturer from the `usb.ids` database
  (`:72-94`); `skip()` drops all-zero vendor ids (`:121-126`); `dump()`
  emits `CAPTION/NAME/VENDORID/PRODUCTID/SERIAL/MANUFACTURER` (`:128-143`).
- `PartNumber.pm`: discovery sorted by `priority` (default 50) at
  `legacy/lib/GLPI/Agent/Tools/PartNumber.pm:26-47`, `match()` filters by
  category / mm_id / manufacturer and applies the subclass `match_re`
  (`:56-87`); subclasses expose `get()`, `speed()`, `type()`, `revision()`
  (`:91-109`).
- `Screen.pm`: fixed manufacturer→subclass map keyed on the EDID 3-letter
  code (`legacy/lib/GLPI/Agent/Tools/Screen.pm:50-58`), re-bless via
  `_overloaded` (`:60-73`); base implements serial selection
  (13-byte ASCII serial preferred, 0x0A truncation for Lenovo, `%08x` numeric
  fallback, `:29-37`), `week_year_manufacture` with week-255 rule (`:89-94`)
  and caption cleanup (`:96-110`). Subclasses override `serial`/`altserial`,
  e.g. Samsung EISA-id dependent byte-order swaps
  (`legacy/lib/GLPI/Agent/Tools/Screen/Samsung.pm:9-70`).

`Batteries.pm` and `PowerSupplies.pm` use a second pattern: a device object
(`Battery` `:163-229` / `PowerSupply` `:101-161`) with a `deviceid`
(serial+manufacturer+model, `Batteries.pm:183-187`; vendor+serial,
`PowerSupplies.pm:121-124`), a field-preserving `merge()` and a `dump()` whose
field list is *derived from the Inventory object*
(`batteryFields` `Batteries.pm:20-29`, `powersupplyFields`
`PowerSupplies.pm:17-26`). The Perl files deliberately split the secondary
package names across lines so CPAN sees a single module
(`Batteries.pm:90-93`, `PowerSupplies.pm:29-30`).

### 5. Hardware identifier databases (`Generic.pm`)

Lazily loaded, process-cached lookup tables
(`legacy/lib/GLPI/Agent/Tools/Generic.pm:26-30`): `pci.ids` vendors/classes
(`_loadPCIDatabase` `:381`), `usb.ids` (`_loadUSBDatabase` `:390`),
EDID-vendor codes (`_loadEDIDDatabase` `:433`), all read via `_getIdsFile`
(`:347`) from `/usr/share/misc` and `/usr/share/hwdata` on Linux
(`:342-344`), with a `datadir` override used by tests
(`legacy/t/agent/tools/generic.t:9217`). Parsers built on `getAllLines`:
`getDmidecodeInfos` (DMI type blocks, `:32-44`), `getCpusFromDmidecode`
(`:109`), `getHdparmInfo` (`:209`), `getPCIDevices` (`:246`), and
`isInvalidBiosValue` (`:80`).

### 6. Vendored archive extractor (`Archive.pm`)

A copy of `Archive::Extract` 0.88 (`Archive.pm:3-5`). Type is guessed from the
file name in `type_for` (`:115-128`; TGZ/TAR/GZ/ZIP/TBZ/BZ2/Z/LZMA/XZ/TXZ).
`extract` (`:157-269`) distinguishes compressed-file targets (output is a
file, `:169-189`) from archive targets (output is a directory), then tries,
per type, a pure-Perl extractor (CPAN `Compress::*`, `Archive::Tar`,
`Archive::Zip`, e.g. `:576`, `:813`) and/or the external binary
(`gzip`/`tar`/`unzip`/`bunzip2`/`uncompress`/`unlzma`/`unxz`, `bin_*` at
`:286-293`), with `PREFER_BIN` ordering (`:228`). The extraction runs after a
`chdir` into the target with restore (`:200-266`). The file's later half
(`:271-1203`) is the per-type `bin`/`pp` extractor implementations.

### 7. Miscellaneous helpers

- `IpmiFru.pm`: `getIpmiFru` runs `ipmitool fru print`
  (`legacy/lib/GLPI/Agent/Tools/IpmiFru.pm:55`), caches the parsed result in a
  package global (`:50`, cleared when a test `file` is given, `:59-62`);
  `parseFru` (`:102-140`) maps FRU fields through a `MAPPING` table
  (`:18-48`) into inventory fields, running canonicalizers and PartNumber
  validation (`:119-136`).
- `License.pm`: `_decodeAdobeKey` transposition cipher
  (`legacy/lib/GLPI/Agent/Tools/License.pm:19-41`); `getAdobeLicenses`
  parses a sqlite-style `<>`-delimited export (`:43-82`);
  `getAdobeLicensesWithoutSqlite` regexes the binary Adobe license DB
  (`:84-124`); `decodeMicrosoftKey` decodes the 15-byte product key at offset
  808 (or 52) with base-24 arithmetic and an optional `N`
  (`:127-188`).
- `UUID.pm`: v4 random, v5-from-name (DNS namespace), lowercase string form
  and a UUID string regex (`legacy/lib/GLPI/Agent/Tools/UUID.pm:18-41`).
- `Virtualization.pm`: `getVirtualUUID` = `sha1_hex(machineid . name)`
  (`legacy/lib/GLPI/Agent/Tools/Virtualization.pm:24-34`) plus VM status
  constants.
- `Expiration.pm`: set/get a global soft expiration used alongside `alarm`
  (`legacy/lib/GLPI/Agent/Tools/Expiration.pm:15-32`).
- `Hostname.pm`: `getHostname` branches on `$remote`
  (`getRemoteFQDN`/`getRemoteHostname`, `legacy/lib/GLPI/Agent/Tools/Hostname.pm:36-42`);
  on Windows it preloads `Win32::API` and disables DLL release for kernel32
  (`:19-28`) — a Windows-only concern that belongs to `tools-win32`.
- `Standards/MobileCountryCode.pm`: static table + `getCountryMCC`, unknown
  1xx/2xx/8xx codes return `'Reserved'`
  (`legacy/lib/GLPI/Agent/Tools/Standards/MobileCountryCode.pm:260-270`).
- `Storages/HP.pm`: exported as an inventory module (`use parent
  'GLPI::Agent::Task::Inventory::Module'`,
  `legacy/lib/GLPI/Agent/Tools/Storages/HP.pm:8`); `HpInventory`
  (`:20-37`) walks `hpacucli` slots/drives (`:39-71`) and normalises drive
  output into a `STORAGES` entry (`:73-117`); it sets
  `INFOMGR_BYPASS_NONSA=1` to speed up startup (`:18`).

## CPAN dependencies

Per `docs/port/inventory/tools-common.md`: `UNIVERSAL::require` (dynamic
submodule loading, e.g. `PartNumber.pm:28`), `File::Basename`, `File::Spec`,
`File::stat` (`Generic.pm:8`), `Compress::Zlib`, `IO::Uncompress::Bunzip2`
(`Archive.pm:524`), `IO::Uncompress::UnXz` (`:539`), `IO::Uncompress::UnLzma`,
`Compress::unLZMA`, `IPC::Cmd` (`Archive.pm:10`), `FileHandle`, `File::Path`,
`File::Glob` (`PartNumber.pm:33`, `USB.pm:32`), `Data::UUID`
(`UUID.pm:8`), `File::Which`, `Archive::Tar` (`Archive.pm:576`), `IO::Zlib`,
`Archive::Zip` (`Archive.pm:813`), `Net::Domain`, `Digest::SHA`
(`Virtualization.pm:31`). Core modules also used: `Cwd` (`Archive.pm:9`),
`Encode` (`Hostname.pm:8`), `English`, `parent`, `constant`.

## External commands and data files

Commands invoked through the runner (per inventory): `dmidecode`
(`Generic.pm:34`), `lspci` (`Generic.pm:246` area), `hdparm`
(`Generic.pm:209`), `hostname` (Hostname.pm, local path), `ipmitool fru print`
(`IpmiFru.pm:55`), `uname`; plus the `hpacucli` subcommands
`ctrl all show` / `ctrl slot=N pd all show` / `ctrl slot=N pd D show`
(`Storages/HP.pm:42,58,76`) and the archive binaries `gzip`, `tar`, `unzip`,
`bunzip2`, `uncompress`, `unlzma`, `unxz` (`Archive.pm:286-293`). Data files:
`/usr/share/misc` and `/usr/share/hwdata` (`Generic.pm:342-344`) containing
`pci.ids`, `usb.ids` and the EDID vendor table; test fixtures under
`legacy/resources/generic/{dmidecode,lspci,hdparm}/`
(`legacy/t/agent/tools/generic.t:9191-9210`) and `legacy/t/share`
(`legacy/t/agent/tools/generic.t:9217`).

## Tests

Seven legacy tests define expected behaviour (per inventory):

- `t/agent/tools.t` – Tools.pm helpers: canonicalizer, hex and version checks
  (`:181-386`) and `runFunction` dynamic loading + timeout
  (`:381-400`, e.g. "indirect infinite loop function execution, timeout" at
  `:400`).
- `t/agent/tools/generic.t` – ~9,200 lines: large inline expected-value tables
  (`:11` ff.) plus fixture-driven dmidecode/lspci/hdparm/EDID tests
  (`:9191-9217`).
- `t/agent/tools/archive.t` – extraction round-trips (uses
  `Test::Exception`/`Test::NoWarnings`, `:13-15`).
- `t/agent/tools/license.t` – Adobe sqlite export (`:64`), binary Adobe DB
  (`:71`) and Microsoft key decode vectors (`:80`).
- `t/agent/tools/storages/hp.t` – expected slots/drives/storage tables for
  three `hpacucli` fixtures (`:14-55`), including canonicalized
  `DISKSIZE`/`MANUFACTURER` values (`:30-32`).
- `t/agent/tools/usb.t` – named USB device cases with expected `dump`
  (`:36-51` ff.), uses `Test::MockModule`.
- `t/06pod-listed-categories.t` – author-only consistency test that runs
  `bin/glpi-agent --list-categories`, expects 37 categories
  (`:12-29`) and cross-checks the POD (`:31-35`). It indirectly exercises the
  category registry that includes `Storages/HP.pm`'s `HpInventory`.

Fixtures live in `legacy/resources` and are reused in place per the
compatibility contract in `AGENTS.md`.

## Rust port notes

Language choice: **Rust for the whole area; no C++ justification found.**
Every CPAN dependency has a Rust equivalent of comparable or better quality,
and the only component with a plausible C++ argument (the archive extractor)
becomes simpler in Rust, not harder:

- **Command runner** – one small `exec` module wrapping
  `std::process::Command` with the three input modes, `LC_ALL=C` env, stderr
  discard, and a timeout that kills the child (spawner + watchdog, replacing
  Perl's `alarm`). The AppImage `LD_*` stripping
  (`Tools.pm:488-489`) is retained as a one-line env guard. This is the single
  choke point every parser depends on, so it should be built and tested first.
- **`$remote` indirection** – a trait (e.g. `HostOps`) with the methods observed
  (`os_name`, `glob`, `test_folder/file/link`, `file_stat`, `read_link`,
  `next_user`, `file_handle`, `can_run`, `remote_fqdn/hostname`); a local
  implementation plus the remote one (supplied by the `remoteinventory` area).
  The runner takes the trait rather than a global, which also removes the
  package-global state at `Tools.pm:72`.
- **`runFunction`** – a name-keyed function registry (static table of
  `(category/module, function, closure)`) or an enum of task modules; the
  timeout wrapper maps directly. Callers (`Task::Inventory`, `Task::Collect`,
  `SNMP/Hardware`) adapt to the registry API.
- **Canonicalizers and parsers** – pure functions, straightforward
  line-by-line port; the legacy tests pin exact output formats. Keep byte-for-
  byte behaviour of `trimWhitespace`, `getSanitizedString`,
  `getCanonicalSize` etc., since these values flow into the inventory JSON.
  `Generic.pm`'s database loaders become lazy cached `HashMap`s loaded from
  the same on-disk `pci.ids`/`usb.ids`/EDID files (the files stay the source
  of truth; no format change).
- **Smart objects** – the Perl runtime `*.pm` glob discovery
  (`PartNumber.pm:33`, `USB.pm:32`) becomes a **static registry** of subclass
  implementations per manufacturer. For the shipped tree this is
  behaviour-identical; it only diverges if someone installs extra subclass
  `.pm` files at runtime (see Open questions). EDID/USB/PartNumber subclass
  logic (e.g. `Screen/Samsung.pm:9-70`) ports unchanged.
- **Archive extractor** – replace the vendored module with the pure-Rust stack
  `flate2`, `bzip2`, `xz2`, `zip`, `tar`. This removes all seven external
  binaries, the bin/pp fallback machinery and the `chdir` dance
  (`Archive.pm:200-266`); the public surface to preserve is "extract this
  file/directory into this directory, report files extracted". No C++ is
  needed: none of these formats requires an external toolchain in Rust.
- **Key decoders** – `License.pm` ports directly with 16-bit integer math;
  `decodeMicrosoftKey`'s Perl `/` (fractional, then truncated by `|`) is
  exactly floor division for these positive values, so `u16` `/` and `%` by 24
  reproduce it – the vectors at `legacy/t/agent/tools/license.t:80` verify.
- **MCC table** – copy the table verbatim; note the duplicate keys (e.g. 340
  at `MobileCountryCode.pm:83-84`, 362 at `:95-97`) where Perl last-write-
  wins; in Rust define the mapping so the surviving value is
  `Martinique`/`Bonaire, Sint Eustatius and Saba`.
- **UUID / sha1** – `uuid` (v4, v5-DNS) and `sha2` crates replace
  `Data::UUID`/`Digest::SHA`.
- **Batteries/PowerSupplies** – `deviceid`/`merge`/`dump` port directly; the
  field list must come from the Rust inventory schema constant for
  `BATTERIES`/`POWERSUPPLIES` instead of the Perl `Inventory::getFields()`
  (cross-area: `inventory`).
- **`IpmiFru`, `Storages/HP`, `Expiration`, `Constants`, `Virtualization`** –
  small, direct ports. The IPMI FRU cache becomes a `Mutex<Option<_>>` or
  lives inside the FRU task; `Expiration` becomes shared timeout state (the
  agent is single-threaded, so a plain `static`/thread-local suffices).
- **Hostname** – local path is OS work (belongs with `tools-linux` /
  `tools-win32`); this area keeps only the branching logic and the remote
  helpers. The Windows `Win32::API` pinning (`Hostname.pm:19-28`) moves to the
  `tools-win32` survey's concerns.

## Open questions

1. **Who sets `$remote` in production?** The setter is at
   `legacy/lib/GLPI/Agent/Tools.pm:77`, but a grep for qualified assignments
   (`$GLPI::Agent::Tools::remote =`) found none in `legacy/lib`; the caller
   presumably lives in the `remoteinventory` area under a shorter form. The
   Rust `HostOps` design is unaffected, but the wiring must be found during
   that area's survey.
2. **Who builds the EDID hash for `Screen`?** `Screen.pm`'s POD says it
   consumes "a hash returned by `Parse::EDID::parse_edid()`"
   (`legacy/lib/GLPI/Agent/Tools/Screen.pm:144-145`); `Parse::EDID` does not
   appear in this area's CPAN list and no call site was found here. The
   producer is probably in `tools-linux` (X11) or `tools-win32`; its field
   names (`manufacturer_name`, `serial_number`, `serial_number2`, `EISA_ID`,
   `week`, `year`, `monitor_name`, `monitor_text`) are the cross-area
   contract.
3. **Which module imports `Net::Domain`?** It is in the area's CPAN list but
   only `Hostname.pm:1-42` was read; the remote FQDN/domain helpers
   (`Hostname.pm:11-15`) likely use it. Confirm during the `tools-win32` /
   `remoteinventory` surveys.
4. **Do any deployments add USB/PartNumber/Screen subclasses at runtime?**
   The Perl glob-based discovery would pick up extra `.pm` files in the module
   directory; a static Rust registry would not. If that is a real use case the
   plan needs a plugin story (unlikely, but unverified).
5. **Archive.pm caller behaviour** – only the header, type detection and
   `extract` were read in depth (`Archive.pm:1-270`); whether callers use
   `extract_path`, `files` or the streaming `_no_buffer_*` helpers
   (`:864`, `:1190`, `:1197`) is unconfirmed. The consuming task (believed to
   be deploy) must be checked when that area is surveyed.
6. **Exact output formats of `getCanonicalPower` (`Tools.pm:345`) and the
   `Tools.pm` helpers between lines 606 and 680** were identified but not
   re-verified line by line in this session; the porting session should
   confirm each against `t/agent/tools.t`.
