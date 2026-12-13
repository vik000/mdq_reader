//! Starting and stopping the Python backend ("sidecar", R7.1) from the desktop app.
//!
//! The app never runs Python code itself. It starts the sidecar program as a child process, reads ONE line from
//! its stdout and opens the address in that line in a window. The protocol is described in
//! `src/mdq_reader/sidecar.py`:
//!
//! ```text
//! MDQ-READER-READY {"protocol": 1, "url": "http://127.0.0.1:PORT/#t=TOKEN", ...}
//! MDQ-READER-ERROR {"protocol": 1, "code": "...", "message": "..."}
//! ```
//!
//! The sidecar stops when its stdin is closed. We keep the write end of that pipe in [`Sidecar`] and never write
//! to it. When the `Sidecar` value is dropped (its window closed, the app quit) we close the pipe; if the app
//! crashes, the operating system closes it for us. Either way the server stops.
//!
//! Rust notes for a Python developer:
//! - `Result<T, String>` is "either a T or an error message"; `?` returns early with the error, like `raise`.
//! - `impl Drop for Sidecar` is like `__del__`, but guaranteed: Rust runs it exactly when the value goes away.
//! - `Option<T>` is "a T or None".

use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use serde::Deserialize;

/// The protocol version this app understands (the `protocol` field of the handshake line).
pub const PROTOCOL: u32 = 1;
const READY: &str = "MDQ-READER-READY ";
const ERROR: &str = "MDQ-READER-ERROR ";
/// How long to wait for the ready line. The first launch of a freshly installed app can be slow (macOS scans
/// every file of a new app once), so this is generous.
pub const STARTUP_TIMEOUT: Duration = Duration::from_secs(90);

/// The ready line's data. `#[derive(Deserialize)]` makes serde_json fill it from the JSON (like a dataclass).
#[derive(Debug, Clone, Deserialize)]
pub struct Ready {
    pub protocol: u32,
    pub url: String,
    pub port: u16,
    pub root: String,
    pub entry: Option<String>,
    pub version: String,
}

#[derive(Debug, Deserialize)]
struct Failure {
    code: String,
    message: String,
}

/// Where the sidecar program is, and how to call it.
#[derive(Debug, Clone)]
pub enum Program {
    /// The frozen program built by scripts/build_sidecar.py (what the installed app uses).
    Bundled(PathBuf),
    /// `PYTHON -m mdq_reader.sidecar`: for development, so Python changes show without rebuilding the bundle.
    Python(PathBuf),
}

impl Program {
    /// Choose the program: `MDQ_READER_DEV_PYTHON` (a Python with mdq_reader installed), else
    /// `MDQ_READER_SIDECAR` (a built program), else the one bundled in the app's resources.
    pub fn choose(resource_dir: Option<&Path>) -> Result<Program, String> {
        if let Some(py) = std::env::var_os("MDQ_READER_DEV_PYTHON") {
            return Ok(Program::Python(PathBuf::from(py)));
        }
        if let Some(exe) = std::env::var_os("MDQ_READER_SIDECAR") {
            return Ok(Program::Bundled(PathBuf::from(exe)));
        }
        let dir = resource_dir.ok_or("the app's resource folder could not be found")?;
        let name = if cfg!(windows) { "mdq-reader-sidecar.exe" } else { "mdq-reader-sidecar" };
        let exe = dir.join("sidecar").join("mdq-reader-sidecar").join(name);
        if exe.is_file() {
            Ok(Program::Bundled(exe))
        } else {
            Err(format!(
                "the reader's backend is missing from this build ({}). Build it with \
                 `uv run python scripts/build_sidecar.py`, then build the app again.",
                exe.display()
            ))
        }
    }

    fn command(&self) -> Command {
        match self {
            Program::Bundled(exe) => Command::new(exe),
            Program::Python(py) => {
                let mut c = Command::new(py);
                c.args(["-m", "mdq_reader.sidecar"]);
                c
            }
        }
    }
}

/// A running sidecar. Dropping it stops the server.
pub struct Sidecar {
    child: Child,
    stdin: Option<ChildStdin>,
    pub ready: Ready,
}

impl Sidecar {
    /// Start the sidecar for `path` (a file or folder) and wait for its ready line.
    pub fn start(program: &Program, path: &Path, timeout: Duration) -> Result<Sidecar, String> {
        let mut cmd = program.command();
        cmd.arg(path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit()); // its log goes wherever the app's log goes
        #[cfg(windows)]
        {
            // Don't flash a console window for the child process.
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd.spawn().map_err(|e| format!("cannot start the reader's backend: {e}"))?;
        let stdin = child.stdin.take();
        let stdout = child.stdout.take().ok_or("no stdout pipe")?;

        // Read the first line in a helper thread, so we can give up after `timeout` (a plain read would wait
        // forever if the program hangs). The thread then keeps reading, so the pipe never fills up.
        let (tx, rx) = mpsc::channel::<std::io::Result<String>>();
        thread::Builder::new()
            .name("sidecar-stdout".into())
            .spawn(move || {
                let mut reader = BufReader::new(stdout);
                let mut line = String::new();
                let first = reader.read_line(&mut line).map(|_| line);
                let _ = tx.send(first);
                let _ = std::io::copy(&mut reader.take(u64::MAX), &mut std::io::sink());
            })
            .map_err(|e| e.to_string())?;

        let mut sidecar = Sidecar {
            child,
            stdin,
            ready: Ready {
                protocol: 0,
                url: String::new(),
                port: 0,
                root: String::new(),
                entry: None,
                version: String::new(),
            },
        };
        let line = match rx.recv_timeout(timeout) {
            Ok(Ok(line)) => line,
            Ok(Err(e)) => return Err(format!("cannot read from the reader's backend: {e}")),
            Err(_) => return Err(format!("the reader's backend did not start within {}s", timeout.as_secs())),
        };
        // From here on, returning an error drops `sidecar`, which stops the child: nothing is left running.
        sidecar.ready = parse_line(&line)?;
        Ok(sidecar)
    }

    /// Stop the server and wait (briefly) for it to exit; kill it if it doesn't. Returns its exit code.
    pub fn stop(&mut self) -> Option<i32> {
        self.stdin.take(); // dropping the pipe's write end = end of file for the sidecar = stop
        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            match self.child.try_wait() {
                Ok(Some(status)) => return status.code(),
                Ok(None) => thread::sleep(Duration::from_millis(25)),
                Err(_) => break,
            }
        }
        let _ = self.child.kill();
        self.child.wait().ok().and_then(|s| s.code())
    }

    pub fn pid(&self) -> u32 {
        self.child.id()
    }
}

impl Drop for Sidecar {
    fn drop(&mut self) {
        self.stop();
    }
}

/// Parse the handshake line. Anything unexpected is an error with a readable message.
pub fn parse_line(line: &str) -> Result<Ready, String> {
    let line = line.trim_end();
    if let Some(json) = line.strip_prefix(READY) {
        let ready: Ready = serde_json::from_str(json).map_err(|e| format!("bad ready line from the backend: {e}"))?;
        if ready.protocol != PROTOCOL {
            return Err(format!(
                "the backend speaks protocol {}, this app speaks {PROTOCOL}; rebuild the app",
                ready.protocol
            ));
        }
        if !ready.url.starts_with(&format!("http://127.0.0.1:{}/", ready.port)) {
            return Err("the backend gave an address that is not on 127.0.0.1".into());
        }
        Ok(ready)
    } else if let Some(json) = line.strip_prefix(ERROR) {
        match serde_json::from_str::<Failure>(json) {
            Ok(f) => Err(format!("{} ({})", f.message, f.code)),
            Err(_) => Err(format!("the backend failed: {json}")),
        }
    } else if line.is_empty() {
        Err("the reader's backend stopped before it was ready".into())
    } else {
        Err(format!("unexpected output from the reader's backend: {line:.200}"))
    }
}
