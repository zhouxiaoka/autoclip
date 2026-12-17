use std::net::{SocketAddr, TcpStream};
#[cfg(unix)]
use std::process::Child;
#[cfg(unix)]
use std::thread;
use std::time::Duration;

pub(crate) const WATCHDOG_TIMEOUT_MARKER: &str = "watchdog_timeout";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShutdownIntent {
    UserQuit,
    Update,
}

impl ShutdownIntent {
    pub fn as_str(self) -> &'static str {
        match self {
            ShutdownIntent::UserQuit => "user_quit",
            ShutdownIntent::Update => "update",
        }
    }
}

pub(crate) fn intent_acknowledged(result: &std::io::Result<bool>) -> bool {
    matches!(result, Ok(true))
}

/// Gracefully terminate a Unix sidecar process group: send SIGTERM to `-pgid`,
/// wait up to `grace` for clean leader exit / SQLite WAL checkpoint, then send
/// SIGKILL to `-pgid` to guarantee no ffmpeg/yt-dlp/whisper grandchildren survive.
#[cfg(unix)]
pub(crate) fn terminate_unix_process_group(child: &mut Child, grace: Duration) -> Result<(), String> {
    if child.try_wait().map_err(|e| e.to_string())?.is_some() {
        return Ok(());
    }
    let pgid = child.id() as libc::pid_t;
    if pgid <= 1 {
        return child.kill().map_err(|e| e.to_string());
    }

    let term_rc = unsafe { libc::kill(-pgid, libc::SIGTERM) };
    if term_rc != 0 {
        let err = std::io::Error::last_os_error();
        if err.raw_os_error() != Some(libc::ESRCH) {
            let _ = unsafe { libc::kill(pgid, libc::SIGTERM) };
        }
    }

    let deadline = std::time::Instant::now() + grace;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => {
                // Leader exited cleanly; send best-effort SIGKILL to -pgid to reap any
                // stubborn grandchildren that ignored SIGTERM.
                let _ = unsafe { libc::kill(-pgid, libc::SIGKILL) };
                return Ok(());
            }
            Ok(None) => {
                if std::time::Instant::now() >= deadline {
                    break;
                }
                thread::sleep(Duration::from_millis(25));
            }
            Err(e) => return Err(e.to_string()),
        }
    }

    let kill_rc = unsafe { libc::kill(-pgid, libc::SIGKILL) };
    if kill_rc != 0 {
        let err = std::io::Error::last_os_error();
        if err.raw_os_error() != Some(libc::ESRCH) {
            return Err(err.to_string());
        }
    }
    // Defensive fallback: if child was not a process-group leader (so -pgid returned ESRCH),
    // make sure the direct child PID itself is still terminated.
    if matches!(child.try_wait(), Ok(None)) {
        let _ = child.kill();
    }
    Ok(())
}

/// R21 #196: the single shutdown-record dir for this launch (shell and backend both use it).
pub(crate) fn shutdown_marker_dir(app_dir: &std::path::Path) -> std::path::PathBuf {
    app_dir.join("shutdown_markers")
}

/// R19 #98 / R20 #134: the same per-instance record the backend writes (`<marker dir>/<instance>`)
/// with content `unacked` -> unknown. Created only if no marker exists yet: a marker that landed in time wins.
pub(crate) fn record_unacknowledged_intent(dir: &std::path::Path, instance: &str) -> std::io::Result<()> {
    if instance.len() != 32 || !instance.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "instance"));
    }
    use std::io::Write;
    std::fs::create_dir_all(dir)?;
    match std::fs::OpenOptions::new().write(true).create_new(true).open(dir.join(instance)) {
        Ok(mut file) => file.write_all(b"unacked"),
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => Ok(()),
        Err(error) => Err(error),
    }
}

/// 1.5.9 / 1.7.9: map a process ExitStatus to the on-disk crash marker body.
/// - Unix signals become `signal:<n>`; normal exit codes become `exit:<code>` (or raw wait status hex).
/// - Windows NTSTATUS high-bit codes (>= 0x80000000, e.g. 0xC0000005 Access Violation) become
///   `exit:0x<HEX>` via unsigned `raw()`; regular codes become `exit:<code>`.
pub(crate) fn crash_marker_text(status: &std::process::ExitStatus) -> String {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(sig) = status.signal() {
            return format!("signal:{sig}");
        }
        if let Some(code) = status.code() {
            return format!("exit:{code}");
        }
        return format!("exit:0x{:X}", status.into_raw() as u32);
    }
    #[cfg(windows)]
    {
        return match status.code() {
            Some(code) => {
                let raw = code as u32;
                if raw >= 0x8000_0000 {
                    format!("exit:0x{raw:08X}")
                } else {
                    format!("exit:{raw}")
                }
            }
            None => "exit:unknown".to_string(),
        };
    }
    #[cfg(not(any(unix, windows)))]
    match status.code() {
        Some(code) => format!("exit:{code}"),
        None => "exit:unknown".to_string(),
    }
}

/// Write `exit:*` / `signal:*` / `watchdog_timeout` for an unexpected exit. Same create-new rule
/// as `record_unacknowledged_intent`: an existing marker (user_quit / update / unacked) wins.
pub(crate) fn record_crash_exit(dir: &std::path::Path, instance: &str, text: &str) -> std::io::Result<()> {
    if instance.len() != 32 || !instance.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "instance"));
    }
    if !(text == WATCHDOG_TIMEOUT_MARKER || text.starts_with("exit:") || text.starts_with("signal:")) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "marker"));
    }
    use std::io::Write;
    std::fs::create_dir_all(dir)?;
    match std::fs::OpenOptions::new().write(true).create_new(true).open(dir.join(instance)) {
        Ok(mut file) => file.write_all(text.as_bytes()),
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => Ok(()),
        Err(error) => Err(error),
    }
}

/// Bounded stderr tail sidecar (`<dir>/<instance>.stderr`) written on unexpected backend exit
/// so `nonzero_other` / native crashes carry diagnostic context without leaking unbounded logs.
pub(crate) fn record_crash_stderr(
    dir: &std::path::Path,
    instance: &str,
    lines: &[String],
) -> std::io::Result<()> {
    if lines.is_empty()
        || instance.len() != 32
        || !instance
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Ok(());
    }
    const MAX_BYTES: usize = 1500;
    let joined = lines.join("\n");
    let tail: String = if joined.len() <= MAX_BYTES {
        joined
    } else {
        let mut start = joined.len() - MAX_BYTES;
        while start < joined.len() && !joined.is_char_boundary(start) {
            start += 1;
        }
        joined[start..].to_string()
    };
    use std::io::Write;
    std::fs::create_dir_all(dir)?;
    let path = dir.join(format!("{instance}.stderr"));
    match std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
    {
        Ok(mut file) => file.write_all(tail.as_bytes()),
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => Ok(()),
        Err(error) => Err(error),
    }
}

/// R16 #42: POST /internal/shutdown-intent on loopback and wait (bounded by `budget`) for 200.
pub(crate) fn notify_shutdown_intent(port: u16, token: &str, intent: ShutdownIntent, budget: Duration) -> std::io::Result<bool> {
    use std::io::{Read, Write};
    let deadline = std::time::Instant::now() + budget;
    let left = || deadline.saturating_duration_since(std::time::Instant::now()).max(Duration::from_millis(1));
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = TcpStream::connect_timeout(&addr, left().min(Duration::from_secs(1)))?;
    stream.set_write_timeout(Some(left()))?;
    let body = format!("{{\"kind\":\"{}\"}}", intent.as_str());
    let request = format!(
        "POST /internal/shutdown-intent HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nX-AutoClip-Local-Token: {token}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(request.as_bytes())?;
    let mut head = Vec::new();
    let mut buf = [0u8; 64];
    while head.len() < 12 {
        stream.set_read_timeout(Some(left()))?;
        let n = stream.read(&mut buf)?;
        if n == 0 {
            break;
        }
        head.extend_from_slice(&buf[..n]);
    }
    Ok(head.len() >= 12 && &head[9..12] == b"200")
}
