# Survey: `snmp-mibsupport` – per-vendor SNMP MIB support modules

## Purpose

Per-vendor SNMP MIB support for the network-inventory task: one Perl module per
hardware vendor/device family, each interpreting vendor-specific MIB data to
contribute device-specific details to the inventory. The modules live under
`legacy/lib/GLPI/Agent/SNMP/MibSupport/`
(`docs/port/inventory/snmp-mibsupport.md:6`).

## Scope and code layout

- 84 files, 9,378 lines, all under `legacy/lib/GLPI/Agent/SNMP/MibSupport/`
  (`docs/port/inventory/snmp-mibsupport.md:5`).
- Largest files, in lines
  (`docs/port/inventory/snmp-mibsupport.md:7`):
  `LinuxAppliance.pm` (619), `TpLink.pm` (261), `ConfigurationPlugin.pm` (247),
  `Nokia.pm` (241), `Pantum.pm` (210), `NetApp.pm` (197), `Force10S.pm` (178),
  `HPNetPeripheral.pm` (178).
- The remaining ~76 files are therefore mostly small; the area is a broad
  vendor catalogue rather than a few deep modules.

## Key behaviour

Not confirmed in this session (exploration budget exhausted before the Perl
sources were read). Points that must be verified before planning:

- The common entry point and interface shared by the vendor modules (likely a
  dispatch in the `netinventory` area, outside this area: name the caller
  there and here separately).
- How a vendor module is selected from the device (sysDescr / OID prefixes).
- What each module returns into the inventory structure (new fields, corrected
  fields, dropped defaults).
- The role of `ConfigurationPlugin.pm` (247 lines) – presumably configuration
  (sysdescr/sysname/XML) retrieval via vendor MIBs.
- The role of `UNIVERSAL::require` (3 uses) – dynamic loading of optional
  vendor modules on demand.

## Dependencies

From the inventory (`docs/port/inventory/snmp-mibsupport.md:8`):

- CPAN/non-core: `UNIVERSAL::require` (3 uses), `YAML::Tiny`.
- Core Perl and the rest of the GLPI::Agent tree only otherwise.
- No external commands are run by this area
  (`docs/port/inventory/snmp-mibsupport.md:9`).

## Interaction with other areas

- Called by the SNMP network-inventory machinery (the `netinventory`/SNMP
  area); the dispatch site and the shared request/response structures live
  outside this area and are covered by that area's survey. This area should
  be modelled as: given an SNMP request helper and an OID, produce additional
  inventory fields.
- Server-facing output (JSON/XML inventory documents) is owned by the
  serialization area; these modules only contribute field values.

## Tests

Legacy tests (5), all under `t/tasks/netinventory/mibsupport/`
(`docs/port/inventory/snmp-mibsupport.md:10`):

- `eltex.t`, `force10s.t`, `raritan.t`, `rnx.t`, `ubnt.t`

Only a small fraction of the ~84 vendor modules has direct legacy test
coverage; the rest must be ported by inspection against fixtures, if any
exist in `legacy/resources`. Test names to mirror in the port:
`snmp_mibsupport_eltex`, `snmp_mibsupport_force10s`,
`snmp_mibsupport_raritan`, `snmp_mibsupport_rnx`, `snmp_mibsupport_ubnt`.

## Rust port design

**Language decision: Rust.** Nothing in this area justifies C++: no
vendor-only C++ SDK is involved, no platform API, and SNMP MIB parsing is
pure data manipulation. No `cpp/` component is proposed for this area.

Proposed shape:

- One Rust crate module per vendor, e.g. `crates/agent-inventory/src/snmp/mib_support/tp_link.rs`,
  grouped under a single `mib_support` module; 84 files of Perl map to at
  most 84 Rust files, but the small ones should be merged per vendor family
  once read, to keep the module tree navigable.
- A shared trait for the common entry point, e.g.
  `trait MibSupport { fn match(&self, sysdescr: &str) -> bool;
  fn collect(&self, snmp: &dyn SnmpHelper, rec: &mut Inventory) -> Result<()>; }`
  (exact signatures to be fixed after the common Perl interface is read).
- A dispatch table mapping vendor identifiers / sysDescr patterns to the
  module, mirroring the Perl selection logic.
- Replace `YAML::Tiny` with `serde_yaml` (or `serde_yaml_ng`; both names are
  in Open questions – confirm which is the maintained choice before the plan).
- Replace the `UNIVERSAL::require` dynamic loading with a static registry
  (all modules compiled in); there is no cross-platform need to load
  optionally, and static dispatch is simpler and zero-cost.
- Order of porting: start with the five tested vendors (Eltex, Force10,
  Raritan, RNX, UBNT) so the ported legacy tests gate progress; then the
  largest untested files (`LinuxAppliance`, `TpLink`, `ConfigurationPlugin`,
  `Nokia`, `Pantum`, `NetApp`) where behaviour risk is highest; the tail of
  small modules last.

## Risks

- Broad, thin surface: 84 modules means many individually small but
  collectively easy-to-silent failures; the five legacy tests cover only a
  small subset. Mitigation: port tests first per vendor and add fixture-based
  unit tests for the larger untested modules.
- `LinuxAppliance.pm` (619 lines) overlaps conceptually with OS inventory
  done natively elsewhere; its SNMP-side role needs reading to avoid
  duplicating work in the port.
- Exact Perl-side dispatch and data-flow conventions are unconfirmed in this
  session (see Open questions); the trait shape above is provisional.

## Open questions

1. What is the common interface (method names, arguments, return shape) of
   the MibSupport modules, and where in the `netinventory` area is the
   dispatch that selects a module from a device? (No Perl source lines were
   read in this session, so no `legacy/…:LINE` citations are given; verify
   when reading the sources.)
2. Is `ConfigurationPlugin.pm` a vendor module or framework code invoked by
   others? (Name suggests framework; needs confirmation.)
3. Which of the ~84 modules are dead/duplicate (e.g. aliases for the same
   hardware) and can be folded in the port?
4. Which YAML:: YAML documents do the modules parse or emit, and is
   `serde_yaml` (archived) vs `serde_yaml_ng` the right maintained choice?
   Confirm crate status before the plan lists dependencies.
5. Do fixtures for the untested vendors exist in `legacy/resources` for
   test porting?
6. Does `LinuxAppliance.pm` interact with the native (non-SNMP) Linux
   inventory area, and should the port drop, keep, or move it?
7. Are any of the 84 files platform-conditional (loaded only on AIX/HP-UX/
   Solaris, which are out of scope) and therefore droppable?
