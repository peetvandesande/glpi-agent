# Survey: `wakeonlan` – Wake-on-Lan task

Status: surveyed (planning phase). Language recommendation: **Rust** (no C++ required).

The area is tiny (2 Perl files, 233 lines, plus a standalone CLI and two tests) but has
two behaviour traps worth pinning down before the port: the method-selection control flow
only ever tries the first method, and the standalone `glpi-wakeonlan` tool would crash on a
real run because it stores the target in a field `run` never reads.

## 1. What the area does

The Wake-on-Lan task sends a WOL "magic packet" to one or more MAC addresses on the
agent's local network, either as a raw Ethernet frame (per interface, requires root) or as
a UDP broadcast. It is invoked two ways:

- As a **daemon task**, selected by the server via the `wakeonlan` task name, gated on
  a `WAKEONLAN` option in the server response.
- As a **standalone CLI**, `glpi-wakeonlan`, with no GLPI server involved.

Files:

| File | Lines | Role |
|---|---|---|
| `legacy/lib/GLPI/Agent/Task/WakeOnLan.pm` | 225 | The task: enable gate, method dispatch, both senders, interface enumeration, payload builder, Windows device-name resolution. |
| `legacy/lib/GLPI/Agent/Task/WakeOnLan/Version.pm` | 8 | Task version constant `2.2`. |
| `legacy/bin/glpi-wakeonlan` | 86 | Standalone CLI wrapper. |
| `legacy/t/tasks/wakeonlan.t` | 73 | Unit tests: payload + Windows registry mapping. |
| `legacy/t/apps/wakeonlan.t` | 33 | CLI smoke tests: `--help` / `--version` only. |

## 2. Wire format

The payload is the standard 102-byte magic packet (`WakeOnLan.pm:180-186`):

```
_getPayload($target) = FF:FF:FF:FF:FF:FF  (6 bytes)  +  <target MAC> × 16 (96 bytes)
```

- **UDP method** (`WakeOnLan.pm:115-132`): the 102-byte payload is sent as a single UDP
  datagram to `255.255.255.255` port **9** (the "9" string in `sockaddr_in("9", …)` at
  `:124`). The socket is given `SO_BROADCAST` (`:120`).
- **Ethernet method** (`WakeOnLan.pm:84-113`): the 102-byte payload is wrapped in a raw
  Ethernet frame, sent once per eligible interface:

  | Frame field | Bytes | Value |
  |---|---|---|
  | Destination MAC | 6 | target MAC (`pack('H12',$target)`, `:96`) |
  | Source MAC | 6 | local interface MAC, colons stripped (`:91-92,97`) |
  | EtherType | 2 | `0x0842` (Wake-on-Lan / PUP, `pack('H4',"0842")`, `:98`) |
  | Payload | 102 | `_getPayload($target)` (`:99`) |

  Total 116 bytes on the wire (no FCS; `Net::Write::Layer2` appends it).

Target MACs are validated against `$mac_address_pattern` and normalised by stripping
colons before use (`WakeOnLan.pm:39-44`).

## 3. Task behaviour (daemon path)

### 3.1 Enable gate – `isEnabled` (`WakeOnLan.pm:18-55`)

Returns false (task skipped) unless all hold:

1. `$self->{target}->isType('server')` — the target must be a server, not a local
   target (`:21-24`). *Target model lives in the daemon/target area.*
2. The contact is **not** a `GLPI::Agent::Protocol::*` object — WOL over the new GLPI
   Agent Protocol is explicitly unsupported (TODO at `:26`).
3. The server response carries at least one `WAKEONLAN` option
   (`$contact->getOptionsInfoByName('WAKEONLAN')`, `:29-33`). *That method lives in
   `GLPI::Agent::XML::Response::getOptionsInfoByName` (`Response.pm:39-47`),
   protocol/XML area.*

It then collects `MAC` from every `PARAM` of every `WAKEONLAN` option, validates each
against `$mac_address_pattern` (error + skip on mismatch, `:39-42`), strips colons, and
stores the list in `$self->{addresses}` (`:53`). Errors on empty list (`:48-51`).

### 3.2 Dispatch – `run` (`WakeOnLan.pm:57-82`)

- Resets any pending event so it does not re-trigger (`resetEvent`, `:61`).
- `@methods` = caller `methods` param, else default `qw/ethernet udp/` (`:63`).
- **Control-flow quirk (important):** for each method it loops over all addresses, and the
  first address that dies is caught, logged, and breaks the address loop
  (`last ADDRESSES`, `:71-77`). Immediately after the address loop, an **unconditional**
  `last METHODS` (`:79-80`) exits the method loop. Consequence: **only the first method in
  the list is ever attempted**, whether it succeeds or fails. The UDP fallback in the
  default `ethernet udp` list is therefore dead code on the daemon path. UDP is reachable
  only if a caller explicitly puts it first (e.g. `methods => [qw/udp/]`). The port should
  reproduce this exactly (compatibility contract), and this should be called out to the
  human as a probable legacy bug rather than "fixed" silently.
- The method is dispatched by method name → `_send_magic_packet_$method` (`:66`).

### 3.3 Ethernet sender (`WakeOnLan.pm:84-113`)

`die`s unless `$UID == 0` (root, `:87`) and `Net::Write::Layer2` is loadable (`:88`).
Iterates `_getInterfaces()` and, per interface, builds and sends the raw frame on
`$interface->{DESCRIPTION}` (the device name) via `Net::Write::Layer2->new(dev=>…)` →
`open`/`send`/`close` (`:90-111`).

### 3.4 UDP sender (`WakeOnLan.pm:115-132`)

Plain UDP broadcast (see §2). No privilege requirement.

### 3.5 Interface enumeration – `_getInterfaces` (`WakeOnLan.pm:134-178`)

Dispatches on `$OSNAME` (from `GLPI::Agent::Tools`, `Tools.pm:84`):

| OS | Source | Notes |
|---|---|---|
| `linux` | `GLPI::Agent::Tools::Linux::getInterfacesFromIfconfig` (`Linux.pm:519`) | parses `ifconfig -a`; `DESCRIPTION` = interface name (e.g. `eth0`). |
| BSD family | `GLPI::Agent::Tools::BSD::getInterfacesFromIfconfig` (`BSD.pm:16`) | BSDs are **out of scope** for the port — record as dropped. |
| `MSWin32` | `GLPI::Agent::Tools::Win32::getInterfaces` (`Win32.pm:590`) | WMI-based; `DESCRIPTION` is rewritten to an NPF device name (below). |

All results are filtered to: `DESCRIPTION ne 'lo'`, has `IPADDRESS`, has `MACADDR`
(`:171-177`). *These three `getInterfaces*` functions belong to the tools/linux,
tools/bsd and tools/win32 areas; the port should reuse whatever Rust port of them the
inventory work produces, not re-implement here.*

### 3.6 Windows device-name resolution – `_getWin32InterfaceId` (`WakeOnLan.pm:188-213`)

Walks the registry under
`HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Network` (`:194`), finds GUID
subkeys (`{…}/`, `:199`), then a `Connection/` child whose `PnpInstanceID` equals the
interface's `PNPDEVICEID` (`:203-205`), and returns `\Device\NPF_<device_id>` (`:209`).
This is the Npcap/WinPcap device name that `Net::Write::Layer2` needs on Windows. It is
only needed if raw-Ethernet is supported on Windows (see §6).

## 4. Standalone CLI – `glpi-wakeonlan` (`bin/glpi-wakeonlan:18-64`)

Options: `--mac=MAC` (required), `--methods=METHODS` (comma list), `--debug`, `--help`,
`--version` (`:22-29`).

- `--version` prints `WakeOnLan task <VERSION>` + agent provider/version, exits 0
  (`:31-39`).
- `--help` prints usage, exits 0 (`:40`).
- `--mac` is required and validated against `$mac_address_pattern` (`:41-46`).
- Then it constructs the task with `target => {}` and a logger, and calls `run(%params)`
  where `%params` carries `methods` only if `--methods` was given (`:48-64`).

### 4.1 Latent bug in the CLI path (pin down before porting)

The CLI sets `$task->{options}` (a `WAKEONLAN` option hash, `:53-60`) but `run` reads
`$self->{addresses}` (`WakeOnLan.pm:67`), which is only ever set inside `isEnabled`
(`:53`). The CLI never calls `isEnabled`. So a **real** CLI run (e.g.
`glpi-wakeonlan --mac=AA:BB:CC:DD:EE:FF`) would attempt
`@{$self->{addresses}}` with `addresses` undefined and die with
"Can't use an undefined value as an ARRAY ref". This is masked because
`t/apps/wakeonlan.t` only exercises `--help` and `--version` (`:17-33`), both of which
exit before `run`. Neither test exercises the actual send path. Decide with the human
whether the port should (a) reproduce the bug for exact parity (unlikely to be wanted) or
(b) fix it so the CLI stores `addresses` (recommended).

## 5. External dependencies / cross-area boundaries

Cross-area (name only; each has its own survey):

- `GLPI::Agent::Task` base class — `new` (`Task.pm:12`), `resetEvent` (`Task.pm:129`).
  Task-framework area.
- `GLPI::Agent::Tools::Network` → `$mac_address_pattern` (`Network.pm:39-41`). Tools/network area.
- `GLPI::Agent::Tools` → `$OSNAME` (`Tools.pm:84`).
- `GLPI::Agent::Tools::Linux::getInterfacesFromIfconfig` (`Linux.pm:519`);
  `Tools::BSD::getInterfacesFromIfconfig` (`BSD.pm:16`);
  `Tools::Win32::getInterfaces` (`Win32.pm:590`) and `Tools::Win32::getRegistryKey`.
  Tools/linux, tools/bsd, tools/win32 areas.
- `GLPI::Agent::XML::Response::getOptionsInfoByName` (`Response.pm:39-47`). Protocol/XML area.
- Target model — `target->isType('server')`. Daemon/target area.
- `GLPI::Agent::Logger`. Logger area.
- Task registration: `Daemon.pm:265-272` maps `wakeonlan` → `WakeOnLan`;
  `GLPI::Agent::runTaskReal` (`Agent.pm:505-551`) calls `isEnabled` (`:536`) and
  `run()` with **no** `methods` arg (`:542`), so the daemon always uses the default
  `ethernet udp` list.

External (not vendored in `legacy/`):

- **`Net::Write::Layer2`** — CPAN module used only by the Ethernet sender
  (`WakeOnLan.pm:88,105`). Not present in the tree. Notably, it is **commented out of the
  Windows Perl build** (`contrib/windows/packaging/PerlBuildJob.pm:161`) and noted as
  broken on macOS (`contrib/macosx/glpi-agent-packaging.sh:340`). So in practice the
  raw-Ethernet method is only really available on **Linux** (and requires root there); on
  Windows and macOS — both in-scope targets — it is effectively unavailable and the task
  operates via UDP.

## 6. Rust port design (recommendation)

Implement the whole area in **Rust**; no C++ component is required.

- **Magic packet + UDP** — pure `std`: build the 102-byte payload; `UdpSocket` with
  `SO_BROADCAST` (via the `socket2` crate) → sendto `255.255.255.255:9`. Trivial and
  cross-platform.
- **Raw Ethernet on Linux** — pure Rust via `socket2`/`libc`: `AF_PACKET` / `SOCK_RAW`,
  bind to each eligible interface index, `sendto` the 116-byte frame with a `sockaddr_ll`.
  Gated on root/`CAP_NET_RAW` (mirror the `die` at `WakeOnLan.pm:87`). No C++ needed.
  (Exact socket protocol constant for the custom `0x0842` EtherType is an open question —
  see §8.)
- **Raw Ethernet on Windows/macOS** — Windows is the only plausible C++ trigger (Npcap/
  WinPcap raw frames, and the `\Device\NPF_…` registry mapping at `WakeOnLan.pm:188-213`);
  macOS has no vendored raw-socket path at all (packaging notes it fails,
  `glpi-agent-packaging.sh:340`). In both cases the legacy build does **not** ship
  `Net::Write::Layer2` (Windows build commented out, `PerlBuildJob.pm:161`), so raw
  Ethernet is effectively unavailable there today and the task operates via UDP.
  **Recommendation:** match legacy by supporting only UDP on Windows and macOS and skipping
  raw Ethernet, keeping the port pure Rust. If a decision is later made to add Windows raw
  Ethernet, that is the one place C++ (Npcap SDK) becomes justifiable — record the crate
  alternatives then rather than now.
- **MAC parsing** — the pattern is a fixed 6-byte colon-hex format; a small hand-rolled
  validator/parser avoids a `regex` dependency here. Coordinate with whichever area
  centralises `$mac_address_pattern` so both share one implementation.
- **Interface enumeration** — reuse the Rust ports of `getInterfaces*` from the
  inventory/tools areas rather than re-implementing. If Windows raw Ethernet is dropped,
  the registry `NPF` walk (`_getWin32InterfaceId`) is not needed at all.
- **CLI** — `clap` for `--mac/--methods/--debug/--help/--version`. Fix the §4.1
  `options`/`addresses` mismatch so the standalone tool actually works (flag to human).
- **Preserve** the §3.2 first-method-only dispatch semantics verbatim, with a comment.

C++ assessment (per AGENTS.md): no C++ component is named with a concrete, Rust-blocked
reason, because the single candidate (Npcap raw frames on Windows) is not needed to match
legacy behaviour. "No C++" is the evidence-backed outcome here.

## 7. Legacy tests

- `t/tasks/wakeonlan.t` — **PASS**. Checks `_getPayload` header (`ffff…`) and 16× MAC body
  for two MACs (`:21-47`), and `_getWin32InterfaceId` against two registry samples using a
  mocked `getRegistryKey` (`:26-33,49-73`; the registry part is skipped without threads).
  Port both: a payload test (pure) and a registry-mapping test (only if the NPF walk is
  ported).
- `t/apps/wakeonlan.t` — **PASS**. Smoke-tests `glpi-wakeonlan --help` (stdout `^Usage:`,
  empty stderr, rc 0) and `--version` (stdout contains the task `VERSION`, rc 0)
  (`:17-33`). Port as CLI tests.

## 8. Open questions

1. **First-method-only dispatch (§3.2):** confirm the port must reproduce the
   unconditional `last METHODS` (UDP fallback dead on the daemon path) exactly, and
   whether the human wants this flagged upstream as a probable bug.
2. **CLI `options`/`addresses` crash (§4.1):** confirm the port should fix the standalone
   tool so `--mac` actually sends (recommended), rather than preserve the crash.
3. **Windows/macOS raw Ethernet:** confirm we match legacy by *not* supporting it (UDP
   only on both), keeping the port pure Rust. If Windows raw Ethernet is wanted, name the
   Npcap approach and the Rust crate alternatives at that time (no crate asserted here).
4. **`0x0842` raw socket on Linux:** confirm the exact `AF_PACKET` socket setup
   (protocol constant, per-interface bind via `sockaddr_ll`) and the capability gate
   (`root`/`CAP_NET_RAW`) used by `socket2`/`libc` in the port.
5. **`Net::Write::Layer2` internals:** not vendored; its precise framing behaviour
   (FCS, any header padding) is assumed to be "append FCS to the supplied frame only".
   Verify if byte-exact Ethernet framing matters to any consumer.
6. **MAC pattern ownership:** confirm which Rust area owns the shared
   `$mac_address_pattern` equivalent so this task reuses it instead of duplicating.
