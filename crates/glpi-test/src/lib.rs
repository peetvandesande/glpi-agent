//! Golden equivalence harness for the port (WP-01, `docs/port/PLAN.md` §2/§6).
//!
//! This crate is test support only: it lets every work package verify its
//! Rust code against the Perl oracle.
//!
//! * [`workspace_root`], [`scripts_dir`] and [`legacy_resources`] locate the
//!   checkout. The Perl fixture tree is always used **in place** – never
//!   copied, never edited – and resolves workspace-relative, with the
//!   `GLPI_LEGACY_RESOURCES` environment variable as an override.
//! * [`legacy_agent`] and [`legacy_test`] wrap `scripts/legacy-agent.sh` and
//!   `scripts/legacy-test.sh`, capturing exit status, stdout and stderr.
//! * [`GoldenStore`] holds the stored golden outputs (default: `goldens/` at
//!   the workspace root, overridable with `GLPI_GOLDENS`) and compares
//!   actual output against them with a line diff ([`diff_lines`]).
//!
//! Goldens are blessed from live Perl runs with the `glpi-golden` binary in
//! this crate:
//!
//! ```sh
//! # store the document written by a local inventory run:
//! cargo run -p glpi-test --bin glpi-golden -- \
//!     bless local-inventory.json -- --local /tmp/inv --json
//!
//! # diff any file against a stored golden (exit 1 on mismatch, full diff):
//! cargo run -p glpi-test --bin glpi-golden -- \
//!     compare local-inventory.json actual.json
//! ```

use std::io;
use std::path::{Path, PathBuf};
use std::process::Command;

/// The workspace root: the directory holding the workspace `Cargo.toml` and
/// the `legacy/` tree. Found by walking up from this crate's manifest
/// directory, so the harness works wherever the workspace is checked out.
///
/// # Panics
///
/// If no ancestor of this crate carries a `Cargo.toml` (broken checkout).
pub fn workspace_root() -> PathBuf {
    for ancestor in Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().skip(1) {
        if ancestor.join("Cargo.toml").is_file() {
            return ancestor.to_path_buf();
        }
    }
    panic!(
        "glpi-test: no Cargo.toml found above {manifest} – not a GLPI port workspace?",
        manifest = env!("CARGO_MANIFEST_DIR")
    );
}

/// The `scripts/` directory of the port (home of `legacy-agent.sh`,
/// `legacy-test.sh`, `check.sh`).
pub fn scripts_dir() -> PathBuf {
    workspace_root().join("scripts")
}

/// The Perl fixture tree, used in place.
///
/// Resolves `$GLPI_LEGACY_RESOURCES` when set, otherwise
/// `<workspace_root>/legacy/resources`.
///
/// # Panics
///
/// If the directory does not exist: a missing fixture tree is a checkout
/// problem, and callers should fail loudly rather than invent fixtures.
pub fn legacy_resources() -> PathBuf {
    match std::env::var("GLPI_LEGACY_RESOURCES") {
        Ok(dir) if !dir.is_empty() => {
            let path = PathBuf::from(dir);
            assert!(
                path.is_dir(),
                "GLPI_LEGACY_RESOURCES points at a missing directory: {path:?}"
            );
            path
        }
        _ => {
            let path = workspace_root().join("legacy").join("resources");
            assert!(
                path.is_dir(),
                "legacy fixture tree not found at {}",
                path.display()
            );
            path
        }
    }
}

/// The newest `*.json`, `*.xml` or `*.html` file in `dir`, by modification
/// time. A `scripts/legacy-agent.sh --local <dir>` run writes its document
/// under a name that carries a timestamp, so callers find it this way.
pub fn latest_inventory_file(dir: &Path) -> Option<PathBuf> {
    let entries = std::fs::read_dir(dir).ok()?;
    let mut best: Option<(std::time::SystemTime, PathBuf)> = None;
    for entry in entries.flatten() {
        let path = entry.path();
        let is_document = path
            .extension()
            .and_then(|ext| ext.to_str())
            .is_some_and(|ext| matches!(ext, "json" | "xml" | "html"));
        if !is_document {
            continue;
        }
        let mtime = entry.metadata().ok()?.modified().ok()?;
        if best.as_ref().is_none_or(|(time, _)| mtime > *time) {
            best = Some((mtime, path));
        }
    }
    best.map(|(_, path)| path)
}

/// Captured output of a command run through this harness.
#[derive(Debug)]
pub struct Run {
    /// The command line that was run (program + arguments), for failures.
    pub command: Vec<String>,
    /// Standard output, lossily converted to UTF-8.
    pub stdout: String,
    /// Standard error, lossily converted to UTF-8.
    pub stderr: String,
    /// Exit status (`-1` if the process was killed by a signal).
    pub status: i32,
}

impl Run {
    /// `true` if the command exited 0.
    pub fn ok(&self) -> bool {
        self.status == 0
    }

    /// If this run is a Perl command that died before doing anything because
    /// a module is missing from the Perl environment, the module path as
    /// Perl reports it (e.g. `Data/UUID.pm`), from the standard
    /// `Can't locate DATA/UUID.pm in @INC` diagnostic. `None` otherwise.
    ///
    /// Used to distinguish "the oracle is unavailable in this environment"
    /// (for example, the minimal Perl of the Linux test container) from a
    /// real failure.
    pub fn perl_missing_module(&self) -> Option<&str> {
        self.stderr.lines().find_map(|line| {
            let rest = line.strip_prefix("Can't locate ")?;
            let (module, _) = rest.split_once(" in @INC")?;
            Some(module)
        })
    }

    /// Panic – with the full command, status, stdout and stderr – if the
    /// command did not exit 0. `what` is a short description for the message.
    #[track_caller]
    pub fn assert_ok(self, what: &str) -> Self {
        if self.ok() {
            return self;
        }
        panic!(
            "{what}: `{cmd}` failed with status {status}\n--- stdout ---\n{stdout}--- stderr ---\n{stderr}",
            cmd = self.command.join(" "),
            status = self.status,
            stdout = self.stdout,
            stderr = self.stderr,
        );
    }
}

/// Run `scripts/legacy-agent.sh` with the given arguments – the Perl oracle
/// agent. The scripts source `scripts/env.sh` themselves, so PATH and
/// `PERL5LIB` are set up regardless of the caller's environment.
pub fn legacy_agent(args: &[&str]) -> Run {
    run_script("legacy-agent.sh", args)
}

/// Run `scripts/legacy-test.sh` with the given arguments – the Perl test
/// runner for `legacy/t`.
pub fn legacy_test(args: &[&str]) -> Run {
    run_script("legacy-test.sh", args)
}

fn run_script(name: &str, args: &[&str]) -> Run {
    run_program(&scripts_dir().join(name), args)
}

/// Run any program, capturing output. POSIX shell scripts (`.sh`) are
/// executed through `bash`; everything else is executed directly.
///
/// There is deliberately no timeout: every caller runs short-lived commands
/// (oracle runs are short by design, on the order of seconds).
pub fn run_program(program: &Path, args: &[&str]) -> Run {
    let is_script = program.extension().and_then(|ext| ext.to_str()) == Some("sh");
    let mut command = if is_script {
        let mut c = Command::new("bash");
        c.arg(program);
        c
    } else {
        Command::new(program)
    };
    let mut line = if is_script {
        format!("bash {}", program.display())
    } else {
        program.display().to_string()
    };
    for arg in args {
        command.arg(arg);
        line.push(' ');
        line.push_str(arg);
    }
    let output = command
        .output()
        .unwrap_or_else(|error| panic!("glpi-test: failed to run `{line}`: {error}"));
    Run {
        command: vec![line],
        stdout: String::from_utf8_lossy(&output.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&output.stderr).into_owned(),
        status: output.status.code().unwrap_or(-1),
    }
}

/// Stored golden outputs: the saved oracle results that later work packages
/// diff their Rust output against.
#[derive(Debug, Clone)]
pub struct GoldenStore {
    dir: PathBuf,
}

impl GoldenStore {
    /// A store rooted at an explicit directory (used by tests with
    /// temporary directories).
    pub fn new(dir: impl Into<PathBuf>) -> Self {
        Self { dir: dir.into() }
    }

    /// The conventional store's root: `$GLPI_GOLDENS` if set, otherwise
    /// `goldens/` at the workspace root. That store is version-controlled –
    /// goldens are the saved oracle outputs, part of the port's evidence –
    /// except `goldens/local-*`: goldens captured from a live machine stay
    /// out of git (they identify the host) and are blessed locally.
    pub fn store_root() -> PathBuf {
        match std::env::var("GLPI_GOLDENS") {
            Ok(dir) if !dir.is_empty() => PathBuf::from(dir),
            _ => workspace_root().join("goldens"),
        }
    }

    /// The directory this store keeps its goldens in.
    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// The path a golden with `name` is stored at.
    pub fn path_for(&self, name: &str) -> PathBuf {
        self.dir.join(name)
    }

    /// Whether a golden with `name` is stored.
    pub fn exists(&self, name: &str) -> bool {
        self.path_for(name).is_file()
    }

    /// Store (or replace) a golden, creating parent directories as needed.
    /// Returns the stored path.
    ///
    /// # Panics
    ///
    /// On filesystem errors.
    pub fn bless(&self, name: &str, content: &str) -> PathBuf {
        let path = self.path_for(name);
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).unwrap_or_else(|error| {
                panic!("glpi-test: cannot create {}: {error}", parent.display())
            });
        }
        std::fs::write(&path, content)
            .unwrap_or_else(|error| panic!("glpi-test: cannot write {}: {error}", path.display()));
        path
    }

    /// Load a stored golden.
    pub fn load(&self, name: &str) -> Result<String, io::Error> {
        std::fs::read_to_string(self.path_for(name))
    }

    /// Assert that `actual` equals the stored golden `name`. On mismatch,
    /// panic with a line diff (at most 100 lines per side, with the full
    /// line counts). `what` is a short description for the message.
    #[track_caller]
    pub fn assert_equals(&self, name: &str, actual: &str, what: &str) {
        let expected = self
            .load(name)
            .unwrap_or_else(|error| panic!("glpi-test: cannot load golden {name}: {error}"));
        if expected == actual {
            return;
        }
        panic!(
            "{what}: does not match golden {name}\n{}",
            diff_lines(&expected, actual, 100)
        );
    }
}

impl std::default::Default for GoldenStore {
    /// The conventional, version-controlled store ([`GoldenStore::store_root`]).
    fn default() -> Self {
        Self::new(Self::store_root())
    }
}

/// Line diff of `expected` against `actual`: the common prefix and suffix
/// lines are elided, and the differing region is shown with line numbers,
/// at most `cap` lines per side (the total counts are always reported).
/// An empty string means the inputs are identical.
pub fn diff_lines(expected: &str, actual: &str, cap: usize) -> String {
    let expected: Vec<&str> = expected.lines().collect();
    let actual: Vec<&str> = actual.lines().collect();
    let mut start = 0;
    while start < expected.len() && start < actual.len() && expected[start] == actual[start] {
        start += 1;
    }
    let mut end_expected = expected.len();
    let mut end_actual = actual.len();
    while end_expected > start
        && end_actual > start
        && expected[end_expected - 1] == actual[end_actual - 1]
    {
        end_expected -= 1;
        end_actual -= 1;
    }
    if start == end_expected && start == end_actual {
        return String::new();
    }
    let mut out = String::new();
    out.push_str(&format!(
        "  {} lines expected, {} lines actual; first difference at line {}\n",
        expected.len(),
        actual.len(),
        start + 1
    ));
    let show_expected = (end_expected - start).min(cap);
    let show_actual = (end_actual - start).min(cap);
    for (offset, line) in expected[start..start + show_expected].iter().enumerate() {
        out.push_str(&format!("  -{}: {line}\n", start + offset + 1));
    }
    if end_expected - start > cap {
        out.push_str(&format!(
            "  … {} more expected lines …\n",
            end_expected - start - cap
        ));
    }
    for (offset, line) in actual[start..start + show_actual].iter().enumerate() {
        out.push_str(&format!("  +{}: {line}\n", start + offset + 1));
    }
    if end_actual - start > cap {
        out.push_str(&format!(
            "  … {} more actual lines …\n",
            end_actual - start - cap
        ));
    }
    out
}
