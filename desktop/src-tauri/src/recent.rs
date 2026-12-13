//! Recent files (R8.2): the last 10 files, folders and packages opened, newest first, in `recent.json` in the app's
//! folder (appdir.rs).
//!
//! ```json
//! {"version": 1, "entries": [{"path": "/Users/v/notes/report.mdq", "kind": "package", "opened": 1765660000}]}
//! ```
//!
//! - `kind` is `file`, `folder` or `package` (a `.mdq` or `.mdq.age` that starts with a ZIP or age header, as the
//!   server decides in host/packages.py). `opened` is the time it was last opened, in seconds since 1970.
//! - Only paths are stored. An encrypted package is listed like any other file and its passphrase or key is asked
//!   again when it is opened (decision D4); nothing secret is ever written here.
//! - A path that no longer exists stays in the list, marked missing (greyed in the menu, with Remove in the start
//!   window), until the user removes it or it falls off the end.
//! - The file is the user's: anything odd in it (bad JSON, relative paths, duplicates, too many entries) is
//!   dropped when it is read, never trusted.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::store::{read_json, write_json};

pub const FILE: &str = "recent.json";
pub const MAX: usize = 10;
const VERSION: u32 = 1;

/// `#[serde(rename_all = "lowercase")]` writes `Kind::Folder` as `"folder"` in the JSON.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    File,
    Folder,
    Package,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Entry {
    pub path: String,
    pub kind: Kind,
    pub opened: u64,
}

impl Entry {
    pub fn missing(&self) -> bool {
        !Path::new(&self.path).exists()
    }
}

#[derive(Serialize, Deserialize)]
struct Stored {
    version: u32,
    entries: Vec<Entry>,
}

/// The list in memory, and the file it is kept in (`None`: no app folder, remember nothing on disk).
pub struct Recent {
    file: Option<PathBuf>,
    entries: Vec<Entry>,
}

pub fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// What kind of thing `path` is. Reads at most the first 64 bytes of a file.
pub fn kind_of(path: &Path) -> Kind {
    if path.is_dir() {
        return Kind::Folder;
    }
    let name = path.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
    if !(name.ends_with(".mdq") || name.ends_with(".mdq.age")) {
        return Kind::File;
    }
    let mut head = Vec::new();
    if let Ok(file) = std::fs::File::open(path) {
        let _ = file.take(64).read_to_end(&mut head);
    }
    const MAGIC: [&[u8]; 4] =
        [b"PK\x03\x04", b"PK\x05\x06", b"age-encryption.org/", b"-----BEGIN AGE ENCRYPTED FILE-----"];
    if MAGIC.iter().any(|m| head.starts_with(m)) {
        Kind::Package
    } else {
        Kind::File
    }
}

impl Recent {
    /// Read the list from `folder/recent.json`. Never fails: a missing or broken file is an empty list.
    pub fn load(folder: Option<&Path>) -> Recent {
        let file = folder.map(|f| f.join(FILE));
        let stored: Option<Stored> = file.as_deref().and_then(read_json);
        let mut recent = Recent { file, entries: Vec::new() };
        if let Some(stored) = stored.filter(|s| s.version == VERSION) {
            for entry in stored.entries {
                let usable = Path::new(&entry.path).is_absolute() && !recent.entries.iter().any(|e| e.path == entry.path);
                if usable && recent.entries.len() < MAX {
                    recent.entries.push(entry);
                }
            }
        }
        recent
    }

    pub fn entries(&self) -> &[Entry] {
        &self.entries
    }

    pub fn find(&self, path: &str) -> Option<&Entry> {
        self.entries.iter().find(|e| e.path == path)
    }

    /// Put `path` first (opened just now). It must exist: only things that really opened are remembered.
    pub fn add(&mut self, path: &Path, opened: u64) -> Result<(), String> {
        self.push(path, opened)?;
        self.save(false)
    }

    /// `add` without saving (the caller saves).
    pub fn push(&mut self, path: &Path, opened: u64) -> Result<(), String> {
        let real = std::fs::canonicalize(path).map_err(|e| format!("cannot remember {}: {e}", path.display()))?;
        let entry = Entry { path: real.to_string_lossy().into_owned(), kind: kind_of(&real), opened };
        self.entries.retain(|e| e.path != entry.path);
        self.entries.insert(0, entry);
        self.entries.truncate(MAX);
        Ok(())
    }

    /// Remove one entry. `Ok(false)` if it was not in the list.
    pub fn remove(&mut self, path: &str) -> Result<bool, String> {
        let before = self.entries.len();
        self.entries.retain(|e| e.path != path);
        if self.entries.len() == before {
            return Ok(false);
        }
        self.save(false).map(|_| true)
    }

    /// Remove every entry whose path no longer exists. Returns how many went.
    pub fn prune(&mut self) -> Result<usize, String> {
        let before = self.entries.len();
        self.entries.retain(|e| !e.missing());
        let gone = before - self.entries.len();
        if gone > 0 {
            self.save(false)?;
        }
        Ok(gone)
    }

    pub fn clear(&mut self) -> Result<(), String> {
        self.entries.clear();
        self.save(false)
    }

    pub fn save(&self, crash_before_rename: bool) -> Result<(), String> {
        match &self.file {
            Some(file) => write_json(file, &Stored { version: VERSION, entries: self.entries.clone() }, crash_before_rename),
            None => Ok(()),
        }
    }
}
