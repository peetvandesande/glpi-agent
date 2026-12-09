# Survey: `tools-macos` – macOS helper library

Scope: `legacy/lib/GLPI/Agent/Tools/MacOS.pm` (475 lines; code 1–424, POD
427–475). A pure parsing layer over three external commands
(`/usr/sbin/system_profiler`, `ioreg`, `sysctl`); the inventory business
logic lives in the task modules that consume it. Port target: Rust.

Exports (`legacy/lib/GLPI/Agent/Tools/MacOS.pm:17-22`):
`getSystemProfilerInfos`, `getIODevices`, `getBootTime`,
`detectLocalTimeOffset`.

Perl imports worth noting: `Encode` (:7), `POSIX 'strftime'` (:9),
`Time::Local` (:10), `Cpanel::JSON::XS` (:12), `GLPI::Agent::Tools` (:14),
`GLPI::Agent::XML` (:15).

## Cross-cutting: the param contract

All three query functions forward `%params` to
`GLPI::Agent::Tools::getAllLines` (`legacy/lib/GLPI/Agent/Tools.pm:569`,
called at MacOS.pm:245-249 and :328-334) or
`GLPI::Agent::Tools::getFirstMatch` (`legacy/lib/GLPI/Agent/Tools.pm:552`,
called at MacOS.pm:416-419) – see the `toolbox` survey for the full
`file`/`string`/`command`/`root`/`logger` contract. Two details that matter
here:

- `getFileHandle` sets `LC_ALL`/`LANG=C` for commands
  (`legacy/lib/GLPI/Agent/Tools.pm:484-485`). The text-mode parser relies on
  this: the keys it matches (`Model Identifier`, `Last Modified`, …) are the
  *English* forms. The Rust port must set the same env vars on the child or
  a non-English macOS will produce localized keys and silently garbage
  output.
- Scalar commands run through the shell with stderr redirected
  (`legacy/lib/GLPI/Agent/Tools.pm:451,501`). The JSON path deliberately uses
  the array form of the command to avoid the shell (MacOS.pm:29-33).

## `getSystemProfilerInfos` (MacOS.pm:236-320)

Three modes, dispatched on `format`:

### Mode 1: `format => 'json'` (dispatch MacOS.pm:242-243)

`_getSystemProfilerInfosJSON` (MacOS.pm:24-45). Runs the array command
`/usr/sbin/system_profiler -json [type]` (MacOS.pm:29-33), wraps
`decode_json` in `eval` so a parse failure yields undef rather than a
crash (MacOS.pm:36-39). If the top level is a hash containing the type key
it returns the slice under that key, else the whole document
(MacOS.pm:41-44). The only consumer is Thunderbolt
(`legacy/lib/GLPI/Agent/Task/Inventory/MacOS/USB.pm:67-71`), which expects an
array of buses each carrying `_items`.

### Mode 2: `format => 'xml'` (dispatch MacOS.pm:239-240)

`_getSystemProfilerInfosXML` (MacOS.pm:47-72). Scalar command
`/usr/sbin/system_profiler -xml [type]` (MacOS.pm:50-51). Only two type
families are implemented:

- `SPApplicationsDataType` → `{ Applications => _extractSoftwaresFromXml(...) }`
  (MacOS.pm:56-60);
- `^SP(NVMe|SerialATA|DiscBurning|CardReader|USB|FireWire)DataType$` →
  `{ storages => _extractStoragesFromXml(...) }` (MacOS.pm:61-66);
- anything else returns an empty hash (MacOS.pm:67-69, "not implemented for
  every data types").

Compatibility-relevant: the result keys are `Applications` (capitalized) and
`storages` (lowercase).

### Mode 3: default indented-text mode (MacOS.pm:245-319)

Runs `/usr/sbin/system_profiler [type]` (MacOS.pm:246-247) and parses the
indented `Key: value` output with a line stack:

- each line is decoded as UTF-8 (MacOS.pm:258);
- line grammar `/^(\s*)(\S[^:]*):(?: (.*\S))?/`; indentation length is the
  level (MacOS.pm:260-263);
- value line: if the level is not deeper than the parent, a just-created
  empty sibling node is discarded (MacOS.pm:271-277) and the stack is popped
  until a suitable parent is found (MacOS.pm:279-284); `Last Modified` is
  special-cased through `_formatDate` (MacOS.pm:286-287); the value is stored
  on the current node (MacOS.pm:290);
- key line (no value): deeper levels push; shallower or equal levels pop
  (MacOS.pm:292-303); a new sub-hash is created and pushed (MacOS.pm:305-315);
  duplicate sibling keys are disambiguated as `key_0`, `key_1`, …
  (MacOS.pm:308-312);
- empty output returns undef (MacOS.pm:250), otherwise the root hashref.

This is the most heavily used mode: Bios, CPU, Memory, OS, Sound, Printers,
Videos, Psu, Batteries, Hostname, Hardware all consume it (see consumers
table below).

### Plist-based internals (XML mode)

- `_getDict` (MacOS.pm:74-87): parses the output as a plist via
  `GLPI::Agent::XML->new(is_plist => 1, %params)->dump_as_hash()`
  (MacOS.pm:79-82) – `GLPI::Agent::XML` is a `protocol`-area module
  (`legacy/lib/GLPI/Agent/XML.pm:292`, XML::LibXML-backed). Returns
  `$xml->{plist}[0]{$dict}` where `$dict` defaults to `_items`, guarded to
  be an array of hashes (MacOS.pm:84-86).
- `_recSubStorage` (MacOS.pm:89-108): recurses through nested `_items` (or
  `units`) arrays, collects leaf dicts that carry a `_name`, and deletes the
  sub-node key before returning a node (MacOS.pm:99-104).
- `_extractStoragesFromXml` (MacOS.pm:110-128): `SPFireWireDataType` uses
  `units` as the sub-list key, everything else `_items` (MacOS.pm:114);
  result is a hash keyed by `_name` (MacOS.pm:121-125).
- `_extractSoftwaresFromXml` (MacOS.pm:153-234): per-software key remapping.
  The resulting key names go straight into the inventory sent to the GLPI
  server, so they are compatibility contract:
  - `has64BitIntelCode` → `64-Bit (Intel)`, ucfirsted (MacOS.pm:171-173);
  - `runtime_environment` → `Kind`: `arch_x86` becomes `Intel`, others
    ucfirsted (MacOS.pm:175-182);
  - `arch_kind` overrides `Kind` via the map
    `arch_arm_i64 → Universal`, `arch_arm → Arm`, `arch_i64 → Intel (x86_64)`,
    `arch_i32 → Intel (i386)`, `arch_other → Other` (MacOS.pm:185-194);
  - `lastModified` → `Last Modified` via `_getOffsetDate($lastmod,
    $params{localTimeOffset})` (MacOS.pm:197-199);
  - `signed_by` (array) → first element matching `/^Developer ID Application:/`
    → `Signed by` (MacOS.pm:202-204);
  - `obtained_from` equal to `identified_developer` →
    `Obtained from = "Identified Developer"` (MacOS.pm:207-209);
  - `version → Version`, `path → Location`, `info → Get Info String`
    (MacOS.pm:211-220);
  - name collisions get `name_0`, `name_1`, … (MacOS.pm:223-229).

### Date helpers

- `_getOffsetDate` (MacOS.pm:130-136): ISO-8601 `...Z` string → epoch via
  `timegm`, plus `$localtimeOffset`, formatted `%d/%m/%Y` with
  `strftime`/`gmtime` (MacOS.pm:134-135). Non-matching input → undef.
- `detectLocalTimeOffset` (MacOS.pm:138-141): exported;
  `-(timelocal(@lt) - timegm(@lt))` on the current `localtime`, i.e. the UTC
  offset in seconds. Called by Softwares (Softwares.pm:39-42).
  `legacy/lib/GLPI/Agent/Task/Inventory/Generic/Timezone.pm:39` notes it may
  later need merging with the generic timezone code.
- `_formatDate` (MacOS.pm:143-151): text-mode `d/m/yy` → `dd/mm/yyyy`
  assuming the 2000s (MacOS.pm:146-149); other strings pass through.

## `getIODevices` (MacOS.pm:322-371)

- Command: `ioreg -c CLASS` (or plain `ioreg -l` when no class), with an
  optional `options` string appended, e.g. `-r -l -w0 -d1`
  (MacOS.pm:328, 331).
- A line matching `<class CLASS,` (when no class is given, any
  `<class X,`) starts a new device block (MacOS.pm:340-345); a line
  `| }` ends it (MacOS.pm:349-354).
- Property lines are parsed by
  `/"([^"]+)" \s = \s ( <?"[^"]+">? | <?[0-9a-f]+>? | {.*} )$/ix`
  (MacOS.pm:356): string `<"…">`, numeric `<hex>` or attribute `{…}`;
  wrappers are stripped (MacOS.pm:358-359) and `{…}` values are handed to
  `_parseIORegAttributes` (MacOS.pm:360).
- The trailing device block is flushed unconditionally (MacOS.pm:367-368).
- Returns a list of hashrefs.

`_parseIORegAttributes` (MacOS.pm:374-409) is a recursive-descent parser for
IORegistry attribute strings (`{ "k" = "v", "n" = (1, 2) }`): `{` → hash,
`(` → array, `"k" = ...` → entry, bare token → value, `,`/`}`/`)` →
separators (MacOS.pm:380-405). Parse state is held in a package global
`$remain` (MacOS.pm:373, :377) – non-reentrant, harmless in single-threaded
Perl, and the Rust port should simply pass the remaining slice as a
parameter.

## `getBootTime` (MacOS.pm:411-422)

Default command `sysctl -n kern.boottime` when neither `string` nor
`command` is given (MacOS.pm:413-415); `getFirstMatch` with
`qr/(?: sec = (\d+)|(\d+)$)/` (MacOS.pm:417). Handles both the
`{ sec = …, usec = … }` form and a bare trailing number. The capture/
fallback semantics come from the toolbox area and are pinned by
`legacy/t/tasks/inventory/macos/uptime.t:13-16`.

## External commands (full list for this area)

| Command | Invoked at | Form |
|---|---|---|
| `/usr/sbin/system_profiler [type]` | MacOS.pm:246-247 | scalar string |
| `/usr/sbin/system_profiler -xml [type]` | MacOS.pm:50-51 | scalar string |
| `/usr/sbin/system_profiler -json [type]` | MacOS.pm:29-33 | array |
| `ioreg -c CLASS [options]` / `ioreg -l` | MacOS.pm:328-331 | scalar string |
| `sysctl -n kern.boottime` | MacOS.pm:414 | scalar string |

## Testing contract

- `legacy/t/tasks/inventory/macos/uptime.t:12-24` – direct `getBootTime`
  tests, three `string => …` cases pinning capture-group vs bare-number
  behaviour.
- `legacy/t/tasks/inventory/macos/softwares.t:30-117` – fixture-driven
  comparison of text-mode vs XML-mode software extraction against
  Data::Dumper dumps; fixtures
  `legacy/resources/macos/system_profiler/SPApplicationsDataType-{1..6}` with
  companion `.results.txt` oracles; passes
  `localTimeOffset => 7200`; the live-on-darwin part is a SKIP block. The
  dumps are the expected-behaviour oracle for `_extractSoftwaresFromXml` and
  the text parser.
- Indirect coverage: the macOS task tests (cpu, memory, videos, storages,
  batteries, os, hostname, usb – see
  `docs/port/inventory/tools-macos.md`) exercise this module through the
  task modules with fixture redirection.
- `legacy/t/agent/xml.t:351` – `SPCardReaderDataType2.xml` is excluded from
  the XML::TreePP round-trip test (fixture quirk; the plist path itself
  belongs to the `protocol` survey).
- `legacy/t/apps/agent.t:79-82` – smoke-runs `system_profiler` on macOS
  hosts.
- Fixtures: `legacy/resources/macos/` (97 files per the inventory):
  `system_profiler/` text dumps `10.4-powerpc` … `11.0-apple-M1`,
  `SP*DataType*.xml` plists (SerialATA, NVMe, CardReader, …),
  `SPThunderboltDataType-*.json`, the `SPApplicationsDataType-{1..6}` samples
  and `.results.txt` dumps, `ioreg/` trees (IOPlatformExpertDevice(-2),
  IOUSBDevice1/2, AppleBacklightDisplay, AppleCLCD2(-2), AppleDisplay),
  `sysctl/`, `SysProfile/` (historical, pre-rewrite), `antivirus/`,
  `firewall/`, `ifconfig/`, `license/`. Tests reuse them in place.

## Cross-area consumers (name only)

All in `legacy/lib/GLPI/Agent/Task/Inventory/MacOS/` unless noted:

| Caller | Call | Mode / type or class |
|---|---|---|
| Bios.pm:23 | `getSystemProfilerInfos` | text, `SPHardwareDataType` |
| Bios.pm:26-29 | `getIODevices` | `IOPlatformExpertDevice`, `-r -l -w0 -d1` |
| CPU.pm:35-36 | `getSystemProfilerInfos` | text, `SPHardwareDataType` |
| Hardware.pm:27-29 | `getSystemProfilerInfos` | text, `SPSoftwareDataType` |
| Hardware.pm:36-38 | `getSystemProfilerInfos` | text, `SPHardwareDataType` |
| Hardware.pm:46-48 | `getIODevices` | `IOPlatformExpertDevice` (UUID fallback) |
| Hostname.pm:35 | `getSystemProfilerInfos` | text, `SPSoftwareDataType` |
| Memory.pm:43-44, 101-102 | `getSystemProfilerInfos` ×2 | text, `SPMemoryDataType` |
| OS.pm:26 | `getBootTime` | |
| OS.pm:35-37 | `getSystemProfilerInfos` | text, `SPSoftwareDataType` |
| Uptime.pm:24 | `getBootTime` | |
| Sound.pm:23 | `getSystemProfilerInfos` | text, `SPAudioDataType` |
| Printers.pm:24 | `getSystemProfilerInfos` | text, `SPPrintersDataType` |
| Videos.pm:34-35 | `getSystemProfilerInfos` | text, `SPDisplaysDataType` |
| Psu.pm:53-55 | `getSystemProfilerInfos` | text, `SPPowerDataType` |
| Batteries.pm:35-38 | `getSystemProfilerInfos` | text, `SPPowerDataType` (the `format => 'xml'` passed at Batteries.pm:23 is overridden by `format => 'text'` at :38 – dead param) |
| Softwares.pm:39-43 | `detectLocalTimeOffset` + `getSystemProfilerInfos` | xml, `SPApplicationsDataType` |
| Storages.pm:41-254 | `getSystemProfilerInfos` ×6 | xml, `SPNVMeDataType`, `SPSerialATADataType`, `SPDiscBurningDataType`, `SPCardReaderDataType`, `SPUSBDataType`, `SPFireWireDataType` |
| USB.pm:57-59 | `getIODevices` | `IOUSBDevice`, `-r -l -w0 -d1` |
| USB.pm:67-69 | `getSystemProfilerInfos` | json, `SPThunderboltDataType` |
| Generic/Screen.pm:290-306 | `getIODevices` ×3 | `AppleBacklightDisplay`, `AppleDisplay`, `AppleCLCD2` (`-r -lw0 -d 1`) |
| Generic/Timezone.pm:39 | (comment only) | notes a possible future merge with `detectLocalTimeOffset` |

## Rust design recommendations

Rust, no C++: this area is text/XML/JSON parsing plus process spawning; no
Apple native API is involved, so no C++-only SDK argument can be made.

- **Return type**: represent parsed results as `serde_json::Value`
  (`Object`/`String`/…) throughout – the Perl code is hashref/string soup,
  and JSON `Value` maps onto it 1:1, letting consumers index the same way
  the Perl task modules do.
- **Text-mode parser** (MacOS.pm:252-317): hand-port the stack machine
  (~80 lines). Must preserve: the line regex, empty-sibling discard,
  `_N`-suffixed duplicate keys, the `Last Modified` special case, and
  per-line UTF-8 decoding (MacOS.pm:258). Perl's `Encode::decode` default
  (replacement for malformed bytes) maps to Rust's lossy `String`
  conversion.
- **ioreg parser** (MacOS.pm:339-371): hand-port; make
  `_parseIORegAttributes` a plain recursive `fn` taking the remaining slice
  – the non-reentrant `$remain` global (MacOS.pm:373) disappears.
- **plist**: the XML mode needs `dump_as_hash` semantics for dict/array/
  string/integer/real (those are the node kinds present in the fixtures, e.g.
  `legacy/resources/macos/system_profiler/SPSerialATADataType.xml:16,22`).
  Prefer a small internal plist→hash parser on `quick-xml` (already required
  by the `protocol` area) to avoid a second XML stack; the crates.io `plist`
  crate is the alternative (see Open questions).
- **JSON mode**: `serde_json`; preserve the tolerant behaviour – a decode
  failure must yield "no data" (Perl returns undef, MacOS.pm:36-44), not an
  error that kills the inventory.
- **Dates**: `time` (or `chrono`, whichever the plan selects for the project)
  for ISO-8601 `Z` parsing and `%d/%m/%Y` formatting; `detectLocalTimeOffset`
  becomes a one-liner returning the local UTC offset in seconds (the value is
  forwarded by Softwares, so keep the function, not just its result).
- **Process spawning**: `std::process::Command` with argument vectors
  everywhere (the Perl scalar forms need no shell features; the options
  strings like `-r -l -w0 -d1` are just word splits). Set `LC_ALL=C` and
  `LANG=C` in the child environment to match
  `legacy/lib/GLPI/Agent/Tools.pm:484-485` – see the cross-cutting note.
- Keep the `file`/`root`/`string` param overrides as an input struct so the
  ported tests reuse the fixtures in place.

## Open questions

- **Minimum supported macOS version.** The code has no version gate:
  `system_profiler -json`/`-xml` exist only on recent macOS, and on older
  systems the XML/JSON paths would just fail to parse and yield nothing. The
  fixture set reaches back to `10.4-powerpc` (text mode only). The plan must
  state the minimum macOS version and whether any fallback is owed for
  `-json`/`-xml`.
- **plist crate name and maintenance.** No web access here: if the plan
  prefers a crate over an internal parser, the human should confirm the
  `plist` crate on crates.io (name/API current as of the plan date) before it
  goes into `PLAN.md`.
- **Malformed-UTF-8 equivalence.** Perl `Encode::decode` default replaces
  bad bytes; Rust lossy conversion is the natural match, but no fixture
  exercises it – accepted as an equivalence choice, flagging it here in case
  a GLPI deploy has non-UTF-8 `system_profiler` output.
- **`getFirstMatch` capture semantics** (first capture vs whole match on the
  bare-number case) are a toolbox-area contract; the ported `getBootTime`
  must simply satisfy `legacy/t/tasks/inventory/macos/uptime.t:13-16`.
