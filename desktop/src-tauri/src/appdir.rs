//! The app's own folder (R8.1): where the shell keeps `recent.json` (R8.2) and `session.json` (R8.5), and where the
//! Python server keeps settings, approvals and the audit log. Both sides must find the SAME folder, so this file
//! repeats the rule of `src/mdq_reader/host/userdir.py` (a test compares the two):
//!
//! - `MDQ_READER_HOME` if set and not empty;
//! - macOS: `~/Library/Application Support/dev.mdq.reader`
//! - Windows: `%APPDATA%\dev.mdq.reader`
//! - Linux and others: `$XDG_CONFIG_HOME/dev.mdq.reader`, or `~/.config/dev.mdq.reader`
//!
//! Tauri has `app.path().app_config_dir()`, which gives the same folders, but it needs a running app and does not
//! know `MDQ_READER_HOME`; the small JSON checks used by the tests (`--recent-check`, ...) run without one.
//!
//! Rust notes for a Python developer:
//! - `#[cfg(target_os = "macos")]` keeps a line only when compiling for that system, like `if sys.platform ==
//!   "darwin":` decided at build time instead of at run time.
//! - `std::env::var_os` returns `Option<OsString>`: `None` if the variable is not set (like `os.environ.get`).

use std::ffi::OsString;
use std::path::PathBuf;

/// The identifier in tauri.conf.json, used as the folder name everywhere.
pub const APP_ID: &str = "dev.mdq.reader";

fn non_empty(name: &str) -> Option<OsString> {
    std::env::var_os(name).filter(|v| !v.is_empty())
}

/// The folder, or `None` if the system gives no home folder at all (then nothing is remembered).
pub fn app_dir() -> Option<PathBuf> {
    if let Some(home) = non_empty("MDQ_READER_HOME") {
        return Some(PathBuf::from(home));
    }
    system_dir().map(|base| base.join(APP_ID))
}

#[cfg(target_os = "macos")]
fn system_dir() -> Option<PathBuf> {
    non_empty("HOME").map(|home| PathBuf::from(home).join("Library").join("Application Support"))
}

#[cfg(windows)]
fn system_dir() -> Option<PathBuf> {
    non_empty("APPDATA").map(PathBuf::from)
}

#[cfg(not(any(target_os = "macos", windows)))]
fn system_dir() -> Option<PathBuf> {
    non_empty("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| non_empty("HOME").map(|home| PathBuf::from(home).join(".config")))
}
