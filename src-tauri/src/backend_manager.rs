use serde::{Deserialize, Serialize};
use std::io::{BufRead, BufReader};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, ChildStderr, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicU8, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter, Manager};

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
const WATCHDOG_TIMEOUT_MARKER: &str = "watchdog_timeout";
const MAX_CRASH_ERROR_LEN: usize = 240;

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

struct BackendLaunch {
    program: String,
    args: Vec<String>,
    working_dir: PathBuf,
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
            .join(Self::exe_name("ffmpeg"));
        if ffmpeg_bin.is_file() {
            cmd.env("AUTOCLIP_FFMPEG_PATH", &ffmpeg_bin);
        }
        let ffprobe_bin = launch
            .working_dir
            .join("ffmpeg")
            .join(Self::exe_name("ffprobe"));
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
                    backend_work_dir.join(Self::backend_binary_name()),
                    backend_work_dir
                        .join("autoclip-backend")
                        .join(Self::backend_binary_name()),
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

                let venv_python = Self::venv_python(&backend_work_dir);
                if venv_python.exists() {
                    return Ok(Self::python_launch(
                        venv_python.to_string_lossy().to_string(),
                        backend_work_dir,
                    ));
                }

                // python-build-standalone bundle:
                //   unix:    resources/python/bin/python3
                //   windows: resources/python/python.exe
                let pbs_python = Self::pbs_python(&backend_work_dir);
                if pbs_python.exists() {
                    return Ok(Self::python_launch(
                        pbs_python.to_string_lossy().to_string(),
                        backend_work_dir,
                    ));
                }

                if let Some(system_python) = Self::system_python() {
                    return Ok(Self::python_launch(system_python, backend_work_dir));
                }
            }
        }

        // 开发模式回退到仓库根目录
        if let Ok(current_dir) = std::env::current_dir() {
            if let Some(project_root) = current_dir.parent() {
                let backend_dir = project_root.join("backend");
                if backend_dir.exists() {
                    let venv_python = Self::venv_python(project_root);
                    if venv_python.exists() {
                        return Ok(Self::python_launch(
                            venv_python.to_string_lossy().to_string(),
                            project_root.to_path_buf(),
                        ));
                    }
                    if let Some(system_python) = Self::system_python() {
                        return Ok(Self::python_launch(
                            system_python,
                            project_root.to_path_buf(),
                        ));
                    }
                }
            }
        }

        if let Ok(current_dir) = std::env::current_dir() {
            let backend_dir = current_dir.join("backend");
            if backend_dir.exists() {
                let venv_python = Self::venv_python(&current_dir);
                if venv_python.exists() {
                    return Ok(Self::python_launch(
                        venv_python.to_string_lossy().to_string(),
                        current_dir,
                    ));
                }
                if let Some(system_python) = Self::system_python() {
                    return Ok(Self::python_launch(system_python, current_dir));
                }
            }
        }

        Err("找不到可用的 Python 环境或后端代码".to_string())
    }

    fn exe_name(base: &str) -> String {
        if cfg!(target_os = "windows") {
            format!("{}.exe", base)
        } else {
            base.to_string()
        }
    }

    fn venv_python(root: &std::path::Path) -> PathBuf {
        if cfg!(target_os = "windows") {
            root.join("venv").join("Scripts").join("python.exe")
        } else {
            root.join("venv").join("bin").join("python")
        }
    }

    fn pbs_python(root: &std::path::Path) -> PathBuf {
        if cfg!(target_os = "windows") {
            root.join("python").join("python.exe")
        } else {
            root.join("python").join("bin").join("python3")
        }
    }

    /// First usable Python 3 interpreter on PATH. Rejects Windows Microsoft Store
    /// `WindowsApps\python.exe` App Execution Alias stubs (which spawn with exit 9009
    /// and flash a console without CREATE_NO_WINDOW).
    fn system_python() -> Option<String> {
        let candidates: [&str; 2] = if cfg!(target_os = "windows") {
            ["python", "python3"]
        } else {
            ["python3", "python"]
        };
        candidates
            .iter()
            .find(|name| {
                let mut cmd = Command::new(name);
                cmd.args([
                    "-c",
                    "import sys; print(f'Python {sys.version_info[0]}.{sys.version_info[1]}|{sys.executable}')",
                ])
                .stdin(Stdio::null())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
                #[cfg(target_os = "windows")]
                {
                    use std::os::windows::process::CommandExt;
                    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
                    cmd.creation_flags(CREATE_NO_WINDOW);
                }
                match cmd.output() {
                    Ok(output) => {
                        is_usable_python_probe(output.status.success(), &output.stdout, &output.stderr)
                    }
                    Err(_) => false,
                }
            })
            .map(|name| name.to_string())
    }

    fn python_launch(program: String, working_dir: PathBuf) -> BackendLaunch {
        BackendLaunch {
            program,
            args: vec!["-m".to_string(), "backend.desktop_main".to_string()],
            working_dir,
        }
    }

    fn backend_binary_name() -> &'static str {
        if cfg!(target_os = "windows") {
            "autoclip-backend.exe"
        } else {
            "autoclip-backend"
        }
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
        if let Some(stderr) = stderr {
            thread::spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().flatten() {
                    eprintln!("Backend error: {}", line);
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
                if let (Some(dir), Some(st)) = (marker_dir, exit_status.as_ref()) {
                    let _ = record_crash_exit(dir, instance_id, &crash_marker_text(st));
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
            if let (Some(dir), Some(st)) = (marker_dir, exit_status.as_ref()) {
                let _ = record_crash_exit(dir, instance_id, &crash_marker_text(st));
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
    ) {
        let mut health_state = HealthMonitorState::new(
            port_received_at,
            HEALTH_STARTUP_GRACE_PERIOD,
            MAX_CONSECUTIVE_HEALTH_FAILURES,
        );
        let mut last_wall_tick = SystemTime::now();
        loop {
            thread::sleep(HEALTH_CHECK_INTERVAL);
            if launch_replaced(&generation, launch_generation) {
                break;
            }
            if let Ok(wall_elapsed) = last_wall_tick.elapsed() {
                if detect_wake_jump(wall_elapsed, HEALTH_CHECK_INTERVAL, HEALTH_WAKE_JUMP_THRESHOLD) {
                    eprintln!(
                        "检测到系统休眠唤醒（间隔 {}s），重置健康检查计数并进入 {}s 唤醒宽限期",
                        wall_elapsed.as_secs(),
                        HEALTH_WAKE_GRACE_PERIOD.as_secs()
                    );
                    health_state.note_system_wake(std::time::Instant::now(), HEALTH_WAKE_GRACE_PERIOD);
                }
            }
            last_wall_tick = SystemTime::now();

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
                    continue;
                }
                if let Ok(probe_wall_elapsed) = last_wall_tick.elapsed() {
                    if detect_wake_jump(
                        probe_wall_elapsed,
                        HEALTH_CHECK_TIMEOUT,
                        HEALTH_WAKE_JUMP_THRESHOLD,
                    ) {
                        eprintln!(
                            "健康探测期间检测到系统休眠唤醒（间隔 {}s），重置计数并进入 {}s 唤醒宽限期",
                            probe_wall_elapsed.as_secs(),
                            HEALTH_WAKE_GRACE_PERIOD.as_secs()
                        );
                        health_state.note_system_wake(
                            std::time::Instant::now(),
                            HEALTH_WAKE_GRACE_PERIOD,
                        );
                        last_wall_tick = SystemTime::now();
                        continue;
                    }
                }
                last_wall_tick = SystemTime::now();
                match health_state.record_failure(std::time::Instant::now()) {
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
                                let _ = record_crash_exit(dir, &instance_id, &crash_marker_text(st));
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
                            let _ = record_crash_exit(dir, &instance_id, &crash_marker_text(st));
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

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum HealthFailureAction {
    WaitStartupGrace,
    WaitWakeGrace,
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

    pub(crate) fn record_failure(&mut self, now: std::time::Instant) -> HealthFailureAction {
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
            HealthFailureAction::Retry
        } else {
            HealthFailureAction::TerminateAndRecover
        }
    }

    pub(crate) fn consecutive_failures(&self) -> u8 {
        self.consecutive_failures
    }
}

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

/// 32 bytes from the OS CSPRNG, hex-encoded (64 chars). Fails the launch rather than fall back.
fn new_local_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|_| "无法生成本地令牌".to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// 16 bytes from the OS CSPRNG, hex (32 chars): the backend's per-launch instance id.
fn new_instance_id() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    getrandom::getrandom(&mut bytes).map_err(|_| "无法生成实例标识".to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

pub(crate) fn intent_acknowledged(result: &std::io::Result<bool>) -> bool {
    matches!(result, Ok(true))
}

/// Unexpected exit only. Quit, tray stop, update shutdown, and a manual restart's stop do not.
pub(crate) const MAX_CRASH_RESTARTS: u8 = 3;

pub(crate) fn should_auto_restart(intentional_stop: bool, restarts_already: u8) -> bool {
    !intentional_stop && restarts_already < MAX_CRASH_RESTARTS
}

fn launch_replaced(generation: &AtomicU64, launch_generation: u64) -> bool {
    generation.load(Ordering::SeqCst) != launch_generation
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
enum StartupPortWait {
    Port(u16),
    Eof,
    TimedOut,
    Cancelled,
}

fn wait_for_port_line(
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

/// Validate `system_python()` probe output. Rejects non-zero exits (e.g. Windows Store stub
/// exit code 9009), Microsoft Store redirect messages, Python 2, and bare `WindowsApps\python.exe`
/// App Execution Alias paths.
pub(crate) fn is_usable_python_probe(success: bool, stdout: &[u8], stderr: &[u8]) -> bool {
    if !success {
        return false;
    }
    let out = String::from_utf8_lossy(stdout);
    let err = String::from_utf8_lossy(stderr);
    let lower_all = format!("{out}\n{err}").to_ascii_lowercase();
    if lower_all.contains("microsoft store") {
        return false;
    }
    let first_line = out.lines().next().unwrap_or("").trim();
    let Some((ver, exe)) = first_line.split_once('|') else {
        return false;
    };
    if !ver.starts_with("Python 3.") {
        return false;
    }
    let exe_trimmed = exe.trim();
    if exe_trimmed.is_empty() {
        return false;
    }
    let exe_norm = exe_trimmed.replace('/', "\\").to_ascii_lowercase();
    // Reject bare App Execution Alias stubs under ...\Microsoft\WindowsApps\python*.exe
    // (real Store-installed interpreters resolve inside a package subdirectory).
    if let Some(rest) = exe_norm.split("\\microsoft\\windowsapps\\").nth(1) {
        if !rest.contains('\\') {
            return false;
        }
    }
    true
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

/// 1s, 2s, then 4s. `restarts_already` is how many relaunches already happened.
pub(crate) fn crash_restart_delay(restarts_already: u8) -> Duration {
    Duration::from_secs(1_u64 << u32::from(restarts_already.min(2)))
}

pub(crate) const SHUTDOWN_MARKER_DIR_ENV: &str = "AUTOCLIP_SHUTDOWN_MARKER_DIR";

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

/// 1.5.9: map a process ExitStatus to the on-disk crash marker body.
/// Unix signals become `signal:<n>`; otherwise `exit:<code>` (or `exit:unknown`).
pub(crate) fn crash_marker_text(status: &std::process::ExitStatus) -> String {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(sig) = status.signal() {
            return format!("signal:{sig}");
        }
    }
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

#[cfg(test)]
mod shutdown_intent_tests {
    use super::{crash_marker_text, crash_restart_delay, intent_acknowledged, new_instance_id, new_local_token, notify_shutdown_intent, record_crash_exit, record_unacknowledged_intent, should_auto_restart, shutdown_marker_dir, ShutdownIntent, MAX_CRASH_RESTARTS, SHUTDOWN_MARKER_DIR_ENV};
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::mpsc;
    use std::thread;
    use std::time::{Duration, Instant};

    #[test]
    fn posts_intent_with_token_and_waits_for_200_before_returning() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let (tx, rx) = mpsc::channel();
        let server = std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut buf = [0u8; 1024];
            let n = conn.read(&mut buf).unwrap();
            // The marker write happens here; the caller must still be blocked.
            std::thread::sleep(Duration::from_millis(300));
            tx.send(Instant::now()).unwrap();
            conn.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n").unwrap();
            String::from_utf8_lossy(&buf[..n]).to_string()
        });
        let ok = notify_shutdown_intent(port, "tok123", ShutdownIntent::Update, Duration::from_secs(3)).unwrap();
        let returned = Instant::now();
        assert!(ok);
        assert!(returned >= rx.recv().unwrap(), "returned before the backend answered");
        let request = server.join().unwrap();
        assert!(request.starts_with("POST /internal/shutdown-intent HTTP/1.1"));
        assert!(request.contains("X-AutoClip-Local-Token: tok123"));
        assert!(request.ends_with("{\"kind\":\"update\"}"));
    }

    #[test]
    fn non_200_is_not_success() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut buf = [0u8; 1024];
            let _ = conn.read(&mut buf);
            conn.write_all(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n").unwrap();
        });
        assert!(!notify_shutdown_intent(port, "bad", ShutdownIntent::UserQuit, Duration::from_secs(3)).unwrap());
    }

    #[test]
    fn silent_backend_times_out_within_budget() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let hold = std::thread::spawn(move || {
            let (conn, _) = listener.accept().unwrap();
            std::thread::sleep(Duration::from_millis(1500));
            drop(conn);
        });
        let started = Instant::now();
        let result = notify_shutdown_intent(port, "t", ShutdownIntent::UserQuit, Duration::from_millis(400));
        assert!(result.is_err() || !result.unwrap());
        assert!(started.elapsed() < Duration::from_millis(1200), "waited past the budget");
        hold.join().unwrap();
    }

    #[test]
    fn unreachable_backend_does_not_block() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        assert!(notify_shutdown_intent(port, "t", ShutdownIntent::UserQuit, Duration::from_secs(3)).is_err());
    }

    #[test]
    fn tokens_are_32_csprng_bytes_and_fresh() {
        let (a, b) = (new_local_token().unwrap(), new_local_token().unwrap());
        assert_eq!(a.len(), 64); // 32 bytes
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, b);
    }

    // --- R19 #98 ---------------------------------------------------------------------------
    #[test]
    fn timeout_or_non_200_is_not_acknowledged_and_leaves_an_unacked_record() {
        let silent = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = silent.local_addr().unwrap().port();
        let _hold = thread::spawn(move || { let (_s, _) = silent.accept().unwrap(); thread::sleep(Duration::from_secs(2)); });
        let timed_out = notify_shutdown_intent(port, "t", ShutdownIntent::UserQuit, Duration::from_millis(300));
        assert!(!intent_acknowledged(&timed_out));
        assert!(!intent_acknowledged(&Ok(false)));
        assert!(!intent_acknowledged(&Err(std::io::Error::from(std::io::ErrorKind::ConnectionRefused))));
        assert!(intent_acknowledged(&Ok(true)));
        let dir = std::env::temp_dir().join(format!("acr19-{}", new_instance_id().unwrap()));
        let instance = new_instance_id().unwrap();
        record_unacknowledged_intent(&shutdown_marker_dir(&dir), &instance).unwrap();
        assert_eq!(std::fs::read(dir.join("shutdown_markers").join(&instance)).unwrap(), b"unacked");
        assert!(record_unacknowledged_intent(&shutdown_marker_dir(&dir), "../../etc/passwd").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn unacked_record_never_overwrites_a_marker_that_landed() {
        // R20 #134: one record per instance in the backend's shutdown_markers dir; marker wins.
        let dir = std::env::temp_dir().join(format!("acr20-{}", new_instance_id().unwrap()));
        let instance = new_instance_id().unwrap();
        std::fs::create_dir_all(dir.join("shutdown_markers")).unwrap();
        std::fs::write(dir.join("shutdown_markers").join(&instance), b"user_quit").unwrap();
        record_unacknowledged_intent(&shutdown_marker_dir(&dir), &instance).unwrap();
        assert_eq!(std::fs::read(dir.join("shutdown_markers").join(&instance)).unwrap(), b"user_quit");
        assert!(!dir.join("shutdown_unacked").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn instance_ids_are_32_hex_and_fresh() {
        let a = new_instance_id().unwrap();
        assert_eq!(a.len(), 32);
        assert!(a.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()));
        assert_ne!(a, new_instance_id().unwrap());
    }

    #[test]
    fn stop_records_unacked_only_when_the_intent_was_not_acknowledged() {
        let src = include_str!("backend_manager.rs");
        let stop = &src[src.find("pub fn stop_with_intent").unwrap()..src.find("pub fn restart").unwrap()];
        let notify = stop.find("notify_shutdown_intent(").unwrap();
        let record = stop.find("record_unacknowledged_intent(").unwrap();
        let kill = stop.find("child.kill()").unwrap();
        assert!(notify < record && record < kill, "record before kill, after notify");
        assert!(stop.contains("if !intent_acknowledged(&result)"));
        assert!(!stop.contains("let _ = notify_shutdown_intent"), "result must not be discarded");
    }
    #[test]
    fn shell_writes_unacked_into_the_dir_it_hands_the_backend() {
        // R21 #196: one resolved dir, passed to the backend in env and used by stop() for `unacked`.
        assert_eq!(SHUTDOWN_MARKER_DIR_ENV, "AUTOCLIP_SHUTDOWN_MARKER_DIR");
        let src = include_str!("backend_manager.rs");
        let start = &src[src.find("pub fn start").unwrap()..src.find("pub fn stop_with_intent").unwrap()];
        assert!(start.contains("cmd.env(SHUTDOWN_MARKER_DIR_ENV, dir)"));
        assert!(start.contains("*self.marker_dir.lock().unwrap() = markers;"));
        let stop = &src[src.find("pub fn stop_with_intent").unwrap()..src.find("pub fn restart").unwrap()];
        assert!(stop.contains("self.marker_dir.lock()"));
    }

    #[test]
    fn unexpected_exit_restarts_and_intentional_stop_does_not() {
        assert!(should_auto_restart(false, 0));
        assert!(should_auto_restart(false, MAX_CRASH_RESTARTS - 1));
        assert!(!should_auto_restart(true, 0));
        assert!(!should_auto_restart(false, MAX_CRASH_RESTARTS));
        assert_eq!(crash_restart_delay(0).as_secs(), 1);
        assert_eq!(crash_restart_delay(1).as_secs(), 2);
        assert_eq!(crash_restart_delay(2).as_secs(), 4);
        assert_eq!(crash_restart_delay(9).as_secs(), 4);
        let src = include_str!("backend_manager.rs");
        let stop = &src[src.find("pub fn stop_with_intent").unwrap()..src.find("pub fn restart").unwrap()];
        let flag = stop.find("intentional_stop.store(true").unwrap();
        let notify = stop.find("notify_shutdown_intent(").unwrap();
        assert!(flag < notify, "quit is recorded before the process is asked to exit");
        assert!(src.contains("should_auto_restart(intentional_stop.load(Ordering::SeqCst), already)"));
        assert!(src.contains("crash_recovery.swap(false, Ordering::SeqCst)"));
        assert!(src.contains("launch_replaced(&generation, launch_generation)"));
        assert!(src.contains("claim_dead_launch("));
    }

    #[test]
    fn crash_marker_text_covers_exit_codes_and_unix_signals() {
        // N7: platform-precise asserts — no signal:/exit: either-or.
        #[cfg(unix)]
        {
            use std::os::unix::process::ExitStatusExt;
            // Wait status with WTERMSIG in the low 7 bits (SIGKILL=9, SIGSEGV=11, SIGABRT=6).
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(9)), "signal:9");
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(11)), "signal:11");
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(6)), "signal:6");
            // Normal exits encode the code in the high byte: status = code << 8.
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(0)), "exit:0");
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(1 << 8)), "exit:1");
            assert_eq!(crash_marker_text(&std::process::ExitStatus::from_raw(137 << 8)), "exit:137");
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::ExitStatusExt;
            let av = std::process::ExitStatus::from_raw(0xC0000005u32);
            assert_eq!(crash_marker_text(&av), "exit:3221225477");
            let stack = std::process::ExitStatus::from_raw(0xC00000FDu32);
            assert_eq!(crash_marker_text(&stack), "exit:3221225725");
            let heap = std::process::ExitStatus::from_raw(0xC0000374u32);
            assert_eq!(crash_marker_text(&heap), "exit:3221226356");
            let clean = std::process::ExitStatus::from_raw(0);
            assert_eq!(crash_marker_text(&clean), "exit:0");
            let other = std::process::ExitStatus::from_raw(1);
            assert_eq!(crash_marker_text(&other), "exit:1");
        }
    }

    #[test]
    fn crash_exit_marker_does_not_overwrite_user_quit() {
        let dir = std::env::temp_dir().join(format!("acr-crash-{}", new_instance_id().unwrap()));
        let instance = new_instance_id().unwrap();
        let markers = shutdown_marker_dir(&dir);
        std::fs::create_dir_all(&markers).unwrap();
        std::fs::write(markers.join(&instance), b"user_quit").unwrap();
        record_crash_exit(&markers, &instance, "exit:1").unwrap();
        assert_eq!(std::fs::read(markers.join(&instance)).unwrap(), b"user_quit");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn crash_marker_is_written_after_restart_decision_and_before_start() {
        let src = include_str!("backend_manager.rs");
        // health_check_loop: should_auto_restart -> record_crash_exit -> start
        let health = &src[src.find("fn health_check_loop").unwrap()..src.find("pub enum ShutdownIntent").unwrap()];
        let decision = health.find("should_auto_restart(intentional_stop.load(Ordering::SeqCst), already)").unwrap();
        let write = health.find("record_crash_exit(").unwrap();
        let start = health.rfind(".start(app_handle.clone())").unwrap();
        assert!(decision < write && write < start, "write marker after should_auto_restart, before start()");
    }

    #[test]
    fn exhausted_crashes_emit_backend_crashed_and_early_eof_is_reaped() {
        assert_eq!(super::BACKEND_CRASHED_EVENT, "backend-crashed");
        let src = include_str!("backend_manager.rs");
        assert!(src.contains("fn wait_for_early_exit("));
        let emit_count = src.matches("BACKEND_CRASHED_EVENT,").count();
        assert!(emit_count >= 3, "start failure, early-exit/timeout, and health-loop exhaustion must emit backend-crashed");
    }

    #[test]
    fn bounded_error_summary_sanitizes_and_truncates() {
        let clean = super::bounded_error_summary("line1\n\tline2   line3");
        assert_eq!(clean, "line1 line2 line3");
        let long = "x".repeat(400);
        let truncated = super::bounded_error_summary(&long);
        assert_eq!(truncated.chars().count(), super::MAX_CRASH_ERROR_LEN);
        assert!(truncated.ends_with('…'));
    }

    #[test]
    fn startup_port_wait_handles_port_eof_timeout_and_cancel() {
        use std::sync::atomic::{AtomicBool, AtomicU64};
        let stop = AtomicBool::new(false);
        let gen = AtomicU64::new(1);

        // 1) Normal PORT= arrival
        let (tx, rx) = mpsc::channel();
        tx.send(54321).unwrap();
        assert_eq!(
            super::wait_for_port_line(&rx, Duration::from_secs(1), &stop, &gen, 1),
            super::StartupPortWait::Port(54321)
        );

        // 2) EOF before PORT=
        let (tx, rx) = mpsc::channel::<u16>();
        drop(tx);
        assert_eq!(
            super::wait_for_port_line(&rx, Duration::from_secs(1), &stop, &gen, 1),
            super::StartupPortWait::Eof
        );

        // 3) Timeout while stdout stays open
        let (_tx, rx) = mpsc::channel::<u16>();
        let started = Instant::now();
        assert_eq!(
            super::wait_for_port_line(&rx, Duration::from_millis(250), &stop, &gen, 1),
            super::StartupPortWait::TimedOut
        );
        assert!(started.elapsed() >= Duration::from_millis(200));
        assert!(started.elapsed() < Duration::from_secs(2));

        // 4) Cancelled via intentional_stop
        stop.store(true, std::sync::atomic::Ordering::SeqCst);
        assert_eq!(
            super::wait_for_port_line(&rx, Duration::from_secs(5), &stop, &gen, 1),
            super::StartupPortWait::Cancelled
        );
    }

    #[test]
    fn probe_backend_health_checks_http_2xx_and_bounds_hangs() {
        // 200 OK -> healthy
        let ok_listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let ok_port = ok_listener.local_addr().unwrap().port();
        let ok_srv = thread::spawn(move || {
            let (mut conn, _) = ok_listener.accept().unwrap();
            let mut buf = [0u8; 512];
            let n = conn.read(&mut buf).unwrap();
            let req = String::from_utf8_lossy(&buf[..n]).to_string();
            conn.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok").unwrap();
            req
        });
        assert!(super::probe_backend_health(ok_port, Duration::from_secs(2)));
        assert!(ok_srv.join().unwrap().starts_with("GET /health HTTP/1.1"));

        // 500 -> unhealthy
        let err_listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let err_port = err_listener.local_addr().unwrap().port();
        thread::spawn(move || {
            let (mut conn, _) = err_listener.accept().unwrap();
            let mut buf = [0u8; 512];
            let _ = conn.read(&mut buf);
            let _ = conn.write_all(b"HTTP/1.1 500 Internal Server Error\r\nContent-Length: 0\r\n\r\n");
        });
        assert!(!super::probe_backend_health(err_port, Duration::from_secs(2)));

        // Unreachable port -> unhealthy
        let dead = TcpListener::bind("127.0.0.1:0").unwrap();
        let dead_port = dead.local_addr().unwrap().port();
        drop(dead);
        assert!(!super::probe_backend_health(dead_port, Duration::from_millis(300)));
        assert!(!super::probe_backend_health(0, Duration::from_millis(100)));
    }

    #[test]
    fn system_python_probe_rejects_windows_store_stubs_and_python2() {
        assert!(super::is_usable_python_probe(
            true,
            b"Python 3.13|C:\\Python313\\python.exe\n",
            b"",
        ));
        assert!(super::is_usable_python_probe(
            true,
            b"Python 3.12|/usr/bin/python3\n",
            b"",
        ));
        // Real Store-installed package resides in a subdirectory under WindowsApps
        assert!(super::is_usable_python_probe(
            true,
            b"Python 3.12|C:\\Users\\u\\AppData\\Local\\Microsoft\\WindowsApps\\PythonSoftwareFoundation.Python.3.12\\python.exe\n",
            b"",
        ));
        // Bare WindowsApps stub alias
        assert!(!super::is_usable_python_probe(
            true,
            b"Python 3.12|C:\\Users\\u\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe\n",
            b"",
        ));
        // MS Store exit 9009 stub
        assert!(!super::is_usable_python_probe(
            false,
            b"",
            b"Python was not found; run without arguments to install from the Microsoft Store",
        ));
        // Python 2 rejected
        assert!(!super::is_usable_python_probe(
            true,
            b"Python 2.7|/usr/bin/python\n",
            b"",
        ));
    }

    #[cfg(unix)]
    #[test]
    fn unix_process_group_shutdown_kills_grandchild_and_honors_sigterm() {
        use std::io::{BufRead, BufReader};
        use std::os::unix::process::CommandExt;
        use std::process::{Command, Stdio};

        // 1) Parent spawns a grandchild (sleep 60) and ignores SIGTERM; grace timeout must
        //    escalate to SIGKILL on -pgid and terminate BOTH parent and grandchild.
        let mut cmd = Command::new("/bin/sh");
        cmd.args(["-c", "trap '' TERM; sleep 60 & echo $!; wait"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = cmd.spawn().unwrap();
        let mut line = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut line)
            .unwrap();
        let grandchild_pid: libc::pid_t = line.trim().parse().expect("grandchild pid");
        assert_eq!(unsafe { libc::kill(grandchild_pid, 0) }, 0, "grandchild should be alive");

        super::terminate_unix_process_group(&mut child, Duration::from_millis(200)).unwrap();
        let _ = child.wait();
        // Give kernel a brief moment to reap grandchild after SIGKILL to -pgid.
        let mut grandchild_dead = false;
        for _ in 0..40 {
            if unsafe { libc::kill(grandchild_pid, 0) } != 0
                && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
            {
                grandchild_dead = true;
                break;
            }
            thread::sleep(Duration::from_millis(25));
        }
        assert!(grandchild_dead, "grandchild must not survive process-group shutdown");

        // 2) Graceful SIGTERM: child traps SIGTERM and exits cleanly well before grace expires.
        let mut graceful_cmd = Command::new("/bin/sh");
        graceful_cmd
            .args(["-c", "trap 'exit 0' TERM; echo ready; while true; do sleep 0.05; done"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        unsafe {
            graceful_cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut graceful = graceful_cmd.spawn().unwrap();
        let mut ready = String::new();
        BufReader::new(graceful.stdout.take().unwrap())
            .read_line(&mut ready)
            .unwrap();
        assert_eq!(ready.trim(), "ready");
        let started = Instant::now();
        super::terminate_unix_process_group(&mut graceful, Duration::from_secs(3)).unwrap();
        let status = graceful.wait().unwrap();
        assert!(status.success(), "child should exit 0 on graceful SIGTERM");
        assert!(started.elapsed() < Duration::from_secs(2), "graceful exit should not wait full grace timeout");
    }

    #[cfg(unix)]
    #[test]
    fn stale_recovery_generation_never_kills_newer_child() {
        use std::os::unix::process::CommandExt;
        use std::process::{Command, Stdio};
        let mgr = super::BackendManager::new();
        mgr.generation.store(2, std::sync::atomic::Ordering::SeqCst);
        let mut cmd = Command::new("/bin/sleep");
        cmd.arg("30").stdout(Stdio::null()).stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = cmd.spawn().unwrap();
        let pid = child.id();
        *mgr.process.lock().unwrap() = Some(child);

        // Stale generation 1 must NOT take or kill generation 2's child.
        assert!(mgr.terminate_hung_child_for_recovery(1).is_none());
        {
            let mut guard = mgr.process.lock().unwrap();
            let c = guard.as_mut().expect("newer child must remain stored");
            assert_eq!(c.id(), pid);
            assert!(c.try_wait().unwrap().is_none(), "newer child must still be running");
        }

        // Current generation 2 cleans up cleanly and quickly via -pgid SIGTERM.
        let started = Instant::now();
        assert!(mgr.terminate_hung_child_for_recovery(2).is_some());
        assert!(started.elapsed() < Duration::from_secs(2));
        assert!(mgr.process.lock().unwrap().is_none());
    }

    #[cfg(unix)]
    #[test]
    fn pipes_are_bound_before_publishing_child_and_never_stolen() {
        use std::io::{BufRead, BufReader};
        use std::process::{Command, Stdio};

        let mgr = super::BackendManager::new();

        // Launch A takes its own pipes before Child A is stored in `mgr.process`.
        let mut child_a = Command::new("/bin/sh")
            .args(["-c", "echo PORT=18181"])
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let (stdout_a, stderr_a) = super::take_child_pipes(&mut child_a);
        assert!(stdout_a.is_some() && stderr_a.is_some());
        assert!(child_a.stdout.is_none() && child_a.stderr.is_none());
        *mgr.process.lock().unwrap() = Some(child_a);

        // Launch B replaces `mgr.process` after taking its own pipes.
        let mut child_b = Command::new("/bin/sh")
            .args(["-c", "echo PORT=29292"])
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let (stdout_b, stderr_b) = super::take_child_pipes(&mut child_b);
        assert!(stdout_b.is_some() && stderr_b.is_some());
        let old_a = mgr.process.lock().unwrap().replace(child_b);
        if let Some(mut a) = old_a {
            let _ = a.wait();
        }

        // Launch A's monitor reads exclusively from A's pipe; Launch B's pipe stays intact.
        let mut line_a = String::new();
        BufReader::new(stdout_a.unwrap()).read_line(&mut line_a).unwrap();
        assert_eq!(line_a.trim(), "PORT=18181");

        let mut line_b = String::new();
        BufReader::new(stdout_b.unwrap()).read_line(&mut line_b).unwrap();
        assert_eq!(line_b.trim(), "PORT=29292");

        if let Some(mut b) = mgr.process.lock().unwrap().take() {
            let _ = b.wait();
        }

        // Source contract: start() binds pipes before publishing `process`, and
        // read_port_and_health_check() never takes pipes out of `self.process`.
        let src = include_str!("backend_manager.rs");
        let start_fn = &src[src.find("pub fn start").unwrap()..src.find("pub fn record_start_failure").unwrap()];
        let take_pos = start_fn.find("take_child_pipes(&mut child)").unwrap();
        let publish_pos = start_fn.find("*process = unpublished_child.take();").unwrap();
        assert!(take_pos < publish_pos, "pipes must be taken before publishing child");

        let read_fn = &src[src.find("fn read_port_and_health_check").unwrap()..src.find("fn wait_for_early_exit").unwrap()];
        assert!(!read_fn.contains("child.stdout.take()"), "monitor must not steal stdout from shared process");
        assert!(!read_fn.contains("child.stderr.take()"), "monitor must not steal stderr from shared process");
    }

    #[cfg(unix)]
    #[test]
    fn early_eof_reaper_checks_generation_and_intentional_stop_before_taking_child() {
        use std::os::unix::process::CommandExt;
        use std::process::{Command, Stdio};
        use std::sync::atomic::Ordering;

        let mgr = super::BackendManager::new();
        mgr.generation.store(2, Ordering::SeqCst);

        let mut cmd = Command::new("/bin/sleep");
        cmd.arg("30").stdout(Stdio::null()).stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = cmd.spawn().unwrap();
        let pid = child.id();
        *mgr.process.lock().unwrap() = Some(child);

        // 1) Stale generation 1 must not poll/take/kill generation 2's running child.
        let (exited, status) = super::BackendManager::wait_for_early_exit_with_budget(
            &mgr.process,
            &mgr.teardown,
            &mgr.intentional_stop,
            &mgr.generation,
            1,
            3,
            Duration::from_millis(15),
        );
        assert!(!exited && status.is_none());
        assert_eq!(mgr.process.lock().unwrap().as_ref().unwrap().id(), pid);
        assert!(mgr.process.lock().unwrap().as_mut().unwrap().try_wait().unwrap().is_none());

        // 2) Intentional stop on current generation 2 must also leave child for stop_with_intent().
        mgr.intentional_stop.store(true, Ordering::SeqCst);
        let (exited, status) = super::BackendManager::wait_for_early_exit_with_budget(
            &mgr.process,
            &mgr.teardown,
            &mgr.intentional_stop,
            &mgr.generation,
            2,
            3,
            Duration::from_millis(15),
        );
        assert!(!exited && status.is_none());
        assert!(mgr.process.lock().unwrap().as_mut().unwrap().try_wait().unwrap().is_none());

        // 3) Generation changes mid-poll -> bails out before `.take()`, child stays alive.
        mgr.intentional_stop.store(false, Ordering::SeqCst);
        let gen_bumper = mgr.generation.clone();
        let bumper = thread::spawn(move || {
            thread::sleep(Duration::from_millis(45));
            gen_bumper.store(3, Ordering::SeqCst);
        });
        let (exited, status) = super::BackendManager::wait_for_early_exit_with_budget(
            &mgr.process,
            &mgr.teardown,
            &mgr.intentional_stop,
            &mgr.generation,
            2,
            20,
            Duration::from_millis(20),
        );
        bumper.join().unwrap();
        assert!(!exited && status.is_none());
        assert_eq!(mgr.process.lock().unwrap().as_ref().unwrap().id(), pid);
        assert!(mgr.process.lock().unwrap().as_mut().unwrap().try_wait().unwrap().is_none());

        // 4) Current generation 3 with intentional_stop=false reaps hung child cleanly.
        let (exited, status) = super::BackendManager::wait_for_early_exit_with_budget(
            &mgr.process,
            &mgr.teardown,
            &mgr.intentional_stop,
            &mgr.generation,
            3,
            2,
            Duration::from_millis(15),
        );
        assert!(exited && status.is_some());
        assert!(mgr.process.lock().unwrap().is_none());
    }

    #[cfg(unix)]
    fn spawn_slow_sigterm_child(delay_secs: &str) -> std::process::Child {
        use std::io::{BufRead, BufReader};
        use std::os::unix::process::CommandExt;
        use std::process::{Command, Stdio};

        let script = format!(
            "trap 'sleep {delay_secs}; exit 0' TERM; echo ready; while true; do sleep 0.05; done"
        );
        let mut cmd = Command::new("/bin/sh");
        cmd.args(["-c", &script])
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = cmd.spawn().unwrap();
        let mut ready = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut ready)
            .unwrap();
        assert_eq!(ready.trim(), "ready");
        child
    }

    #[cfg(unix)]
    #[test]
    fn concurrent_stop_waits_for_in_flight_teardown_until_child_exits() {
        use std::sync::atomic::Ordering;
        use std::sync::Arc;

        let mgr = Arc::new(super::BackendManager::new());
        let child = spawn_slow_sigterm_child("0.4");
        let pid = child.id() as libc::pid_t;
        {
            let mut status = mgr.status.lock().unwrap();
            status.is_running = true;
            status.pid = Some(child.id());
            *mgr.process.lock().unwrap() = Some(child);
            mgr.generation.store(1, Ordering::SeqCst);
        }

        let mgr1 = mgr.clone();
        let stop1 = thread::spawn(move || mgr1.stop_with_intent(ShutdownIntent::UserQuit));

        // Wait until first stop has claimed teardown while child is still gracefully exiting.
        let wait_deadline = Instant::now() + Duration::from_secs(2);
        while !mgr.teardown.is_in_progress() {
            assert!(Instant::now() < wait_deadline, "first stop never entered teardown");
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(unsafe { libc::kill(pid, 0) }, 0, "child should still be alive during teardown");

        // Second concurrent stop must block until the first teardown finishes reaping `child`.
        let second_started = Instant::now();
        let stop2_res = mgr.stop_with_intent(ShutdownIntent::UserQuit);
        let second_elapsed = second_started.elapsed();
        assert!(stop2_res.is_ok());
        assert!(stop1.join().unwrap().is_ok());

        // When second stop returns Ok(()), the child must already be completely reaped (ESRCH).
        assert_ne!(unsafe { libc::kill(pid, 0) }, 0, "child must have exited before second stop returned");
        assert_eq!(
            std::io::Error::last_os_error().raw_os_error(),
            Some(libc::ESRCH)
        );
        assert!(
            second_elapsed >= Duration::from_millis(200),
            "second stop returned too early ({second_elapsed:?}) before teardown finished"
        );
        assert!(!mgr.get_status().is_running);
        assert!(mgr.process.lock().unwrap().is_none());
    }

    #[cfg(unix)]
    #[test]
    fn start_waits_for_in_flight_teardown_and_recovery_yields_to_stop() {
        use std::sync::atomic::Ordering;
        use std::sync::Arc;

        let mgr = Arc::new(super::BackendManager::new());
        let child = spawn_slow_sigterm_child("0.4");
        let pid = child.id() as libc::pid_t;
        {
            let mut status = mgr.status.lock().unwrap();
            status.is_running = true;
            status.pid = Some(child.id());
            *mgr.process.lock().unwrap() = Some(child);
            mgr.generation.store(1, Ordering::SeqCst);
        }

        let mgr_stop = mgr.clone();
        let stop_handle = thread::spawn(move || mgr_stop.stop_with_intent(ShutdownIntent::UserQuit));

        let wait_deadline = Instant::now() + Duration::from_secs(2);
        while !mgr.teardown.is_in_progress() {
            assert!(Instant::now() < wait_deadline, "stop never entered teardown");
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(unsafe { libc::kill(pid, 0) }, 0, "child should still be alive during teardown");

        // Crash recovery yields immediately when an intentional stop is in flight.
        assert_eq!(mgr.begin_launch_after_teardown(true).unwrap(), None);

        // Manual start must wait until teardown finishes reaping `child` so two backends never overlap.
        let mgr_start = mgr.clone();
        let start_started = Instant::now();
        let start_handle = thread::spawn(move || {
            let gen = mgr_start.begin_launch_after_teardown(false).unwrap();
            let child_alive_at_reserve = unsafe { libc::kill(pid, 0) } == 0;
            (gen, child_alive_at_reserve)
        });

        let (reserved_gen, child_alive_at_reserve) = start_handle.join().unwrap();
        let start_elapsed = start_started.elapsed();
        assert!(stop_handle.join().unwrap().is_ok());

        assert!(reserved_gen.is_some(), "manual start should reserve a launch after teardown finishes");
        assert!(
            !child_alive_at_reserve,
            "old backend child must already be dead before new launch is reserved"
        );
        assert!(
            start_elapsed >= Duration::from_millis(200),
            "start reserved too early ({start_elapsed:?}) while teardown was in flight"
        );
        assert!(mgr.get_status().is_running);
    }

    #[test]
    fn teardown_gate_serializes_concurrent_acquires_and_blocks_launch() {
        use std::sync::Arc;

        let mgr = Arc::new(super::BackendManager::new());
        let first_guard = mgr.teardown.acquire();
        assert!(mgr.teardown.is_in_progress());

        let (acquired_tx, acquired_rx) = mpsc::channel();
        let mgr_second = mgr.clone();
        let second_teardown = thread::spawn(move || {
            let _g = mgr_second.teardown.acquire();
            acquired_tx.send(Instant::now()).unwrap();
        });

        let (launched_tx, launched_rx) = mpsc::channel();
        let mgr_start = mgr.clone();
        let start_waiter = thread::spawn(move || {
            let gen = mgr_start.begin_launch_after_teardown(false).unwrap();
            launched_tx.send((Instant::now(), gen)).unwrap();
        });

        // Neither the second teardown nor a manual start may proceed while the first guard is held.
        assert!(acquired_rx.recv_timeout(Duration::from_millis(80)).is_err());
        assert!(launched_rx.recv_timeout(Duration::from_millis(40)).is_err());

        let released_at = Instant::now();
        drop(first_guard);

        let second_acquired_at = acquired_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        let (launched_at, gen) = launched_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        second_teardown.join().unwrap();
        start_waiter.join().unwrap();

        assert!(second_acquired_at >= released_at);
        assert!(launched_at >= released_at);
        assert!(gen.is_some());
        assert!(!mgr.teardown.is_in_progress());
        assert!(mgr.get_status().is_running);
    }

    #[test]
    fn health_monitor_honors_startup_grace_before_first_healthy_probe() {
        use super::{HealthFailureAction, HealthMonitorState, HEALTH_STARTUP_GRACE_PERIOD};

        assert!(
            HEALTH_STARTUP_GRACE_PERIOD >= Duration::from_secs(60),
            "startup grace must be generous enough for slow migrations"
        );

        let t0 = Instant::now();

        // 1) Never healthy yet: >3 consecutive failures inside 90s grace must NOT terminate.
        let mut cold_start = HealthMonitorState::new(t0, Duration::from_secs(90), 3);
        for secs in [5, 10, 15, 25, 45, 89] {
            assert_eq!(
                cold_start.record_failure(t0 + Duration::from_secs(secs)),
                HealthFailureAction::WaitStartupGrace,
                "must not kill backend at +{secs}s inside startup grace"
            );
        }
        // Once grace window elapses with >= 3 consecutive failures and still unhealthy -> recover.
        assert_eq!(
            cold_start.record_failure(t0 + Duration::from_secs(90)),
            HealthFailureAction::TerminateAndRecover
        );

        // 2) Once /health succeeds at least once, normal 3-failure threshold applies immediately
        //    even if still within the original 90s window.
        let mut recovered_then_hung = HealthMonitorState::new(t0, Duration::from_secs(90), 3);
        for secs in [5, 10, 15, 20] {
            assert_eq!(
                recovered_then_hung.record_failure(t0 + Duration::from_secs(secs)),
                HealthFailureAction::WaitStartupGrace
            );
        }
        recovered_then_hung.record_success();
        assert_eq!(recovered_then_hung.consecutive_failures(), 0);
        assert_eq!(
            recovered_then_hung.record_failure(t0 + Duration::from_secs(30)),
            HealthFailureAction::Retry
        );
        assert_eq!(
            recovered_then_hung.record_failure(t0 + Duration::from_secs(35)),
            HealthFailureAction::Retry
        );
        assert_eq!(
            recovered_then_hung.record_failure(t0 + Duration::from_secs(40)),
            HealthFailureAction::TerminateAndRecover
        );

        // 3) Sleep/wake edge case: first failure occurs after grace window already elapsed ->
        //    still requires 3 consecutive failures rather than killing on a single transient miss.
        let mut post_sleep = HealthMonitorState::new(t0, Duration::from_secs(90), 3);
        assert_eq!(
            post_sleep.record_failure(t0 + Duration::from_secs(100)),
            HealthFailureAction::Retry
        );
        assert_eq!(
            post_sleep.record_failure(t0 + Duration::from_secs(105)),
            HealthFailureAction::Retry
        );
        assert_eq!(
            post_sleep.record_failure(t0 + Duration::from_secs(110)),
            HealthFailureAction::TerminateAndRecover
        );
    }

    #[test]
    fn health_monitor_default_budget_tolerates_at_least_60_seconds_of_busy_backend() {
        use super::{
            HealthFailureAction, HealthMonitorState, HEALTH_CHECK_INTERVAL, HEALTH_CHECK_TIMEOUT,
            HEALTH_STARTUP_GRACE_PERIOD, MAX_CONSECUTIVE_HEALTH_FAILURES,
        };

        assert!(
            HEALTH_CHECK_TIMEOUT >= Duration::from_secs(5),
            "probe timeout must be >= 5s to avoid false timeouts under heavy load"
        );
        assert!(
            MAX_CONSECUTIVE_HEALTH_FAILURES >= 6,
            "consecutive failure threshold must be >= 6"
        );
        let consecutive_budget = (HEALTH_CHECK_INTERVAL + HEALTH_CHECK_TIMEOUT)
            * u32::from(MAX_CONSECUTIVE_HEALTH_FAILURES);
        assert!(
            consecutive_budget >= Duration::from_secs(60),
            "total consecutive watchdog budget must be >= 60s, got {:?}",
            consecutive_budget
        );

        let t0 = Instant::now();
        let mut state = HealthMonitorState::new(
            t0,
            HEALTH_STARTUP_GRACE_PERIOD,
            MAX_CONSECUTIVE_HEALTH_FAILURES,
        );
        state.record_success();
        for idx in 1..MAX_CONSECUTIVE_HEALTH_FAILURES {
            assert_eq!(
                state.record_failure(t0 + Duration::from_secs(u64::from(idx) * 10)),
                HealthFailureAction::Retry,
                "failure {idx}/{} must not prematurely kill a busy backend",
                MAX_CONSECUTIVE_HEALTH_FAILURES
            );
        }
        assert_eq!(
            state.record_failure(
                t0 + Duration::from_secs(u64::from(MAX_CONSECUTIVE_HEALTH_FAILURES) * 10)
            ),
            HealthFailureAction::TerminateAndRecover
        );
    }

    #[test]
    fn health_monitor_wake_jump_opens_grace_window_and_resets_failures() {
        use super::{
            detect_wake_jump, HealthFailureAction, HealthMonitorState, HEALTH_CHECK_INTERVAL,
            HEALTH_WAKE_GRACE_PERIOD, HEALTH_WAKE_JUMP_THRESHOLD,
        };

        assert!(!detect_wake_jump(
            HEALTH_CHECK_INTERVAL + Duration::from_secs(10),
            HEALTH_CHECK_INTERVAL,
            HEALTH_WAKE_JUMP_THRESHOLD,
        ));
        assert!(detect_wake_jump(
            HEALTH_CHECK_INTERVAL + HEALTH_WAKE_JUMP_THRESHOLD,
            HEALTH_CHECK_INTERVAL,
            HEALTH_WAKE_JUMP_THRESHOLD,
        ));

        let t0 = Instant::now();
        let mut state = HealthMonitorState::new(t0, Duration::from_secs(90), 3);
        state.record_success();
        assert_eq!(state.record_failure(t0 + Duration::from_secs(10)), HealthFailureAction::Retry);
        assert_eq!(state.record_failure(t0 + Duration::from_secs(15)), HealthFailureAction::Retry);
        assert_eq!(state.consecutive_failures(), 2);

        // OS wake resets accumulated failures and opens wake grace window.
        let wake_at = t0 + Duration::from_secs(100);
        state.note_system_wake(wake_at, HEALTH_WAKE_GRACE_PERIOD);
        assert_eq!(state.consecutive_failures(), 0);
        for offset in [0, 10, 30, 59] {
            assert_eq!(
                state.record_failure(wake_at + Duration::from_secs(offset)),
                HealthFailureAction::WaitWakeGrace
            );
        }
        assert_eq!(state.consecutive_failures(), 0);

        // Once wake grace expires, normal 3-strike threshold resumes.
        let after = wake_at + HEALTH_WAKE_GRACE_PERIOD;
        assert_eq!(state.record_failure(after), HealthFailureAction::Retry);
        assert_eq!(state.record_failure(after + Duration::from_secs(5)), HealthFailureAction::Retry);
        assert_eq!(
            state.record_failure(after + Duration::from_secs(10)),
            HealthFailureAction::TerminateAndRecover
        );
    }

    #[test]
    fn watchdog_kill_writes_distinct_marker_and_windows_job_uses_nonzero_terminate() {
        let dir = std::env::temp_dir().join(format!(
            "autoclip-watchdog-marker-{}",
            new_instance_id().unwrap()
        ));
        let instance = new_instance_id().unwrap();
        let markers = shutdown_marker_dir(&dir);
        record_crash_exit(&markers, &instance, super::WATCHDOG_TIMEOUT_MARKER).unwrap();
        assert_eq!(
            std::fs::read(markers.join(&instance)).unwrap(),
            super::WATCHDOG_TIMEOUT_MARKER.as_bytes()
        );
        let _ = std::fs::remove_dir_all(&dir);

        let bm_src = include_str!("backend_manager.rs");
        assert!(bm_src.contains("WATCHDOG_TIMEOUT_MARKER"));
        assert!(bm_src.contains("if unresponsive_failure {"));
        assert!(bm_src.contains("record_crash_exit(dir, &instance_id, WATCHDOG_TIMEOUT_MARKER)"));
        assert!(bm_src.contains("job.terminate(1);"));
        let job_src = include_str!("windows_job.rs");
        assert!(job_src.contains("TerminateJobObject(self.0, exit_code)"));
    }
}
