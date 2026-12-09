# Survey: snmp-core

Area: SNMP engine, device model and the NetDiscovery/NetInventory tasks.
19 files in scope (see `docs/port/inventory/snmp-core.md`). The
`legacy/lib/GLPI/Agent/SNMP/MibSupport/*.pm` vendor directory is **out of
scope** here; it belongs to the `snmp-mibsupport` area and is referenced
below only by the loader contract (`MibSupport.pm`, `MibSupportTemplate.pm`).

## 1. What the area does

The agent can be pointed at network gear (routers, switches, printers,
storage, phones) and must:

1. **Discover** a set of addresses (`NetDiscovery` task): for each IP, try a
   chain of probes (ARP, ICMP ping, NetBIOS, SNMP v1/v2c/v3 with a list of
   credential/port/domain tuples, remote esx/ssh/winrm, IEC 61850) and emit
   one "device found" XML result per IP.
2. **Inventory** a set of SNMP devices (`NetInventory` task): for each
   device, walk a fixed list of OIDs plus LLDP/CDP/EDP, VLAN/trunk/
   aggregation MIBs and vendor-specific MIBs, and build a device structure
   that is serialised to the GLPI server as an `SNMPQUERY` XML response.
3. Provide an abstract SNMP client with two back-ends: **Live** (real
   `Net::SNMP` session) and **Mock** (replays captured `snmpwalk` files for
   simulation/testing) — the port must keep both, since the test suite and
   `--snmp-simulation` depend on the file format in `legacy/resources/walks/`.

Discovery and inventory are chained: `NetDiscovery` can run an inline
`NetInventory` per found device (`netscan` mode) and can trigger a remote
inventory (esx / ssh / winrm) for devices that answer the remote probe.

## 2. Module-by-module

### 2.1 `SNMP.pm` (base client interface)

- Abstract client. `new` takes a parameter hash and blesses; concrete
  classes must implement `get`/`walk`/`switch_vlan_context`/
  `reset_original_context` (legacy/lib/GLPI/Agent/SNMP.pm).
- `get_first` walks and returns the first value (SNMP.pm:interface section
  — used by callers that only need one value, e.g. sysName).
- Contract used everywhere: `walk($oid)` returns a hash keyed by the OID
  **suffix after the walked prefix**, with values already sanitised by
  `Tools::SNMP::getSanitizedValue`/type-specific canonicalisers.

### 2.2 `SNMP/Live.pm` — real Net::SNMP wrapper

- Wraps `Net::SNMP->session`. Session params: `version` (v1/v2c/v3),
  `hostname`, `port`, `domain` (udp/tcp), `timeout`, `retries`
  (cfg `snmp-retries`), `community`, and for v3 `username`,
  `authpassword`/`authprotocol`, `privpassword`/`privprotocol`,
  `contextname`.
- `testSession` performs a `get` of `sysUpTime`; on failure with SNMPv3 it
  retries once and then checks `usmStatsNotInTimeWindows` to distinguish a
  time-window rejection (Live.pm `testSession`).
- **Bulk-support discovery**: unless cfg
  `skip-bulk-support-discovery` is set, it probes cfg
  `bulk-support-discovery-oid` (default `sysDescr`) with a
  `get_bulk`/`getnext` difference to detect whether the peer supports
  SNMPv2c bulk; results cached per (host, port, community), 60 s reload
  throttle (Live.pm).
- **VLAN context switching**: for SNMPv3, `switch_vlan_context($id)` sets
  the context name to `"vlan-$id"`; for v1/v2c it opens a **new** session
  with community `"comm@vlan"` (pattern `"$community" . "@" . $id`)
  (Live.pm, `switch_vlan_context`). `reset_original_context` restores the
  original session. `Mock.pm` mirrors this with `<walkfile>@<vlan>` files.
- `get`/`walk` strip the walked OID prefix from each result key before
  returning the hash (Live.pm `walk` — contract relied on by
  `Hardware.pm`, `Device.pm`, `Components.pm`).
- Undocumented: uses `Net::SNMP`'s internal `transport()` to read the peer
  address (Live.pm) — brittle; see Open questions.
- Forces the vendored `USM.pm` (below) because Net::SNMP 6.0.1 lacks the
  extra auth/priv protocols.
- `snmp-advanced-support.cfg` keys read at construction: `oids`,
  `maxrepetitions`, `skip-bulk-support-discovery`,
  `bulk-support-discovery-oid` (Live.pm).

### 2.3 `SNMP/Mock.pm` — snmpwalk replay

- Reads a walk file (`key = value` lines, symbolic **or** numeric OIDs;
  symbolic resolved via a `%prefixes` table).
- Builds an in-memory trie for prefix-based `walk`.
- `get` resolves a full OID (or OID prefix).
- Multi-line STRING continuation supported (indented line continues the
  previous value).
- `_getSanitizedValue`: `Hex-STRING ...` → `0x...`; INTEGER `const(name)`
  → number; `Kbytes` unit → ×1024; STRING quotes stripped; Timeticks kept.
- VLAN switching: file `<walkfile>@<vlan>` (Mock.pm).
- Must stay byte-compatible with `legacy/resources/walks/*.walk` fixtures
  (11 files).

### 2.4 `SNMP/Security/USM.pm` — vendored Net::SNMP v3 security fork

- **Injection**: at line 10 sets
  `$INC{"Net/SNMP/Security/USM.pm"} = __FILE__`, then re-opens
  `package Net::SNMP::Security::USM` (USM.pm:10,15-16). It is a **fork of
  Net::SNMP v4.0.1's USM module**, not a patch file.
- **Extension over stock**: auth protocols NONE/MD5/SHA (RFC 3414) **plus
  SHA-224/256/384/512** (USM.pm:86-89); priv protocols NONE/DES/
  AES-CFB-128 **plus** draft 3DES-EDE (`1.3.6.1.6.3.10.1.3.1`), AES-CFB
  128/192/256 (`.2`/`.3`/`.4`) (USM.pm:111-129), and Cisco `cusmAESCfb192`
  / `cusmAESCfb256` (`.1`/`.2` under 9.12.6.1) (USM.pm:111-129).
- Pure-Perl crypto: `Crypt::DES`, `Digest::MD5`, `Digest::SHA`
  (hmac_sha1..512), `Digest::HMAC_MD5` (USM.pm:38-43).
- Key sub-map (USM.pm): `new` (136); `generate_request_msg` (230);
  `process_incoming_msg` (382); `_engine_id` (653); `_snmp_engine_init`
  (702); `_auth_password` (760); `_priv_password` (837);
  `_security_params` (952); `_engine_id_discovery` (1033); `_synchronize`
  (1059); `_timeliness` (1098); `_authenticate_outgoing_msg` (1141) /
  `_authenticate_incoming_msg` (1157); `_auth_hmac` (1171);
  `_auth_data_init` (1181); `_priv_data_init` (1320); DES
  init/enc/dec (1350/1371/1407); 3DES-EDE init/enc/dec (1441/1480/1524);
  AES-CFB 128/192/256 init/enc (1563/1588/1640);
  `_auth_key_generate` (1689); `_auth_key_validate` (1702);
  `_priv_key_generate` (1734); `_priv_key_validate` (1813);
  `_password_localize` (1876).
- **Porting implication**: the extended protocol set (SHA-2 family, 3DES,
  AES-CFB 192/256, Cisco cusm) is *not* what Net-SNMP's libsnmp ships, so
  "just bind libsnmp" does not cover v3 as deployed. Re-implementing the
  USM layer in Rust (RFC 3414 base + the extensions above) with
  RustCrypto primitives is the pragmatic path. See §6.

### 2.5 `SNMP/Device.pm` — device object

- Thin object: `new` takes a client (`snmp`), `config`, `device` (job
  params); `get`/`walk` delegate to the client; holds `device` hash with
  `INFO`, `PORTS`, `MAC` etc. keys.
- Holds the **discovery** key list (IP, MAC, TYPE, SNMPTYPE, DNSHOSTNAME,
  SNMPHOSTNAME, MANUFACTURER, MODEL, FIRMWARE, OSVERSION, SERIAL, …) and
  the **inventory** key list (DEVICEID, INFO, PORTS, CONNECTIONS…) used to
  prune/serialise.
- `MibSupport` plumbing: on first use, instantiates vendor MibSupport
  modules matched for the device and runs their `getMethod` hooks
  (Device.pm, via `SNMP/MibSupport.pm`).
- Setters with heuristics (all in Device.pm):
  - `setSerial`: 12 vendor OID tables + Entity-MIB/Printer-MIB fallback;
    rejects values matching `/^X+$/` (placeholder serials).
  - `setFirmware`, `setMacAddress` (BRIDGE-MIB dot1dBaseBridgeAddress +
    peer address + "consecutive MAC in port list" heuristic),
    `setModel` (incl. `%sysmodel_first_word`, e.g. dell → Dell),
    `setType`/`setManufacturer`.
  - `setBaseInfos`: strips the literal hint `"edit /etc/snmp/snmpd.conf"`
    style text from LOCATION/CONTACT strings.
  - `setInventoryBaseInfos`: CPU/MEMORY/RAM sizing; accepts `kb`/`bytes`
    unit suffixes.
  - `setIp`: IP-MIB v1 (`ipNetToMediaPhysAddress`) **and** IP-MIB v2
    `ipAddressTable` (IPv4 + IPv6, with `::` compression handling).
  - `setComponents` → `Device/Components.pm`.

### 2.6 `SNMP/Device/Components.pm`

- Walks ENTITY-MIB `entPhysicalEntry` (`.1.3.6.1.2.1.47.1.1.1.1`) and maps
  columns to a `COMPONENTS` structure: INDEX (entPhysicalIndex, .1), NAME
  (entPhysicalName, .7), DESCRIPTION (entPhysicalDescr, .2), SERIAL
  (entPhysicalSerialNum, .11), MODEL (entPhysicalModelName, .13), TYPE
  (entPhysicalClass, .5) (Components.pm:9-41+).
- Dell-specific: `productIdentificationSerialNumber`
  (`.1.3.6.1.4.1.674.10895.3000.1.2.100.8.1.2`) from Dell-Vendor-MIB
  (Components.pm:13-15).
- Uses `Tools::SNMP` canonicalisers for values.

### 2.7 `SNMP/Hardware.pm` — full device information builder

- Exports `getDeviceInfo` (discovery-depth), `getDeviceFullInfo`
  (inventory-depth), `getManufacturerIDInfo` (Hardware.pm:15-19).
- `%types` maps numeric SNMP type → COMPUTER/NETWORKING/PRINTER/STORAGE/
  POWER/PHONE/VIDEO/KVM (Hardware.pm:21-30).
- `%sysdescr_first_word`: first word of `sysDescr` → manufacturer+type
  heuristic table (3Com, Alcatel-Lucent, Allied, Alteon, APC, Apple, …)
  (Hardware.pm:34-200+).
- **`%sysobjectid`** built-in enterprise/device ID → vendor/device
  database, matched full then progressively partial
  (`.manufacturer.device...` trimmed one OID at a time)
  (Hardware.pm:401-430+, `getManufacturerIDInfo`).
- Printer page-counter MIBs incl. Kyocera-specific vendor OIDs
  (Hardware.pm:200-207).
- `getDeviceFullInfo` (475-564): orchestrates `_setGenericProperties` then
  `_setNetworkingProperties`.
- `_setGenericProperties` (564+): walks each entry of
  `%interface_variables` (a table of OID(s) + value type: constant,
  string, mac, integer, ...); array OIDs tried in order until one walks
  non-empty; results keyed by port id = index suffix (Hardware.pm:575-600+).
- `_setNetworkingProperties` (821-860) calls, in order:
  `_setVlans` (1665), `_setTrunkPorts`, `_setConnectedDevices` (LLDP/CDP/
  EDP, vendor-dispatched), `_setKnownMacAddresses` (FDB),
  `_setAggregatePorts`.
- `_getLLDPInfo` (1290-1496): walks `lldpLoc*` (.1.0.8802.1.1.2.1.3.7.1.2
  …1.4) and `lldpRem*` (.1.0.8802.1.1.2.1.4.1.1.4 …1.10); port↔interface
  mapping via Cisco `portIfIndex` (`.1.3.6.1.4.1.9.5.1.4.1.1.11.1`) then
  IF-MIB `ifIndex` (Hardware.pm:1298-1312).
- `_getCDPInfo` (1497+): Cisco Discovery Protocol MIB
  (`cdpCacheDeviceId` etc., `.1.3.6.1.4.1.9.9.231` tree).
- `_setVlans` (1665+), `_setTrunkPorts`, `_setAggregatePorts`:
  802.1Q-QBR-MIB / bridge MIB / vendor LAG MIBs (reading pending).
- `SKIP_CDP_ON_IPPHONE` (243): CDP skipped for Cisco IP phones.

### 2.8 Vendor hardware overrides: `Hardware/Brocade.pm`, `Hardware/Qlogic.pm`

- `Brocade::run` (87 lines): maps IF-MIB ports → FIBRE-CHANNEL-FE-MIB
  ports (`getFcPorts`), walks connected WWNs (`getConnectedWWNs`) and
  appends each WWN to the matching port's `CONNECTIONS.{CONNECTION}.{MAC}`
  (Brocade.pm:8-45+).
- `Qlogic::run` (132 lines): sets `INFO.SERIAL` via `getSerial`;
  **synthesises** FC ports into the port table with generated
  `IFNUMBER = sprintf("10%02d00", $idx)`, `IFTYPE = 56` (fibreChannel),
  `IFNAME = "FC port $idx"`, MAC = WWN, status from `getFcPortStatus`
  (Qlogic.pm:8-42+).
- Both use `Tools::SNMP::getCanonicalMacAddress` (and
  `getCanonicalSerialNumber` for Qlogic).

### 2.9 `SNMP/MibSupport.pm` + `SNMP/MibSupportTemplate.pm` (loader contract)

- `MibSupport.pm`: discovers vendor modules in
  `SNMP/MibSupport/` (the vendor dir itself is the *other* area);
  matching precedence: **sysobjectid regexp** > **private OID GET** >
  **sysORID** (`.1.3.6.1.2.1.1.9.1.2`) match; multiple matches run in
  descending `priority` order; `getMethod` returns a method name, `run`
  executes it with `snmp`/`device`/`logger` params (MibSupport.pm).
- `MibSupportTemplate.pm`: base class for vendor modules; constant
  `priority = 10`; `enterprises = '.1.3.6.1.4.1'` (MibSupportTemplate.pm).
- The port must keep this plug-in contract; the 20+ vendor modules in
  `SNMP/MibSupport/*` are surveyed under `snmp-mibsupport`.

### 2.10 `Task/NetDiscovery.pm`

- `isEnabled` (30): on when the task is configured (ip-range / ip /
  snmpwalk present).
- `run` (119-585):
  - ARP cache probe: runs external `arp -a`, falling back to
    `ip neighbor show` (129-137).
  - Lazy `require` of `Net::Ping`, `Net::NBName`, IEC61850 (all skipped
    under snmp_simulation) and `SNMP::Live` (140-166).
  - `glpi_version` from the `inventory` target task, else cfg
    `glpi-version` (169-170); MibSupport preload (172-176).
  - Win32: cap worker count at 60 threads (183-186); `Parallel::ForkManager`
    in a tempdir (189-191).
  - **Two-phase fork pool** (217-368): phase 1 sends queue-parameter
    messages per IP range; phase 2 scans IPs. Control messages are always
    emitted by a dedicated forked worker 0, "to avoid issues on win32"
    (237-249, 350-368).
  - Expiration: `max_count × (backend-collect-timeout || 60, ×5 if netscan,
    floor 60 s)` but at least `1 + Σ(size × job->timeout)` (256-272);
    `worker_count = min(max_threads, max_count)` (275); per-worker finish
    may extend via `manager->finish(1, {timeout})` (313-317).
  - Per-IP job address: `{ip, snmp_ports, snmp_domains, entity, pid,
    timeout, iec61850_credentials, snmp_credentials, remote_credentials,
    walk?}` (384-395).
  - **Scan merge** (`_scanAddress`, 717-759): sources tried in order
    remote → IEC61850 → Netbios → Ping → Arp → SNMP, **later sources
    override earlier**; SNMP skipped entirely if a remote probe already
    authenticated (AUTHREMOTE). A device is reported only if it has at
    least one of AUTHREMOTE, MAC, SNMPHOSTNAME, DNSHOSTNAME, IEDNAME,
    NETBIOSNAME (744-751). MAC canonicalised (755).
  - `_scanAddressByArp` (761): parses three `arp`/`ip neighbor` output
    formats (Linux, Win32 with `-`-style MACs, lladdr form) via
    `getFirstMatch` regexes (761-803).
  - `_scanAddressByPing` (805): `Net::Ping` ICMP; `echo` then, if
    Net::Ping ≥ 2.67, `timestamp`; success sets `DNSHOSTNAME = ip`
    (805-847).
  - `_scanAddressByNetbios` (849): `Net::NBName::node_status`;
    WORKGROUP (suffix 0, GROUP), USERSESSION (suffix 3, UNIQUE),
    NETBIOSNAME (suffix 0 UNIQUE, skipping `^IS~` names), MAC (849-896).
  - `_scanAddressBySNMP` (898): expands `ports × credentials`, applying
    domain and per-credential PORT/PROTOCOL fallbacks (898-919).
  - `_scanAddressBySNMPReal` (961): Mock if the job has a `walk` file,
    else `SNMP::Live->new(version, hostname, port, domain, timeout,
    community, username, authpassword= AUTHPASSPHRASE//AUTHPASSWORD,
    authprotocol, privpassword, privprotocol, contextname,
    retries=snmp-retries)` + `testSession`; success sets AUTHSNMP /
    AUTHPORT / AUTHPROTOCOL (917-1008).
  - Then `getDeviceInfo(snmp, config, datadir, logger)`
    (Hardware.pm, 999).
  - `_scanAddressByRemote` (1010): `esx` → `Task::ESX` connect (HTTP 405
    → "not supporting VMWare SOAP API"; any error still `TYPE=COMPUTER`);
    ssh/winrm → `RemoteInventory::Remote` URL (scheme = type, `?mode=`),
    `prepare` + `checking_error`; success → AUTHREMOTE + `TYPE=COMPUTER`
    (1010-1091). **Cross-area**: ESX task and RemoteInventory are other
    areas.
  - `_scanAddressByIEC61850` (1093): `IEC61850::Device->new(timeout,
    glpi, iec-dump, iec-file, logger)->scan(ip, port)` (1093-1116).
    **Cross-area**: IEC61850 module is its own area.
  - **Netscan chaining** (441-491): per found device, runs an inline
    `NetInventory` task with a Job (`THREADS_QUERY=1`,
    `TIMEOUT=max(job->timeout,15)`, `NO_START_STOP=1`), overriding
    credential PORT/PROTOCOL from AUTHPORT/AUTHPROTOCOL.
  - **Remote chaining** (519-547): `esx` → `$found->serverInventory`;
    otherwise builds `Task::Inventory` with `setRemote(protocol)` +
    `setRemoteForTools`.
  - `_storeNetDiscoDevices` (586-618): persist
    `ip → {credential, ip_range, expiration, deviceid → {hostid → id}}`
    in storage "NetDisco-Devices"; local-task credentials stored with
    expiration 7776000 s (≈ 3 months) (429).
  - Remote-inventory results are **not** re-sent as XML when the target is
    the server (437-439).
- `_sendMessage` (655-715): `XML::Query` with query `NETDISCOVERY`;
  local target `-` → STDOUT (control messages included), else file
  `<path>/netdiscovery/<ip>.xml` (Win32 via `Win32::Unicode::File`);
  server → `HTTP::Client::OCS->send`.
- Message builders: `_sendStartMessage` (1130), `_sendStopMessage` (1143),
  `_sendExitMessage` (1155), `_sendBlockMessage` (1167),
  `_sendResultMessage` (1178).

### 2.11 `Task/NetDiscovery/Job.pm`

- Params: `params` (PID, TIMEOUT, THREADS_DISCOVERY, MAX_COUNT,
  IP_RANGES…), `credentials` (snmp/remote/iec lists), `ranges`, `file`
  (snmpwalk), `netscan`, `showcontrol`, `localtask` (Job.pm:13-27).
- Accessors: `pid` (30), `timeout` (36, default 60), `snmp_simulation`
  (39), `max_threads` (44+), `max_in_queue`, `getQueueParams` (block size /
  IP counting per range), credential accessors, `netscan`, `localtask`.
- Range expansion built on `Net::IP` (Job.pm:8).

### 2.12 `Task/NetInventory.pm`

- Parses the request as `XML::Response` query `SNMPQUERY`; aborts on
  SIGTERM; reports `glpi_version` in the response.
- Preloads MibSupport modules (NetInventory.pm).
- Expiration = `max(3600, devices × 5 × backend-collect-timeout)` via
  `setExpirationTime`.
- `Parallel::ForkManager` pool with `THREADS_QUERY` workers; sends
  START/STOP/EXIT control messages plus per-device result messages via
  the same `_sendMessage`/OCS mechanism as NetDiscovery (query
  `SNMPQUERY`).
- `_queryDevice`: optional IEC61850 scan first, then Mock (walk file) or
  Live SNMP with the full v3 credential set (community/username/
  authpassword/authprotocol/privpassword/privprotocol/contextname),
  `testSession`, then `getDeviceFullInfo` (NetInventory.pm, `_queryDevice`
  ≈ 121-130 for IEC, 571 for full info).
- Result mapping: `STORAGES` keys re-keyed to `CONTENT`;
  `MODULEVERSION` = "8.1" and `PROCESSNUMBER` items added (NetInventory.pm).
- `Task/NetInventory/Job.pm`: parameter holder (devices list, threads,
  timeout, `no_start_stop`).
- `Task/NetInventory/Version.pm` = "8.1"; `Task/NetDiscovery/Version.pm` =
  "8.1".

### 2.13 `Tools/SNMP.pm` — value canonicalisers

- `getCanonicalSerialNumber`, `getCanonicalString`,
  `getCanonicalMacAddress`, `isInteger`, `getCanonicalMemory`,
  `getCanonicalCount`, `getCanonicalConstant` (constant name→number for
  well-known MIBs), `getRegexpOidMatch`, `getCanonicalDate` (7 formats),
  `sortedPorts`/`_numifyPort` (Tools/SNMP.pm).
- These define the **exact value shapes** in the output JSON/XML — the
  port must replicate them, not approximate them.

### 2.14 `Tools/Network.pm` — network math

- All built on `Net::IP` (Tools/Network.pm): patterns,
  `getSubnetAddress`/`getNetworkMask`/`isSameNetwork` (incl. IPv6),
  `hex2canonical`, `alt2canonical` (IP literal ↔ numeric), `resolve`,
  `compile` (IP/CIDR → canonical list), `isPartOf`, `_expand_ipv4_to_ipv6`.
- Used by `NetDiscovery::Job` (range expansion), `Hardware.pm`
  (`Net::IP :PROC` imported at Hardware.pm:8) and `Tools::SNMP::setIp`.

## 3. External dependencies (from inventory, confirmed by reads)

| Dependency | Used for | Where |
|---|---|---|
| `Net::SNMP` | SNMP v1/v2c/v3 engine, UDP/TCP | Live.pm |
| `Net::SNMP::Security/Message` (via USM fork) | v3 USM | USM.pm |
| `Crypt::DES`, `Digest::MD5`, `Digest::SHA`, `Digest::HMAC_MD5` | USM crypto | USM.pm:38-43 |
| `Net::IP` | IP/CIDR math | Tools/Network.pm, Job.pm, Hardware.pm |
| `Net::Ping` (ICMP) | reachability | NetDiscovery.pm:805 |
| `Net::NBName` | NetBIOS names | NetDiscovery.pm:849 |
| `Parallel::ForkManager` | process pools | both tasks |
| `Win32::Unicode::File` (Win32) | write results | NetDiscovery.pm:655+ |
| external `arp` / `ip neighbor` | ARP cache | NetDiscovery.pm:129-137 |
| `XML::Query`/`XML::Response`, `HTTP::Client::OCS` | wire protocol (cross-area) | both tasks |
| IEC61850 module, Task::ESX, RemoteInventory | chained probes (cross-area) | NetDiscovery.pm |

## 4. Compatibility contract (must stay drop-in)

1. **Wire**: XML queries `NETDISCOVERY` and `SNMPQUERY` (start/block/stop/
   exit/result itemtypes), item values (IP, MAC, TYPE, DNSHOSTNAME,
   SNMPHOSTNAME, NETBIOSNAME, WORKGROUP, USERSESSION, IEDNAME,
   AUTHSNMP/AUTHPORT/AUTHPROTOCOL, AUTHIEC, AUTHREMOTE; inventory:
   DEVICEID, INFO, PORTS, CONNECTIONS, STORAGES/CONTENT, MODULEVERSION
   8.1, PROCESSNUMBER). Same local file layout `<path>/netdiscovery/<ip>.xml`
   and `-` → STDOUT with control messages.
2. **`agent.cfg` keys**: `snmp-retries`, `backend-collect-timeout`,
   `glpi-version`, `snmp-advanced-support.cfg` (`oids`,
   `maxrepetitions`, `skip-bulk-support-discovery`,
   `bulk-support-discovery-oid`), task params (`THREADS_DISCOVERY`,
   `MAX_COUNT`, `TIMEOUT`, `IP_RANGES`, `FILE`, `NETSCAN`,
   `SHOWCONTROL`, `LOCTASK`), SNMP credentials fields (PORT, PROTOCOL,
   VERSION, COMMUNITY, USERNAME, AUTHPASSPHRASE/AUTHPASSWORD,
   AUTHPROTOCOL, PRIVPASSPHRASE, PRIVPROTOCOL, CONTEXTNAME).
3. **SNMP behaviour**: v1/v2c/v3 incl. the extended USM matrix (auth
   MD5/SHA/SHA-224/256/384/512; priv DES/3DES-EDE/AES-CFB-128/192/256 +
   Cisco cusm 192/256); vlan context switching ("vlan-N" context for v3,
   `comm@N` community for v1/v2c); bulk-support auto-discovery;
   `walk()` prefix-stripping contract.
4. **Value canonicalisation** per `Tools::SNMP.pm`.
5. **Mock format**: `legacy/resources/walks/*.walk` replay byte-
   compatible (multi-line strings, symbolic/numeric OIDs, `@vlan`
   suffix files).
6. **CLI/tasks**: `--snmp-simulation`, `netscan` chaining semantics,
   expiration maths, 60-thread Win32 cap (cap itself may be dropped — see
   §6.2).

## 5. Tests & fixtures

8 tests (see inventory): `t/agent/snmp/hardware.t`,
`t/agent/snmp/mock.t`, `t/agent/tools/network.t`,
`t/apps/netdiscovery.t`, `t/apps/netinventory.t`,
`t/tasks/netdiscovery.t`, `t/tasks/netinventory.t`, `t/03var.t`.
Fixtures: `legacy/resources/walks/` (11 `.walk` files). All run via
`scripts/legacy-test.sh`. (Assertion details pending — see Open
questions.)

## 6. Rust porting recommendations

### 6.1 Language: Rust for the whole area

No C++ component is justified:

- **SNMP engine**: the tempting "existing library" is libsnmp (Net-SNMP),
  but its USM does **not** implement the extended protocol set the
  deployed agent relies on (SHA-2, 3DES-EDE, AES-CFB-192/256, Cisco cusm
  AES-192/256 — USM.pm:86-129). Binding libsnmp would still require the
  USM rewrite, at an FFI boundary, for 3 OSes, without gaining the
  extended protocols. Rust alternatives for the codec itself (to be
  verified, Open questions): a thin home-grown BER/ASN.1 + SNMP message
  layer is small (~v3 message build is a few hundred lines of struct
  packing) and pairs with RustCrypto for USM. C++ would add exactly the
  cross-compilation burden §6.2 warns about. **Recommendation: Rust,
  home-grown codec + RFC 3414 USM with the documented extensions.**
- **Crypto** (USM): RustCrypto — `md5`, `sha2`, `hmac`, `aes` (CFB128),
  `des`/3DES, `cbc`/counter modes as needed; pure Rust, no C.
- **IPv4/IPv6 math**: `ipnet`-class crate (Open questions: exact crate)
  or std `IpAddr` + bit ops; `Net::IP` features used (proc, expand,
  canonical) are modest.
- **Concurrent probe pools**: `Parallel::ForkManager` → Rust threads with
  a blocking UDP client (or `mio`/`tokio` async UDP). The whole reason
  forking existed is per-process isolation of a C extension (`Net::SNMP`
  is a C extension; forking around it avoids interpreter issues) plus the
  Win32 control-message workaround (NetDiscovery.pm:237). None of that
  applies in Rust: a thread pool is simpler and drops the Win32 fork
  special-case and the 60-thread cap.
- **ICMP ping**: Open questions — options are a pure-Rust ICMP crate
  (needs raw sockets; permission differences across the 3 OSes) or
  spawning the OS `ping`/`ping6`/`arp`. Must preserve "echo then
  timestamp if ≥ 2.67" semantics (NetDiscovery.pm:805-847).
- **NetBIOS**: no known Rust equivalent — Open questions (implement
  node_status over UDP 137 is ~a small protocol; or drop with a
  documented behaviour note — needs human decision since NETBIOSNAME /
  WORKGROUP / USERSESSION are output fields).
- **ARP cache**: keep running `arp -a` / `ip neighbor show` via
  `std::process::Command` (it is a cache read, not a probe) — same
  external commands as today.
- **XML wire messages**: `XML::Query`-shaped payloads are flat
  (query + items); a small hand-rolled writer (or `quick-xml`) suffices;
  must match byte-for-byte where the server compares (item names,
  CDATA/escaping).
- **Mock replay**: straightforward Rust re-implementation; keep as a
  first-class feature (`--snmp-simulation` and the test suite rely on
  it).

### 6.2 Structure

- `snmp` crate (or module): codec (BER/ASN.1 subset), v1/v2c/v3 message
  layer, USM (with extensions), session (UDP, retries, timeout),
  walk/get_next/get_bulk, vlan context switching, bulk-support
  discovery.
- `device` module: `Device` object + setters (current Device.pm),
  `Components`, `Hardware` (generic + networking + LLDP/CDP/EDP +
  VLAN/trunk/aggregation), vendor hooks (Brocade/Qlogic) behind the
  MibSupport-style trait (see `snmp-mibsupport` survey for the vendor
  module set).
- `tools::snmp` (canonicalisers), `tools::network` (IP math).
- `tasks::netdiscovery` / `tasks::netinventory`: task run loops, Job
  parsers, message senders (shared with the HTTP/Storage areas —
  cross-area: HTTP::Client::OCS and Storage are other areas; name them,
  don't implement them here).

## 7. Open questions

1. **Rust SNMP codec crates**: no web access — whether a maintained pure-
   Rust SNMP message codec exists (and with what v3 coverage) is
   unverified. Default plan: home-grown codec on `snmp-async`/`rustls`-
   style UDP; confirm crate landscape with the human before planning.
2. **USM diff vs stock**: the vendored USM is a fork of Net::SNMP v4.0.1
   USM. Which *other* (non-protocol-list) behaviours differ from RFC
   3414 as shipped in v4.0.1 is unknown without a diff; the port should
   treat the fork's `testSession`-time behaviour (`usmStatsNotInTimeWindows`
   check, Live.pm) as the source of truth, but a diff would de-risk the
   port.
3. **AES-CFB 192/256**: RFC 3414 defines only AES-CFB128; 192/256 are the
   IETF drafts / Cisco variants. Confirm whether the `aes` crate (Rust-
   Crypto `cipher` trait) exposes CFB for all three key sizes, or whether
   the CFB mode (128-bit feedback) must be implemented manually —
   mechanically simple either way.
4. **3DES-EDE and DES**: confirm crate availability/maintenance for DES
   and triple-DES (ECB, K1K2K3) in pure Rust.
5. **ICMP**: which approach (raw-socket crate vs spawning `ping`)
   keeps the "echo + timestamp" semantics on Windows without admin;
   the Perl code runs `arp -a`/`ip` freely, but ICMP echo from a
   non-root user differs per OS.
6. **NetBIOS**: keep (implement node_status), or drop with a documented
   gap in NETBIOSNAME/WORKGROUP/USERSESSION fields?
7. **`transport()` peer address**: Live.pm reads Net::SNMP's internal
   `transport()` for the peer address (undocumented API). The port's own
   codec removes this concern entirely — confirm no other consumer needs
   "peer address" (e.g. for CDP/LLDP validation).
8. **Test assertion details**: the 8 tests' exact expectations (message
   shapes, ordering of START/BLOCK/STOP vs results, mock walk coverage)
   have not all been read yet — will be captured in §5 after the
   remaining targeted reads.
9. **Win32::Unicode::File**: only needed for non-ASCII path handling on
   Windows; Rust `std::fs` handles wide paths natively — confirm no
   byte-order-mark subtlety in existing .xml outputs.
10. **C++**: none recommended (see §6.1). The only named candidate
    (libsnmp) is ruled out by the USM extension requirement; no
    vendor C++ API is involved in this area.
