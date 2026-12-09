# Survey: inventory-virtualization – hypervisor and container discovery

Status: done

From `docs/port/inventory/inventory-virtualization.md`: 20 backend modules under
`legacy/lib/GLPI/Agent/Task/Inventory/Virtualization/` plus a category stub
(2 674 lines), 11 tests under `legacy/t/tasks/inventory/virtualization/`,
fixtures under `legacy/resources/virtualization/` and
`legacy/resources/containers/docker/`. The only non-core CPAN dependency in the
area is `Cpanel::JSON::XS` (Docker).

## Purpose

Discover the virtual machines and containers on the host and add one entry per
machine to the `VIRTUALMACHINES` section via
`$inventory->addEntry(section => 'VIRTUALMACHINES', entry => {...})`. Every
backend parents `GLPI::Agent::Task::Inventory::Module` directly, probes for its
tooling in `isEnabled()`, and in `doInventory(%params)` parses command output,
WMI or registry data into a flat hash. The package
`GLPI::Agent::Task::Inventory::Virtualization`
(`legacy/lib/GLPI/Agent/Task/Inventory/Virtualization.pm:1-17`) is only a
category stub (`category => "virtualmachine"`, always enabled, empty
`doInventory`); no module uses it as parent.

Shared entry keys: `NAME`, `UUID`, `VCPU`, `MEMORY`, `STATUS`, `SUBSYSTEM`,
`VMTYPE`, `SERIAL`, `MAC`, `IMAGE`, `COMMENT`, `OWNER`, `VMID`. HyperV adds the
GLPI-version-gated extended keys `NETWORKS`, `DRIVES`, `IPADDRESS`,
`OPERATINGSYSTEM`. STATUS values come from
`legacy/lib/GLPI/Agent/Tools/Virtualization.pm:9-16`: `running`, `blocked`,
`idle`, `paused`, `shutdown`, `crashed`, `dying`, `off`. `getVirtualUUID`
(`:24-34`) is `sha1_hex($machineid . $name)`.

## Modules

### Qemu (KVM) – `Qemu.pm`, Linux/Windows

- Windows: enabled if a `Win32_Process` named `qemu-system-*` exists via
  `getWMIObjects` (`:16-23`); otherwise dedup `return if canRun('virsh')`
  (`:26`), then `canRun('qemu') || canRun('kvm') || canRun('qemu-kvm')`
  (`:28-31`).
- Parses each process's `CMD` (from `Tools::Unix::getProcesses`, `:115`) by
  splitting on ` -` (`:40`); skips `qemu-ga` (`:122`). Options: `-m` memory via
  `getCanonicalSize`, defaulting to 128 when all-zeros (`:52-57,87-89`);
  `-smp cores/threads/sockets` multiplied into the VCPU count (`:62-73`);
  `uuid` (`:58-59`) or smbios `uuid=`/`serial=` (`:78-82`); binary name becomes
  `VMTYPE` kvm/qemu (`:44,61`).
- Entry always `STATUS_RUNNING` (`:134-140`).
- The `CMD`-splitting parser is fragile (embedded spaces, quoted values) but
  fixture tests pin the exact behaviour.

### Libvirt (KVM/LXC via virsh) – `Libvirt.pm`, Linux

- `isEnabled` = `canRun('virsh')` (`:13-15`). `virsh --readonly list --all`
  (`:44`), then `virsh --readonly dumpxml <name>` per domain (`:50`) parsed by
  `GLPI::Agent::XML->dump_as_hash` (`:116`).
- Memory from `currentMemory`, kB→MB by stripping three trailing zeros when the
  value ends in `\d{3}` (`:127-131`); UUID (`:124`); `VMTYPE` from the
  `<domain>` `-type` attribute (`:125`). The pass is repeated with `-c lxc:///`
  for libvirt-LXC guests (`:29-33`). `--readonly` is load-bearing: the agent
  must not perturb the hypervisor.

### Lxc – `Lxc.pm`, Linux

- `isEnabled` = `canRun('lxc-ls') || canRun('pct')` (`:16-18`); list via
  `pct list` or `lxc-ls -1` (`:135`); older LXC detected with
  `lxc-ls --version` (`:141`); state parsed per container
  (`:38`, default `STATUS_OFF` `:44`).
- Per container: `lxc-info -n '<ctid>' -c lxc.cgroup.memory.limit_in_bytes -c lxc.cgroup2.memory.max -c lxc.cgroup.cpuset.cpus -c lxc.cgroup2.cpuset.cpus`
  (`:76`); MAC = any value matching `$mac_address_pattern` from
  `Tools::Network` (`:102`); VCPU from cpuset (`:115-118`) with fallback
  `Tools::Linux::getCPUsFromProc` (`:189`).
- Identity: `lxc-attach -n '<ctid>' -- /bin/cat /etc/machine-id` and
  `/etc/hostname` (`:196-201`), falling back to reading the rootfs directly
  (`:213-219`); UUID = `getVirtualUUID($machineid, $hostname)` (`:225`).

### Lxd – `Lxd.pm`, Linux

- `isEnabled` = `canRun('/snap/bin/lxd') && canRun('lxc')` – the snap path is
  checked deliberately because Ubuntu ships `lxc`/`lxd` as wrapper scripts
  (`:11-15`).
- `lxc list` table (`:23-34`); state map Running/FROZEN/Stopped →
  RUNNING/PAUSED/OFF (`:52-54`); `limits.memory` via `getCanonicalSize`
  (`:80-81`), `limits.cpu` (`:82-83`); per container `lxc info` (`:119`),
  `lxc config show` (`:124`), and `lxc file pull <name> /etc/machine-id -`
  (`:129`); UUID = `getVirtualUUID($machineid, $name)` (`:139`).

### Xen – `Xen.pm`, Linux

- `$runMeIfTheseChecksFailed = [Libvirt, XenCitrixServer]` (`:11-14`): runs
  only when both fail, i.e. Xen is the fallback when virsh/xe are absent.
- `isEnabled` = `canRun('xm') || canRun('xl')` (`:16-18`); `xm list` with
  fallback to `xl list` (`:27-38`). Status letters r/b/p/s/c/d map to the
  Tools::Virtualization constants; UUID comes from the extended
  `xm list -l` / `xl list -v` output (`Xen.pm:43-127`).

### XenCitrixServer (XCP/CloudStack) – `XenCitrixServer.pm`, Linux

- `$runMeIfTheseChecksFailed = [Libvirt]` (`:11`); `isEnabled` =
  `canRun('xe')` (`:13-15`).
- `xe vm-list` (`:23-26`), then `xe vm-param-list uuid=<uuid>` per VM
  (`:30-33`); Dom0 (dom-id 0) is skipped (`:35-36`) and the param list is
  merged over the list row (`:38-40`). Memory = `memory-actual` / 1048576
  (`XenCitrixServer.pm:43-123`).

### VirtualBox – `VirtualBox.pm`, cross-platform

- `isEnabled` requires `canRun('VBoxManage')` and version ≥ 2.1, compared as
  two numeric components via `compareVersion($major, $minor, 2, 1)` from
  `VBoxManage --version` (`:13-22`).
- `VBoxManage -nologo list vms` (`:30-35`) then `VBoxManage -nologo
  showvminfo <vm>` per VM (`:36-40`). The `Index:` field disambiguates VMs with
  duplicate names, and an optional per-home-directory scan (`su '<user>' -c
  …`) is gated on the `scan_homedirs` param and skips `$REAL_USER_ID`
  (`VirtualBox.pm:43-155`).

### Virtuozzo (OpenVZ) – `Virtuozzo.pm`, Linux

- `isEnabled`: `return if canRun('virsh')` (dedup), then
  `canRun('vzlist')` (`:12-17`).
- `vzlist --all --no-header -o hostname,ctid,cpulimit,status,ostemplate`
  (`:38-41`); memory from `/etc/vz/conf/<ctid>.conf`; UUID derived from the
  host UUID and ctid; MACs from `vzctl exec <ctid> 'ip -0 a'`
  (`Virtuozzo.pm:46-152`).

### Docker – `Docker.pm`, cross-platform

- `isEnabled` = `canRun('docker')` (`:19-21`).
- `docker ps -a --format "{{.ID}}#=#=#{{.Image}}#=#=#{{.Ports}}#=#=#{{.Names}}"`
  (`:14-36`); per container `docker inspect` output is decoded with
  `Cpanel::JSON::XS` and reduced to the entry hash (image, MAC/IP from network
  settings, memory/CPU limits from host config, status from state)
  (`Docker.pm:43-93`). `docker.t` plus the `docker_inspect.json` fixture pin
  the exact mapping.

### HyperV – `HyperV.pm`, Windows only (421 lines, the largest module)

- Gated on `OSNAME eq 'MSWin32'` (`:16`); talks to WMI namespace
  `root/virtualization/v2` (fallback `root/virtualization`) via
  `Tools::Win32::getWMIObjects`, filtering `InstanceID` by
  `/^Microsoft:([^\\]+)/` (cross-area tools-win32).
- Extended-field levels 0/1/2 are gated on the GLPI server version:
  `supportsGlpiVersion('12')` and `('10.0.25')` (`:44-48`); DRIVES is marked
  "pending inventory_format PR" for GLPI ≥ 12 (`:43`).
- Memory `MSVM_MemorySettingData` (`:62-71`); VCPU
  `MSVM_ProcessorSettingData` (`:74-83`); BIOSGUID (braces stripped) and
  BIOSSerialNumber from `MSVM_VirtualSystemSettingData` (`:87-102`); MACs from
  `Msvm_SyntheticEthernetPortSettingData` with Generation-1 fallback
  `Msvm_EmulatedEthernetPortSettingData`, normalized by `Tools::Network::alt2canonical`
  (`:104-141`).
- Level ≥ 2 DRIVES: `MSVM_StorageAllocationSettingData` ResourceType 31,
  skipping `.iso`/`.vfd`; VHD size obtained by running
  `Get-VHD -Path …` through `Tools::Win32::runPowerShell` (`:143-196`).
- Level ≥ 1 guest KVP: `Msvm_KvpExchangeComponent` XML items –
  `NetworkAddressIPv4` (else `IP_DEPRECATED`), OSName/OSVersion/OSBuildNumber/
  OSMajorVersion/OSMinorVersion/FullyQualifiedDomainName (`:197-293`), with
  IP fallback from `Msvm_GuestNetworkAdapterConfiguration` (`:266-293`).
- Main loop over `MSVM_ComputerSystem` (`:295-418`); host skipped when no
  InstallDate (`:303`); EnabledState map: 2→running, 3/32769→off, 9/32770→
  paused/blocked, 32773/32776/32777→blocked, 32774→shutdown (`:305-317`).
  `IPADDRESS` is also attached to `NETWORKS[0]` (`:348-350`);
  `OPERATINGSYSTEM` block (`:351-399`).

### Wsl – `Wsl.pm`, Windows only

- `isEnabled` = `OSNAME eq "MSWin32" && canRun('wsl')` (`:20-22`);
  `$runAfterIfEnabled = [Win32::Hardware, Win32::CPU]` (`:15-18`) because it
  reads host memory/CPU totals collected earlier.
- Reads per-user `HKEY_USERS\<sid>\…\Lxss\` registry keys via
  `Tools::Win32::Users` (`:38-47`); WSL2 memory is a fixed fraction of host
  RAM (build < 20175: 80 %, else min(50 %, 8192 MB)); honors `.wslconfig`;
  UUID = `uc(create_uuid_from_name($sid . "/" . $distro))` from
  `Tools::UUID` (`:98`).

### Parallels – `Parallels.pm`, macOS

- Only runs when the `scan_homedirs` param is set (`:21-27`); globs `/Users/*`
  skipping Shared/hidden/space/quote names (`:29-34`), then per user
  `su '<user>' -c 'prlctl list -a'` (`:38`).
- Header line shifted before parsing (`:76`); UUID stripped of `{}` and of
  `;|&` (`:43,86-89`); status map running/blocked/paused|suspended/crashed/
  dying/stopped→off (`:64-72`); per-VM `prlctl list -i <uuid>` for memory
  `(\d+)Mb` and VCPU `\d{1,2}` (`:103-120`).

### VmWareDesktop – `VmWareDesktop.pm`, macOS/Windows

- Finds `vmrun` on PATH, else the macOS Fusion or Windows Workstation install
  path (`:14-19,29-37`). `vmrun list` output, first line skipped (`:59`);
  each line must be an existing `.vmx` file (`has_file`, `:64`); subsystem set
  by OSNAME (`:61`).
- `.vmx` key=value parse (quotes stripped, `:93-97`): NAME from
  displayName, VCPU from numvcpus (default 1), UUID from uuid.bios, MEMORY
  from memsize, STATUS always RUNNING, COMMENT from annotation
  (`:68-77`).

### VmWareESX – `VmWareESX.pm`, Linux/ESX hosts

- `vmware-cmd -l` (`:21`) listing `.vmx` paths, filtered with `has_file`
  (`:37`); status via `vmware-cmd '<vmx>' getstate` pattern `= (\w+)`,
  default `unknown` (`:49-53`); UUID de-spaced then dash-formatted with
  `s/^(........)(....)(....)-(....)(.+)$/$1-$2-$3-$4-$5/` (`:56-57`); same
  `.vmx` parser as VmWareDesktop (`:74`).

### SystemdNspawn – `SystemdNspawn.pm`, Linux

- `isEnabled` = `canRun('machinectl') && canRun('systemctl')` (`:14`).
- Registered machines from
  `systemctl --system --all -q --plain list-units systemd-nspawn@*`
  (`:36,44`); merged with `machinectl --no-pager --no-legend` to catch
  unregistered machines, skipping the `libvirt-qemu` service (`:61-86`).
- UUID: running → `machinectl show -p Id`; stopped → first
  `RequiresMountsFor` dir + `/etc/machine-id` (`:94-111`); 32-hex dash-formatted
  (`:113-114`). VCPU from `CPUQuota=%` / 100, MEMORY from `MemoryMax` via
  `getCanonicalSize(…." bytes", 1024)` (`:118-127`), VCPU fallback
  `getCPUsFromProc` (`:130-132`).

### Vserver (OpenVServer) – `Vserver.pm`, Linux

- `vserver-info` parsed for `cfg-Directory:` and `util-vserver:` (`:37-38`);
  each config file in that directory is one VM; per-VM
  `vserver <name> status` → "is stopped"/"is running" (`:51-55`);
  `SUBSYSTEM` = the util-vserver value (`:60`).

## Dropped platforms

Per AGENTS.md these are recorded as dropped, not ported:

- **Hpvm** (`Hpvm.pm`, HP-UX): `hpvmstatus -X` XML (`:23`) →
  `pman/virtual_machine` (`:35-36`), memory × unit factor (`:38-41,54-55`),
  On/Off/Invalid → running/off/crashed (`:43-47`).
- **SolarisZones** (`SolarisZones.pm`, Solaris): `zoneadm list -ip` gated on
  `Tools::Solaris::getZone() eq 'global'` and Solaris 10 ≥ 08/07
  (`:12-17,96-106`); installed→off (`:29-32`); OmniOS per-zone XML rctl
  limits (`:46-60`) else mcap/1024² + `psrinfo -p` (`:62-78`); VCPU from
  `psrinfo -p -v` (`:40-44`).
- **Jails** (`Jails.pm`, BSDs): `jls -n` key=value, `VMTYPE bsdjail`,
  `NAME host.hostname`, STATUS always RUNNING (`:28-56`).

## Cross-area dependencies (named, not surveyed)

- `GLPI::Agent::Tools`: `canRun`, `getAllLines`, `getFirstLine`,
  `getFirstMatch`, `has_file`, `has_folder`, `getDirectoryHandle`,
  `getCanonicalSize`, `compareVersion`, `$REAL_USER_ID`.
- `GLPI::Agent::Tools::Virtualization`: STATUS_* constants,
  `getVirtualUUID` (this area's helper, `:9-34`).
- `GLPI::Agent::Tools::Network`: `alt2canonical`, `$mac_address_pattern`.
- `GLPI::Agent::Tools::Win32` + `Tools::Win32::Users`: `getWMIObjects`,
  `runPowerShell`, registry read (HyperV, Wsl, Qemu-Windows).
- `GLPI::Agent::Tools::Linux::getCPUsFromProc`;
  `GLPI::Agent::Tools::Unix::getProcesses`;
  `GLPI::Agent::Tools::Solaris::getZone`/`getReleaseInfo` (dropped platform).
- `GLPI::Agent::Tools::UUID::create_uuid_from_name`;
  `GLPI::Agent::XML::dump_as_hash`/`force_array`.
- Inventory interface (inventory-generic area): `addEntry`,
  `supportsGlpiVersion`.
- Ordering hooks: `Module.pm:33-48` defines `$runAfter`,
  `$runAfterIfEnabled`, `$runMeIfTheseChecksFailed`; used by
  `Xen.pm:11-14`, `XenCitrixServer.pm:11`, `Wsl.pm:15-18`.
- CPAN `UNIVERSAL::require` for lazy loading of the Win32 toolchain
  (`Qemu.pm:8`, `Wsl.pm:9`, `HyperV.pm:9`).

## Tests

11 legacy tests in `legacy/t/tasks/inventory/virtualization/`:
docker.t (152), hyperv.t (231), jails.t (53), libvirt.t (133), lxc.t (85),
parallels.t (40), qemu.t (111), virtualbox.t (289), virtuozzo.t (151),
xen.t (607), xencitrixserver.t (136). No tests exist for Lxd, Wsl,
VmWareDesktop, VmWareESX, Hpvm, Vserver, SolarisZones or SystemdNspawn.

Pattern (verified in qemu.t, docker.t, libvirt.t, hyperv.t and
`t/lib/GLPI/Test/Inventory.pm`): build a test inventory (default GLPI version
"11", which drives `supportsGlpiVersion` gating), use Test::MockModule to
redirect `canRun`/`getAllLines`/`getFirstLine`/`getFirstMatch` at the
`GLPI::Agent::Tools` level, feed fixture output, run the module, and diff the
collected entries against expected hashes. Fixtures:
`legacy/resources/virtualization/{jails,lxc,openvz,prlctl,vboxmanage,virsh,virtuozzo,xe,xm,README}`
and `legacy/resources/containers/docker/{docker_inspect.json,
docker_ps-a-with-template.sample}`. `hyperv.t:26-28` skips without thread
support because `GLPI::Test::Utils::mockGetWMIObjects` (loading WMI/registry
dumps from `t/lib/fake/windows`) depends on the Win32 WMI path, not because the
module itself threads. xen.t is the largest because it covers both the xm and
xl toolstacks plus extended-list UUID lookups.

## Rust design notes

- One `virtualization` module inside the inventory crate, one submodule per
  backend. Backends are thin command-output parsers: model each as a pure
  `parse(lines) -> Vec<VirtualMachineEntry>` plus a small driver that knows
  which command(s) to run. Purity makes them directly unit-testable against the
  legacy fixtures (reused in place per the compatibility contract).
- A shared `VirtualMachineEntry` struct (or a map keyed by the GLPI field
  names) and a `Status` enum serializing to the eight canonical strings from
  `Tools/Virtualization.pm:9-16`; `uuid_from(machine_id, name)` =
  `sha1_hex(machine_id . name)` (sha1 crate) reproduces `getVirtualUUID`.
- Command probing/running reuses the tools area's process runner
  (`canRun`/`getAllLines` equivalents); nothing here needs its own.
- JSON: `Cpanel::JSON::XS` → `serde_json` + `serde` (Docker).
- XML (Libvirt dumpxml, HyperV KVP items): `quick-xml` is the candidate –
  see Open questions.
- Ordering hooks become scheduler data (`run_me_if_these_checks_failed`,
  `run_after_if_enabled`), declared per module, consumed by the task-scheduler
  area; dedup rules to preserve: Qemu and Virtuozzo disabled when virsh is
  present (`Qemu.pm:26`, `Virtuozzo.pm:14`), Xen/XenCitrixServer run only when
  Libvirt (and for Xen, XenCitrixServer) fail, Wsl runs after the Win32
  hardware/CPU modules.
- Windows backends (HyperV WMI + PowerShell, Wsl registry, Qemu
  Win32_Process) depend on the tools-win32 area's WMI/registry access decision;
  this area consumes it and makes none of its own.
- **Rust/C++ decision: no C++ is justified in this area.** Everything is
  process spawning, text/JSON/XML parsing and (on Windows) WMI/registry access;
  the only candidate C++ territory (COM/WMI) belongs to tools-win32.
- Dropped: Hpvm, SolarisZones, Jails are not ported; the module list in the
  port must record them as dropped platforms.

## Open questions

1. WMI/COM access from Rust for HyperV (nine WMI classes), Wsl (registry) and
   Qemu-Windows: which mechanism – a Rust crate or a `cxx`/COM FFI – is chosen
   in the tools-win32 survey? No Rust WMI crate name is verified here (no web
   access). The HyperV/KVP, WSL and Qemu-Windows designs finalize once that is
   decided.
2. HyperV DRIVES (level ≥ 2) is flagged "pending inventory_format PR" for
   GLPI ≥ 12 (`HyperV.pm:43`) and shells out to PowerShell `Get-VHD`. Is the
   GLPI 12 DRIVES format final, and do we keep the PowerShell dependency, drop
   DRIVES, or compute VHD size by parsing the VHD header ourselves?
3. Confirm PLAN.md records Hpvm/SolarisZones/Jails as dropped platforms (per
   AGENTS.md this is the expectation, but the plan should say so explicitly).
4. Verify current versions/maintenance of `quick-xml` (XML), `serde_json`
   (JSON) and `sha1` (UUID); not checked online in this session.
5. Do we keep the Qemu Windows path (WMI `Win32_Process` scan, `Qemu.pm:16-23`),
   or restrict Qemu to non-Windows process scanning? Affects Windows support
   and the tools-win32 dependency surface.
6. Lxc relies on `lxc-info`/`lxc-attach`, which are deprecated/absent on newer
   LXC stacks; the compatibility contract says keep behaviour, but should the
   port note this as a known limitation?
7. SystemdNspawn's special case skipping the `libvirt-qemu` service
   (`SystemdNspawn.pm:61-86`): confirm it is still needed in current systemd,
   or keep it unconditionally for drop-in compatibility.
