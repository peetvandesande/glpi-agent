//! Bless and inspect the stored goldens of the equivalence harness (WP-01,
//! `docs/port/PLAN.md` §2/§6).
//!
//! ```sh
//! # store a golden from a live Perl run. For `--local <dir>` runs the
//! # document the agent writes into <dir> is stored; otherwise stdout:
//! cargo run -p glpi-test --bin glpi-golden -- \
//!     bless local-inventory.json -- --local /tmp/inv --json
//!
//! # diff a file against a stored golden (exit 1, full diff, on mismatch):
//! cargo run -p glpi-test --bin glpi-golden -- compare local-inventory.json actual.json
//!
//! # print a stored golden:
//! cargo run -p glpi-test --bin glpi-golden -- show local-inventory.json
//! ```

use std::default::Default;
use std::path::Path;
use std::process::ExitCode;

use glpi_test::{diff_lines, latest_inventory_file, legacy_agent, GoldenStore};

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("bless") => bless(&args[1..]),
        Some("compare") => compare(&args[1..]),
        Some("show") => show(&args[1..]),
        _ => {
            usage();
            ExitCode::from(2)
        }
    }
}

fn usage() {
    eprintln!(
        "usage: glpi-golden <command>
  bless <name> [-- <legacy agent args>]   store a golden from a live Perl run
  compare <name> <file>                   diff a file against a stored golden
  show <name>                             print a stored golden"
    );
}

/// `bless <name> [-- <legacy agent args>]`: run the Perl agent and store its
/// output. For `--local <dir>` runs the document written into `<dir>` (the
/// newest `*.json`/`*.xml`/`*.html` file) is stored; otherwise stdout is.
fn bless(args: &[String]) -> ExitCode {
    if args.is_empty() {
        usage();
        return ExitCode::from(2);
    }
    let name = &args[0];
    let agent_args: Vec<&str> = if args.get(1).is_some_and(|arg| arg == "--") {
        args[2..].iter().map(String::as_str).collect()
    } else {
        Vec::new()
    };

    let run = legacy_agent(&agent_args);
    if !run.ok() {
        eprintln!(
            "legacy agent failed with status {}:\n{}",
            run.status, run.stderr
        );
        return if run.status < 0 {
            ExitCode::FAILURE
        } else {
            ExitCode::from(run.status as u8)
        };
    }

    let local_dir = agent_args
        .windows(2)
        .find(|pair| pair[0] == "--local")
        .map(|pair| pair[1]);
    if let Some(dir) = local_dir {
        if let Some(file) = latest_inventory_file(Path::new(dir)) {
            let content = std::fs::read_to_string(&file)
                .unwrap_or_else(|error| panic!("cannot read {}: {error}", file.display()));
            let path = GoldenStore::default().bless(name, &content);
            println!(
                "blessed {} ({} bytes) from {}",
                path.display(),
                content.len(),
                file.display()
            );
            return ExitCode::SUCCESS;
        }
        eprintln!("note: no inventory document found in {dir}; storing stdout instead");
    }

    let path = GoldenStore::default().bless(name, &run.stdout);
    println!(
        "blessed {} ({} bytes) from agent stdout",
        path.display(),
        run.stdout.len()
    );
    ExitCode::SUCCESS
}

/// `compare <name> <file>`: exit 0 and a short note when equal, otherwise the
/// full line diff on stdout and exit 1.
fn compare(args: &[String]) -> ExitCode {
    if args.len() != 2 {
        usage();
        return ExitCode::from(2);
    }
    let (name, file) = (&args[0], &args[1]);
    let store = GoldenStore::default();
    let expected = match store.load(name) {
        Ok(expected) => expected,
        Err(error) => {
            eprintln!("no golden {name}: {error}");
            return ExitCode::from(1);
        }
    };
    let actual = match std::fs::read_to_string(file) {
        Ok(actual) => actual,
        Err(error) => {
            eprintln!("cannot read {file}: {error}");
            return ExitCode::from(2);
        }
    };
    if expected == actual {
        println!("golden {name} matches {file}");
        return ExitCode::SUCCESS;
    }
    println!(
        "golden {name} does NOT match {file}:\n{}",
        diff_lines(&expected, &actual, usize::MAX)
    );
    ExitCode::from(1)
}

/// `show <name>`: print a stored golden to stdout.
fn show(args: &[String]) -> ExitCode {
    if args.len() != 1 {
        usage();
        return ExitCode::from(2);
    }
    match GoldenStore::default().load(&args[0]) {
        Ok(content) => {
            print!("{content}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("no golden {}: {error}", args[0]);
            ExitCode::from(1)
        }
    }
}
