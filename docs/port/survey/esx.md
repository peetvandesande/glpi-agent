# Survey: `esx` area

Legacy: 65 files, ~4600 lines (see `docs/port/inventory/esx.md`).
Purpose: remote inventory of VMware ESX/ESXi/vCenter hosts over the vendor
SOAP protocol (`/sdk/vimService`), plus the WS-Management (WinRM) SOAP stack
that the `remoteinventory` area uses as its WinRM backend.

## Components

### 1. `legacy/lib/GLPI/Agent/Task/ESX.pm` (428 lines) — the task

Server-target-only: `run()` bails with a debug message unless the target is a
server (`ESX.pm:25-26`).

Flow in `run()` (`ESX.pm:167`):

1. `GLPI::Agent::Target->request()` with `action => "getConfig"` (`ESX.pm:183`)
   to fetch the server-side schedule; a job with `task` `ESX` and
   `remote` = an ESX URL is expected. Absence logs either "No ESX job enabled
   or ESX support disabled server side." (`ESX.pm:203`) or "No ESX job found
   in server jobs list." (`ESX.pm:212`).
2. `getJobs` on `$self->{esxRemote}` (`ESX.pm:217-219`) returns per-host jobs
   with `host`/`user`/`password` fields (`ESX.pm:232-234`).
3. For each job (`ESX.pm:229`): `connect()`
   (`ESX.pm:231-235`); on failure a `setLog` with `part => 'login'`,
   `code => 'ko'`, the job `uuid` and the last error is sent to the ESX
   remote (`ESX.pm:236-246`), plus an error log identifying the host
   (`ESX.pm:248-251`); on success `serverInventory()` (`ESX.pm:256`) then a
   `setLog` `part => 'inventory'`, `code => 'ok'`/`'ko'`
   (`ESX.pm:258-273`).

Key methods:

- `connect(host, user, password)` — builds
  `https://<host>/sdk/vimService` (`ESX.pm:36`), constructs
  `GLPI::Agent::SOAP::VMware` with `timeout => $self->timeout()`
  (`ESX.pm:41`), `connect(user, password)` (`ESX.pm:43`).
- `createInventory($hostId)` — builds a `GLPI::Agent::Inventory`
  (`inventory` area), `setRemote('esx')`, itemtype from the
  `esx-itemtype` config key, default `Computer` (`ESX.pm:70`). Populates
  BIOS / HARDWARE / OS / CPUS / CONTROLLERS / NETWORKS / STORAGES / DRIVES /
  VIRTUALMACHINES from the `SOAP::VMware::Host` getters (cited below).
  Controllers with PCICLASS `300` additionally produce a VIDEOS entry
  (`ESX.pm:100`).
- `_esxTotalMemory` (`ESX.pm:143-159`) — rounds total memory (input in MB)
  to 1 GB when < 16 GB, 4 GB when < 100 GB, 16 GB above that.
- `serverInventory($path, $host_callback, $deviceids)` (`ESX.pm:279-378`):
  - server target: GLPI protocol — `GLPI::Agent::HTTP::Client::GLPI` +
    `GLPI::Agent::Protocol::Inventory` (JSON), `setFormat('json')`
    (`ESX.pm:338`); or the deprecated OCS path — `HTTP::Client::OCS` +
    `XML::Query::Inventory` (`ESX.pm:313` area). Both live in other areas;
    this task only drives them.
  - local target: writes a file, format from the `json` config key
    (`ESX.pm:355-356`); optional `$host_callback` and `$deviceids`
    (deviceid consistency, `ESX.pm:280-281`, `ESX.pm:328-332`).
- `timeout($t)` (`ESX.pm:391-399`): stores `_timeout`, propagates to the
  VMware client only if it already exists (`ESX.pm:397`), returns
  `$self->{_timeout} || $self->{config}->{"backend-collect-timeout"} // 60`
  (`ESX.pm:399`).
- `getHostIds` / `lastError` — `lastError()` reads `$self->{esx}` (a left
  over from a former module name; the rest of the task uses `$self->{vpbs}`),
  `ESX.pm:383`.

Latent Perl bugs to record as port decisions:

- `$$self->lastError(...)` double-deref at `ESX.pm:321` — a typo that would
  fatal at runtime on that path; it never executes cleanly in Perl.
- `lastError()` reading `$self->{esx}` at `ESX.pm:383` — the attribute set
  elsewhere under `{vpbs}` is not what this getter reads.
- `timeout()` propagation only when `$self->{vpbs}` already exists
  (`ESX.pm:397`).

### 2. `legacy/bin/glpi-esx` (263 lines) — standalone CLI

Options (`glpi-esx:24-42`): `--host`, `--user`, `--password`, `--directory`
(deprecated), `--path`, `-t/--timeout`, `--stdout`, `--tag`, `--debug`,
`--help`, `--version`, `--dump`, `--dumpfile`, `--json`, `--glpi-version`,
`--esx-itemtype`. Version constant is `2.15`
(`legacy/lib/GLPI/Agent/Task/ESX/Version.pm:6`); `--version` prints
`glpi-esx <VERSION>` plus agent provider lines (`glpi-esx:52-59`).

Behaviour:

- With `--host/--user/--password`: connects, then
  `serverInventory(path, dump ? \&dump_from_hostfullinfo)`
  (`glpi-esx:97-109`); exit 1 if `lastError` (`glpi-esx:111`).
- `--dump` writes a Data::Dumper dump of the `getHostFullInfo` hash to
  `<hostId>-hostfullinfo.dump` (`glpi-esx:113-135`), requiring the
  `Data::Dumper` module (`glpi-esx:92-95`).
- `--dumpfile` regenerates one inventory from a saved dump
  (`glpi-esx:137-174`): it `eval`s the Data::Dumper Perl text
  (`glpi-esx:159-164`, an explicit `ProhibitStringyEval` waiver) and then
  swaps in a `GLPI::Agent::Task::ESX::Dump` object — a subclass of
  `SOAP::VMware::Host` returning the loaded hash (`glpi-esx:176-194`).
  `.gz` files are decompressed by opening the external command
  `gunzip -c <file>` as a pipe (`glpi-esx:152-155`) — this is the area's one
  genuine external-command use.
- POD documents that SSL hostname checking is disabled
  (`glpi-esx:262-263`).

### 3. `legacy/lib/GLPI/Agent/SOAP/VMware.pm` (350 lines) — VMware SOAP client

Transport: `LWP::UserAgent` with a `HTTP::Cookies` jar, POST-redirectable,
agent string `$GLPI::Agent::AGENT_STRING`, default timeout 180, and SSL
verification **fully disabled**: `verify_hostname => 0, SSL_verify_mode => 0`
(`VMware.pm:31`). This is an intentional, documented default (see
`glpi-esx:262-263`).

XML: responses are parsed with `GLPI::Agent::XML` (core area) using
`force_array => [qw(returnval propSet)]` and `skip_attr => 1`
(`VMware.pm:20-21`), producing namespace-prefixed keys such as
`soapenv:Envelope` (exercised at `t/agent/soap.t:496-497`).

Key methods:

- `_send($action, $xml)` (`VMware.pm:51`) — POSTs with
  `SOAPAction "urn:vim25#<action>"` (`VMware.pm:56`); on non-200 responses
  extracts `<faultstring>` by regex into `_lastError` (`VMware.pm:70-76`).
- `_parseAnswer` (`VMware.pm:85`) — unwraps Envelope/Body, iterates the
  `returnval` array and `propSet` name/val pairs, returning flat hashes
  (this is what `SOAP::VMware::Host` consumes).
- `connect($user, $password)` (`VMware.pm:121`) — `RetrieveServiceContent`,
  then checks `about.apiType` (`VMware.pm:149`): `VirtualCenter` keeps
  `SessionManager`/`propertyCollector`, an ESX host switches to
  `ha-sessionmgr`/`ha-property-collector` (`VMware.pm:155-156`); then
  `Login`. A `/ServerFaultCode/` anywhere in the response is a failure.
- `getHostFullInfo($id = 'ha-host')` (`VMware.pm:250`, default at
  `:253`) — `RetrieveProperties` for `HostSystem` with all=1
  (`VMware.pm:261`). ESX 3.5 quirk: `vm` entries can be plain
  ManagedObjectReferences (`VMware.pm:274`), otherwise a `TraversalSpec`
  walk from `ha-folder-root` via `_getVirtualMachineList`
  (`VMware.pm:191-202`), then `_getVirtualMachineById` per VM
  (`VMware.pm:228-237`).
- `getHostIds` (`VMware.pm:294`) — non-vCenter: `['ha-host']`
  (`VMware.pm:298`); vCenter: traverses `group-d1` (`VMware.pm:307`) and
  returns the `obj` ids.

### 4. `legacy/lib/GLPI/Agent/SOAP/VMware/Host.pm` (530 lines) — host model

A stateless reader over the `hash` (host data) + `vms` (VM data) returned by
`getHostFullInfo`. GLPI-version gating: `enableFeaturesForGlpiVersion` /
`supportGlpiVersion` enable extra per-VM fields for GLPI >= 10.0.17
(`ESX.pm:61-63` drives this). Field mapping (the compatibility contract for
the port):

| Getter | Citations | Mapping |
|---|---|---|
| `getBiosInfo` | `Host.pm:60-114` | SMANUFACTURER/SMODEL/BDATE/SERIAL from ServiceTag, AssetTag, EnclosureSerialNumberTag, SerialNumberTag in priority order (with ESXi 6.5 build-10884925 notes) |
| `getHardwareInfo` | `Host.pm:115-131` | NAME, DNS, WORKGROUP, MEMORY in MB, UUID |
| `getOperatingSystemInfo` | `Host.pm:132-165` | product fields, FQDN, BOOT_TIME from ISO regex `^([0-9-]+)T([0-9:]+)\.` (via `getBootTime`, `Host.pm:47`), TIMEZONE from `gmtOffset/3600` formatted `±HHMM` |
| `getCPUs` | `Host.pm:166-195` | per-package cores/threads/packages; vendor map `amd`→AMD, `intel`→Intel; MHz |
| `getControllers` | `Host.pm:196-222` | `pciDevice` → 4-hex PCICLASS / VENDORID / PRODUCTID, PCISUBSYSTEMID `sub:dev`, PCISLOT = device `id` |
| `getNetworks` | `Host.pm:259-290` (via `_getNic`, `Host.pm:223`) | `vnic`/`pnic`/`consoleVnic` + vmotion `candidateVnic`, dedup by device, STATUS Up/Down from IPADDRESS presence |
| `getStorages` | `Host.pm:291-350` | `scsiLun`: SERIALNUM from `alternateName` data, size in MB; vendor `ATA` → `getCanonicalManufacturer($model)` (tools-common area) |
| `getDrives` | `Host.pm:351-380` | `mountInfo`; NFS → `remoteHost:remotePath`; TOTAL = capacity / 1e6; FILESYSTEM = lowercased type |
| `getVirtualMachines` | `Host.pm:381-530` | powerState → STATUS_RUNNING/OFF/PAUSED constants from `GLPI::Agent::Tools::Virtualization` (inventory-virtualization area); templates skipped when `template eq 'true'`; MACs from `config.hardware.device`; COMMENT annotation with `\n` → `&#10;`; SERIAL = `"VMware-"` + UUID bytes space-grouped; GLPI >= 10.0.17 adds guest IPADDRESS / OPERATINGSYSTEM FULL_NAME, FQDN, DNS_DOMAIN, BOOT_TIME |
| `getHostname` | `Host.pm:53` | host name used for `getHostIds` in the Dump path |

Cross-area dependencies of `Host.pm`: `GLPI::Agent::Tools` (`empty`,
`glpiVersion`), `GLPI::Agent::Tools::Virtualization` (status constants),
`GLPI::Agent::Tools::UUID` (`is_uuid_string`),
`GLPI::Agent::Tools::Generic` (`getCanonicalManufacturer`).

One debug `print` to stdout for an unknown VM power state at `Host.pm:393`.

### 5. `legacy/lib/GLPI/Agent/SOAP/WsMan.pm` (938 lines) + ~60 wrappers

`GLPI::Agent::SOAP::WsMan` is a subclass of `GLPI::Agent::HTTP::Client`
(http-server area, `WsMan.pm:6`) speaking WS-Management over HTTP:
envelope/header/body XML is **built** from a tree of small node classes
(`SOAP/WsMan/*.pm`) and responses are parsed back into the same node tree.

- Namespaces are fixed prefixes (`Envelope.pm:21-30`): `s`
  soap-envelope, `a` addressing, `n` enumeration, `w` DMTF wsman,
  `p` Microsoft wsman, `b` CIM binding, `wsmid` identity.
- `Node.pm` (267 lines) is the base builder: children are matched against
  each class's `support()` map; the `__nodeclass__` sentinel
  (`Node.pm:42-43`) triggers `_load_class`, which resolves the node-class
  URI to a Perl package **lazily via `UNIVERSAL::require`**
  (`Node.pm:20,43`). `Envelope.pm` shows the pattern: `support()` maps
  `s:Body`/`s:Header` to wrapper classes (`Envelope.pm:32-37`).
- `WsMan.pm` operations (each builds a Header/Body request, calls `_send`,
  re-parses the Envelope, validates the response `Action`):
  - `enumerate($url, %params)` — builds `Enumerate` (selector-set variants)
    with `Action "enumerate"`, `MaxEnvelopeSize 512000`,
    `OperationTimeout 60`, then a pull loop following the enumerate
    response (`WsMan.pm:201-240`).
  - registry/value actions — `SelectorSet` of `sSubKeyName`/`sValueName`
    nodes into `<method>_INPUT`, `Action "<url>/<method>"`
    (`WsMan.pm:401-430`).
  - `command` — a shell commandline request (`$shell->commandline($command)`
    into `Body`, `WsMan.pm:617-619`) followed by a pull loop collecting
    stdout/stderr; `Stream` nodes hold base64 payload text, decoded with
    `MIME::Base64` (`Stream.pm:35`), with `-End` flags
    (`Stream.pm:37,60-74`).
  - `signal` — terminate/stop requests, validated as `signalresponse` with
    matching `RelatesTo` (`WsMan.pm:801-830`).
- UUIDs: `Data::UUID` generates the `SessionId`, `OperationID` and
  `MessageID` headers (`WsMan/SessionId.pm:15,26`,
  `WsMan/OperationID.pm:15,26,54,67`, `WsMan/MessageID.pm:15,24,49`).
- The inventory file's "External commands: `Command`" entry is a false
  positive: `Command`/`CommandLine` are node-builder classes for the
  WS-Management `Command` action (`WsMan.pm:617-619`), not spawned
  processes. The only real external command in this area is `gunzip -c` in
  `bin/glpi-esx:152-155`.
- Consumer outside this area:
  `GLPI::Agent::Task::RemoteInventory::Remote::Winrm`
  (`Task/RemoteInventory/Remote/Winrm.pm:17,53` — constructs
  `GLPI::Agent::SOAP::WsMan`) — surveyed under `remoteinventory`.

## Tests and fixtures

- `t/agent/soap.t` (541 lines): expected-data table `%tests` keyed by fixture
  set (e.g. `esx-4.1.0-1`) covering `connect`, `getHostname`, `getBiosInfo`,
  hardware/OS/CPUs/… getters (`soap.t:21-40+`). Mechanism: mocks
  `LWP::UserAgent->new` with `Test::MockObject::Extends`
  (`soap.t:479-517`); the mocked `request` extracts the action from the
  `SOAPAction` header, distinguishes per-VM `RetrieveProperties` by the
  `obj` id in the request XML, and replays
  `resources/esx/<set>/<Action>.soap` as an HTTP 200 body
  (`soap.t:487-514`). Per-set it runs `connect()` then all getters and
  `cmp_deeply`s the results.
- `t/apps/esx.t` (62 lines, 13 tests): drives the `glpi-esx` executable —
  `--help` exit/stdout (`esx.t:17-24`), unknown host → stderr matching
  `500 \S` (`esx.t:26-30`), `--version` output (`esx.t:32-39`), and
  `--dumpfile resources/esx/esx-4.1.0-1-hostfullinfo.dump.gz` producing XML
  (`esx.t:45-52`) and JSON (`esx.t:54-61`) with a
  `DEVICEID`/`"deviceid"` of `esx-test.teclib.local-…`.
- Fixtures `legacy/resources/esx/`: per-version directories (e.g.
  `esx-4.1.0-1/` with `ServiceInstance.soap`, `RetrieveProperties.soap`,
  `RetrieveProperties-VM-{16,32,48,64,80}.soap`,
  `RetrievePropertiesVMList.soap`, `Login.soap`),
  `esx-4.1.0-1-hostfullinfo.dump.gz` (77 KB Data::Dumper dump) and
  `esx-4.1.0-1.json`.

## Rust porting approach

Language: **all Rust**. The whole area is HTTP + XML + base64 + UUIDs +
gzip; no platform SDK or C++-only library is involved, and the WsMan
"Command" machinery is remote (WS-Management), not local process spawning.
No C++ component is justified.

Suggested shape:

- One crate module (or a small crate) with:
  - `vmware/`: `client.rs` (connect / `get_host_full_info` /
    `get_host_ids`), `host.rs` (the field mappings in the table above),
    typed structs for the `vim25` responses instead of the Perl
    namespace-prefixed hash tree. The public boundary the task consumes is
    the hash-shaped outputs of the getters, so typed structs + final
    `HashMap`-shaped outputs keep `t/agent/soap.t` portable (its assertions
    are on the getter outputs, not on the intermediate XML dump).
  - `wsman/`: request builder (replaces the ~60 node classes with Rust
    structs/impls that emit XML) and a generic response reader that maps
    envelope/header/body into typed accessors; `Stream` base64 decoding;
    UUID generation for `SessionId`/`OperationID`/`MessageID`.
  - `task/` (the ESX task) and `cli/` (`glpi-esx` equivalent).
- Crates (to be confirmed in the plan): `reqwest` (cookie jar;
  `danger_accept_invalid_certs(true)` to keep the disabled-verification
  default), `quick-xml` or `roxmltree` (parsing; `quick-xml` writer for
  WsMan request construction), `base64`, `uuid` (v4), `flate2` (replaces
  the `gunzip -c` pipe in `--dumpfile`), `clap` (CLI), `serde`/`serde_json`.
- Test port: `t/agent/soap.t` maps cleanly — the Rust client must expose an
  injectable HTTP backend (trait) so the `.soap` fixtures replay through
  the same action-routing logic (`soap.t:487-514`). `t/apps/esx.t` maps to
  `trybuild`-style CLI tests or integration tests on the binary.
- Compatibility decisions to carry into the plan:
  - keep SSL verification disabled toward ESX servers by default
    (`VMware.pm:31`, `glpi-esx:262-263`), exposed as an option.
  - fix the two `lastError` typos (`ESX.pm:321`, `ESX.pm:383`) to correct
    behaviour; they are bugs, not contract.
  - drop the deprecated OCS (XML) submission path or keep it — decided in
    the plan (it is driven here at `ESX.pm:313` but implemented in the
    http-server/protocol areas).
  - keep the debug `print` at `Host.pm:393` as a log line, not stdout.

## Open questions

- Which XML crate: `roxmltree` (simple tree API; its
  `qualified_name()` keeps the prefix — needs verification) vs `quick-xml`
  (streaming, also a writer for building WsMan requests). Not verified
  against current crate docs.
- `--dump`/`--dumpfile` format: the legacy fixtures are Perl
  Data::Dumper text (eval'd at `glpi-esx:159-164`). The Rust port cannot
  read those directly; options: convert the `esx-4.1.0-1-hostfullinfo`
  fixture to JSON (an `esx-4.1.0-1.json` fixture already exists), or keep a
  one-shot Perl-format reader. Needs a decision in the plan; `t/apps/esx.t`
  reuses the `.dump.gz` fixture in place, so fixture reuse constrains this.
- `reqwest`'s `danger_accept_invalid_certs(true)`: confirm it also disables
  hostname verification (it should disable the whole cert check) — no web
  access to verify from here.
- Which WsMan operations does the `Winrm` consumer actually use (command /
  enumerate / signal / values)? Only `command`-related paths are certain;
  the rest may be dead weight worth trimming in the port. To be checked
  against the `remoteinventory` survey.
