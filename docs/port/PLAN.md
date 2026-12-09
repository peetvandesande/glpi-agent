# Porting plan: GLPI Agent to Rust and C++

Status: draft, pending human approval (`docs/port/APPROVED`). Written 8 December
2026 from `docs/port/legacy-inventory.md` and the 23 survey digests in
`docs/port/survey-digest.md`; full surveys cited where they settle a decision.

## 1. Scope

**Targets.** Linux (x86_64, aarch64), Windows (x86_64), macOS (aarch64,
x86_64), per `AGENTS.md`. Nothing else is ported.

**What is ported.** All 22 in-scope areas of `docs/port/legacy-inventory.md`:
`core`, `protocol`, `http-server`, `toolbox`, `tools-common`, `tools-linux`,
`tools-win32`, `tools-macos`, `inventory-generic`, `inventory-linux`,
`inventory-win32`, `inventory-macos`, `inventory-virtualization`, `deploy`,
`collect`, `remoteinventory`, `snmp-core`, `snmp-mibsupport`, `esx`,
`wakeonlan`, `iec61850`, `packaging`. The entry-point scripts under
`legacy/bin/` (`glpi-agent`, `glpi-inventory`, `glpi-netdiscovery`,
`glpi-netinventory`, `glpi-esx`, `glpi-wakeonlan`, `glpi-remote`,
`glpi-injector`, `glpi-win32-service`; the full list is in
`docs/port/survey/core.md`) become Rust binaries in the workspace.

**What is dropped, with reasons.**

- `legacy-unix` (AIX, HP-UX, Solaris, BSD inventory and helpers; 60 files,
  5938 lines): out of scope per `AGENTS.md`. Its 39 tests
  (`t/agent/tools/{aix,hpux,solaris,bsd}.t`, `t/tasks/inventory/{aix,hpux,
  solaris,bsd}/**`) are not ported; the fixtures under
  `legacy/resources/{aix,hpux,solaris,bsd}` stay in place but go unused.
- The `$0` process rename that paints the agent status into `ps`
  (`legacy/lib/GLPI/Agent.pm:566-581`): cosmetic, no portable Rust
  equivalent, and unimportant to the wire contract. Dropped, subject to
  confirmation (Open question 2).
- The Syslog logger backend on Windows (effectively Unix-only;
  `docs/port/survey/core.md`, open question 5). Dropped on Windows, subject
  to confirmation (Open question 3).

**Compatibility contract.** Unless this plan says otherwise, the port is a
drop-in replacement for:

1. the command-line surface of each binary (e.g. the ~60 options of
   `glpi-agent`, `legacy/bin/glpi-agent:21-92`);
2. the `agent.cfg` key table and its normalisation rules
   (`legacy/lib/GLPI/Agent/Config.pm:15-70`, `_checkContent` at L323-400),
   including the Windows registry backend;
3. the inventory JSON/XML document for local targets and for the GLPI
   server, including normalisation order and sorted-key XML;
4. the server protocol: the OCS GLPI/Fusion HTTP exchange, contact and
   prolog, and the embedded HTTP interface, including the event wire forms
   (`k=v&` parameters; the `TYPE,task,JSON` child-IPC framing at
   `legacy/lib/GLPI/Agent/Daemon.pm:505-517`);
5. the on-disk layout: the vardir tree, `<vardir>/glpi-agent.pid`, and the
   Windows service name `glpi-agent`
   (`legacy/lib/GLPI/Agent/Daemon/Win32.pm:27`);
6. the behaviour pinned by the 229 test files under `legacy/t` and the
   fixtures under `legacy/resources`, ported alongside the code and reusing
   the fixtures in place.

One planned exception, pending human confirmation: the binary Storable
`.dump` state files of `GLPI::Agent::Storage`
(`legacy/lib/GLPI/Agent/Storage.pm:101`) – see Open question 1.

## 2. Architecture

### Cargo workspace

```
Cargo.toml            (workspace)
crates/
  glpi-tools          glpi-protocol        glpi-core
  glpi-inventory      glpi-snmp            glpi-wsman
  glpi-esx            glpi-remoteinventory glpi-deploy
  glpi-collect        glpi-wakeonlan       glpi-iec61850
  glpi-httpd          glpi-toolbox         glpi-agent
  glpi-test           (test support only)
packaging/            (installer toolchains, not a crate)
```

| Crate | Area(s) | Responsibility | Internal depends on |
|---|---|---|---|
| `glpi-tools` | tools-common, tools-linux, tools-win32, tools-macos | the `Env` trait (command runner with `root`/`dump`/logger injection); canonicalisers; PCI/USB/EDID database loaders; archive extractor; per-OS collectors as `cfg(target_os)` modules | – |
| `glpi-protocol` | protocol | message layer and normalisation; inventory document builder; XML layer; HTTP client, GLPI/Fusion/OCS protocol clients, sessions and CA handling | `glpi-tools` |
| `glpi-core` | core | config, logger, storage, targets, events, the `Task` trait and registry API, the agent lifecycle and scheduling, the daemon loop (thread model), Windows service | `glpi-tools`, `glpi-protocol` |
| `glpi-inventory` | inventory-generic, inventory-linux, inventory-win32, inventory-macos, inventory-virtualization | the `Inventory` task, the module registry and all inventory modules (per-OS families as `cfg` modules) | `glpi-core` |
| `glpi-snmp` | snmp-core, snmp-mibsupport | SNMP codec (v1/v2c/v3), USM, session, device model, per-vendor MIB support, NetDiscovery and NetInventory tasks | `glpi-core`, `glpi-protocol` |
| `glpi-wsman` | esx (shared) | the WS-Management request/response stack shared by the ESX task and RemoteInventory's WinRM driver | `glpi-protocol` |
| `glpi-esx` | esx | VMware SOAP client, host field mappings, ESX task | `glpi-core`, `glpi-wsman` |
| `glpi-remoteinventory` | remoteinventory | RemoteInventory task and the SSH/WinRM remote drivers | `glpi-core`, `glpi-inventory`, `glpi-wsman` |
| `glpi-deploy` | deploy | Deploy task: datastore, P2P, actions, checks, user interaction | `glpi-core` |
| `glpi-collect` | collect | Collect task: file/registry/WMI/command collection, answers | `glpi-core` |
| `glpi-wakeonlan` | wakeonlan | WakeOnLan payload, UDP and Linux AF_PACKET senders | `glpi-core` |
| `glpi-iec61850` | iec61850 | FFI to the vendored C library `libiec61850` (built by `cc` in `build.rs`, behind the cargo feature `iec61850`); protocol and device modules | `glpi-core`, `glpi-snmp` (per `docs/port/survey-digest.md`) |
| `glpi-httpd` | http-server | the embedded HTTP/1.1 server, routing and trust model, session store, proxy/inventory/ssl/test plugins | `glpi-core`, `glpi-protocol` |
| `glpi-toolbox` | toolbox | the ToolBox web UI plugin: YAML engine, pages, results archiving, CRUD | `glpi-httpd`, `glpi-inventory`, `glpi-snmp` |
| `glpi-agent` | core (binaries); composition root | lib = composition root (task registration, agent factory from CLI options); binaries: `glpi-agent`, `glpi-inventory`, `glpi-netdiscovery`, `glpi-netinventory`, `glpi-esx`, `glpi-wakeonlan`, `glpi-remote`, `glpi-injector`, `glpi-win32-service` | everything |
| `glpi-test` | – (dev-dependency only) | resolves `legacy/resources` (workspace-relative, `GLPI_LEGACY_RESOURCES` override); the golden equivalence harness (Section 6) | – |

Dependency direction is strictly downward in that list; there are no cycles.
`glpi-agent` is the only crate that sees every task, which is how the
compile-time task registry (below) is assembled without inverting the graph.

`packaging/` holds the installer toolchains (rpm/deb/AppImage scripts, the
WiX project for MSI, the macOS pkg/DMG scripts). It is build tooling, not
Rust code, and is not part of the workspace.

### Where C++ sources live

Nowhere. There are no C++ components in this plan (Section 3), so there is
no `cpp/` directory and no `cxx` boundary. The only foreign code is
`libiec61850`, a C library (not C++), vendored under
`crates/glpi-iec61850/vendor/` and compiled by `cc` from `build.rs` behind
the `iec61850` feature; bindings are hand-written `extern "C"` blocks
(`bindgen` is allowed at build time if needed).

### Separation of per-OS code

`cfg(target_os)` modules inside shared crates, not per-OS crates:

- `glpi-tools`: `mod linux`, `mod win32`, `mod macos` leaves under one
  shared API (the `Env`-based command runner, canonicalisers);
- `glpi-inventory`: per-OS module families plus the shared generic family;
- small `cfg` blocks in `glpi-core` (pidfile vs service, `$SIG` handling),
  `glpi-protocol` (CA store) and `glpi-httpd` (platform socket options).

Rationale: the per-OS code is leaf collectors sharing one framework; the
largest per-OS area is `inventory-win32` (29 files, 5105 lines), small
enough not to justify crate multiplication. `scripts/check.sh`
cross-compiles all six target triples, which is what enforces every `cfg`
gate on every OS.

### The plug-in pattern in Rust

Perl discovers three families of plug-ins at runtime; Rust expresses each
as a compile-time registry, preserving the observable surface:

- **Tasks.** Perl globs `Task/*/Version.pm`
  (`legacy/lib/GLPI/Agent.pm:589-633`) and reads `$PROVIDER`/`$VERSION`.
  `glpi-core` defines `trait Task` plus `TaskFactory { name, provider,
  version, new }`; `glpi-agent` (composition root) assembles the factory
  list from the task crates. `--list-tasks` reproduces the legacy output
  format; `no-task`/`tasks` config keys are honoured; the task base
  (`legacy/lib/GLPI/Agent/Task.pm`, `Version.pm`) is ported into
  `glpi-core`.
- **Inventory modules.** Perl enumerates modules per task via `%INC` +
  `File::Find` (`legacy/lib/GLPI/Agent/Task.pm:40-68`). `glpi-inventory`
  holds a static registry per OS family reproducing enumeration, ordering
  and the category semantics that drive full/partial inventory. Runtime
  discovery of packager-added modules is **not** reproduced; if that is
  needed in the field, see Open question 18.
- **Logger backends and events.** Static enums. The event factory's
  priority scan over `Event/*.pm` (`legacy/lib/GLPI/Agent/Event.pm:62-95`)
  is unnecessary because Rust variants are exclusive by construction; the
  *wire* forms (the `k=v&` HTTP parameter form and the
  `TYPE,task,JSON` IPC framing) remain compatibility surface and are
  implemented as codecs.
- **httpd plugins.** A small plugin trait registered per build (proxy,
  ssl, inventory, test, toolbox), replacing the dynamic loading.

### Concurrency model

One model on all operating systems: one OS thread per task execution,
replacing both the Unix `fork` + 5-character socket-IPC child protocol
(`legacy/lib/GLPI/Agent/Daemon.pm:536-556`) and the Windows
thread-per-task (`legacy/lib/GLPI/Agent/Daemon/Win32.pm:420`). Parent/child
messages (`LEAVE`, `AGENTCACHE,task,JSON`, `TASKEVENT,task,JSON`, `RNAME`,
`ABORT`, `EFILE`; semantics at `Daemon.pm:500-556`) become messages on
`std::sync::mpsc` channels with the same effects; task cancellation is a
cooperative flag (the Unix child receives SIGINT). The daemon's 20 ms tick
that polls the embedded HTTP server (`Daemon.pm:616-625`) is preserved, so
the legacy "one accept per tick" pacing stays observable.

No async runtime: `std::thread` + `std::net`, with `mio` for the
non-blocking spots (SNMP UDP/TCP, `poll`). Rationale: the legacy behaviour
is synchronous and its pacing is observable; an async runtime would add a
heavy dependency and risk changing timing-visible behaviour for no gain.

### Windows service

Uses the `windows` crate (`Win32::System::Services`) and `windows-service`
– the named Rust path that rules out C++ for this area (Section 3).
Preserved behaviour: the 200 ms control-poll state machine for
start/stop/pause/continue
(`legacy/lib/GLPI/Agent/Daemon/Win32.pm:144-229`), the 10 s stop timeout
(L219-222), service registration/deletion used by `glpi-win32-service`
(L71-142), pause/continue killing the current task thread (L306-340), and
the self-restart via `net stop`/`net start` (L385-390).

### Test-injection seam (cross-cutting)

The legacy tests inject fixtures through `root`/`dump` parameters on
modules and on the `Tools` command runner. `glpi-tools` therefore exposes
an `Env` trait – command runner (root prefix, dump cache, logger) – that
every collector reads through, mirroring that contract
(`docs/port/survey/tools-linux.md`). This is decided up front because the
fixture-based tests are the verification oracle (Section 6) and every
inventory WP depends on it.

## 3. Language decision

| Area | Language | Reason |
|---|---|---|
| `core` | Rust | The only C++ candidate, the Win32 service-SCM calls behind `Win32::Daemon`, is covered by the named Rust crates `windows`/`windows-service` (every API in use: `CreateService`, `DeleteService`, `StartService`, `State`, `AcceptedControls`, `QueryLastMessage`, `GetLastError`, `FormatMessage`); the rest is pure logic |
| `protocol` | Rust | LWP/`IO::Socket::SSL`/`XML::LibXML` map to `reqwest`/`rustls`/`quick-xml`; no vendor SDK, COM or C++-only API |
| `http-server` | Rust | The hand-rolled HTTP/1.1 server builds on `std::net` + `mio` + `rustls`; every capability (sockets, TLS, compression, hashing) has a Rust path |
| `toolbox` | Rust | Pure HTTP page generation plus YAML/XML data manipulation; no platform API |
| `tools-common` | Rust | Command runner, canonicalisers and archive extraction are all crate-covered; the archive extractor is simpler in Rust than the shelled-out Perl version |
| `tools-linux` | Rust | `/proc`, `/sys`, `/etc` and vendor CLI parsing; the single ioctl goes through `libc`/`nix` |
| `tools-win32` | Rust | WMI, registry, Win32 APIs are all C-ABI or COM reachable from Rust via the `windows` crate; no C++-only SDK |
| `tools-macos` | Rust | `system_profiler`/`ioreg` output parsing (text/XML/plist/JSON); no Apple native API involved |
| `inventory-generic` | Rust | CLI tools, flat files, sockets; the EDID parser is implemented in-house in Rust |
| `inventory-linux` | Rust | Text parsing of `/proc`, `/sys`, `/etc` and CLI output; no platform or vendor C/C++ API |
| `inventory-win32` | Rust | WMI/registry data collection via `windows`/`winreg` + the `glpi-tools` WMI worker |
| `inventory-macos` | Rust | `system_profiler`, `ioreg`, plist, XML, JSON and SQLite files |
| `inventory-virtualization` | Rust | Process spawning plus text/JSON/XML parsing; WMI access belongs to `tools-win32` |
| `deploy` | Rust | Registry, WTS and disk-free-space calls are covered by the `windows` crate; the rest is pure logic |
| `collect` | Rust | Filesystem, hashing, regex, process spawning, JSON; the only platform surface is consumed from `tools-win32` |
| `remoteinventory` | Rust | SSH via `russh` (or `libssh2-sys`); WinRM via the shared Rust `glpi-wsman` stack |
| `snmp-core` | Rust | Binding `libsnmp` (C) is ruled out: it lacks the extended USM set (SHA-2, 3DES-EDE, AES-CFB-192/256, Cisco cusm) the deployed agent relies on, so the FFI would still need a USM rewrite at the boundary (`docs/port/survey/snmp-core.md`); a from-scratch Rust codec is the cheaper, safer path |
| `snmp-mibsupport` | Rust | 84 vendor modules of pure data manipulation over the SNMP device model |
| `esx` | Rust | VMware SOAP and WS-Management are HTTP + XML; the WsMan machinery is remote protocol, not a local C++ SDK |
| `wakeonlan` | Rust | UDP broadcast plus Linux `AF_PACKET` raw sockets via `socket2`; the legacy Windows build does not ship raw Ethernet, so no Npcap argument arises |
| `iec61850` | Rust | The vendor stack is `libiec61850`, a **C** library consumable via Rust FFI (`cc` + hand-written `extern "C"`); there is no C++-only API |
| `packaging` | Rust + build tooling | Installers are scripts and external toolchains (rpm, dpkg-deb, AppImage, WiX, productbuild); the single C++ file in the legacy tree (MSI `customaction.cpp`) is replaced by standard MSI attributes (`docs/port/survey/packaging.md`) |
| `legacy-unix` | Dropped | AIX, HP-UX, Solaris and BSD are out of scope per `AGENTS.md` |

### C++ components

None. No component of the port is written in C++.

The surveys flagged exactly one place where C++ could be argued: the
Windows service-SCM state machine in `core`
(`docs/port/survey-digest.md`, core). The named Rust alternatives are
`windows` (`Win32::System::Services`) and `windows-service`; both cover
every `Win32::Daemon` call the legacy code makes
(`legacy/lib/GLPI/Agent/Daemon/Win32.pm`), so the C++ candidate is ruled
out on its own terms. The `snmp-core` alternative of binding the C
`libsnmp` is ruled out for the USM-coverage reason above. `iec61850`
links a C (not C++) library through Rust FFI, which is within the Rust
option. Consequently the port carries no cross-compilation burden beyond
the normal Rust six-target matrix, plus the single feature-gated vendored
C build of `libiec61850` (WP-27).

## 4. Dependencies

Rust crates the port relies on, the Perl they replace, and verification
status (`unverified` = existence or maintenance not confirmed offline, per
`AGENTS.md`).

| Crate | Replaces (Perl) | Status |
|---|---|---|
| `serde`, `serde_json` | `Cpanel::JSON::XS` | known |
| `serde_yaml` (or `serde_yml`, the maintained fork) | the YAML used by ToolBox and MIB support | `serde_yml` unverified |
| `bincode` (or a hand-rolled Storable reader) | `Storable` for the `.dump` state files | Storable-format crate unverified; see Open question 1 |
| `clap` | `Getopt::Long` | known |
| `flate2` | `Compress::Zlib` | known |
| `bzip2`, `xz2`, `zip`, `tar` | shelled-out `unzip`/`bzip2`/`xz` and archive handling in `Tools::Archive` | known |
| `sha1`, `sha2`, `md5`, `hmac`, `aes`, `cbc`, `des` | `Digest::SHA` and the SNMP USM crypto (stock and extended set) | known (RustCrypto) |
| `quick-xml` | `XML::LibXML` (read + write, protocol XML, SOAP) | known |
| `roxmltree` | read-only SOAP/XML parsing (ESX) | known |
| `url` | `URI` | known |
| `ipnet` | `Net::IP` | known |
| `hex`, `base64` | hex/base64 encoding | known |
| `uuid` | `Data::UUID` | known |
| `chrono` | `DateTime` | known |
| `rand`, `getrandom` | `rand()` for nonces, sids, jitter | known; CSPRNG-vs-legacy-weak-rand is Open question 12 |
| `regex` | Perl `m//` | known; linear-time engine changes which regexes compile – Open question 9 |
| `walkdir` | `File::Find` | known |
| `which` | `File::Which` | known |
| `glob` | `File::Glob` | known |
| `filetime` | mtime handling in `Storage::modified` (`legacy/lib/GLPI/Agent/Storage.pm:121-131`) | known |
| `tempfile` | `File::Temp` | known |
| `socket2` | `IO::Socket` options (broadcast, AF_PACKET) | known |
| `mio` | `select`/`poll` (httpd pacing, SNMP) | known |
| `nix` | `POSIX`, `flock`, signals | known |
| `libc` | low-level syscalls (the tools-linux ioctl, `prctl`) | known |
| `syslog` | `Sys::Syslog` (Unix logger backend) | unverified |
| `windows` | `Win32::*`, `Win32::OLE` (WMI COM), `Win32::API`, SCM | known |
| `windows-service` | `Win32::Daemon` (service control dispatcher) | known |
| `winreg` | `Win32::TieRegistry` | known |
| `wmi` | alternative WMI layer over COM | unverified (maintenance); WP-12 spike decides `wmi` vs driving `IWbemServices` via `windows` |
| `plist` | plist/XML modes of the macOS system-profiler parsing | unverified |
| `russh` (or `libssh2-sys`) | the SSH layer of RemoteInventory | `russh` maturity for our use unverified; WP-22 spike |
| `reqwest` (blocking) | `LWP::UserAgent` (including the retry semantics of `HTTP::Client`) | known; `danger_accept_invalid_certs` hostname behaviour is Open question (esx) |
| `rustls`, `rustls-pemfile` | `IO::Socket::SSL` | known |
| `webpki-roots` | `Mozilla::CA` | known |
| `rustls-platform-verifier` | platform trust store (Windows SchRoot, macOS keychain) | unverified; default is `webpki-roots` for legacy parity – Open question 4 |
| `cc` (build-only) | – | known; builds vendored `libiec61850` |
| `bindgen` (build-only, optional) | – | known |
| `anyhow`, `thiserror` | `die`/`eval` idioms | known |
| `once_cell` | package globals (e.g. the shared logger config, `legacy/lib/GLPI/Agent/Logger.pm:19-37`) | known |

C libraries and external tools:

| Library / tool | Role | Status |
|---|---|---|
| `libiec61850` 1.6.1 (C, vendored, feature-gated) | the IEC 61850 stack (`docs/port/survey/iec61850.md`) | buildability on Windows x86_64 and aarch64 unverified – Open question 11 |
| WiX (external build tool) | Windows MSI authoring (replaces the legacy MSI pipeline incl. `customaction.cpp`) | version to be pinned in WP-29 – Open question 13 |
| rpm / dpkg-deb / AppImage tooling (external) | Linux installers | known |
| `pkgbuild` / `productbuild` (external, macOS) | macOS pkg/DMG; the legacy munkipkg fork pin is Open question 14 | known |

The Perl toolchain is **not** a runtime dependency; it is used only by
`scripts/legacy-agent.sh` / `scripts/legacy-test.sh` as the equivalence
oracle during the port.

## 5. Work packages

Twenty-nine work packages, in execution order. Foundations first
(WP-01…07), then one thin end-to-end slice (WP-08), then breadth. Each
package names the legacy tests that become its acceptance criteria; the
full per-area test lists are in `docs/port/inventory/<area>.md`, and the
fixture trees it runs against are the `legacy/resources/…` directories
listed in `docs/port/legacy-inventory.md`. Perl-only meta tests
(`t/05pod-coverage.t`, `t/06pod-listed-categories.t`, `t/08changelog.t`)
check the Perl tree's POD and changelog and are not ported (Open question
8); `scripts/check.sh`'s rustdoc/clippy steps are their Rust equivalent.

### Foundations

**WP-01 — Workspace skeleton and the equivalence harness.**
Language: Rust. Creates the Cargo workspace (Section 2 layout), the
`glpi-test` harness crate, and CI wiring for `scripts/check.sh`.
`glpi-test` resolves `legacy/resources` in place (workspace-relative,
`GLPI_LEGACY_RESOURCES` override) and wraps `scripts/legacy-agent.sh` and
`scripts/legacy-test.sh` so any WP can run a Perl golden run and diff its
output against the Rust binary's. Perl sources replaced: none. Depends on:
–. Acceptance: `scripts/check.sh` passes on the empty workspace; the
harness produces a stored golden from
`scripts/legacy-agent.sh --local <tmp> --json` on the dev host.

**WP-02 — `glpi-tools`: the command runner and data layer.**
Language: Rust. Area: `tools-common` (`legacy/lib/GLPI/Tools.pm` and
`Tools/*`). Builds the `Env` trait (command runner with `root`/`dump`/
logger injection — the test seam every later collector uses), the
canonicalisers and PCI/USB/EDID database loaders, the smart-object
registry, and the in-process archive extractor replacing the shelled-out
Perl `Tools::Archive`. Digest sub-steps in order: runner + remote trait,
canonicalisers + database loaders, smart objects + registries, archive
extractor, misc helpers. Perl sources replaced: the whole `tools-common`
area. Depends on: WP-01. Acceptance: ported tests for `t/agent/tools.t`,
`t/agent/tools/archive.t`, `t/agent/tools/generic.t`,
`t/agent/tools/license.t`, `t/agent/tools/storages/hp.t`,
`t/agent/tools/usb.t` (fixtures `legacy/resources/archive`, 5 files);
the `dump` cache demonstrably serves fixture data through the `root`
prefix, as the Perl `dump` parameter does.

**WP-03 — `glpi-core`: configuration and logging.**
Language: Rust. Area: `core` (config/logger subset;
`legacy/lib/GLPI/Agent/Config.pm`, `legacy/lib/GLPI/Agent/Logger.pm` and
`Logger/*`). Ports the `agent.cfg` key table and normalisation
(`Config.pm:15-70`, `_checkContent` L323-400) including the Windows
registry backend (via `winreg`), and the logger with its Unix backends
(file, stdout, syslog); the Windows syslog backend is dropped (Open
question 3). Perl sources replaced: those modules. Depends on: WP-02.
Acceptance: `t/agent/config.t` against all 20 fixtures in
`legacy/resources/config`, and `t/agent/logger.t`; a hand-written
`agent.cfg` run through Perl and Rust yields identical normalised key
sets.

**WP-04 — `glpi-core`: storage, targets, events, task base.**
Language: Rust. Area: `core` (state/scheduling subset;
`legacy/lib/GLPI/Agent/Storage.pm`, `Target.pm` + `Target/*`,
`Event.pm` + `Event/*`, `Task.pm` + `Version.pm`). Ports the storage
with its persistence (the `.dump` question is Open question 1), target
types and scheduling fields, the event enum with its `k=v&` wire codecs,
and the `Task` trait + `TaskFactory` registry API. Perl sources replaced:
those modules. Depends on: WP-03. Acceptance: `t/agent/storage.t`,
`t/agent/target.t`, `t/agent/event.t`; `nextRunDate` arithmetic and
event priority selection reproduce the Perl outputs byte-for-byte on the
fixtures.

**WP-05 — `glpi-protocol`: the message and transport layer.**
Language: Rust. Area: `protocol`
(`legacy/lib/GLPI/Agent/HTTP/*`, `GLPI/Agent/XML/*`, the OCS/GLPI/Fusion
client family). Ports the JSON message layer and normalisation rules,
the inventory document builder (sorted-key XML), the XML layer, the HTTP
client with the LWP retry semantics (read-timeout retry, the 12× pending
poll), the OCS GLPI/Fusion protocol clients, contact/prolog, sessions,
and CA handling. Perl sources replaced: the whole `protocol` area.
Depends on: WP-02. Acceptance: the eleven client tests
`legacy/t/agent/http/client/{connection,instanciation,ssl,fusion/response,ocs/{compression,response},glpi/protocol/{contact,inventory,message}}.t`
plus `t/agent/inventory.t`, `t/agent/xml/netinventory.t`,
`t/agent/xml/query/inventory.t` (fixtures `legacy/resources/ssl` – 17
files, `legacy/resources/xml`, `legacy/resources/messages`); the sorted-key
XML golden for a sample inventory matches the Perl output exactly.

**WP-06 — `glpi-core`: agent lifecycle and the daemon loop.**
Language: Rust. Area: `core` (lifecycle subset;
`legacy/lib/GLPI/Agent.pm`, `Daemon.pm`, `lib/setup.pm`). Ports the
agent factory, the compile-time task-registry wiring, the scheduler, the
20 ms daemon tick (single accept per tick, `Daemon.pm:616-625`), and the
thread-per-task model that replaces both the Unix fork + 5-character
socket IPC (`Daemon.pm:536-556`) and the Windows threads + SCM loop. The
child-message set (`LEAVE`, `AGENTCACHE,…`, `TASKEVENT,…`, `RNAME`,
`ABORT`, `EFILE`; semantics `Daemon.pm:500-556`) becomes
`std::sync::mpsc` messages with the same effects. Perl sources replaced:
those modules. Depends on: WP-04, WP-05. Acceptance: `t/agent/agent.t`,
`t/agent/daemon.t` (which requires the in-process
`service => 1, no-httpd => 1` daemon construct), `t/apps/agent.t`.

**WP-07 — Windows service integration.**
Language: Rust (`windows`, `windows-service`). Area: `core` (Windows
subset; `legacy/lib/GLPI/Agent/Daemon/Win32.pm`, `bin/glpi-win32-service`).
Ports the 200 ms control-poll state machine (Win32.pm:13,156,223,300),
the 10 s stop timeout (L219-222), pause/continue task-thread handling
(L306-340), self-restart via `net stop`/`net start` (L385-390), and
service register/delete for `glpi-win32-service` (L71-142). Perl sources
replaced: `Daemon/Win32.pm` and that binary's logic. Depends on: WP-06.
Acceptance: cross-compiles for `x86_64-pc-windows-msvc`; the service
name constant is `glpi-agent` (Win32.pm:27); on a Windows host (Open
question 15) install/run/pause/continue/remove all work, and the control
state machine steps with the legacy 200 ms cadence.

### The thin end-to-end slice

**WP-08 — Minimal local inventory, one OS.**
Language: Rust. Areas: `core` + `protocol` + `inventory-generic`
(framework subset). Builds the `Inventory` task skeleton, the module
registry (compile-time, Section 2), just enough generic modules to make
a small inventory, the `--local <dir> --json` path, and the
`glpi-agent` + `glpi-inventory` binaries' local-inventory surface. This
is the first time the whole stack runs end to end: config → scheduler →
task thread → inventory modules (via the `Env` fixture seam) → document
builder → JSON file on disk. Perl sources replaced: `Task/Inventory.pm`
framework subset, the chosen generic modules, the relevant `bin`
dispatch. Depends on: WP-02, WP-05, WP-06. Acceptance: on the dev host,
the Rust `glpi-agent --local <tmp> --json` output for the chosen module
set is byte-equivalent (after the documented key-order normalisation) to
`scripts/legacy-agent.sh --local <tmp> --json` for the same run; a
smoke subset of the `t/tasks/inventory/generic/…` tests named in
`docs/port/inventory/inventory-generic.md` passes against
`legacy/resources/generic` fixtures.

### Breadth — inventory

**WP-09 — `inventory-generic` complete.**
Language: Rust. Area: `inventory-generic` (the remaining generic module
families: Dmidecode/IPMI, Databases, Screen/EDID/Vmsystem, and the rest).
Perl sources replaced: the remainder of the generic module tree.
Depends on: WP-08. Acceptance: all 37 tests listed in
`docs/port/inventory/inventory-generic.md` (including
`t/apps/inventory.t`) against `legacy/resources/generic` (473 files).

**WP-10 — `tools-linux` + `inventory-linux`.**
Language: Rust. Areas: both. Ports the Linux DataSource/device
discovery, network-interface collection, `Unix.pm` functions, and the
full Linux module family (system facts, networks, storages/drives,
peripherals/software, LVM, ARM boards, the antivirus vendor modules).
Perl sources replaced: the two areas' module trees. Depends on: WP-09.
Acceptance: `t/agent/tools/linux.t`, `t/agent/tools/unix.t`,
`t/tasks/inventory/linux/multipath.t`, and all 27 tests listed in
`docs/port/inventory/inventory-linux.md`, against
`legacy/resources/linux` (174 files) and `legacy/resources/lvm` (10).

**WP-11 — `tools-macos`.**
Language: Rust. Area: `tools-macos`. Ports the `system_profiler`
text/xml/plist modes, the `ioreg` parser, the JSON mode and date
helpers, and the process-spawning parameter contract. Perl sources
replaced: the `Tools/MacOS` family. Depends on: WP-09. Acceptance:
`t/agent/tools/macos.t` (the one test naming this area; see
`docs/port/inventory/tools-macos.md`), run on a macOS host; `plist`
crate verification (Open question 6).

**WP-12 — `tools-win32`: WMI, registry and Win32.**
Language: Rust. Area: `tools-win32`. Ports the WMI/OLE worker (the first
real use of the `windows` crate's COM surface), registry/process/command
execution, network-adapter enumeration, the key store and certificate
management, and the small families (WTS, users, Bluetooth, time zone,
constants). **Spike first**: decide `wmi` crate versus driving
`IWbemServices` directly through `windows` (Section 4); the outcome and
its rationale are recorded in `docs/port/progress.md`. Perl sources
replaced: the `Tools/Win32` family. Depends on: WP-09. Acceptance:
`t/agent/tools/win32.t`, `t/agent/tools/win32/bluetooth.t` (the two tests
naming this area) where fixture-runnable, cross-compiles for
`x86_64-pc-windows-msvc`, and on a Windows host (Open question 15) the
WMI worker returns real `Win32_OperatingSystem` data in the canonical
shape the Perl `Tools::Win32` worker produces.

**WP-13 — `inventory-win32`.**
Language: Rust. Area: `inventory-win32` (29 files, 5105 lines). Ports the
Windows module families (hardware & system, storage & drives, software &
licenses, network & peripherals, users/processes/config) on top of
WP-12's workers. Perl sources replaced: the `Task/Inventory/Windows`
tree. Depends on: WP-12. Acceptance: all 16 tests listed in
`docs/port/inventory/inventory-win32.md` (e.g.
`t/tasks/inventory/windows/{bios,controllers,cpu,drives,firewall,license,memory,networks,printers,registry,softwares,sounds}.t`)
against `legacy/resources/win32` (170 files).

**WP-14 — `inventory-macos`.**
Language: Rust. Area: `inventory-macos`. Ports the macOS module family
(hardware/system, network/storage, antivirus vendors, licenses/firewall)
on top of WP-11's parsers. Perl sources replaced: the
`Task/Inventory/MacOS` tree. Depends on: WP-11, WP-09. Acceptance: all
17 tests listed in `docs/port/inventory/inventory-macos.md` (e.g.
`t/tasks/inventory/macos/{os,cpu,memory,networks,batteries,hostname,psu,antivirus,firewall}.t`)
against `legacy/resources/macos` (97 files).

**WP-15 — `inventory-virtualization`.**
Language: Rust. Area: `inventory-virtualization`. Ports the shared types
and ordering hooks, then the backend families: Linux/cross-platform
(`libvirt`, `lxc`, `jails`, `qemu`, `xen`, `docker`, `parallels`,
`virtualbox`, `virtuozzo`, `hyperv`, `xencitrixserver`) with the
Windows backends on WP-12's WMI worker and the macOS backend on WP-11.
Perl sources replaced: the `Task/Inventory/Virtualization` tree. Depends
on: WP-09 (plus WP-11/WP-12 for the non-Linux backends). Acceptance: all
11 tests in `docs/port/inventory/inventory-virtualization.md`
(`t/tasks/inventory/virtualization/*.t`) against
`legacy/resources/virtualization` (53 files) and
`legacy/resources/containers` (2).

### Breadth — embedded server and network

**WP-16 — `glpi-httpd`: the embedded HTTP server.**
Language: Rust. Area: `http-server`. Ports the hand-rolled HTTP/1.1
server (routing, the trust model, sessions, compression), the plugin
framework (Section 2), and the proxy, inventory, ssl and test plugins —
the toolbox plugin lands later in WP-26. `mio` carries the non-blocking
socket handling; `rustls` the TLS. Perl sources replaced: the
`GLPI/Agent/HTTP/Server` tree. Depends on: WP-06 (it is embedded in the
daemon tick). Acceptance: `t/agent/http/server.t`,
`t/agent/http/server/proxy.t`, `t/agent/http/server/cors-headers.t`; the
one-accept-per-tick pacing is observable as in the Perl server; the
embedded interface answers the same routes with the same status codes
and headers on a live host.

**WP-17 — `glpi-snmp`: codec, USM, session, device model.**
Language: Rust. Area: `snmp-core` (first half). Ports the from-scratch
SNMP v1/v2c/v3 codec (no `libsnmp` binding — Section 3), the USM layer
including the extended crypto set, the session and retry engine, the
device model with hardware mapping and vendor hooks, and the network
canonicalisers/IP math. Perl sources replaced: the SNMP codec/session/
device modules. Depends on: WP-02. Acceptance: `t/agent/snmp/mock.t`,
`t/agent/snmp/hardware.t`, `t/agent/snmp/live.t`,
`t/agent/tools/network.t`, `t/03var.t`; USM vectors (stock plus the
extended set: SHA-2, 3DES-EDE, AES-CFB-192/256, Cisco cusm — see Open
question 16) round-trip against the Perl codec on the
`legacy/resources/walks` fixtures.

**WP-18 — `glpi-snmp`: NetDiscovery and NetInventory tasks.**
Language: Rust. Area: `snmp-core` (task half). Ports the discovery walk
engine, the net-inventory document assembly, and the two task
entry points with their CLI. Perl sources replaced: the NetDiscovery /
NetInventory task modules and their `bin` dispatch. Depends on: WP-17,
WP-04. Acceptance: `t/apps/netdiscovery.t`, `t/apps/netinventory.t`,
`t/tasks/netdiscovery.t`, `t/tasks/netinventory.t`; a mocked SNMP walk
produces a net-inventory document byte-equivalent to the Perl agent's
for the same walk data.

**WP-19 — `glpi-snmp`: the MIB vendor support.**
Language: Rust. Area: `snmp-mibsupport`. Ports the shared vendor trait
and dispatch table, then the 84 vendor modules in descending size order
(tested vendors first: eltex, force10s, raritan, rnx, ubnt). Perl
sources replaced: the `GLPI/Agent/NetInventory/MIB` tree. Depends on:
WP-17. Acceptance: `t/tasks/netinventory/mibsupport/{eltex,force10s,raritan,rnx,ubnt}.t`
against `legacy/resources/walks` (11 files); every ported vendor
module's OID-to-field mapping is unit-tested from the walk fixtures.

**WP-20 — `glpi-wsman`: the shared WS-Management stack.**
Language: Rust. Areas: `esx` (shared machinery) + `remoteinventory`
(shared WinRM). Ports the WS-Management request/response stack
(authentication, envelopes, pull/push channel handling) once, over
`glpi-protocol`'s HTTP client. Perl sources replaced: the shared
WsMan/WinRM machinery in the Perl tree. Depends on: WP-05. Acceptance:
no test names this machinery directly (it is exercised by WP-21/WP-22);
acceptance is that both consumers build on it and its request encoding
matches the Perl encoder's output on the ESX fixtures.

**WP-21 — `glpi-esx`: the ESX/VMware task.**
Language: Rust. Area: `esx`. Ports the VMware SOAP client, the host
field mappings, the ESX task, and the `glpi-esx` CLI. Perl sources
replaced: the ESX task tree. Depends on: WP-20, WP-04. Acceptance:
`t/agent/soap.t`, `t/apps/esx.t` against `legacy/resources/esx` (11
files); the certificate/hostname handling decision (Open question 7) is
applied here.

**WP-22 — `glpi-remoteinventory`: remote inventory.**
Language: Rust. Area: `remoteinventory`. Ports the task orchestration
and worker pool, the remote base class and store, the SSH remote
implementation, the WinRM remote implementation (on WP-20), and the
`glpi-remote` CLI. **Spike first**: `russh` versus `libssh2-sys`
(Section 4); outcome recorded in `docs/port/progress.md`. Perl sources
replaced: the RemoteInventory tree and `bin/glpi-remote`. Depends on:
WP-20, WP-09 (it drives the same inventory modules remotely). Acceptance:
`t/tasks/remoteinventory.t`; a fixture-driven remote session produces the
same remote-inventory document the Perl agent produces.

### Breadth — remaining tasks

**WP-23 — `glpi-deploy`.**
Language: Rust. Area: `deploy`. Ports the datastore and file parts, P2P
peer discovery and scan, the job state machine and actions, the check
processor, and user interaction/WTS (Windows interaction on WP-12). Perl
sources replaced: the Deploy task tree. Depends on: WP-06, WP-12
(Windows-only interaction paths). Acceptance: all 6 tests in
`docs/port/inventory/deploy.md` (`t/tasks/deploy/{actionprocessor,checkprocessor,diskfree,file,p2p,validate}.t`).

**WP-24 — `glpi-collect`.**
Language: Rust. Area: `collect`. Ports task orchestration and result
submission, file collection with filters and regex, registry/WMI
collection (via WP-12), osquery execution, and answer validation with
the spec system. Perl sources replaced: the Collect task tree. Depends
on: WP-06, WP-12 (registry/WMI paths). Acceptance: `t/agent/task.t`
(the test naming this area per `docs/port/inventory/collect.md`);
a fixture-driven collect run returns answers in the Perl wire form.

**WP-25 — `glpi-wakeonlan`.**
Language: Rust. Area: `wakeonlan`. Ports the WOL payload builder, the
UDP broadcast sender, and the Linux `AF_PACKET` raw-ethernet sender
(via `socket2`); the Windows raw path does not exist in the legacy
agent, so none is added. Perl sources replaced: the WakeOnLan tree and
`bin/glpi-wakeonlan`. Depends on: WP-04. Acceptance:
`t/apps/wakeonlan.t`, `t/tasks/wakeonlan.t`; on a Linux host a raw frame
is captured and its bytes match the Perl sender's for the same MAC.

**WP-26 — `glpi-toolbox`: the ToolBox web UI plugin.**
Language: Rust. Area: `toolbox`. Ports the base plugin and YAML engine,
the inventory page, the results page and archiving, the CRUD pages, and
the templates and assets — as an httpd plugin registered at build time.
Perl sources replaced: the ToolBox plugin tree. Depends on: WP-16,
WP-09 (inventory page), WP-19 (network pages). Acceptance: no test names
this area (see `docs/port/inventory/toolbox.md`); the equivalence harness
goldens each page's rendered output (YAML results archive format
included) against the Perl plugin on a live embedded server, and the
page inventory/CRUD round-trips match.

**WP-27 — `glpi-iec61850`: the IEC 61850 stack.**
Language: Rust + vendored C (`libiec61850`, not C++). Area: `iec61850`.
Vendors `libiec61850` 1.6.1 under `crates/glpi-iec61850/vendor/`,
builds it with `cc` from `build.rs` behind the cargo feature
`iec61850`, and writes the `extern "C"` bindings (hand-written;
`bindgen` allowed at build time). Then ports the protocol module
(connect, scan, dump/load) and the device module (scan mapping,
inventory construction). Perl sources replaced: the IEC 61850 tree.
Depends on: WP-04. Acceptance: the feature builds on the target triples
where `libiec61850` compiles (Open question 11 decides the fallback per
triple); dump-file-based behaviour-equivalence tests compare scan/dump
output against the Perl agent's on the same device data.

**WP-28 — `glpi-agent`: binaries and CLI compatibility.**
Language: Rust. Area: `core` (entry points). Completes all nine
binaries (`glpi-agent`, `glpi-inventory`, `glpi-netdiscovery`,
`glpi-netinventory`, `glpi-esx`, `glpi-wakeonlan`, `glpi-remote`,
`glpi-injector`, `glpi-win32-service`) against the full legacy CLI
surface (e.g. the ~60 options of `glpi-agent`,
`legacy/bin/glpi-agent:21-92`), the `--list-tasks` output format,
daemon start/stop/restart flows, and the `glpi-injector` local/remote
injection. Perl sources replaced: the `bin` dispatch layers. Depends on:
WP-08…27 as each task lands. Acceptance: `t/apps/agent.t`,
`t/apps/inventory.t`, `t/apps/netdiscovery.t`, `t/apps/netinventory.t`,
`t/apps/esx.t`, `t/apps/wakeonlan.t` all green; every documented
`--help` option is accepted by the Rust binary with the same defaults;
`--list-tasks` output matches the Perl listing.

**WP-29 — `packaging`: installers for the five targets.**
Language: Rust + build tooling (no Rust crate). Area: `packaging`. Ports
the Linux self-installer and rpm/deb/AppImage tooling, the Windows MSI
pipeline (WiX; the legacy `customaction.cpp` is replaced by standard MSI
attributes — `docs/port/survey/packaging.md`), the macOS pkg/DMG
scripts, and the `glpi-injector` packaging hooks. Perl sources replaced:
the packaging script trees. Depends on: WP-28. Acceptance: each
installer builds on its host and installs an agent that passes
`t/apps/agent.t` post-install; the WiX version is pinned (Open question
13) and the macOS munkipkg pin decided (Open question 14); the installed
service name on Windows is still `glpi-agent`.

## 6. Verification

Three layers, all reusing the Perl side as the oracle:

1. **Ported tests, fixtures in place.** Each WP ports its acceptance
   tests from `legacy/t` to Rust test files in the owning crate, reading
   the same fixture trees (`legacy/resources/…`) in place through
   `glpi-test` (never copied, never edited). The Perl `root`/`dump`
   injection contract becomes the `Env` trait (WP-02), so a fixture-driven
   Perl test translates directly: same inputs, same expected document.
   Fixture-based tests run on any host; host-bound tests (live daemon,
   Windows service, raw sockets, `system_profiler`) run on the matching
   OS (Open question 15 covers the host matrix).
2. **Golden equivalence runs.** For the observable wire surfaces the
   harness (WP-01) runs both agents with identical arguments and targets
   and diffs: `--local … --json` inventory output (WP-08 gate),
   net-inventory documents (WP-18), embedded-HTTP routes and pages
   (WP-16, WP-26), SNMP walk documents (WP-17/19), and the `--help` /
   `--list-tasks` CLI text (WP-28). Diffs are reported honestly, with the
   full output, before a WP is closed (`AGENTS.md` rule).
3. **`scripts/check.sh`.** fmt, clippy, the whole Rust test suite, and
   cross-compilation of all six target triples must pass before a work
   package is called done; `scripts/check.sh quick` (host only) is the
   inner development loop. No C++ exists in the tree, so the cross-
   compile burden is the plain Rust matrix plus the feature-gated
   `libiec61850` C build where enabled (WP-27).

The Perl tests in `legacy/t` remain runnable throughout via
`scripts/legacy-test.sh` as the reference oracle; they are the
definition of expected behaviour per the compatibility contract
(Section 1).

## 7. Risks

1. **Normalisation drift.** The protocol's normalisation order and the
   sorted-key XML are observable wire format; a silent reordering breaks
   the GLPI server. Mitigation: golden XML diff in WP-05, byte-equivalent
   document tests in WPs 08/18/22.
2. **LWP retry semantics.** The read-timeout retry plus 12× pending
   polling is timing-visible to the server. Mitigation: ported client
   tests (WP-05) with a mocked socket clock; equivalence run against a
   scripted server.
3. **Storable `.dump` state (Open question 1).** Field agents carry
   agent identity and per-target `nextRunDate` in Perl Storable
   binaries; a format change is a one-time migration, and a mixed-version
   rollback would strand state. Mitigation: decide migration policy
   before WP-04 ships.
4. **WMI surface breadth (WP-12 spike).** If the `wmi` crate is unmaintained
   or short of classes, the fallback is raw `IWbemServices` via
   `windows` — more code, but still Rust. Either way there is no C++
   fallback, which is the point of the spike.
5. **SNMP USM crypto set.** The extended set (SHA-2, 3DES-EDE,
   AES-CFB-192/256, Cisco cusm) is a from-scratch crypto surface.
   Mitigation: round-trip tests against the Perl codec (WP-17) and the
   Open question 16 check on whether the extended set is really used in
   the field.
6. **SSH crate maturity (WP-22 spike).** `russh` may be shorter than
   needed; the fallback `libssh2-sys` is a C library through Rust FFI —
   it adds a build dependency but not a C++ component.
7. **`libiec61850` portability.** A single C library, feature-gated; if
   it fails on a triple (e.g. Windows) the feature is dropped there and
   recorded, not papered over (Open question 11).
8. **Regex engine change.** Rust's `regex` is linear-time; legacy
   patterns that rely on backtracking semantics behave differently.
   Mitigation: audit the ported patterns in each WP; Open question 9
   confirms the boundary.
9. **Process-model observability.** The Unix fork-per-task becomes a
   thread: `ps` no longer shows a child per running task, and the
   5-character socket IPC becomes in-process channels. The wire and
   state effects are preserved; the process-table view is not (Open
   question 10).
10. **Embedded-server pacing.** Preserving one accept per 20 ms tick
    (Open question 17) trades throughput for parity; if it is dropped,
    a busy server's accept behaviour changes observably.
11. **Windows/macOS-only acceptance.** Service, WTS, WMI and
    `system_profiler` paths cannot be fully verified without those hosts
    (Open question 15); until then they are cross-compile + fixture
    coverage only.

## 8. Open questions for the human

1. **Storable `.dump` state** (`legacy/lib/GLPI/Agent/Storage.pm:101`):
   which serialisation do we adopt (e.g. `bincode`, or a hand-rolled
   Storable-compatible reader), and do we accept a one-time migration of
   existing `<vardir>/*.dump` files (agent identity, per-target
   `nextRunDate`)? Related: keep the mtime-based `modified` check
   (`Storage.pm:121-131`) or an embedded counter? Crate existence is
   unconfirmed offline.
2. **Process rename**: confirm dropping the `$0` rewrite that paints task
   status into `ps` (`legacy/lib/GLPI/Agent.pm:566-581`).
3. **Syslog on Windows**: confirm dropping the syslog logger backend on
   Windows (it is effectively Unix-only).
4. **Certificate trust**: default to `webpki-roots` everywhere for
   legacy parity, or use the platform store (Windows SchRoot, macOS
   keychain) via `rustls-platform-verifier` (unverified offline)? Per
   target or global?
5. **YAML crate**: `serde_yaml` versus the maintained fork `serde_yml`
   (unverified offline). Needed by ToolBox and MIB support.
6. **Unverified crates**: please confirm existence/maintenance of
   `syslog`, `plist`, `wmi`, `russh` (and `rustls-platform-verifier`,
   `serde_yml`) — none could be confirmed without web access.
7. **ESX certificates**: the legacy SOAP client's invalid-cert /
   hostname-verification behaviour for self-signed ESX hosts — what is
   the acceptable `reqwest`/`rustls` mapping (accept-invalid with
   pinned fingerprint, per-target toggle, or keep the legacy laxity)?
8. **Perl meta tests**: confirm that `t/05pod-coverage.t`,
   `t/06pod-listed-categories.t` and `t/08changelog.t` are not ported
   (they check the Perl tree's POD/changelog; the Rust equivalents are
   the `check.sh` doc/clippy steps).
9. **Regex semantics**: confirm the linear-time Rust `regex` engine is
   acceptable, and acknowledge that any legacy pattern relying on
   backtracking must be rewritten (per-WP audit, Section 7 risk 8).
10. **Process-table view**: confirm it is acceptable that running tasks
    are threads, not forked child processes, in `ps`/task managers
    (state and wire behaviour are preserved, the visible process tree
    is not).
11. **`libiec61850` on all triples**: if it does not build on a target
    (most likely Windows x86_64), confirm dropping the `iec61850`
    feature there rather than porting the stack.
12. **Randomness**: legacy uses `rand()` for nonces, sids and jitter;
    the port would use a CSPRNG (`rand`/`getrandom`). Confirm this
    upgrade is acceptable (values change; protocols do not observe
    them).
13. **WiX version** for the Windows MSI pipeline (WP-29): which
    version to pin?
14. **macOS packaging**: confirm the legacy munkipkg fork pin, or
    replace it with stock `pkgbuild`/`productbuild`.
15. **Host matrix**: which Windows and macOS hosts are available for
    host-bound acceptance (service install, WTS/WMI live runs, raw
    sockets)? Fixture coverage is the floor, live runs the bar.
16. **SNMP USM scope**: is the extended USM crypto set (SHA-2,
    3DES-EDE, AES-CFB-192/256, Cisco cusm) actually used in the field?
    If not, WP-17 can ship the stock set first and the extended set
    follows.
17. **Server pacing**: confirm keeping the legacy one-accept-per-20 ms
    tick (parity) rather than a faster Rust listener (risk 10).
18. **Inventory module discovery**: is the compile-time module registry
    sufficient, or must packager-added modules remain discoverable at
    runtime (the Perl `%INC` + `File::Find` enumeration)?
