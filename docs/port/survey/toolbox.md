# Survey: `toolbox` — ToolBox web UI plugin

## Overview

ToolBox is a plugin for the agent's embedded HTTP server. It serves a
server-rendered web UI (default path `/toolbox`) for configuring and running
network inventories: IP ranges, SNMP/SSH/ESX credentials, scheduling, MibSupport
rules, local inventory tasks, and a results browser/exporter over the XML files
the tasks write to disk. Facts: 20 files, 7294 lines (see
`docs/port/inventory/toolbox.md`). Scope: all target platforms.

The plugin has two parts:

1. **Base plugin** `GLPI::Agent::HTTP::Server::ToolBox`
   (`legacy/lib/GLPI/Agent/HTTP/Server/ToolBox.pm`, 1391 lines): URL routing,
   shared YAML configuration engine, session/cookies, HTML template rendering,
   temporary file download mechanism, and a configuration page.
2. **Pages**, one module each in
   `legacy/lib/GLPI/Agent/HTTP/Server/ToolBox/*.pm`, auto-discovered at init via
   `File::Glob` over the module directory (ToolBox.pm:66-203):

   | Page module | Index name |
   |---|---|
   | `Inventory.pm` (1527) | `inventory` (Inventory.pm:25-27) |
   | `Results.pm` (699) + 11 `Results/*` helpers | `results` (Results.pm:23-25) |
   | `IpRange.pm` (464) | `ip_range` (IpRange.pm:19-21) |
   | `Credentials.pm` (455) | `credentials` (Credentials.pm:17-19) |
   | `Scheduling.pm` (383) | `scheduling` (Scheduling.pm:17-19) |
   | `MibSupport.pm` (642) | `mibsupport` (MibSupport.pm:17-19) |

Pages share a common interface: `index()`, `yaml_config_specs()`,
`update_template_hash($hash)`, `handle_form($form)`, and optionally
`ajax_support()`/`ajax($query)` (only `inventory` implements the latter,
Inventory.pm:1221-1238). The base plugin dispatches forms to the page named by
the hidden `form` field and renders one shared template
(`$htmldir/toolbox/index.tpl`, rendered with `Text::Template` —
`use` ToolBox.pm:10, template load ToolBox.pm:1027-1032).

## Base plugin (`ToolBox.pm`)

### Plugin configuration (agent-side, not YAML)

`config_file()` returns `toolbox-plugin.cfg` (ToolBox.pm:253-255). Defaults
(ToolBox.pm:257-270): `disabled: yes`, `url_path: /toolbox`, `port: 0` (share
the main server port), `yaml: toolbox.yaml`, `logo: toolbox/logo.png`,
`raw_edition: no`, `forbid_not_trusted: no`. The plugin stays a drop-in
extension of the embedded HTTP server — it is not a standalone service.

### URL surface

`urlMatch` (ToolBox.pm:45-64) routes under `url_path`; `handle` (ToolBox.pm:205-237)
dispatches GET/POST only (`supported_method`, ToolBox.pm:1039-1047). Routed
endpoints (from `%api_match` and the handlers):

- `GET <url_path>/` — the main page (`_index`, ToolBox.pm:668-904); renders the
  navbar + the selected page's template hash.
- `POST <url_path>/` — form submission; decodes URI/HTML/UTF-8 form fields
  (`_get_form`, ToolBox.pm:1049-1063) and hands the hash to the page's
  `handle_form` (or the base `_configuration`, ToolBox.pm:1207-1230+).
- `GET <url_path>/version` — returns the plugin version (`%api_match` key,
  ToolBox.pm:24-44).
- `GET/POST <url_path>/configuration`, `/yaml`, `/credentials` — API-style
  entries in `%api_match` (table at ToolBox.pm:24; routing built from its keys
  into a path regex, ToolBox.pm:129-130, 208, 236).
- Static assets: CSS, logo, favicon and tabler-icons files served from the
  server html dir via `_file`/send-file helpers (ToolBox.pm:935-993).
- Temporary download endpoint: `send_file_register($file, $expiration)` creates a
  UUID-named registration; the file is then fetched via the registered path and
  left with a `.delete_me` marker (ToolBox.pm:955-959) for later cleanup
  (ToolBox.pm:195-200 in `init`, 988).

### YAML configuration engine

All UI state (credentials, ip_range, scheduling, mibsupport, jobs, results
settings) lives in YAML files, not in `agent.cfg`:

- `read_yaml`/`yaml`/`invalidate_yaml` (ToolBox.pm:403-495) load a *set* of YAML
  files (default `confdir/toolbox.yaml` plus any extra files a page points at via
  `*_yaml` keys); some numeric fields are normalised on load (session timeout,
  job dates, threads/timeout, credential port).
- `scan_yaml_files` (ToolBox.pm:631-640) lists available YAML files for the
  per-page `*_yaml` selector (e.g. `credentials_yaml`,
  Credentials.pm:56-64; `iprange_yaml`, IpRange.pm:57-66; `scheduling_yaml`,
  Scheduling.pm:56-65; `mibsupport_yaml`, MibSupport.pm:63-72).
- `write_yaml` (ToolBox.pm:527-622) writes changes back, with optional backup
  under `confdir/backup`; `need_save`/`save_needed` (ToolBox.pm:642-666) track
  dirty sections; `reload_yaml_on_change` (ToolBox.pm:497-525) reloads when file
  mtimes change.
- `yaml_config_specs` (ToolBox.pm:272-361) is the declarative description of the
  global settings (types: `bool`, `text`, `option`, `readonly`, `navbar`,
  `tips`, `only_if`, `yaml_base`); every page contributes more via its own
  `yaml_config_specs`, aggregated by `_config_specs` (ToolBox.pm:1201-1205) for
  the configuration page (`_configuration`, ToolBox.pm:1207-1230+).
- `YAML::Tiny` is *optional* at runtime: without it the plugin loads but YAML
  edition is disabled (ToolBox.pm:155-157, 671-676).

Key global YAML keys: `updating_support` (default `yes`; when `no` every spec
becomes `readonly`, see e.g. Results.pm:69-135), `raw_edition`,
`networktask_save` (folder for result XMLs), `display_options`
(`30|0|5|10|20|40|50|100|500`), per-page navbar flags with indices
(results 20, iprange 40, credentials 50, scheduling 60, mibsupport 90).

### Session / cookie

There is no user/password authentication — a session cookie is created by the
plugin (`Set-Cookie` in `_index`, ToolBox.pm:883; cookie value builder
ToolBox.pm:1301) and used to keep
per-browser UI state: list ordering/paging (`*_order`, `*_start`, `display`),
edit-keep state (ToolBox.pm:1102-1127), netscan thread option
(Inventory.pm:258, 1347-1350), tag filter and checked fields
(Results.pm:425, 483, 487). `forbid_not_trusted` is a configuration default
(ToolBox.pm:257-270) but I saw no code acting on it inside ToolBox.pm.

### Defaults on first run

`init` (ToolBox.pm:66-203) auto-loads page modules from the plugin directory
(File::Glob, ToolBox.pm:82) and registers each page's index (and `ajax` where
supported, ToolBox.pm:105-112), creates a default `toolbox.yaml`
(`updating_support: yes`, ToolBox.pm:166) when none exists, and removes
`.delete_me` files (ToolBox.pm:195-200).

## Pages

### Inventory (`Inventory.pm`, 1527 lines)

Manages local inventory and network-scan ("netscan") jobs.

- Job list/edit: sorting by name/date/scheduling/config (Inventory.pm:201-216),
  paging via `display_options` (Inventory.pm:216-230), known targets from
  `agent->getTargets()` excluding listeners (Inventory.pm:236-246), default
  target `server0`.
- Add/edit forms: job type constrained to `local|netscan` (Inventory.pm:401-405),
  enable/disable (Inventory.pm:407-413), rename with HTML-entity-escaped
  uniqueness check (Inventory.pm:415-427), unschedule/schedule events via the
  agent's `GLPI::Agent::Event` machinery (Inventory.pm:425-432, 623-631,
  1403-1413).
- Threads and timeout options: `threads_options` YAML key, default
  `1|5|10|20|40` (Inventory.pm:94-99, 255-258, 351-352, 479-481, 1347-1350); the
  chosen value is passed to the netscan task as `THREADS_DISCOVERY`
  (Inventory.pm:912-928).
- "Run now" executes a task in-process: builds a `GLPI::Agent::Target::Local`
  when no agent target (vardir handling for services,
  Inventory.pm:1004-1018), then runs `GLPI::Agent::Task::Inventory`
  (Inventory.pm:1020-1036) or a netscan task built from YAML ip_ranges +
  credentials (credential validation and field mapping incl. non-default
  `PORT`/`PROTOCOL` for SNMP, username/password rules for ESX/RemoteInventory/
  SSH/IEC-61850, Inventory.pm:801-815; `$netdisco->run()` Inventory.pm:939).
  These task classes live in the `tasks` area.
- Progress polling: `ajax` (Inventory.pm:1225-1238+) answers `?debug=1&...`
  queries for running-task state (count/percent/failed, Inventory.pm:1201-1219;
  ping/arp "others" support counter, Inventory.pm:1209-1219).
- Loads persisted jobs into the scheduler at startup: `_load_jobs` creates one
  `GLPI::Agent::Event` per enabled job, honouring `next_run_date`
  (Inventory.pm:1394-1413+).
- Uses `Net::IP` (Inventory.pm:14) for IP handling, `Time::HiRes`
  (Inventory.pm:13), `HTML::Entities`, `URI::Escape`.

### Results (`Results.pm`, 699 + `Results/*`)

Browser/editor/exporter for the XML result files.

- On init/`reset` it walks `$networktask_save/{netdiscovery,netinventory,inventory}/*.xml`
  (File::Glob, Results.pm:162), caches by mtime (Results.pm:170-175), parses each
  file with `GLPI::Agent::XML->dump_as_hash` (Results.pm:177-178; XML area) and
  maintains a `Results::Device` per device name (Results.pm:185-193). Deleted
  files invalidate devices (Results.pm:196-200+).
- Display settings: `display_options`, `default_columns`
  (`name|mac|ip|serial|tag|source|type`), `custom_fields_yaml` (an extra YAML
  file of custom field definitions), `archive_format`, and `other_fields` — a
  per-line `NAME;TEXT;NODE;FILTER` DSL with regex filters into the inventory XML
  (Results.pm:65-137).
- Form actions (Results.pm:390-510): field edit (`edit/...` with datetime fixup,
  Results.pm:391-398), re-scan a device by delegating to the inventory page's
  `netscan()` (Results.pm:399-412), delete device (unlinks its XMLs,
  Results.pm:413-419, 512-524), **export**: builds an archive with the selected
  archiver (`scan-results…` for filtered results, `full-datas-export` for
  everything), names it `YYYY-MM-DD-HHhMM`, registers it via
  `send_file_register` with a 60-second expiry (Results.pm:420-479), plus
  multi-device field copy ("select fields", Results.pm:480-500).
- Saving an edit rewrites the netinventory XML in place: rebuilds
  `REQUEST/DEVICEID=toolbox`, `MODULEVERSION=ToolBox v<VERSION>`, maps fields
  back through `Results::NetInventory->fields()`, writes `INFO` and `IPS`
  (Results.pm:526-589). Local inventories are not rewritten
  (Results.pm:532, 559-560).
- Helper classes under `Results/`:
  - `Archive.pm` (60): base for exporters — `name`, `order`, `format`,
    `file_extension`, `archive()` returning `{name, path, type}`
    (Archive.pm:28-53); refuses to instantiate the base itself
    (Archive.pm:6-12).
  - `ArchiveTarGzip/TarBzip/TarXz` (55 each): spawn `tar czf|cjf|cJf …`
    via `GLPI::Agent::Tools::getAllLines(command => …)`; availability checked
    with `canRun("tar") && canRun("gzip"|"bzip2"|"xz")`
    (ArchiveTarGzip.pm:13, 42-52 and siblings).
  - `Archive7z` (56): first of `7z 7za 7zip` found via `canRun`
    (Archive7z.pm:13-18, 43-51).
  - `ArchiveZip` (33): in-process `Archive::Zip`.
  - `Device.pm` (198): per-device model (name, ip, tag, files, fields,
    `noedit`, `isLocalInventory`).
  - Field mappers: `Fields.pm` (85), `CustomFields.pm` (267), `OtherFields.pm`
    (140), `Inventory.pm` (200), `NetInventory.pm` (225), `NetDiscovery.pm`
    (304) — each declares the fields a UI section shows and how they map into
    the XML tree.
- `update_template_hash`/listing logic for paging/sorting follows the same
  pattern as the other pages (Results.pm:65-137 specs).

### Credentials (`Credentials.pm`, 455)

CRUD for credentials entries in the `credentials` YAML section
(name, type, config, description). Types and validation: `snmp`
(snmpversion mandatory, Credentials.pm:156-160+), `esx`, `ssh`, `winrm`,
`iec61850`; type ordering table `unknown 0 esx 1 snmp_v1 2 snmp_v2c 3
snmp_v3 4 ssh 5 winrm 6` (Credentials.pm:104). Standard list/sort/paging
pattern (Credentials.pm:95-141). Entries are consumed by the Inventory page
when building netscan tasks (Inventory.pm:801-815) and by the `tasks` area
directly (`legacy/lib/GLPI/Agent/Task/NetDiscovery.pm:239,302,357`,
`legacy/lib/GLPI/Agent/Task/NetDiscovery/Job.pm:196,240`).

### Scheduling (`Scheduling.pm`, 383)

CRUD for the `scheduling` YAML section (name, type, configuration, description;
Scheduling.pm:97-102). Standard list/sort/paging pattern
(Scheduling.pm:103-130). Entries are the global schedule definitions used by
netscan jobs (consumed by the `tasks` area; the toolbox side only edits them).

### IP ranges (`IpRange.pm`, 464)

CRUD for the `ip_range` YAML section (name, ip_start, ip_end, credentials list,
description; IpRange.pm:99-105). Input validation uses `Net::IP`
(IpRange.pm:11, 183-192, 230-234, 273-274) to check each `ip_start`/`ip_end`
and the combined `start-end` block. Sorting includes numeric IP comparison via
`__compare_ip`/`__sortable_ip` (IpRange.pm:146-152+). Credential drop-down
built from the
`credentials` section (IpRange.pm:133). These ranges are what the Inventory
page feeds into netscan jobs (Results.pm:403-407 shows a device's
`ip_range` triggering a `netscan`).

### MibSupport (`MibSupport.pm`, 642)

UI over the MibSupport data: YAML sections `aliases`, `rules`, `sysobjectid`,
`mibsupport` (sysOR) (MibSupport.pm:84-127); rule value types
`typedef serial model manufacturer mac ip firmware firmwaredate` and rule
value-type options `raw get-mac get-string get-serial` (MibSupport.pm:116-117).
Form handler table for add/update/delete of aliases, sysobjectids, sysORs and
rules (MibSupport.pm:132-161); editing only active when mibsupport edition is
enabled (MibSupport.pm:170-171+). Global `mibsupport_disabled` switch
(MibSupport.pm:56-62). The `mibs` area plugin reads ToolBox defaults
(`legacy/lib/GLPI/Agent/SNMP/MibSupport/ConfigurationPlugin.pm:17,94`), so the
YAML schema here is a cross-area contract.

## Concurrency

`threads` appears 28 times in the area (per inventory); from what I read, these
are the *netscan job thread-count options* stored in YAML/session
(Inventory.pm:94-99, 255-258, 912-928) and passed to
`GLPI::Agent::Task::NetDiscovery`, which creates the actual threads (tasks
area). The ToolBox UI itself is single-threaded request handling inside the
embedded server; "run now" executes tasks synchronously in the request
(Inventory.pm:939, 1036). No `->create`/`->join` inside this area.

## External commands

| Command | Where | Purpose |
|---|---|---|
| `tar czf` + `gzip` | `Results/ArchiveTarGzip.pm:42-52` | results export (in-process `tar` doing the gzip) |
| `tar cjf` + `bzip2` | `Results/ArchiveTarBzip.pm` (same shape) | results export |
| `tar cJf` + `xz` | `Results/ArchiveTarXz.pm` (same shape) | results export |
| `7z`/`7za`/`7zip` | `Results/Archive7z.pm:13-51` | results export, optional |
| (none — `Archive::Zip` is in-process) | `Results/ArchiveZip.pm` | results export |

All spawned through `GLPI::Agent::Tools::canRun`/`getAllLines`
(Tools, `tools` area). Availability is probed at construction, so archivers
degrade gracefully per platform (e.g. no `xz` on stock macOS/Windows).

## CPAN dependencies used here

`Text::Template` (template rendering, ToolBox.pm), `YAML::Tiny` (optional),
`HTML::Entities` (entity escaping in all listings, e.g. Credentials.pm:86),
`URI::Escape` (Inventory.pm:12), `Net::IP` (IP parsing/comparison,
Inventory.pm:14, IpRange.pm), `File::stat` (mtime caching, Results.pm:11),
`Archive::Zip` (Results export), `UNIVERSAL::require` (lazy loading,
Inventory.pm:9). `File::Glob`/`bsd_glob` for page and XML discovery
(ToolBox.pm:66-203, Results.pm:162).

## Porting notes (Rust)

Default: **Rust for the whole area**. No platform API here is C++-only and
every capability has a Rust equivalent:

- **HTTP surface**: implement as a route handler group mounted at `url_path`
  on the ported embedded server (http-server area). Keep GET/POST-only and the
  exact URL set (`/`, `/version`, `/configuration`, `/yaml`, `/credentials`,
  static assets, send-file endpoint) — they are part of the embedded HTTP
  interface contract.
- **YAML engine**: `serde_yaml` (or `serde_yml`) over a typed schema mirroring
  the YAML sections (`configuration`, `credentials`, `ip_range`,
  `scheduling`, `mibsupport`, `jobs`, …). The Perl code uses a YAML *subset*
  written by the tool itself; a full YAML parser is fine and lets us drop the
  "YAML::Tiny optional" degradation (keep the setting key for compatibility).
  `need_save`/mtime-reload become a config-manager service watching mtimes.
- **Templates**: the UI is plain server-rendered forms with a small amount of
  JS (ajax progress on the inventory page, ajax listing refresh). Rust options:
  server-side templating with `minijinja` or `askama` over ported `.tpl`
  templates, preserving every form field name (`input/…`, `submit/…`,
  `edit/…`, `checkbox/…`, `field-checkbox/…`) and the session-cookie keys, so
  existing bookmarks/scripts keep working. A full SPA rewrite would break the
  "drop-in embedded interface" expectation; not recommended. The actual
  `.tpl`/CSS assets live in the server html dir (packaging area) and must be
  ported with this area (open question: exact file list).
- **Sessions**: small cookie-carried session store (or query-free server-side
  map keyed by a random cookie), mirroring the keys actually used
  (`*_order`, `*_ordering_column`, `*_start`, `display`, `netscan_threads_option`,
  `tag_filter`, `checked_fields`, edit-keep state). No auth in the original —
  do not invent some, but keep `disabled` and `forbid_not_trusted` keys
  accepted.
- **Results scanner**: pure filesystem walk + `mtime` cache — trivial in Rust.
  XML parsing maps to the `xml` area's Rust port; the field-mapper classes
  (`Results/Fields*`, `CustomFields`, `OtherFields`, `NetInventory`,
  `NetDiscovery`) become typed field descriptors driving both display and
  write-back (Results.pm:526-589).
- **Archiving**: use in-process Rust crates — `tar` + `flate2` (tar.gz),
  `tar` + `bzip2` (tar.bz2), `tar` + `lzma`/`xz2` (tar.xz), `zip` (zip). This
  removes the `tar`/`gzip`/`bzip2`/`xz` external dependencies and works on all
  targets. `7z` format has no usable pure-Rust writer; keep it optional via an
  external `7z` probe (same graceful-degradation behaviour) or drop the option
  — see open questions. Crate existence is well established except `xz2` vs
  `lzma` (see open questions).
- **IP handling**: `ipnet` or std `IpAddr` for `__compare_ip`/`__sortable_ip`
  and range editing; confirm the subset of `Net::IP` used (CIDR? octet
  ranges?) before finalising.
- **Scheduling/events**: the page only edits YAML; the event wiring
  (`GLPI::Agent::Event`, `rundate`) belongs to the scheduler area — the ported
  page just needs the same YAML schema and the same "run now" call into the
  tasks area.
- **Cross-area contracts to keep byte-compatible**: the YAML schemas
  (consumed by `Task/NetDiscovery.pm:239,302,357`,
  `Task/NetDiscovery/Job.pm:196,240` and
  `SNMP/MibSupport/ConfigurationPlugin.pm:17,94`), the XML write-back format
  (`DEVICEID=toolbox`, `MODULEVERSION=ToolBox v…`, `INFO`/`IPS`), and the
  result directory layout `networktask_save/{netdiscovery,netinventory,inventory}/`.

## Testing strategy

No legacy test names this area (inventory file, "Legacy tests" line). Suggested
porting tests (new, written alongside the Rust code):

- YAML round-trip: load/modify/write for each section, preserving comments-free
  equivalence and the numeric normalisations (ToolBox.pm:403-495).
- Form-handler unit tests with recorded form hashes (the `input/…`,
  `submit/…` field names are the stable contract).
- Results: fixture XMLs in a temp `networktask_save` tree (create fixtures
  under `legacy/resources` analogue in the new repo), assert device
  enumeration, mtime caching, delete, and exported archive content.
- HTTP contract tests: route table, methods, status codes, session cookie
  behaviour.

## Open questions

1. Exact list of UI assets/templates (`toolbox/index.tpl`, CSS, tabler-icons,
   logo, favicon) and where they are packaged (server `htmldir`, packaging
   area) — needed to finalise the template strategy and to keep asset URLs.
2. Does the Perl UI use any YAML features beyond the `YAML::Tiny` subset
   (anchors, multi-doc)? Determines how much of `serde_yaml` we must preserve
   for hand-edited files.
3. `forbid_not_trusted` (ToolBox.pm:257-270) and the session cookie: confirm
   there is genuinely no authentication anywhere (other areas may gate the
   server); if the port must stay drop-in, we keep none.
4. Which of the `xz2`/`lzma`/`bzip2`/`zip`/`minijinja`/`askama`/`ipnet`
   crates are acceptable to the plan (maintenance status check) — I have no web
   access to verify.
5. Should `7z` export survive as an optional external-command archiver, or be
   dropped (it is the least portable option and absent on macOS/Windows by
   default)?
6. `Net::IP` usage depth: it validates `ip_start`/`ip_end` and the
   `start-end` block (IpRange.pm:183-192) and is also used at
   Inventory.pm:1130. The exact accepted notation (CIDR? IPv6?) is whatever
   `Net::IP` accepts — the port's validator must be checked against the same
   inputs, and `__sortable_ip` (IpRange.pm:146-152+) conversion must be
   mirrored.
7. The inventory-page "run now" executes the task synchronously in the HTTP
   request and can block the embedded server for a long time; confirm whether
   the port may move this to the agent's task/daemon mechanism (behaviour
   change) or must keep the blocking semantics.
