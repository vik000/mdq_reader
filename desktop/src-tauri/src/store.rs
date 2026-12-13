//! Small JSON files in the app's folder (R8.2 `recent.json`, R8.5 `session.json` and `desktop.json`).
//!
//! - Reading never fails: a missing, unreadable, oversized or damaged file reads as "nothing" (`None`), and the
//!   app starts as if it had never run. It is never a reason not to start.
//! - Writing is atomic: the new content goes to a temporary file next to the real one, is flushed to disk, and is
//!   then renamed over it. A crash at any moment leaves either the old file or the new one, never half of one.
//!
//! Rust notes for a Python developer:
//! - `T: DeserializeOwned` means "any type serde can build from JSON", like a generic `def read(cls: type[T]) -> T`.
//! - `impl Serialize` in an argument means "any value serde can turn into JSON".

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use serde::de::DeserializeOwned;
use serde::Serialize;

/// Larger files are not ours (ours are a few kilobytes): ignore them rather than read them.
const MAX_BYTES: u64 = 1024 * 1024;

pub fn read_json<T: DeserializeOwned>(path: &Path) -> Option<T> {
    let file = File::open(path).ok()?;
    if file.metadata().ok()?.len() > MAX_BYTES {
        return None;
    }
    let mut text = String::new();
    file.take(MAX_BYTES).read_to_string(&mut text).ok()?;
    serde_json::from_str(&text).ok()
}

/// Write `value` as JSON to `path`, atomically. `crash_before_rename` is for the tests only: it stops the process
/// after the temporary file is written, the worst moment for a crash.
pub fn write_json(path: &Path, value: &impl Serialize, crash_before_rename: bool) -> Result<(), String> {
    let folder = path.parent().ok_or("no folder for the file")?;
    let mut builder = fs::DirBuilder::new();
    builder.recursive(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700); // private, like the Python side's folder
    }
    builder.create(folder).map_err(|e| format!("cannot create {}: {e}", folder.display()))?;
    let name = path.file_name().ok_or("no file name")?.to_string_lossy();
    let temp: PathBuf = folder.join(format!(".{name}.{}.tmp", std::process::id()));
    let text = serde_json::to_string_pretty(value).map_err(|e| e.to_string())?;
    let written = (|| -> std::io::Result<()> {
        let mut file = File::create(&temp)?;
        file.write_all(text.as_bytes())?;
        file.write_all(b"\n")?;
        file.sync_all()?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&temp, fs::Permissions::from_mode(0o600))?;
        }
        Ok(())
    })();
    if let Err(e) = written {
        let _ = fs::remove_file(&temp);
        return Err(format!("cannot write {}: {e}", path.display()));
    }
    if crash_before_rename {
        std::process::exit(70);
    }
    fs::rename(&temp, path).map_err(|e| {
        let _ = fs::remove_file(&temp);
        format!("cannot replace {}: {e}", path.display())
    })
}
