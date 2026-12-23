use std::net::{SocketAddr, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::Duration;

pub(crate) const MAX_CRASH_ERROR_LEN: usize = 240;

/// Unexpected exit only. Quit, tray stop, update shutdown, and a manual restart's stop do not.
pub(crate) const MAX_CRASH_RESTARTS: u8 = 3;

/// Tracks `/health` probe outcomes for a single backend launch.
///
/// Before `/health` has succeeded at least once, probe failures do not trigger hung-process
/// termination until `startup_grace` has elapsed (giving synchronous SQLite migrations /
/// `Base.metadata.create_all` room to complete). Once `/health` has returned 2xx at least once,
/// `max_consecutive_failures` applies immediately.
#[derive(Debug, Clone)]
pub(crate) struct HealthMonitorState {
    started_at: std::time::Instant,
    startup_grace: Duration,
    max_consecutive_failures: u8,
    ever_healthy: bool,
    consecutive_failures: u8,
    wake_grace_until: Option<std::time::Instant>,
}

/// Maximum consecutive `/health` failures allowed when the backend's heartbeat sidecar
/// proves it is actively rendering (`stage == "render"` or `ffmpeg_children > 0`).
/// 36 × (5s interval + 5s timeout) = ~360s bounded cap prevents false watchdog kills during
/// heavy Windows long-video rendering while still recovering genuinely deadlocked processes.
pub(crate) const MAX_ACTIVE_RENDER_HEALTH_FAILURES: u8 = 36;
pub(crate) const ACTIVE_HEARTBEAT_FRESHNESS: Duration = Duration::from_secs(90);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum HealthFailureAction {
    WaitStartupGrace,
    WaitWakeGrace,
    WaitActiveWork,
    Retry,
    TerminateAndRecover,
}

pub(crate) fn detect_wake_jump(wall_elapsed: Duration, interval: Duration, threshold: Duration) -> bool {
    wall_elapsed.saturating_sub(interval) >= threshold
}

impl HealthMonitorState {
    pub(crate) fn new(
        started_at: std::time::Instant,
        startup_grace: Duration,
        max_consecutive_failures: u8,
    ) -> Self {
        Self {
            started_at,
            startup_grace,
            max_consecutive_failures,
            ever_healthy: false,
            consecutive_failures: 0,
            wake_grace_until: None,
        }
    }

    pub(crate) fn record_success(&mut self) {
        self.ever_healthy = true;
        self.consecutive_failures = 0;
        self.wake_grace_until = None;
    }

    pub(crate) fn note_system_wake(&mut self, now: std::time::Instant, grace: Duration) {
        self.consecutive_failures = 0;
        self.wake_grace_until = Some(now + grace);
    }

    #[cfg(test)]
    pub(crate) fn record_failure(&mut self, now: std::time::Instant) -> HealthFailureAction {
        self.record_failure_with_activity(now, false)
    }

    pub(crate) fn record_failure_with_activity(
        &mut self,
        now: std::time::Instant,
        active_render_heartbeat: bool,
    ) -> HealthFailureAction {
        if self.wake_grace_until.is_some_and(|until| now < until) {
            return HealthFailureAction::WaitWakeGrace;
        }
        self.wake_grace_until = None;
        self.consecutive_failures = self.consecutive_failures.saturating_add(1);
        if !self.ever_healthy
            && now.saturating_duration_since(self.started_at) < self.startup_grace
        {
            return HealthFailureAction::WaitStartupGrace;
        }
        if self.consecutive_failures < self.max_consecutive_failures {
            return HealthFailureAction::Retry;
        }
        if active_render_heartbeat && self.consecutive_failures < MAX_ACTIVE_RENDER_HEALTH_FAILURES
        {
            return HealthFailureAction::WaitActiveWork;
        }
        HealthFailureAction::TerminateAndRecover
    }

    pub(crate) fn consecutive_failures(&self) -> u8 {
        self.consecutive_failures
    }
}

pub(crate) fn should_auto_restart(intentional_stop: bool, restarts_already: u8) -> bool {
    !intentional_stop && restarts_already < MAX_CRASH_RESTARTS
}

pub(super) fn launch_replaced(generation: &AtomicU64, launch_generation: u64) -> bool {
    generation.load(Ordering::SeqCst) != launch_generation
}

/// Truncate and single-line sanitize an error string for UI crash status / event payloads.
pub(crate) fn bounded_error_summary(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let trimmed = cleaned.split_whitespace().collect::<Vec<_>>().join(" ");
    if trimmed.chars().count() <= MAX_CRASH_ERROR_LEN {
        trimmed
    } else {
        let truncated: String = trimmed.chars().take(MAX_CRASH_ERROR_LEN - 1).collect();
        format!("{truncated}…")
    }
}

#[derive(Debug, PartialEq, Eq)]
pub(super) enum StartupPortWait {
    Port(u16),
    Eof,
    TimedOut,
    Cancelled,
}

pub(super) fn wait_for_port_line(
    port_rx: &std::sync::mpsc::Receiver<u16>,
    timeout: Duration,
    intentional_stop: &AtomicBool,
    generation: &AtomicU64,
    launch_generation: u64,
) -> StartupPortWait {
    let deadline = std::time::Instant::now() + timeout;
    loop {
        if intentional_stop.load(Ordering::SeqCst) || launch_replaced(generation, launch_generation)
        {
            return StartupPortWait::Cancelled;
        }
        let now = std::time::Instant::now();
        if now >= deadline {
            return StartupPortWait::TimedOut;
        }
        let step = (deadline - now).min(Duration::from_millis(200));
        match port_rx.recv_timeout(step) {
            Ok(port) => return StartupPortWait::Port(port),
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => continue,
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => return StartupPortWait::Eof,
        }
    }
}

/// HTTP `GET /health` loopback probe bounded by `timeout`.
pub(crate) fn probe_backend_health(port: u16, timeout: Duration) -> bool {
    use std::io::{Read, Write};
    if port == 0 {
        return false;
    }
    let deadline = std::time::Instant::now() + timeout;
    let left = || {
        deadline
            .saturating_duration_since(std::time::Instant::now())
            .max(Duration::from_millis(1))
    };
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, left()) else {
        return false;
    };
    let _ = stream.set_write_timeout(Some(left()));
    let _ = stream.set_read_timeout(Some(left()));
    let req = format!(
        "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 64];
    let mut head = Vec::with_capacity(64);
    while head.len() < 12 {
        let rem = deadline.saturating_duration_since(std::time::Instant::now());
        if rem.is_zero() {
            return false;
        }
        let _ = stream.set_read_timeout(Some(rem));
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => head.extend_from_slice(&buf[..n]),
            Err(_) => return false,
        }
    }
    head.len() >= 12 && head.starts_with(b"HTTP/1.") && head[9] == b'2'
}

/// Check whether `<marker_dir>/<instance>.hb` was updated within `max_age` and reports
/// active pipeline work (`screening` / `download` / `subtitle` / `analyze` / `render`)
/// or live ffmpeg child processes. `idle`, unknown stages, and stale heartbeats return `false`.
pub(crate) fn has_fresh_active_heartbeat(
    marker_dir: &std::path::Path,
    instance: &str,
    max_age: Duration,
) -> bool {
    if instance.len() != 32
        || !instance
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return false;
    }
    let path = marker_dir.join(format!("{instance}.hb"));
    let Ok(meta) = std::fs::metadata(&path) else {
        return false;
    };
    let Ok(modified) = meta.modified() else {
        return false;
    };
    let Ok(age) = std::time::SystemTime::now().duration_since(modified) else {
        return false;
    };
    if age > max_age {
        return false;
    }
    let Ok(text) = std::fs::read_to_string(&path) else {
        return false;
    };
    let Ok(val) = serde_json::from_str::<serde_json::Value>(&text) else {
        return false;
    };
    let stage = val.get("stage").and_then(|v| v.as_str()).unwrap_or("");
    let ffmpeg_children = val
        .get("ffmpeg_children")
        .and_then(|v| v.as_u64())
        .unwrap_or(0);
    matches!(
        stage,
        "screening" | "download" | "subtitle" | "analyze" | "render"
    ) || ffmpeg_children > 0
}

/// 1s, 2s, then 4s. `restarts_already` is how many relaunches already happened.
pub(crate) fn crash_restart_delay(restarts_already: u8) -> Duration {
    Duration::from_secs(1_u64 << u32::from(restarts_already.min(2)))
}
