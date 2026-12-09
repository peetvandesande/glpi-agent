//! Harness self-tests (WP-01 acceptance: `scripts/check.sh` passes on the
//! workspace; the harness produces a stored golden from
//! `scripts/legacy-agent.sh --local <tmp> --json`).

use std::default::Default;
use std::sync::{Mutex, MutexGuard};

use glpi_test::{
    diff_lines, latest_inventory_file, legacy_agent, legacy_resources, legacy_test, workspace_root,
    GoldenStore,
};

/// `GLPI_LEGACY_RESOURCES` is process-global; serialise the tests that read
/// or mutate it so the default-resolution tests cannot observe the override.
static RESOURCES_ENV: Mutex<()> = Mutex::new(());

fn resources_env() -> MutexGuard<'static, ()> {
    RESOURCES_ENV
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

#[test]
fn workspace_root_has_the_legacy_tree() {
    let root = workspace_root();
    assert!(root.join("Cargo.toml").is_file());
    assert!(root.join("legacy").is_dir());
    assert!(root.join("scripts").is_dir());
}

#[test]
fn legacy_resources_resolves_in_place() {
    let _guard = resources_env();
    let resources = legacy_resources();
    assert!(resources.is_dir());
    // Fixture trees the first ported test suites will need
    // (WP-02 archive, WP-03 config, WP-05 ssl/xml):
    for sub in ["archive", "config", "ssl", "xml"] {
        assert!(resources.join(sub).is_dir(), "fixture tree missing: {sub}");
    }
}

#[test]
fn legacy_resources_honours_the_override() {
    let _guard = resources_env();
    let tmp = tempfile::tempdir().expect("tempdir for override test");
    std::env::set_var("GLPI_LEGACY_RESOURCES", tmp.path());
    let resources = legacy_resources();
    std::env::remove_var("GLPI_LEGACY_RESOURCES");
    assert_eq!(resources, tmp.path());
}

#[test]
fn legacy_agent_runs_the_perl_oracle() {
    let mut run = legacy_agent(&["--version"]);
    if let Some(module) = run.perl_missing_module() {
        eprintln!(
            "skipped: the Perl oracle cannot run in this environment \
             (missing module {module})"
        );
        return;
    }
    run = run.assert_ok("legacy agent --version");
    assert!(
        run.stdout.contains("GLPI Agent"),
        "unexpected version output: {}",
        run.stdout
    );
}

#[test]
fn legacy_test_prints_usage_without_arguments() {
    let run = legacy_test(&[]);
    assert_eq!(run.status, 2, "stdout: {}", run.stdout);
    assert!(run.stderr.contains("usage"), "stderr: {}", run.stderr);
}

#[test]
fn golden_store_roundtrip_and_diff() {
    let tmp = tempfile::tempdir().expect("tempdir for golden store test");
    let store = GoldenStore::new(tmp.path().join("goldens"));

    assert!(!store.exists("sample"));
    store.bless("sample", "a\nb\nc\n");
    assert!(store.exists("sample"));
    assert_eq!(store.load("sample").expect("load"), "a\nb\nc\n");
    store.assert_equals("sample", "a\nb\nc\n", "identical content");

    // A mismatch must panic (caught here) and the diff must show both sides.
    let panicked = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        store.assert_equals("sample", "a\nX\nc\n", "deliberate mismatch");
    }))
    .is_err();
    assert!(panicked, "assert_equals must panic on mismatch");

    let diff = diff_lines("a\nb\nc", "a\nX\nc", 100);
    assert!(diff.contains("b"), "diff lost an expected line: {diff}");
    assert!(diff.contains("X"), "diff lost an actual line: {diff}");
    assert!(diff_lines("same\nlines", "same\nlines", 100).is_empty());
}

#[test]
fn diff_caps_long_regions_but_reports_counts() {
    let expected: String = (0..100)
        .map(|i| format!("e{i}"))
        .collect::<Vec<_>>()
        .join("\n");
    let actual: String = (0..100)
        .map(|i| format!("a{i}"))
        .collect::<Vec<_>>()
        .join("\n");
    let diff = diff_lines(&expected, &actual, 10);
    assert!(diff.contains("100 lines expected"), "{diff}");
    assert!(diff.contains("100 lines actual"), "{diff}");
    assert!(diff.contains("more expected lines"), "{diff}");
}

/// The WP-01 golden: the inventory document the Perl agent writes for
/// `--local <tmp> --json` on the dev host, stored in place under
/// `goldens/`. It must be a well-formed inventory JSON.
///
/// Host-specific goldens (`goldens/local-*`) are a live inventory of the
/// machine that blessed them – serial number, processes, environment – so
/// they are kept out of git. On a fresh clone there is none yet and this
/// check is skipped until one is blessed.
#[test]
fn stored_local_inventory_golden_is_well_formed() {
    let store = GoldenStore::default();
    let Ok(raw) = store.load("local-inventory.json") else {
        eprintln!(
            "skipped: no local golden (bless it: glpi-golden bless local-inventory.json -- --local <tmp> --json)"
        );
        return;
    };
    let doc: serde_json::Value = serde_json::from_str(&raw).expect("golden is valid JSON");
    let top = doc.as_object().expect("top-level JSON object");
    for key in ["action", "content", "deviceid", "itemtype", "partial"] {
        assert!(top.contains_key(key), "missing top-level key {key}");
    }
    assert_eq!(top["action"], serde_json::json!("inventory"));
    assert!(
        top["content"]
            .as_object()
            .is_some_and(|content| !content.is_empty()),
        "empty inventory content"
    );
}

/// Host-bound smoke test: run a full legacy local inventory (a few seconds on
/// the dev host) and check the document it produces still has the shape of
/// the stored golden. Not byte-equal: the document carries timestamps and
/// live system data. Run manually:
///
/// ```sh
/// cargo nextest run -p glpi-test -E 'test(local_inventory_live_shape)' --no-fail-fast
/// ```
#[test]
#[ignore]
fn local_inventory_live_shape() {
    let tmp = tempfile::tempdir().expect("tempdir for live inventory");
    let dir = tmp.path().join("local");
    std::fs::create_dir_all(&dir).expect("create local dir");
    let dir_str = dir.to_str().expect("utf-8 path");
    legacy_agent(&["--local", dir_str, "--json"]).assert_ok("legacy local inventory");
    let file = latest_inventory_file(&dir).expect("the agent wrote an inventory document");
    let raw = std::fs::read_to_string(&file).expect("read inventory");
    let doc: serde_json::Value = serde_json::from_str(&raw).expect("inventory is valid JSON");
    let top = doc.as_object().expect("top-level JSON object");
    for key in ["action", "content", "deviceid", "itemtype", "partial"] {
        assert!(top.contains_key(key), "missing top-level key {key}");
    }
}
