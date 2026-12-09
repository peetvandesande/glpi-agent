#!/usr/bin/env python3
"""Generate a factual inventory of the legacy Perl agent for the planning phase.

Writes:
  docs/port/legacy-inventory.md   overview: the table of survey areas and fixtures
  docs/port/inventory/<area>.md   facts for one area (kept separate so a session
                                  only loads the area it is working on)
  docs/port/areas.tsv             area id, scope, LOC, paths (drives survey-all.sh)

Facts only – sizes, dependencies, external commands, platform APIs, tests.
Judgement (what to port, in which language) belongs to the model's plan.
Re-run after pulling changes into legacy/.
"""

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEGACY = ROOT / "legacy"
LIB = LEGACY / "lib" / "GLPI" / "Agent"
OUT = ROOT / "docs" / "port"

# Targets chosen for the port. Areas outside them are listed, not surveyed.
TARGETS = "Linux, Windows, macOS"

# (id, title, scope, [paths relative to legacy/]). A path is a file or a
# directory (recursive). Order matters: a file belongs to the first area whose
# path matches most specifically, so list nothing twice.
AREAS = [
    ("core", "Agent core: lifecycle, config, targets, storage, logging, events", "all", [
        "lib/GLPI/Agent.pm", "lib/GLPI/Agent/Config.pm", "lib/GLPI/Agent/Daemon.pm",
        "lib/GLPI/Agent/Daemon", "lib/GLPI/Agent/Target.pm", "lib/GLPI/Agent/Target",
        "lib/GLPI/Agent/Storage.pm", "lib/GLPI/Agent/Logger.pm", "lib/GLPI/Agent/Logger",
        "lib/GLPI/Agent/Event.pm", "lib/GLPI/Agent/Event", "lib/GLPI/Agent/Task.pm",
        "lib/GLPI/Agent/Version.pm", "lib/setup.pm", "bin"]),
    ("protocol", "Server protocol and inventory document: JSON/XML messages, HTTP client", "all", [
        "lib/GLPI/Agent/Protocol", "lib/GLPI/Agent/Inventory.pm", "lib/GLPI/Agent/Inventory",
        "lib/GLPI/Agent/XML.pm", "lib/GLPI/Agent/XML", "lib/GLPI/Agent/HTTP/Client.pm",
        "lib/GLPI/Agent/HTTP/Client", "lib/GLPI/Agent/HTTP/Protocol", "lib/GLPI/Agent/HTTP/Session.pm"]),
    ("http-server", "Embedded HTTP server and plugins (proxy, SSL, inventory, test)", "all", [
        "lib/GLPI/Agent/HTTP/Server.pm", "lib/GLPI/Agent/HTTP/Server"]),
    ("toolbox", "ToolBox web UI plugin", "all", [
        "lib/GLPI/Agent/HTTP/Server/ToolBox.pm", "lib/GLPI/Agent/HTTP/Server/ToolBox"]),
    ("tools-common", "Shared helpers: command runner, parsers, network, hardware databases", "all", [
        "lib/GLPI/Agent/Tools.pm", "lib/GLPI/Agent/Tools"]),
    ("tools-linux", "Linux/Unix helper library", "linux", [
        "lib/GLPI/Agent/Tools/Linux.pm", "lib/GLPI/Agent/Tools/Unix.pm"]),
    ("tools-win32", "Windows helper library: WMI, registry, Win32 API", "windows", [
        "lib/GLPI/Agent/Tools/Win32.pm", "lib/GLPI/Agent/Tools/Win32"]),
    ("tools-macos", "macOS helper library: system_profiler, ioreg", "macos", [
        "lib/GLPI/Agent/Tools/MacOS.pm"]),
    ("inventory-generic", "Inventory modules shared across operating systems", "all", [
        "lib/GLPI/Agent/Task/Inventory.pm", "lib/GLPI/Agent/Task/Inventory/Generic",
        "lib/GLPI/Agent/Task/Inventory/Generic.pm", "lib/GLPI/Agent/Task/Inventory/Module.pm",
        "lib/GLPI/Agent/Task/Inventory/Provider.pm", "lib/GLPI/Agent/Task/Inventory/Version.pm",
        "lib/GLPI/Agent/Task/Inventory/AccessLog.pm", "lib/GLPI/Agent/Task/Inventory/Vmsystem.pm"]),
    ("inventory-linux", "Linux inventory modules", "linux", [
        "lib/GLPI/Agent/Task/Inventory/Linux", "lib/GLPI/Agent/Task/Inventory/Linux.pm"]),
    ("inventory-win32", "Windows inventory modules", "windows", [
        "lib/GLPI/Agent/Task/Inventory/Win32", "lib/GLPI/Agent/Task/Inventory/Win32.pm"]),
    ("inventory-macos", "macOS inventory modules", "macos", [
        "lib/GLPI/Agent/Task/Inventory/MacOS", "lib/GLPI/Agent/Task/Inventory/MacOS.pm"]),
    ("inventory-virtualization", "Hypervisor and container inventory", "all", [
        "lib/GLPI/Agent/Task/Inventory/Virtualization", "lib/GLPI/Agent/Task/Inventory/Virtualization.pm"]),
    ("deploy", "Deploy task: package download, checks, actions, P2P", "all", [
        "lib/GLPI/Agent/Task/Deploy.pm", "lib/GLPI/Agent/Task/Deploy"]),
    ("collect", "Collect task: registry, WMI, file and command collection", "all", [
        "lib/GLPI/Agent/Task/Collect.pm", "lib/GLPI/Agent/Task/Collect"]),
    ("remoteinventory", "RemoteInventory task: inventory over SSH/WinRM", "all", [
        "lib/GLPI/Agent/Task/RemoteInventory.pm", "lib/GLPI/Agent/Task/RemoteInventory"]),
    ("snmp-core", "SNMP engine, device model, NetDiscovery and NetInventory tasks", "all", [
        "lib/GLPI/Agent/SNMP.pm", "lib/GLPI/Agent/SNMP/Device.pm", "lib/GLPI/Agent/SNMP/Device",
        "lib/GLPI/Agent/SNMP/Hardware.pm", "lib/GLPI/Agent/SNMP/Hardware", "lib/GLPI/Agent/SNMP/Live.pm",
        "lib/GLPI/Agent/SNMP/Mock.pm", "lib/GLPI/Agent/SNMP/Security", "lib/GLPI/Agent/SNMP/MibSupport.pm",
        "lib/GLPI/Agent/SNMP/MibSupportTemplate.pm", "lib/GLPI/Agent/Task/NetDiscovery.pm",
        "lib/GLPI/Agent/Task/NetDiscovery", "lib/GLPI/Agent/Task/NetInventory.pm",
        "lib/GLPI/Agent/Task/NetInventory", "lib/GLPI/Agent/Tools/SNMP.pm", "lib/GLPI/Agent/Tools/Network.pm"]),
    ("snmp-mibsupport", "Per-vendor SNMP MIB support modules", "all", [
        "lib/GLPI/Agent/SNMP/MibSupport"]),
    ("esx", "ESX task and VMware SOAP client", "all", [
        "lib/GLPI/Agent/Task/ESX.pm", "lib/GLPI/Agent/Task/ESX", "lib/GLPI/Agent/SOAP"]),
    ("wakeonlan", "WakeOnLan task", "all", [
        "lib/GLPI/Agent/Task/WakeOnLan.pm", "lib/GLPI/Agent/Task/WakeOnLan"]),
    ("iec61850", "IEC 61850 support", "all", ["lib/GLPI/Agent/IEC61850", "lib/GLPI/Agent/IEC61850.pm"]),
    ("packaging", "Installers and packaging (not Perl modules): rpm/deb/AppImage, MSI, macOS pkg", "all", [
        "contrib", "debian", "snap", "src"]),
    # Outside the chosen targets – recorded so the plan can state them as out of scope.
    ("legacy-unix", "AIX, HP-UX, Solaris and BSD inventory and helpers", "out-of-scope", [
        "lib/GLPI/Agent/Task/Inventory/AIX", "lib/GLPI/Agent/Task/Inventory/AIX.pm",
        "lib/GLPI/Agent/Task/Inventory/HPUX", "lib/GLPI/Agent/Task/Inventory/HPUX.pm",
        "lib/GLPI/Agent/Task/Inventory/Solaris", "lib/GLPI/Agent/Task/Inventory/Solaris.pm",
        "lib/GLPI/Agent/Task/Inventory/BSD", "lib/GLPI/Agent/Task/Inventory/BSD.pm",
        "lib/GLPI/Agent/Tools/AIX.pm", "lib/GLPI/Agent/Tools/HPUX.pm",
        "lib/GLPI/Agent/Tools/Solaris.pm", "lib/GLPI/Agent/Tools/BSD.pm"]),
]

CODE_SUFFIXES = {".pm", ".pl", ".go", ".sh", ".vbs", ""}
CORE_MODULES = {
    "strict", "warnings", "parent", "base", "constant", "utf8", "lib", "integer", "vars",
    "English", "Exporter", "Carp", "Data::Dumper", "Encode", "Getopt::Long", "Pod::Usage",
    "Cwd", "Config", "Fcntl", "IO::Handle", "List::Util", "Scalar::Util", "Storable",
    "Time::Local", "Time::HiRes", "Sys::Hostname", "Sys::Syslog", "Memoize", "bytes", "overload",
}

USE_RE = re.compile(r"^\s*(?:use|require)\s+([A-Z][\w:]+)", re.M)
DYN_REQUIRE_RE = re.compile(r"([A-Z][\w]+(?:::\w+)+)->(?:require|use)\b")
CMD_RE = re.compile(r"""command\s*=>\s*["']([^"'\s|;]+)""")
CANRUN_RE = re.compile(r"""canRun\(\s*["']([^"']+)["']""")
WMI_RE = re.compile(r"""class\s*=>\s*["'](Win32_\w+|MSFT_\w+|CIM_\w+|\w*_\w+)["']""")
WINMOD_RE = re.compile(r"(?<![:\w])(Win32::[A-Z]\w+(?:::\w+)*)")
THREAD_RE = re.compile(r"\b(threads(?:::shared)?|Thread::\w+|Parallel::ForkManager|fork\(\)|Win32::Job)\b")
FILE_RE = re.compile(r"""["'](/(?:proc|sys|etc|dev|var|usr|Library|System)/[\w./*-]+)""")


def is_code(path: Path) -> bool:
    return path.is_file() and path.suffix in CODE_SUFFIXES and ".git" not in path.parts


def files_under(rel: str):
    p = LEGACY / rel
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(f for f in p.rglob("*") if is_code(f))
    return []


def loc(path: Path) -> int:
    try:
        return sum(1 for _ in path.open(errors="replace"))
    except OSError:
        return 0


def assign_files():
    """Map each file to exactly one area: the most specific matching path wins."""
    owner = {}
    for area_id, _title, _scope, paths in AREAS:
        for rel in paths:
            for f in files_under(rel):
                depth = len(Path(rel).parts)
                if f not in owner or depth > owner[f][1]:
                    owner[f] = (area_id, depth)
    by_area = {a[0]: [] for a in AREAS}
    for f, (area_id, _) in owner.items():
        by_area[area_id].append(f)
    return by_area


TEST_MOD_RE = re.compile(r"\b(GLPI::Agent(?:::\w+)*)")


def tests_by_area(by_area):
    """Attribute each test file to the area of the most specific module it names."""
    module_area = {}
    for area_id, files in by_area.items():
        for f in files:
            try:
                rel = f.relative_to(LEGACY / "lib")
            except ValueError:
                continue
            module_area["::".join(rel.with_suffix("").parts)] = area_id
    result = {area_id: [] for area_id in by_area}
    for t in sorted((LEGACY / "t").rglob("*.t")):
        named = [m for m in set(TEST_MOD_RE.findall(t.read_text(errors="replace"))) if m in module_area]
        # Helper libraries are named by nearly every test; prefer anything else
        specific = [m for m in named if "::Tools" not in m and not m.endswith(("::Logger", "::Inventory", "::Config"))]
        pick = max(specific or named, key=len, default=None)
        if pick:
            result[module_area[pick]].append(t)
    return result


def top(counter: Counter, n: int) -> str:
    return ", ".join(f"`{k}` ({v})" if v > 1 else f"`{k}`" for k, v in counter.most_common(n)) or "–"


def main() -> int:
    if not LIB.is_dir():
        print(f"legacy agent not found at {LEGACY}", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    by_area = assign_files()
    area_tests = tests_by_area(by_area)

    all_lib = [f for f in (LEGACY / "lib").rglob("*.pm")]
    assigned = {f for fs in by_area.values() for f in fs}
    unassigned = sorted(f for f in all_lib if f not in assigned)

    rows, tsv = [], []
    for area_id, title, scope, paths in AREAS:
        files = sorted(by_area[area_id])
        if not files:
            continue
        sizes = {f: loc(f) for f in files}
        total = sum(sizes.values())
        text = "\n".join(f.read_text(errors="replace") for f in files if f.suffix in {".pm", ".pl", ""})

        mods = Counter(m for m in USE_RE.findall(text) + DYN_REQUIRE_RE.findall(text)
                       if not m.startswith("GLPI::") and m not in CORE_MODULES and not m.startswith("Win32"))
        cmds = Counter(n for n in (re.split(r"[/\\]+", c)[-1] for c in CMD_RE.findall(text) + CANRUN_RE.findall(text)
                               if not c.startswith("$")) if n and "$" not in n)
        wmi = Counter(WMI_RE.findall(text))
        winmods = Counter(WINMOD_RE.findall(text))
        conc = Counter(THREAD_RE.findall(text))
        sysfiles = Counter(FILE_RE.findall(text))
        tests = area_tests[area_id]

        rows.append(f"| `{area_id}` | {scope} | {len(files)} | {total} | {len(tests)} | {title} |")
        tsv.append(f"{area_id}\t{scope}\t{total}\t{' '.join(paths)}")

        d = [f"### `{area_id}` – {title}", "",
             f"- Scope: {scope} · {len(files)} files · {total} lines",
             f"- Paths: {', '.join('`legacy/' + p + '`' for p in paths if (LEGACY / p).exists())}",
             "- Largest files: " + ", ".join(
                 f"`{f.relative_to(LEGACY)}` ({n})" for f, n in sorted(sizes.items(), key=lambda kv: -kv[1])[:8]),
             f"- CPAN/non-core modules: {top(mods, 20)}",
             f"- External commands run: {top(cmds, 40)}"]
        if sysfiles:
            d.append(f"- System paths read: {top(sysfiles, 25)}")
        if wmi:
            d.append(f"- WMI classes queried: {top(wmi, 40)}")
        if winmods:
            d.append(f"- Win32 Perl modules: {top(winmods, 20)}")
        if conc:
            d.append(f"- Concurrency primitives: {top(conc, 10)}")
        if tests:
            shown = ", ".join(f"`{t.relative_to(LEGACY)}`" for t in tests[:12])
            d.append(f"- Legacy tests ({len(tests)}): {shown}{' …' if len(tests) > 12 else ''}")
        else:
            d.append("- Legacy tests: none name this area's modules – search `legacy/t` and `legacy/resources`")
        d[0] = f"# Inventory: `{area_id}` – {title}"
        d.insert(1, "")
        d.insert(2, "Generated by `scripts/legacy-inventory.py` – do not edit by hand.")
        (OUT / "inventory").mkdir(exist_ok=True)
        (OUT / "inventory" / f"{area_id}.md").write_text("\n".join(d) + "\n")

    fixtures = sorted(p for p in (LEGACY / "resources").iterdir() if p.is_dir())
    fixture_rows = [f"| `legacy/resources/{p.name}` | {sum(1 for f in p.rglob('*') if f.is_file())} |" for p in fixtures]

    total_loc = sum(loc(f) for f in all_lib)
    md = [
        "# Legacy inventory: GLPI Agent (Perl)",
        "",
        "Generated by `scripts/legacy-inventory.py` – do not edit by hand. Facts only.",
        "",
        f"- Port targets: {TARGETS}. Areas marked `out-of-scope` serve other platforms.",
        f"- Perl modules: {len(all_lib)} files, {total_loc} lines under `legacy/lib`.",
        f"- Test files: {sum(1 for _ in (LEGACY / 't').rglob('*.t'))} under `legacy/t`; fixtures under `legacy/resources`.",
        "- Run the legacy agent: `scripts/legacy-agent.sh --help`; its tests: `scripts/legacy-test.sh <t/file.t>`.",
        "",
        "## Areas",
        "",
        "Each area is one survey unit (`/survey <id>`). Scope `linux`/`windows`/`macos` means the",
        "code only runs there; `all` means it is shared. Facts for one area – largest files,",
        "CPAN modules, external commands, system APIs, tests – are in `docs/port/inventory/<id>.md`.",
        "",
        "| Area | Scope | Files | Lines | Tests | What it is |",
        "|---|---|---:|---:|---:|---|",
        *rows,
        "",
        "## Test fixtures",
        "",
        "Captured command output and sample files the legacy tests parse. They are the",
        "raw material for behaviour-equivalence tests in the port.",
        "",
        "| Directory | Files |",
        "|---|---:|",
        *fixture_rows,
        "",
    ]
    if unassigned:
        md += ["## Unassigned modules", "",
               "These files matched no area – assign them in `scripts/legacy-inventory.py`.", "",
               *[f"- `{f.relative_to(LEGACY)}` ({loc(f)})" for f in unassigned], ""]

    (OUT / "legacy-inventory.md").write_text("\n".join(md))
    (OUT / "areas.tsv").write_text("\n".join(tsv) + "\n")
    print(f"wrote {OUT / 'legacy-inventory.md'} ({len(rows)} areas, {len(unassigned)} unassigned modules)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
