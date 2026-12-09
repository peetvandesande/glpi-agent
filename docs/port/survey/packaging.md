# Survey: packaging

Area: build and distribution of the agent — the Linux self-installer,
RPM, Debian, Snap and AppImage packaging, Windows MSI, macOS pkg/DMG, and
the Go `glpi-injector` helper. This area is build tooling, not runtime code:
the port decision is about how the *packaging* is done from Rust sources, and
whether any of it needs C++.

## Scope notes

- `contrib/netdisco/netdisco_2_glpi.sh` is a Netdisco-to-GLPI database
  migration helper, not packaging. Recommend dropping it from the port
  (record as dropped in the plan).
- `src/cmd/glpi-injector/main.go` is a standalone Go CLI shipped inside the
  packages (file list in `legacy/contrib/unix/glpi-agent.spec:223`, present in
  debs/snap too). See sub-part 8.

## 1. Linux self-installer

Files: `legacy/contrib/unix/glpi-agent-linux-installer.pl` (83 L),
`legacy/contrib/unix/installer/{InstallerVersion,LinuxDistro,RpmDistro,
DebDistro,SnapInstall,Getopt,Archive}.pm`, and the build script
`legacy/contrib/unix/make-linux-installer.sh` (233 L).

### How it works

`make-linux-installer.sh` assembles a single self-contained Perl script:

- Copies RPMs to `pkg/rpm`, debs to `pkg/deb`, the snap to `pkg/snap`, and
  `--deps` files to `pkg/rpm/deps` — note the deb deps are copied to
  `pkg/rpm/deps`, a pre-existing bug
  (`legacy/contrib/unix/make-linux-installer.sh:129-131`). Config files
  (`*.cfg`, `*.pem`, `*.crt`) go to `config/`.
- Emits one Perl file: an inline `InstallerVersion` module (VERSION/DISTRO
  constants), the six `installer/*.pm` sources with their trailing `1;`
  stripped (`grep -Ev "^1;$"`), an `@files` manifest of
  `[ path => size ]` pairs, the base script (`use lib`/shebang stripped), and
  the raw file payloads after `__DATA__`
  (`legacy/contrib/unix/make-linux-installer.sh:163-220`). Validates with
  `perl -c` (163-226). Output name
  `glpi-agent-$VERSION-$DISTRO-installer.pl`.

### Runtime behaviour

- Requires root: `id -u` check in the installer main
  (`legacy/contrib/unix/glpi-agent-linux-installer.pl:47-51`).
- Extracts the embedded files to the CWD, then runs
  `yum/dnf/zypper/apt-get -y install` on the local package files; distro
  choice via `LinuxDistro->detect` reading `/etc/os-release`.
- `DebDistro.pm` (264 L) handles apt vs yum/dnf/zypper per distro family and
  writes the agent config to `/etc/glpi-agent/conf.d/00-install.cfg`.
- `RpmDistro.pm` cron option edits
  `/etc/sysconfig/glpi-agent` via `sed -i s/=none/=cron/`
  (`legacy/contrib/unix/installer/RpmDistro.pm:341-355`); OpenSUSE logic adds
  the `devel:languages:perl` repository (`RpmDistro.pm:248-269`) —
  droppable for the port since the Rust binary has no perl dependencies.
- `SnapInstall.pm` (156 L) supports installing the snap from the same
  payload.
- `--clean` = `rm -rf /etc/glpi-agent /var/lib/glpi-agent`.
- Likely bug: `LinuxDistro.pm` matches config files in the archive with
  `^config/` at one site and `^confs/` at another
  (`legacy/contrib/unix/installer/LinuxDistro.pm:335` vs `:393`).
- `Getopt.pm` (224 L) is a bespoke option parser for the installer; options
  include distro selection, deps, clean, and target paths.

### Port notes

The "Perl embeds packages" trick is trivially replaced by a Rust
self-extracting installer: one static binary carrying the tarball payload
(`include_bytes!` or a generated module), extracting to a temp dir and
shelling out to `dnf -i` / `apt-get -i` / `snap install` on the local files.
Distro detection is ~50 lines reading `/etc/os-release`. No C++ anywhere.
Open questions: whether the installer should keep the snap path at all, and
the exact option set to preserve for drop-in compatibility (see Open
questions).

## 2. RPM / AppImage / portable (Linux, non-installer)

Files: `legacy/contrib/unix/glpi-agent.spec` (371 L),
`glpi-agent-rpm-build.sh` (167 L, structure only), `make-linux-appimage.sh`
(301 L), `glpi-agent-appimage-hook` (659 L, sample only),
`glpi-agent-portable.sh` (136 L), `install-deb.sh` (147 L).

### glpi-agent.spec

- Version extracted from `GLPI::Agent::Version` via a `perl -Ilib` one-liner
  (`legacy/contrib/unix/glpi-agent.spec:10`). For the Rust port this becomes
  the Cargo workspace version.
- `BuildArch: noarch` (`:27`) — will stay noarch (or better, arch-specific
  native) for the Rust binary.
- Perl Requires: `perl(LWP)`, `Net::SSLeay`, etc. (`:14-26`) — all disappear
  with the port.
- Subpackages: `task-esx`, `task-network`, `task-deploy`, `task-wakeonlan`,
  `task-collect`, `cron` (`:81-124`); the cron subpackage Requires `cronie`
  (`:121`).
- `%prep` strips `./inc`, sed-rewrites `etc/agent.cfg` (logger syslog,
  `include conf.d`) (`:138-142`); generates `/etc/sysconfig/glpi-agent` with
  `AGENTMODE[0]=none` (`:144-173`).
- `%preun` runs `systemctl --no-reload disable --now` (`:297-301`); `%postun`
  `systemctl try-restart` on upgrade (`:303-307`). These scriptlets carry
  over almost verbatim to a native package.
- `%files` enumerates every Perl module explicitly (`:206-295`) and includes
  `glpi-injector` (`:223`).

### AppImage / portable

`make-linux-appimage.sh` (301 L) and `glpi-agent-appimage-hook` (659 L) build
an AppImage bundling the Perl agent; the hook carries the runtime
environment. Not fully read — see Open questions. For a static Rust binary
the AppImage collapses to a plain static binary (or a trivial AppImage with
no interpreter), which is a simplification, not a port. `install-deb.sh`
(147 L) is an end-user helper: downloads debs for the running distro from
GitHub releases (`BaseUrl .../releases/download/$shortversion/`, `:52`),
`dpkg -i`s them, writes `/etc/glpi-agent/conf.d/config.cfg` from a
`--agentconfig` pipe-separated option (`:136`) and does
`service glpi-agent start` (`:139`).

## 3. Debian

Files: `debian/rules` (55 L), `debian/control` (175 L), maintainer scripts
`debian/glpi-agent.{postinst,postrm,purge,cruft,manpages,docs,dirs}` (the
postinst/postrm not yet read — see Open questions),
`debian/patches/simpler-setup-module.patch`.

- `rules` uses dh/debhelper 13 (`:9`); builds IEC 61850 1.6.1 from a
  `g-bougard/libiec61850` tarball with SWIG perl5 + gcc, hardening flags,
  producing `libiec61850-glpi-agent` — the only `Architecture: any` package
  (`rules:5-51`, `control:167-175`). With a Rust agent the SWIG binding
  disappears and the IEC 61850 binding must be done in Rust (that is the
  `hardware-inventory` area's concern, not packaging's).
- `dh_builddeb -- -Zgzip` for old distros (`rules:54-55`); TEST_FILES
  restricted (`rules:15-16`); service sed strips `syslog.target` (`:34`).
- `control` declares five packages, `Architecture: all` except
  `libiec61850-glpi-agent`.

## 4. Snap

Files: `legacy/snap/snapcraft.yaml` (218 L), `legacy/snap/hooks/configure`
(84 L).

- base `core24`, classic confinement, amd64 only (`:19-24`).
- Daemon app: `glpi-agent --listen --no-fork --daemon`, restart on-success
  with 10 s backoff (`:67-74`).
- Perl 5.44.0 part with `-Dprefix=/usr/share/glpi-agent -Duserelocatableinc`
  (`:91-95`), a cpanm module list (`:107-118`), and an in-snap SWIG
  IEC 61850 1.6.1 build (`:119-133`). All of this is replaced by one Rust
  static binary part.
- Agent part: `LOCALSTATEDIR=/var/snap/glpi-agent/common` (`:182-184`),
  appends `include /var/snap/glpi-agent/current` to agent.cfg (`:190`),
  rewrites plugin cfg includes and `glpi-*` shebangs (`:192-196`). Grade
  `devel` for `-dev/-git/-beta/-test` versions (`:174-181`).
- `hooks/configure` (84 L) maps `snap set` keys to
  `$SNAP_DATA/<key>.cfg` files (default-value list at `:47-75`) and restarts
  the daemon on change (`:77-82`). This hook carries over unchanged in
  spirit; the key list is a compatibility contract.

## 5. Windows MSI

Files: `legacy/contrib/windows/glpi-agent-packaging.pl`,
`glpi-agent-extlibs-build.pl` (812 L, structure sampled),
`packaging/{PerlBuildJob,ToolchainBuildJob,setup,CustomCodeSigning}.pm`
(not yet read), `packaging/tools/ca/dll/customaction.cpp`, `jobfiles/*`
(sampled), vendored libssh2 CVE patches (per inventory).

- `glpi-agent-packaging.pl` reimplements Perl::Dist::Strawberry steps with
  custom Step packages (InstallPerlCore, Update, OutputMSI, Test, ToolChain,
  InstallModules, Github, BuildModule; `:26, 168-600`). It hacks `$INC` for
  the step modules (`:26`) and fakes a `wixbin` directory for WiX 3.11
  detection (`:28-34`). The OutputMSI step drives WiX to produce the MSI.
- MSI version coercion: the MSI version must be 3-part, so a 4-part agent
  version `v1.v2.v3.v4` becomes `v1.v2.(v3*1000+v4)`
  (`legacy/contrib/windows/glpi-agent-packaging.pl:603-605`). Preserve this
  rule.
- `glpi-agent-extlibs-build.pl` builds external C libraries (toolchain +
  libssh2 et al.) via jobfiles, with `ToolchainBuildJob`,
  `load_jobfile` (`:153`), `prepare_build_ENV` (`:162`),
  `CustomActionDllBuildJob` and `CustomCodeSigning` imports. Not fully read.
- `customaction.cpp` is the one C++ file in the area: a vendored WiX
  custom-action DLL. `CheckElevatedCustomAction` entry point (`:38`) calls
  `OpenProcessToken`/`GetTokenInformation` (`:12-17`) to check elevation.
  This is a small, standard MSI custom action.

### Port notes

For a Rust agent the whole Strawberry pipeline (build Perl, install CPAN
modules, build C libs) disappears. What remains is: authoring a Windows MSI
(or a different installer) for a static Rust binary, plus signing. Options
are: keep WiX (MSI authoring as an external tool call, no Rust crate
needed; `candle`/`light` invoked from the build script), or a Rust MSI
authoring approach. See Open questions — I have not confirmed a maintained
crate for MSI authoring. The only C++ candidate is keeping `customaction.cpp`
as-is under WiX; its elevation check may be replaceable by the standard MSI
`RunAs`/`RequestedPrivileges` attributes, which would make the C++
unnecessary. Recommendation: decide in the plan; default is no C++.

## 6. macOS pkg / DMG

Files: `legacy/contrib/macosx/glpi-agent-packaging.sh` (633 L, fully read),
`contrib/macosx/scripts/{preinstall,postinstall,uninstaller.sh}`,
`munkipkg.patch` (skimmed).

- Builds static zlib 1.4, relocatable Perl 5.44.0
  (`-Duserelocatableinc`, prefix `/Applications/GLPI-Agent`, `:107, :198`),
  and static OpenSSL 3.5.10. Deployment targets: 10.12 x86_64 / 11.0 arm64
  (`:69, :74`). The `dmidecode` helper is excluded on arm64 (`:131`).
- Downloads munkipkg from the fork `g-bougard/munki-pkg`
  (branch `used-by-glpi-agent`) at build time (`:112-120`) and builds a
  distribution pkg + DMG (HFS+, via `hdiutil`, `:624`).
- agent.cfg is sed-edited at build time: `scan-homedirs=1`,
  `scan-profiles=1`, `httpd-trust=127.0.0.1`, `logger=File`,
  `logfile=/var/log/glpi-agent.log`, `tasks=inventory` (`:427-440`).
- `build-info.plist` carries signing/notarization info (`:443-502`);
  notarization failure is bypassed for `nightly-*` tags (`:599-608`);
  `product-requirements.plist` pins OS + arch (`:504-519`); minimal GUI
  `Distribution.xml` (`:541-562`). Payload under `/Applications/GLPI-Agent`
  with `Contents/Info.plist` (`:565-591`).
- `preinstall` stops the old `org.glpi-project.glpi-agent.plist` daemon and
  saves conf/var to `glpi-agent-conf-on-upgrade.tar` (`:47-50`). `postinstall`
  installs the LaunchDaemon `com.teclib.glpi-agent`, relocates hardcoded
  paths if the destination differs from `/` (`:36-46`), hides files with
  `chflags hidden` (`:93`), and uses `launchctl bootstrap` on macOS ≥ 13.
  `uninstaller.sh` removes everything and ends with
  `pkgutil --forget com.teclib.glpi-agent` (`:50`).

### Port notes

Same shape, minus Perl/OpenSSL/zlib source builds: one static Rust binary
per arch, same pkg/DMG scripts, same LaunchDaemon name (compatibility). The
munkipkg fork question (pin vs replace with plain `pkgbuild`/`productbuild`)
is an Open question.

## 7. glpi-injector (Go)

`legacy/src/cmd/glpi-injector/main.go` (304 L; lines 1-200 read). Standalone
Go CLI, version 0.9 (`:20`), UA `GLPI-Injector-v0.9` (`:22`), dependency
`github.com/jessevdk/go-flags` (`:17`). POSTs a file, directory, or stdin
inventory to a server URL; flags include `-u/--url` (required),
`-R/--recursive`, `-m/--max-depth` (default 5), `-r/--remove`,
`-k/--no-ssl-check`, `--ssl-finger-print`, `--ssl-cert-subject`,
`--stdin`, `-U/--useragent` (`:24-43`). Lines 201-304 (TLS configuration,
main flow, exit codes) not yet read.

It is shipped inside every package but is not packaging machinery. Options:
port to Rust as a small second crate (HTTP + TLS, straightforward), keep
building it with Go and bundle the binary, or drop it. See Open questions.

## 8. Rust/C++ implications (summary)

- No C++ component in this area is justified. The only C++ in the tree,
  `customaction.cpp`, is a small WiX custom action; if we keep WiX it can
  either be reused unchanged or replaced by standard MSI attributes
  (`RequestedPrivileges`/`RunAs`). Rust alternatives to a C++ MSI custom
  action would be Win32 FFI from a Rust-compiled DLL, which is not cheaper.
- The packaging scripts (bash, perl, the Go tool) are build tooling: for the
  port most of them shrink dramatically because there is no interpreter to
  bundle. They can be kept as-is where they already do packaging only
  (macOS scripts, spec, debian/snap metadata), with the perl-dependent parts
  (self-installer, Windows Strawberry pipeline, AppImage hook) rewritten or
  retired.
- Compatibility contracts that survive the port: package names and
  subpackage names (debs, RPM subpackages, snap), the systemd unit,
  LaunchDaemon name `com.teclib.glpi-agent`, config file locations
  (`/etc/glpi-agent/...`, `/etc/sysconfig/glpi-agent`,
  `/var/snap/glpi-agent/common`), the MSI product code/layout only if WiX is
  kept, and the installer CLI options.

## 9. Tests

- `legacy/t/installer/linux-perl-installer.t` (565 L): distro-detection and
  installer behaviour tests using `LinuxDistro->new` with inline tempdir
  fixtures (fedora, ubuntu, almalinux, unknown-distro-dies); skipped unless
  running on Linux (`:17-18`); six tests per distro (`:516-518`);
  `use lib 'contrib/unix/installer'`. No fixture directory under
  `legacy/resources` for this area — fixtures are inline.
- `legacy/t/01compile.t:25-28` compiles the installer modules on Linux.
- No tests exist for the packaging scripts themselves (spec, snap, macOS,
  Windows).

## Open questions

1. Windows installer: do we keep WiX (external tool, `candle`/`light` from a
   build script) or use a Rust MSI authoring approach? I have not confirmed
   a maintained Rust crate for MSI authoring or MSI custom-action
   compilation; a name is needed from the human or from the plan phase.
2. Does the WiX custom action need to stay as `customaction.cpp`, or is the
   MSI `RequestedPrivileges`/`RunAs` attribute enough to replace the
   `CheckElevatedCustomAction` logic? (Requires reading the rest of
   `customaction.cpp` and the WXS templates, which were not fully read.)
3. `glpi-injector`: port to Rust (second crate), keep building with Go and
   bundle the prebuilt binary, or drop it? It is listed in the spec file
   list and in the other packages, so dropping is a compatibility break.
   The TLS/exit-code behaviour (main.go lines 201-304) is unread.
4. AppImage: retire it (static Rust binary makes it redundant) or keep a
   minimal AppImage for distribution channels that expect one?
   `make-linux-appimage.sh` and `glpi-agent-appimage-hook` were only
   sampled.
5. Self-installer compatibility: which of the bespoke `Getopt.pm` options
   (224 L) must the Rust installer keep for drop-in compatibility? The full
   option list was not exhaustively transcribed.
6. macOS: pin the `g-bougard/munki-pkg` fork, or move to stock
   `pkgbuild`/`productbuild`? The fork carries patches (see
   `munkipkg.patch`, only skimmed) whose effect I have not verified.
7. Debian maintainer scripts `debian/glpi-agent.postinst` and
   `debian/glpi-agent.postrm` were not read; their exact actions (user
   creation? cron install? service start?) need transcription before the
   plan.
8. Is `contrib/netdisco/netdisco_2_glpi.sh` in scope at all? I recommend
   dropping it as a migration tool, not packaging.
9. Windows `glpi-agent-extlibs-build.pl` and the `packaging/*.pm` job
   classes were only structurally sampled; if any part of the external-libs
   build (libssh2 CVE patches etc.) is still needed for the Rust agent
   (e.g. to link a vendored C library), that work moves to the area that
   consumes those libraries, not to packaging.
