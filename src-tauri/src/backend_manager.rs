mod health;
mod launch;
mod shutdown;

#[cfg(test)]
#[path = "backend_manager/tests.rs"]
mod shutdown_intent_tests;

use health::{
    bounded_error_summary, crash_restart_delay, detect_wake_jump, has_fresh_active_heartbeat,
    launch_replaced, probe_backend_health, should_auto_restart, wait_for_port_line,
    HealthFailureAction, HealthMonitorState, StartupPortWait, ACTIVE_HEARTBEAT_FRESHNESS,
    MAX_ACTIVE_RENDER_HEALTH_FAILURES,
};
#[cfg(test)]
use health::{MAX_CRASH_ERROR_LEN, MAX_CRASH_RESTARTS};
#[cfg(test)]
use launch::is_usable_python_probe;
use launch::{
    backend_binary_name, exe_name, new_instance_id, new_local_token, pbs_python, python_launch,
    system_python, venv_python, BackendLaunch,
};
#[cfg(unix)]
use shutdown::terminate_unix_process_group;
pub use shutdown::ShutdownIntent;
use shutdown::{
    crash_marker_text, intent_acknowledged, notify_shutdown_intent, record_crash_exit,
    record_crash_stderr, record_unacknowledged_intent, shutdown_marker_dir,
    WATCHDOG_TIMEOUT_MARKER,
};

use serde::{Deserialize, Serialize};
use std::collections::VecDeque;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, ChildStderr, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicU8, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, Manager};

pub(crate) const SHUTDOWN_MARKER_DIR_ENV: &str = "AUTOCLIP_SHUTDOWN_MARKER_DIR";

/// Event emitted to the webview when auto-restarts are exhausted or startup fails.
pub const BACKEND_CRASHED_EVENT: &str = "backend-crashed";

/// Maximum time to wait for the backend to emit `PORT=<n>` on stdout during startup.
const STARTUP_PORT_TIMEOUT: Duration = Duration::from_secs(35);

/// Graceful shutdown wait after sending SIGTERM to the Unix process group before SIGKILL.
#[cfg(unix)]
const UNIX_GRACEFUL_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(3);

/// Health monitor polling interval, probe timeout, startup grace window, and failure threshold.
/// 6 consecutive failures × (5s interval + 5s probe timeout) >= 60s tolerance prevents false kills
/// during macOS first-load native dylib scanning (amfid/syspolicyd) or heavy local media encoding,
/// while still recovering genuinely wedged backends within ~1 minute.
const HEALTH_CHECK_INTERVAL: Duration = Duration::from_secs(5);
const HEALTH_CHECK_TIMEOUT: Duration = Duration::from_secs(5);
/// Grace period after `PORT=` is received during which `/health` probe failures do not
/// trigger hung-process termination (FastAPI lifespan / SQLite migrations may block HTTP
/// readiness for >20s on cold start or upgrade). Once `/health` succeeds at least once,
/// normal `MAX_CONSECUTIVE_HEALTH_FAILURES` enforcement applies immediately.
const HEALTH_STARTUP_GRACE_PERIOD: Duration = Duration::from_secs(90);
/// Wall-clock jump beyond `HEALTH_CHECK_INTERVAL` that indicates OS sleep/hibernation resume.
const HEALTH_WAKE_JUMP_THRESHOLD: Duration = Duration::from_secs(30);
/// Post-wake grace window during which transient `/health` misses do not kill a waking backend.
const HEALTH_WAKE_GRACE_PERIOD: Duration = Duration::from_secs(60);
const MAX_CONSECUTIVE_HEALTH_FAILURES: u8 = 6;

/// Coordinates process-tree teardown so a concurrent `stop_with_intent()` waits for an
/// in-flight shutdown/reap to finish before returning `Ok(())`, and `start()` cannot
/// reserve a new launch while teardown is still in progress.
#[derive(Default)]
struct TeardownGate {
    in_progress: Mutex<bool>,
    done: Condvar,
}

struct TeardownGuard<'a> {
    gate: &'a TeardownGate,
}

impl TeardownGate {
    fn acquire(&self) -> TeardownGuard<'_> {
        let mut active = self.in_progress.lock().unwrap();
        while *active {
            active = self.done.wait(active).unwrap();
        }
        *active = true;
        TeardownGuard { gate: self }
    }

    #[cfg(test)]
    fn is_in_progress(&self) -> bool {
        *self.in_progress.lock().unwrap()
    }
}

impl Drop for TeardownGuard<'_> {
    fn drop(&mut self) {
        let mut active = self.gate.in_progress.lock().unwrap();
        *active = false;
        self.gate.done.notify_all();
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BackendStatus {
    pub is_running: bool,
    pub port: u16,
    pub pid: Option<u32>,
    pub start_time: Option<u64>, // 改为u64以支持序列化
    #[serde(default)]
    pub crashed: bool,
    #[serde(default)]
    pub last_error: Option<String>,
}

impl Default for BackendStatus {
    fn default() -> Self {
        Self {
            is_running: false,
            port: 8000,
            pid: None,
            start_time: None,
            crashed: false,
            last_error: None,
        }
    }
}

pub struct BackendManager {
    status: Arc<Mutex<BackendStatus>>,
    process: Arc<Mutex<Option<Child>>>,
    /// R16 #42: per-launch secret for POST /internal/shutdown-intent; never logged.
    local_token: Mutex<String>,
    /// R19 #98: per-launch backend instance id (not secret) and the app dir the backend was given,
    /// so an unacknowledged shutdown intent can be recorded for exactly this backend.
    instance_id: Mutex<String>,
    marker_dir: Mutex<Option<PathBuf>>,
    /// Set for quit, tray stop, update shutdown, and the stop half of a manual restart.
    /// A hard kill leaves this false so the health loop can launch the backend again.
    intentional_stop: Arc<AtomicBool>,
    /// Crash-loop cap. Reset once a relaunched process stays up through a health tick.
    crash_restarts: Arc<AtomicU8>,
    /// Health-loop recovery calls `start` with this set, so an intentional stop that
    /// lands first is not cleared and does not spawn another process.
    crash_recovery: Arc<AtomicBool>,
    /// Bumped on every launch that gets past the early returns. A health loop from an
    /// older launch must not clear status or start another process after this moves.
    generation: Arc<AtomicU64>,
    /// Serializes child termination/reaping and keeps concurrent stop/start calls waiting
    /// until the previous process has exited.
    teardown: Arc<TeardownGate>,
    #[cfg(windows)]
    job: Mutex<Option<crate::windows_job::BackendJob>>,
}

impl BackendManager {
    pub fn new() -> Self {
        Self {
            status: Arc::new(Mutex::new(BackendStatus::default())),
            process: Arc::new(Mutex::new(None)),
            local_token: Mutex::new(String::new()),
            instance_id: Mutex::new(String::new()),
            marker_dir: Mutex::new(None),
            intentional_stop: Arc::new(AtomicBool::new(false)),
            crash_restarts: Arc::new(AtomicU8::new(0)),
            crash_recovery: Arc::new(AtomicBool::new(false)),
            generation: Arc::new(AtomicU64::new(0)),
            teardown: Arc::new(TeardownGate::default()),
            #[cfg(windows)]
            job: Mutex::new(None),
        }
    }

    /// Wait for any in-flight teardown to finish reaping the previous child, then atomically
    /// reserve a new launch generation under canonical lock order (`teardown -> status`) so
    /// two backend processes can never overlap. Returns `Ok(None)` when crash recovery yields
    /// to an intentional stop.
    fn begin_launch_after_teardown(&self, recovering: bool) -> Result<Option<u64>, String> {
        let mut teardown_active = self.teardown.in_progress.lock().unwrap();
        while *teardown_active {
            if recovering && self.intentional_stop.load(Ordering::SeqCst) {
                return Ok(None);
            }
            teardown_active = self.teardown.done.wait(teardown_active).unwrap();
        }
        let mut status = self.status.lock().unwrap();
        // Re-check under the same lock stop_with_intent holds after it sets the flag.
        if recovering && self.intentional_stop.load(Ordering::SeqCst) {
            return Ok(None);
        }
        if status.is_running {
            return Err("后端服务已在运行".to_string());
        }
        if !recovering {
            self.intentional_stop.store(false, Ordering::SeqCst);
            self.crash_restarts.store(0, Ordering::SeqCst);
        }
        // Mark starting so concurrent start() calls fail fast without holding the mutex
        // across launch-path probing (system_python) or process spawn.
        status.is_running = true;
        status.port = 0;
        status.pid = None;
        status.start_time = None;
        status.crashed = false;
        status.last_error = None;
        Ok(Some(self.generation.fetch_add(1, Ordering::SeqCst) + 1))
    }

    pub fn start(&self, app_handle: AppHandle) -> Result<(), String> {
        let recovering = self.crash_recovery.swap(false, Ordering::SeqCst);
        let Some(launch_generation) = self.begin_launch_after_teardown(recovering)? else {
            return Ok(());
        };

        // 启动后端服务
        let launch = match self.get_backend_launch(&app_handle) {
            Ok(launch) => launch,
            Err(error) => {
                self.record_start_failure(&app_handle, launch_generation, &error);
                return Err(error);
            }
        };

        if launch_replaced(&self.generation, launch_generation)
            || self.intentional_stop.load(Ordering::SeqCst)
        {
            let _ = claim_dead_launch(&self.status, &self.generation, launch_generation);
            return Ok(());
        }

        let mut cmd = Command::new(&launch.program);
        cmd.args(&launch.args)
            .current_dir(&launch.working_dir)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("AUTOCLIP_DESKTOP_MODE", "true")
            .env("AUTOCLIP_MODE", "desktop")
            .env(
                "AUTOCLIP_BUILD_ENVIRONMENT",
                if cfg!(debug_assertions) { "development" } else { "production" },
            )
            // Keep signed bundle resources immutable, including Python startup imports.
            .env("PYTHONDONTWRITEBYTECODE", "1")
            // Single source of truth for the version the backend reports in /settings.
            .env("AUTOCLIP_APP_VERSION", env!("CARGO_PKG_VERSION"))
            // The backend exits when this process is gone, even after kill -9 or a crash
            // (macOS has no Job Object; on Windows the job already covers it).
            .env("AUTOCLIP_PARENT_PID", std::process::id().to_string());
        let token = match new_local_token() {
            Ok(token) => token,
            Err(error) => {
                self.record_start_failure(&app_handle, launch_generation, &error);
                return Err(error);
            }
        };
        cmd.env("AUTOCLIP_SHUTDOWN_TOKEN", &token); // env only: never argv, never logged
        *self.local_token.lock().unwrap() = token;
        let instance_id = match new_instance_id() {
            Ok(id) => id,
            Err(error) => {
                self.record_start_failure(&app_handle, launch_generation, &error);
                return Err(error);
            }
        };
        cmd.env("AUTOCLIP_INSTANCE_ID", &instance_id);
        *self.instance_id.lock().unwrap() = instance_id;

        // 崩溃上报：构建时若注入了 SENTRY_DSN，传给 Python 后端（未配置则为空，sentry_setup no-op）
        if let Some(dsn) = option_env!("SENTRY_DSN") {
            cmd.env("SENTRY_DSN", dsn);
        }
        // 和前端同一个项目 key。空值不传，后端遥测保持关闭。只走环境变量，不进 argv，也不写日志。
        if let Some(key) = option_env!("VITE_PUBLIC_POSTHOG_KEY") {
            if !key.is_empty() {
                cmd.env("AUTOCLIP_POSTHOG_KEY", key);
            }
        }

        // Point the backend at the bundled ffmpeg/ffprobe when present.
        // The backend's ffmpeg_utils reads these env vars before falling back
        // to PATH, so this is what makes video processing work on machines
        // without a system ffmpeg installed.
        let ffmpeg_bin = launch
            .working_dir
            .join("ffmpeg")
            .join(exe_name("ffmpeg"));
        if ffmpeg_bin.is_file() {
            cmd.env("AUTOCLIP_FFMPEG_PATH", &ffmpeg_bin);
        }
        let ffprobe_bin = launch
            .working_dir
            .join("ffmpeg")
            .join(exe_name("ffprobe"));
        if ffprobe_bin.is_file() {
            cmd.env("AUTOCLIP_FFPROBE_PATH", &ffprobe_bin);
        }

        // The backend prints emoji/Chinese to stdout; with a piped stdout on
        // Windows Python falls back to the ANSI code page and dies with
        // UnicodeEncodeError before it ever reaches "PORT=". Force UTF-8.
        cmd.env("PYTHONUTF8", "1");
        cmd.env("PYTHONIOENCODING", "utf-8");

        // Backend defaults its data dir to ~/Library/Application Support/AutoClip,
        // which only makes sense on macOS. Resolve the platform data dir here
        // (%APPDATA%\AutoClip on Windows, ~/.local/share/AutoClip on Linux) —
        // on macOS this is exactly the old default, so existing installs keep
        // their data.
        let app_dir = crate::telemetry_runtime::app_dir(app_handle.path().data_dir().ok());
        crate::telemetry_runtime::configure_backend(&mut cmd, app_dir.as_deref());
        // R21 #196: one marker dir, resolved here, handed to the backend; the shell writes `unacked` there too.
        let markers = app_dir.as_deref().map(shutdown_marker_dir);
        if let Some(dir) = markers.as_deref() {
            cmd.env(SHUTDOWN_MARKER_DIR_ENV, dir);
        }
        *self.marker_dir.lock().unwrap() = markers;

        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            // Place the sidecar in its own process group (pgid == child pid) so shutdown can
            // signal the entire process tree (-pgid) and never orphan ffmpeg/yt-dlp/whisper.
            unsafe {
                cmd.pre_exec(|| {
                    if libc::setpgid(0, 0) != 0 {
                        return Err(std::io::Error::last_os_error());
                    }
                    Ok(())
                });
            }
        }

        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            // Without this every launch pops a black console window for python.exe.
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        match cmd.spawn() {
            #[allow(unused_mut)]
            Ok(mut child) => {
                #[cfg(windows)]
                let mut windows_job = {
                    // Own the complete process tree, including Celery/ffmpeg.
                    // Closing the app handle (even on a crash) releases DLL locks.
                    match crate::windows_job::BackendJob::attach(&child) {
                        Ok(job) => Some(job),
                        Err(error) => {
                            let _ = child.kill();
                            let _ = child.wait();
                            let message = format!("无法管理后端进程生命周期: {error}");
                            self.record_start_failure(&app_handle, launch_generation, &message);
                            return Err(message);
                        }
                    }
                };
                let pid = child.id();
                // Bind stdout/stderr pipes directly to this launch BEFORE publishing `child` into
                // `self.process` so an older launch's monitor thread can never steal a newer
                // launch's pipes.
                let (child_stdout, child_stderr) = take_child_pipes(&mut child);
                let start_time = SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .map(|duration| duration.as_secs())
                    .unwrap_or(0);

                // Atomically publish status, process, and Windows job under canonical lock order
                // (status -> process -> job), re-checking generation/intentional_stop inside the
                // locks so a concurrent stop_with_intent() cannot race and orphan `child`.
                let mut unpublished_child = Some(child);
                let published = {
                    let mut status = self.status.lock().unwrap();
                    let mut process = self.process.lock().unwrap();
                    if launch_replaced(&self.generation, launch_generation)
                        || self.intentional_stop.load(Ordering::SeqCst)
                    {
                        false
                    } else {
                        #[cfg(windows)]
                        {
                            *self.job.lock().unwrap() = windows_job.take();
                        }
                        *status = BackendStatus {
                            is_running: true,
                            port: 0, // 端口将在读取stdout后更新
                            pid: Some(pid),
                            start_time: Some(start_time),
                            crashed: false,
                            last_error: None,
                        };
                        *process = unpublished_child.take();
                        true
                    }
                };

                if !published {
                    drop(child_stdout);
                    drop(child_stderr);
                    let _teardown = self.teardown.acquire();
                    #[cfg(windows)]
                    let terminated_tree = {
                        let owned = windows_job.is_some();
                        drop(windows_job);
                        owned
                    };
                    #[cfg(not(windows))]
                    let terminated_tree = false;
                    if let Some(mut c) = unpublished_child {
                        if !terminated_tree && matches!(c.try_wait(), Ok(None)) {
                            #[cfg(unix)]
                            let _ = terminate_unix_process_group(&mut c, UNIX_GRACEFUL_SHUTDOWN_TIMEOUT);
                            #[cfg(not(unix))]
                            let _ = c.kill();
                        }
                        let _ = c.wait();
                    }
                    return Ok(());
                }

                // 启动端口读取和健康检查
                let status_clone = self.status.clone();
                let process_clone = self.process.clone();
                let teardown_clone = self.teardown.clone();
                let app_handle_clone = app_handle.clone();
                let intentional = self.intentional_stop.clone();
                let crash_restarts = self.crash_restarts.clone();
                let crash_recovery = self.crash_recovery.clone();
                let generation = self.generation.clone();
                // Capture this launch's marker identity before a later start() overwrites them.
                let launch_markers = self.marker_dir.lock().unwrap().clone();
                let launch_instance = self.instance_id.lock().unwrap().clone();

                thread::spawn(move || {
                    Self::read_port_and_health_check(
                        status_clone,
                        process_clone,
                        teardown_clone,
                        app_handle_clone,
                        intentional,
                        crash_restarts,
                        crash_recovery,
                        generation,
                        launch_generation,
                        launch_markers,
                        launch_instance,
                        child_stdout,
                        child_stderr,
                    );
                });

                Ok(())
            }
            Err(e) => {
                let message = format!("启动后端服务失败: {}", e);
                self.record_start_failure(&app_handle, launch_generation, &message);
                Err(message)
            }
        }
    }

    /// Persist crash state into `BackendStatus` (so `BackendCrashBanner` can hydrate on mount)
    /// and emit `backend-crashed` with a bounded, sanitized error summary.
    pub fn record_start_failure(&self, app_handle: &AppHandle, launch_generation: u64, error: &str) {
        if launch_replaced(&self.generation, launch_generation)
            || self.intentional_stop.load(Ordering::SeqCst)
        {
            return;
        }
        let summary = bounded_error_summary(error);
        {
            let mut status = self.status.lock().unwrap();
            if launch_replaced(&self.generation, launch_generation) {
                return;
            }
            *status = BackendStatus {
                is_running: false,
                port: 0,
                pid: None,
                start_time: None,
                crashed: true,
                last_error: Some(summary.clone()),
            };
        }
        let restarts = self.crash_restarts.load(Ordering::SeqCst);
        let _ = app_handle.emit(
            BACKEND_CRASHED_EVENT,
            serde_json::json!({
                "restarts": restarts,
                "reason": "start_failed",
                "error": summary,
            }),
        );
    }

    /// Backstop for `lib.rs` setup: ensures a startup failure is persisted in `BackendStatus`
    /// and emitted as `backend-crashed` if `start()` did not already record it.
    pub fn ensure_start_failure_reported(&self, app_handle: &AppHandle, error: &str) {
        let already_recorded = {
            let status = self.status.lock().unwrap();
            status.crashed || status.is_running
        };
        if already_recorded {
            return;
        }
        let gen = self.generation.load(Ordering::SeqCst);
        self.record_start_failure(app_handle, gen, error);
    }

    /// Terminate an unresponsive or startup-timed-out process tree during crash recovery
    /// without marking `intentional_stop`. Re-checks generation & intentional_stop inside the
    /// canonical locks (teardown -> status -> process -> job) before taking ownership so an
    /// older recovery thread can never steal or kill a newer generation's child.
    fn terminate_hung_child_for_recovery(&self, launch_generation: u64) -> Option<std::process::ExitStatus> {
        let _teardown = self.teardown.acquire();
        #[cfg(windows)]
        let (job_opt, child_opt) = {
            let _status = self.status.lock().unwrap();
            let mut process = self.process.lock().unwrap();
            if launch_replaced(&self.generation, launch_generation)
                || self.intentional_stop.load(Ordering::SeqCst)
            {
                return None;
            }
            let job = self.job.lock().unwrap().take();
            let child = process.take();
            (job, child)
        };
        #[cfg(windows)]
        let terminated_tree = if let Some(job) = job_opt {
            job.terminate(1);
            true
        } else {
            false
        };

        #[cfg(not(windows))]
        let (terminated_tree, child_opt) = {
            let _status = self.status.lock().unwrap();
            let mut process = self.process.lock().unwrap();
            if launch_replaced(&self.generation, launch_generation)
                || self.intentional_stop.load(Ordering::SeqCst)
            {
                return None;
            }
            (false, process.take())
        };

        if let Some(mut child) = child_opt {
            if !terminated_tree && matches!(child.try_wait(), Ok(None)) {
                #[cfg(unix)]
                let _ = terminate_unix_process_group(&mut child, UNIX_GRACEFUL_SHUTDOWN_TIMEOUT);
                #[cfg(not(unix))]
                let _ = child.kill();
            }
            return child.wait().ok();
        }
        None
    }

    pub fn stop(&self) -> Result<(), String> {
        self.stop_with_intent(ShutdownIntent::UserQuit)
    }

    /// R16 #42: tell the backend why it is stopping (it writes its marker and answers 200, waited
    /// on for at most 3 s), then gracefully stop the process tree (Unix SIGTERM -> 3s -> SIGKILL
    /// to -pgid; Windows Job Object). Never holds status/process mutexes across blocking I/O.
    pub fn stop_with_intent(&self, intent: ShutdownIntent) -> Result<(), String> {
        // Before any lock, so a health-loop restart sees the quit immediately.
        self.intentional_stop.store(true, Ordering::SeqCst);
        // Serialize teardown and keep shutdown pending until any in-flight child reap finishes,
        // so a concurrent second stop_with_intent() never returns Ok(()) while the child is
        // still alive and start() cannot launch a second overlapping backend.
        let _teardown = self.teardown.acquire();
        // Re-assert intentional_stop once we own teardown in case a manual start() cleared it
        // between our initial store and waking from an earlier teardown.
        self.intentional_stop.store(true, Ordering::SeqCst);
        let stop_generation = self.generation.fetch_add(1, Ordering::SeqCst) + 1;

        // Snapshot port & liveness under short locks; release locks before blocking TCP I/O.
        let (port, child_running) = {
            let status = self.status.lock().unwrap();
            let mut process = self.process.lock().unwrap();
            let running = process
                .as_mut()
                .map_or(false, |c| matches!(c.try_wait(), Ok(None)));
            (status.port, running)
        };
        if port != 0 && child_running {
            let token = self.local_token.lock().unwrap().clone();
            let result = notify_shutdown_intent(port, &token, intent, Duration::from_secs(3));
            // R19 #98: no 200 in time (timeout, refused, non-200) -> leave a record so the next start
            // reads this exit as unknown instead of crash. Best effort; never blocks the kill.
            if !intent_acknowledged(&result) {
                let instance = self.instance_id.lock().unwrap().clone();
                let marker_dir = self.marker_dir.lock().unwrap().clone();
                if let Some(dir) = marker_dir.as_deref() {
                    let _ = record_unacknowledged_intent(dir, &instance);
                }
            }
        }

        // Take ownership under canonical lock order (status -> process -> job), only while this
        // stop call is still the latest generation (so a newer manual start() is never clobbered).
        #[cfg(windows)]
        let (job_opt, child_opt) = {
            let _status = self.status.lock().unwrap();
            let mut process = self.process.lock().unwrap();
            if self.generation.load(Ordering::SeqCst) != stop_generation {
                (None, None)
            } else {
                let job = self.job.lock().unwrap().take();
                let child = process.take();
                (job, child)
            }
        };
        #[cfg(windows)]
        let terminated_tree = if let Some(job) = job_opt {
            job.terminate(1);
            true
        } else {
            false
        };
        #[cfg(not(windows))]
        let (terminated_tree, child_opt) = {
            let _status = self.status.lock().unwrap();
            let mut process = self.process.lock().unwrap();
            if self.generation.load(Ordering::SeqCst) != stop_generation {
                (false, None)
            } else {
                (false, process.take())
            }
        };

        if let Some(mut child) = child_opt {
            if !terminated_tree && child.try_wait().map_err(|e| e.to_string())?.is_none() {
                #[cfg(unix)]
                let term_result =
                    terminate_unix_process_group(&mut child, UNIX_GRACEFUL_SHUTDOWN_TIMEOUT);
                #[cfg(not(unix))]
                let term_result = child.kill().map_err(|e| e.to_string());

                if let Err(error) = term_result {
                    // Fallback direct kill before returning error and retaining ownership.
                    if child.kill().is_err() {
                        *self.process.lock().unwrap() = Some(child);
                        return Err(format!("停止后端服务失败: {error}"));
                    }
                }
            }
            let _ = child.wait();
        }

        {
            let mut status = self.status.lock().unwrap();
            if self.generation.load(Ordering::SeqCst) == stop_generation {
                *status = BackendStatus::default();
            }
        }
        Ok(())
    }

    pub fn restart(&self, app_handle: AppHandle) -> Result<(), String> {
        // 先停止
        if let Err(e) = self.stop() {
            return Err(format!("停止后端服务失败: {}", e));
        }

        // 等待一秒
        std::thread::sleep(Duration::from_secs(1));

        // 再启动
        self.start(app_handle)
    }

    pub fn get_status(&self) -> BackendStatus {
        self.status.lock().unwrap().clone()
    }

    fn get_backend_launch(&self, app_handle: &AppHandle) -> Result<BackendLaunch, String> {
        if let Ok(resource_path) = app_handle.path().resource_dir() {
            for backend_work_dir in [resource_path.clone(), resource_path.join("resources")] {
                for backend_binary in [
                    backend_work_dir.join(backend_binary_name()),
                    backend_work_dir
                        .join("autoclip-backend")
                        .join(backend_binary_name()),
                ] {
                    if backend_binary.is_file() {
                        let working_dir = backend_binary
                            .parent()
                            .map(|path| path.to_path_buf())
                            .unwrap_or_else(|| backend_work_dir.clone());
                        return Ok(BackendLaunch {
                            program: backend_binary.to_string_lossy().to_string(),
                            args: Vec::new(),
                            working_dir,
                        });
                    }
                }

                let backend_dir = backend_work_dir.join("backend");
                if !backend_dir.exists() {
                    continue;
                }

                let venv = venv_python(&backend_work_dir);
                if venv.exists() {
                    return Ok(python_launch(
                        venv.to_string_lossy().to_string(),
                        backend_work_dir,
                    ));
                }

                // python-build-standalone bundle:
                //   unix:    resources/python/bin/python3
                //   windows: resources/python/python.exe
                let pbs = pbs_python(&backend_work_dir);
                if pbs.exists() {
                    return Ok(python_launch(
                        pbs.to_string_lossy().to_string(),
                        backend_work_dir,
                    ));
                }

                if let Some(sys_py) = system_python() {
                    return Ok(python_launch(sys_py, backend_work_dir));
                }
            }
        }

        // 开发模式回退到仓库根目录
        if let Ok(current_dir) = std::env::current_dir() {
            if let Some(project_root) = current_dir.parent() {
                let backend_dir = project_root.join("backend");
                if backend_dir.exists() {
                    let venv = venv_python(project_root);
                    if venv.exists() {
                        return Ok(python_launch(
                            venv.to_string_lossy().to_string(),
                            project_root.to_path_buf(),
                        ));
                    }
                    if let Some(sys_py) = system_python() {
                        return Ok(python_launch(
                            sys_py,
                            project_root.to_path_buf(),
                        ));
                    }
                }
            }
        }

        if let Ok(current_dir) = std::env::current_dir() {
            let backend_dir = current_dir.join("backend");
            if backend_dir.exists() {
                let venv = venv_python(&current_dir);
                if venv.exists() {
                    return Ok(python_launch(
                        venv.to_string_lossy().to_string(),
                        current_dir,
                    ));
                }
                if let Some(sys_py) = system_python() {
                    return Ok(python_launch(sys_py, current_dir));
                }
            }
        }

        Err("找不到可用的 Python 环境或后端代码".to_string())
    }

    #[allow(clippy::too_many_arguments)]
    fn read_port_and_health_check(
        status: Arc<Mutex<BackendStatus>>,
        process: Arc<Mutex<Option<Child>>>,
        teardown: Arc<TeardownGate>,
        app_handle: AppHandle,
        intentional_stop: Arc<AtomicBool>,
        crash_restarts: Arc<AtomicU8>,
        crash_recovery: Arc<AtomicBool>,
        generation: Arc<AtomicU64>,
        launch_generation: u64,
        marker_dir: Option<PathBuf>,
        instance_id: String,
        stdout: Option<ChildStdout>,
        stderr: Option<ChildStderr>,
    ) {
        let stderr_tail: Arc<Mutex<VecDeque<String>>> = Arc::new(Mutex::new(VecDeque::with_capacity(24)));
        if let Some(stderr) = stderr {
            let tail_ref = Arc::clone(&stderr_tail);
            thread::spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().flatten() {
                    eprintln!("Backend error: {}", line);
                    if let Ok(mut buf) = tail_ref.lock() {
                        if buf.len() >= 24 {
                            buf.pop_front();
                        }
                        buf.push_back(line);
                    }
                }
            });
        }

        let (port_tx, port_rx) = std::sync::mpsc::channel::<u16>();
        if let Some(stdout) = stdout {
            thread::spawn(move || {
                let reader = BufReader::new(stdout);
                let mut sent_port = false;
                for line in reader.lines().flatten() {
                    println!("Backend output: {}", line);
                    if !sent_port {
                        if let Some(port_str) = line.strip_prefix("PORT=") {
                            if let Ok(port) = port_str.trim().parse::<u16>() {
                                if port > 0 {
                                    let _ = port_tx.send(port);
                                    sent_port = true;
                                }
                            }
                        }
                    }
                }
            });
        } else {
            drop(port_tx);
        }

        match wait_for_port_line(
            &port_rx,
            STARTUP_PORT_TIMEOUT,
            &intentional_stop,
            &generation,
            launch_generation,
        ) {
            StartupPortWait::Port(port) => {
                let port_received_at = std::time::Instant::now();
                let backend_status = {
                    let mut status_guard = status.lock().unwrap();
                    if launch_replaced(&generation, launch_generation)
                        || intentional_stop.load(Ordering::SeqCst)
                    {
                        return;
                    }
                    status_guard.port = port;
                    status_guard.crashed = false;
                    status_guard.last_error = None;
                    status_guard.clone()
                };

                let _ = app_handle.emit("backend-started", backend_status);
                println!("Backend started on port: {}", port);

                let status_health = status.clone();
                let process_health = process.clone();
                let app_health = app_handle.clone();
                let intentional_health = intentional_stop.clone();
                let restarts_health = crash_restarts.clone();
                let recovery_health = crash_recovery.clone();
                let generation_health = generation.clone();
                let markers_health = marker_dir.clone();
                let instance_health = instance_id.clone();
                let stderr_health = Arc::clone(&stderr_tail);
                thread::spawn(move || {
                    Self::health_check_loop(
                        app_health,
                        status_health,
                        process_health,
                        intentional_health,
                        restarts_health,
                        recovery_health,
                        generation_health,
                        launch_generation,
                        markers_health,
                        instance_health,
                        port_received_at,
                        stderr_health,
                    );
                });
            }
            StartupPortWait::Cancelled => {}
            StartupPortWait::Eof => {
                Self::restart_if_unexpected_exit(
                    &app_handle,
                    &status,
                    &process,
                    &teardown,
                    &intentional_stop,
                    &crash_restarts,
                    &crash_recovery,
                    &generation,
                    launch_generation,
                    marker_dir.as_deref(),
                    &instance_id,
                    None,
                    "restarts_exhausted",
                    "后端进程在启动阶段意外退出",
                );
            }
            StartupPortWait::TimedOut => {
                eprintln!(
                    "后端启动超时（{}s 内未收到 PORT=），正在终止卡死进程",
                    STARTUP_PORT_TIMEOUT.as_secs()
                );
                let exit_status = app_handle
                    .state::<BackendManager>()
                    .terminate_hung_child_for_recovery(launch_generation);
                Self::restart_if_unexpected_exit(
                    &app_handle,
                    &status,
                    &process,
                    &teardown,
                    &intentional_stop,
                    &crash_restarts,
                    &crash_recovery,
                    &generation,
                    launch_generation,
                    marker_dir.as_deref(),
                    &instance_id,
                    Some(exit_status),
                    "startup_timeout",
                    "后端服务启动超时，未能在限定时间内就绪",
                );
            }
        }
    }

    /// Reap a child whose stdout closed before printing `PORT=`.
    /// Waiting briefly avoids a race where EOF arrives before the OS marks the child exited,
    /// which would otherwise leave `status.is_running = true, port = 0` permanently stuck.
    /// Re-checks launch ownership (`generation`) and `intentional_stop` inside the `process`
    /// lock on every poll and before `.take()` so a stale EOF reaper can never kill a newer
    /// launch's process group.
    fn wait_for_early_exit(
        process: &Arc<Mutex<Option<Child>>>,
        teardown: &Arc<TeardownGate>,
        intentional_stop: &Arc<AtomicBool>,
        generation: &Arc<AtomicU64>,
        launch_generation: u64,
    ) -> (bool, Option<std::process::ExitStatus>) {
        Self::wait_for_early_exit_with_budget(
            process,
            teardown,
            intentional_stop,
            generation,
            launch_generation,
            40,
            Duration::from_millis(50),
        )
    }

    fn wait_for_early_exit_with_budget(
        process: &Arc<Mutex<Option<Child>>>,
        teardown: &Arc<TeardownGate>,
        intentional_stop: &Arc<AtomicBool>,
        generation: &Arc<AtomicU64>,
        launch_generation: u64,
        attempts: usize,
        poll_interval: Duration,
    ) -> (bool, Option<std::process::ExitStatus>) {
        for attempt in 0..attempts {
            let poll = {
                let mut process_guard = process.lock().unwrap();
                if launch_replaced(generation, launch_generation)
                    || intentional_stop.load(Ordering::SeqCst)
                {
                    return (false, None);
                }
                if let Some(child) = process_guard.as_mut() {
                    match child.try_wait() {
                        Ok(None) => None,
                        Ok(Some(st)) => {
                            *process_guard = None;
                            Some((true, Some(st)))
                        }
                        Err(_) => {
                            *process_guard = None;
                            Some((true, None))
                        }
                    }
                } else {
                    Some((true, None))
                }
            };
            if let Some(result) = poll {
                return result;
            }
            if attempt + 1 < attempts {
                thread::sleep(poll_interval);
            }
        }
        // Stdout closed without emitting PORT= and the process still did not exit; kill & reap it
        // only while this launch still owns `process` and no intentional stop is active.
        let _teardown = teardown.acquire();
        let child_opt = {
            let mut process_guard = process.lock().unwrap();
            if launch_replaced(generation, launch_generation)
                || intentional_stop.load(Ordering::SeqCst)
            {
                return (false, None);
            }
            process_guard.take()
        };
        if let Some(mut child) = child_opt {
            #[cfg(unix)]
            let _ = terminate_unix_process_group(&mut child, UNIX_GRACEFUL_SHUTDOWN_TIMEOUT);
            #[cfg(not(unix))]
            let _ = child.kill();
            return (true, child.wait().ok());
        }
        (true, None)
    }

    /// Process died or timed out before `PORT=` (or the health loop has not taken over).
    /// Same auto-restart cap and crash-banner hydration contract as a later crash.
    #[allow(clippy::too_many_arguments)]
    fn restart_if_unexpected_exit(
        app_handle: &AppHandle,
        status: &Arc<Mutex<BackendStatus>>,
        process: &Arc<Mutex<Option<Child>>>,
        teardown: &Arc<TeardownGate>,
        intentional_stop: &Arc<AtomicBool>,
        crash_restarts: &Arc<AtomicU8>,
        crash_recovery: &Arc<AtomicBool>,
        generation: &Arc<AtomicU64>,
        launch_generation: u64,
        marker_dir: Option<&std::path::Path>,
        instance_id: &str,
        already_reaped: Option<Option<std::process::ExitStatus>>,
        exhausted_reason: &str,
        error_summary: &str,
    ) {
        let (exited, exit_status) = match already_reaped {
            Some(st) => (true, st),
            None => Self::wait_for_early_exit(
                process,
                teardown,
                intentional_stop,
                generation,
                launch_generation,
            ),
        };
        if !exited
            || launch_replaced(generation, launch_generation)
            || intentional_stop.load(Ordering::SeqCst)
        {
            return;
        }
        let already = crash_restarts.load(Ordering::SeqCst);
        if !should_auto_restart(intentional_stop.load(Ordering::SeqCst), already) {
            if !intentional_stop.load(Ordering::SeqCst) {
                if let Some(dir) = marker_dir {
                    let marker = exit_status
                        .as_ref()
                        .map(crash_marker_text)
                        .unwrap_or_else(|| "exit:handle_lost".to_string());
                    let _ = record_crash_exit(dir, instance_id, &marker);
                }
                let summary = bounded_error_summary(error_summary);
                let _ = mark_dead_launch_crashed(status, generation, launch_generation, &summary);
                let _ = app_handle.emit(
                    BACKEND_CRASHED_EVENT,
                    serde_json::json!({
                        "restarts": already,
                        "reason": exhausted_reason,
                        "error": summary,
                    }),
                );
            }
            return;
        }
        // Write crash marker after the restart decision and before start() (A1-4).
        if !intentional_stop.load(Ordering::SeqCst) {
            if let Some(dir) = marker_dir {
                let marker = exit_status
                    .as_ref()
                    .map(crash_marker_text)
                    .unwrap_or_else(|| "exit:handle_lost".to_string());
                let _ = record_crash_exit(dir, instance_id, &marker);
            }
        }
        let delay = crash_restart_delay(already);
        thread::sleep(delay);
        if intentional_stop.load(Ordering::SeqCst) || launch_replaced(generation, launch_generation) {
            return;
        }
        if !claim_dead_launch(status, generation, launch_generation) {
            return;
        }
        crash_restarts.fetch_add(1, Ordering::SeqCst);
        crash_recovery.store(true, Ordering::SeqCst);
        match app_handle.state::<BackendManager>().start(app_handle.clone()) {
            Ok(()) => {}
            Err(error) if error.contains("已在运行") => {}
            Err(error) => eprintln!("自动重启后端失败: {error}"),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn health_check_loop(
        app_handle: AppHandle,
        status: Arc<Mutex<BackendStatus>>,
        process: Arc<Mutex<Option<Child>>>,
        intentional_stop: Arc<AtomicBool>,
        crash_restarts: Arc<AtomicU8>,
        crash_recovery: Arc<AtomicBool>,
        generation: Arc<AtomicU64>,
        launch_generation: u64,
        marker_dir: Option<PathBuf>,
        instance_id: String,
        port_received_at: std::time::Instant,
        stderr_tail: Arc<Mutex<VecDeque<String>>>,
    ) {
        let mut health_state = HealthMonitorState::new(
            port_received_at,
            HEALTH_STARTUP_GRACE_PERIOD,
            MAX_CONSECUTIVE_HEALTH_FAILURES,
        );
        let mut last_wall_tick = SystemTime::now();
        let mut last_mono_tick = std::time::Instant::now();
        loop {
            thread::sleep(HEALTH_CHECK_INTERVAL);
            if launch_replaced(&generation, launch_generation) {
                break;
            }
            let wall_jump = last_wall_tick
                .elapsed()
                .ok()
                .filter(|d| detect_wake_jump(*d, HEALTH_CHECK_INTERVAL, HEALTH_WAKE_JUMP_THRESHOLD));
            let mono_jump = Some(last_mono_tick.elapsed())
                .filter(|d| detect_wake_jump(*d, HEALTH_CHECK_INTERVAL, HEALTH_WAKE_JUMP_THRESHOLD));
            if let Some(elapsed) = wall_jump.or(mono_jump) {
                eprintln!(
                    "检测到系统休眠唤醒（间隔 {}s），重置健康检查计数并进入 {}s 唤醒宽限期",
                    elapsed.as_secs(),
                    HEALTH_WAKE_GRACE_PERIOD.as_secs()
                );
                health_state.note_system_wake(std::time::Instant::now(), HEALTH_WAKE_GRACE_PERIOD);
            }
            last_wall_tick = SystemTime::now();
            last_mono_tick = std::time::Instant::now();

            // 检查状态
            let (should_continue, port) = {
                let status_guard = status.lock().unwrap();
                (status_guard.is_running, status_guard.port)
            };

            if !should_continue {
                break;
            }

            // 检查进程是否还在运行
            let mut exit_status = None;
            let mut unresponsive_failure = false;
            let mut process_exited = {
                let mut process_guard = process.lock().unwrap();
                if launch_replaced(&generation, launch_generation)
                    || intentional_stop.load(Ordering::SeqCst)
                {
                    break;
                }
                if let Some(ref mut child) = process_guard.as_mut() {
                    match child.try_wait() {
                        Ok(Some(st)) => {
                            exit_status = Some(st);
                            *process_guard = None;
                            true
                        }
                        Ok(None) => false, // 进程仍在运行
                        Err(_) => {
                            // 检查进程状态失败
                            *process_guard = None;
                            true
                        }
                    }
                } else {
                    true
                }
            };

            // 进程仍在运行时，探测 HTTP /health；启动迁移宽限期内（首次 /health 成功前且未满
            // HEALTH_STARTUP_GRACE_PERIOD）不因探测失败杀进程，超过阈值后再主动回收并走有界重启。
            if !process_exited && port > 0 {
                if probe_backend_health(port, HEALTH_CHECK_TIMEOUT) {
                    health_state.record_success();
                    crash_restarts.store(0, Ordering::SeqCst);
                    last_wall_tick = SystemTime::now();
                    last_mono_tick = std::time::Instant::now();
                    continue;
                }
                let probe_wall_jump = last_wall_tick
                    .elapsed()
                    .ok()
                    .filter(|d| detect_wake_jump(*d, HEALTH_CHECK_TIMEOUT, HEALTH_WAKE_JUMP_THRESHOLD));
                let probe_mono_jump = Some(last_mono_tick.elapsed())
                    .filter(|d| detect_wake_jump(*d, HEALTH_CHECK_TIMEOUT, HEALTH_WAKE_JUMP_THRESHOLD));
                if let Some(elapsed) = probe_wall_jump.or(probe_mono_jump) {
                    eprintln!(
                        "健康探测期间检测到系统休眠唤醒（间隔 {}s），重置计数并进入 {}s 唤醒宽限期",
                        elapsed.as_secs(),
                        HEALTH_WAKE_GRACE_PERIOD.as_secs()
                    );
                    health_state.note_system_wake(
                        std::time::Instant::now(),
                        HEALTH_WAKE_GRACE_PERIOD,
                    );
                    last_wall_tick = SystemTime::now();
                    last_mono_tick = std::time::Instant::now();
                    continue;
                }
                last_wall_tick = SystemTime::now();
                last_mono_tick = std::time::Instant::now();
                let active_render_hb = marker_dir
                    .as_deref()
                    .is_some_and(|dir| has_fresh_active_heartbeat(dir, &instance_id, ACTIVE_HEARTBEAT_FRESHNESS));
                match health_state
                    .record_failure_with_activity(std::time::Instant::now(), active_render_hb)
                {
                    HealthFailureAction::WaitStartupGrace => {
                        eprintln!(
                            "后端启动宽限期内健康检查暂未就绪（已等待 {}s / {}s，端口 {}）",
                            port_received_at.elapsed().as_secs(),
                            HEALTH_STARTUP_GRACE_PERIOD.as_secs(),
                            port
                        );
                        continue;
                    }
                    HealthFailureAction::WaitWakeGrace => {
                        eprintln!(
                            "系统唤醒宽限期内健康检查暂未就绪（端口 {}），继续等待恢复",
                            port
                        );
                        continue;
                    }
                    HealthFailureAction::WaitActiveWork => {
                        eprintln!(
                            "后端正在活跃渲染（心跳新鲜），暂缓看门狗终止 ({}/{}): 端口 {}",
                            health_state.consecutive_failures(),
                            MAX_ACTIVE_RENDER_HEALTH_FAILURES,
                            port
                        );
                        continue;
                    }
                    HealthFailureAction::Retry => {
                        eprintln!(
                            "后端健康检查失败 ({}/{}): 端口 {} 无响应",
                            health_state.consecutive_failures(),
                            MAX_CONSECUTIVE_HEALTH_FAILURES,
                            port
                        );
                        continue;
                    }
                    HealthFailureAction::TerminateAndRecover => {
                        eprintln!(
                            "后端健康检查连续失败 {} 次，终止无响应进程并尝试恢复",
                            health_state.consecutive_failures()
                        );
                    }
                }
                if intentional_stop.load(Ordering::SeqCst)
                    || launch_replaced(&generation, launch_generation)
                {
                    break;
                }
                exit_status = app_handle
                    .state::<BackendManager>()
                    .terminate_hung_child_for_recovery(launch_generation);
                unresponsive_failure = true;
                process_exited = true;
            }

            if process_exited {
                if launch_replaced(&generation, launch_generation) {
                    break;
                }
                let already = crash_restarts.load(Ordering::SeqCst);
                if !should_auto_restart(intentional_stop.load(Ordering::SeqCst), already) {
                    if !intentional_stop.load(Ordering::SeqCst) {
                        eprintln!("后端进程已退出，自动重启次数已用尽");
                        if let Some(dir) = marker_dir.as_deref() {
                            if unresponsive_failure {
                                let _ = record_crash_exit(dir, &instance_id, WATCHDOG_TIMEOUT_MARKER);
                            } else if let Some(st) = exit_status.as_ref() {
                                let marker = crash_marker_text(st);
                                if let Some(code) = st.code() {
                                    eprintln!("后端异常退出码: {} (0x{:08X})", code, code as u32);
                                }
                                let _ = record_crash_exit(dir, &instance_id, &marker);
                            } else {
                                let _ = record_crash_exit(dir, &instance_id, "exit:handle_lost");
                            }
                            if let Ok(buf) = stderr_tail.lock() {
                                let lines: Vec<String> = buf.iter().cloned().collect();
                                let _ = record_crash_stderr(dir, &instance_id, &lines);
                            }
                        }
                        let (reason, summary) = if unresponsive_failure {
                            ("health_check_failed", bounded_error_summary("后端健康检查连续失败，已停止自动重启"))
                        } else {
                            ("restarts_exhausted", bounded_error_summary("后端进程多次意外退出，已停止自动重启"))
                        };
                        let _ = mark_dead_launch_crashed(&status, &generation, launch_generation, &summary);
                        let _ = app_handle.emit(
                            BACKEND_CRASHED_EVENT,
                            serde_json::json!({
                                "restarts": already,
                                "reason": reason,
                                "error": summary,
                            }),
                        );
                    }
                    break;
                }
                // Write crash marker after the restart decision and before start() (A1-4).
                if !intentional_stop.load(Ordering::SeqCst) {
                    if let Some(dir) = marker_dir.as_deref() {
                        if unresponsive_failure {
                            let _ = record_crash_exit(dir, &instance_id, WATCHDOG_TIMEOUT_MARKER);
                        } else if let Some(st) = exit_status.as_ref() {
                            let marker = crash_marker_text(st);
                            if let Some(code) = st.code() {
                                eprintln!("后端异常退出码: {} (0x{:08X})", code, code as u32);
                            }
                            let _ = record_crash_exit(dir, &instance_id, &marker);
                        } else {
                            let _ = record_crash_exit(dir, &instance_id, "exit:handle_lost");
                        }
                        if let Ok(buf) = stderr_tail.lock() {
                            let lines: Vec<String> = buf.iter().cloned().collect();
                            let _ = record_crash_stderr(dir, &instance_id, &lines);
                        }
                    }
                }
                let delay = crash_restart_delay(already);
                eprintln!(
                    "后端进程意外退出，{} 秒后自动重启（第 {} 次）",
                    delay.as_secs(),
                    already + 1
                );
                thread::sleep(delay);
                if intentional_stop.load(Ordering::SeqCst) || launch_replaced(&generation, launch_generation) {
                    break;
                }
                if !claim_dead_launch(&status, &generation, launch_generation) {
                    break;
                }
                crash_restarts.fetch_add(1, Ordering::SeqCst);
                crash_recovery.store(true, Ordering::SeqCst);
                match app_handle.state::<BackendManager>().start(app_handle.clone()) {
                    Ok(()) => {}
                    Err(error) if error.contains("已在运行") => {}
                    Err(error) => eprintln!("自动重启后端失败: {error}"),
                }
                break;
            }
        }
    }
}


/// Take a freshly spawned child's stdout and stderr pipes before publishing `Child` into
/// shared state, guaranteeing each launch's monitor thread reads exclusively from its own child.
fn take_child_pipes(child: &mut Child) -> (Option<ChildStdout>, Option<ChildStderr>) {
    (child.stdout.take(), child.stderr.take())
}

/// Drop this launch's status only while it is still the current one.
fn claim_dead_launch(
    status: &Arc<Mutex<BackendStatus>>,
    generation: &AtomicU64,
    launch_generation: u64,
) -> bool {
    let mut status_guard = status.lock().unwrap();
    if launch_replaced(generation, launch_generation) {
        return false;
    }
    *status_guard = BackendStatus::default();
    true
}

/// Mark a dead launch as crashed with a bounded error summary so `get_service_status`
/// lets `BackendCrashBanner` hydrate even if the event fired before React mounted.
fn mark_dead_launch_crashed(
    status: &Arc<Mutex<BackendStatus>>,
    generation: &AtomicU64,
    launch_generation: u64,
    error_summary: &str,
) -> bool {
    let mut status_guard = status.lock().unwrap();
    if launch_replaced(generation, launch_generation) {
        return false;
    }
    *status_guard = BackendStatus {
        is_running: false,
        port: 0,
        pid: None,
        start_time: None,
        crashed: true,
        last_error: Some(bounded_error_summary(error_summary)),
    };
    true
}
