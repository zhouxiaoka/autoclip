use std::path::PathBuf;
use std::process::{Command, Stdio};

pub(super) struct BackendLaunch {
    pub(super) program: String,
    pub(super) args: Vec<String>,
    pub(super) working_dir: PathBuf,
}

pub(super) fn exe_name(base: &str) -> String {
    if cfg!(target_os = "windows") {
        format!("{}.exe", base)
    } else {
        base.to_string()
    }
}

pub(super) fn venv_python(root: &std::path::Path) -> PathBuf {
    if cfg!(target_os = "windows") {
        root.join("venv").join("Scripts").join("python.exe")
    } else {
        root.join("venv").join("bin").join("python")
    }
}

pub(super) fn pbs_python(root: &std::path::Path) -> PathBuf {
    if cfg!(target_os = "windows") {
        root.join("python").join("python.exe")
    } else {
        root.join("python").join("bin").join("python3")
    }
}

/// First usable Python 3 interpreter on PATH. Rejects Windows Microsoft Store
/// `WindowsApps\python.exe` App Execution Alias stubs (which spawn with exit 9009
/// and flash a console without CREATE_NO_WINDOW).
pub(super) fn system_python() -> Option<String> {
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

pub(super) fn python_launch(program: String, working_dir: PathBuf) -> BackendLaunch {
    BackendLaunch {
        program,
        args: vec!["-m".to_string(), "backend.desktop_main".to_string()],
        working_dir,
    }
}

pub(super) fn backend_binary_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "autoclip-backend.exe"
    } else {
        "autoclip-backend"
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

/// 32 bytes from the OS CSPRNG, hex-encoded (64 chars). Fails the launch rather than fall back.
pub(super) fn new_local_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|_| "无法生成本地令牌".to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// 16 bytes from the OS CSPRNG, hex (32 chars): the backend's per-launch instance id.
pub(super) fn new_instance_id() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    getrandom::getrandom(&mut bytes).map_err(|_| "无法生成实例标识".to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}
