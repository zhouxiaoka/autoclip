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
    let src = include_str!("../backend_manager.rs");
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
    let src = include_str!("../backend_manager.rs");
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
    let src = include_str!("../backend_manager.rs");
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
        assert_eq!(crash_marker_text(&av), "exit:0xC0000005");
        let stack = std::process::ExitStatus::from_raw(0xC00000FDu32);
        assert_eq!(crash_marker_text(&stack), "exit:0xC00000FD");
        let heap = std::process::ExitStatus::from_raw(0xC0000374u32);
        assert_eq!(crash_marker_text(&heap), "exit:0xC0000374");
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
    let src = include_str!("../backend_manager.rs");
    // health_check_loop: should_auto_restart -> record_crash_exit -> start
    let health = &src[src.find("fn health_check_loop").unwrap()..src.find("fn take_child_pipes").unwrap()];
    let decision = health.find("should_auto_restart(intentional_stop.load(Ordering::SeqCst), already)").unwrap();
    let write = health.find("record_crash_exit(").unwrap();
    let start = health.rfind(".start(app_handle.clone())").unwrap();
    assert!(decision < write && write < start, "write marker after should_auto_restart, before start()");
}

#[test]
fn exhausted_crashes_emit_backend_crashed_and_early_eof_is_reaped() {
    assert_eq!(super::BACKEND_CRASHED_EVENT, "backend-crashed");
    let src = include_str!("../backend_manager.rs");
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
    let src = include_str!("../backend_manager.rs");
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

    let bm_src = include_str!("../backend_manager.rs");
    assert!(bm_src.contains("WATCHDOG_TIMEOUT_MARKER"));
    assert!(bm_src.contains("if unresponsive_failure {"));
    assert!(bm_src.contains("record_crash_exit(dir, &instance_id, WATCHDOG_TIMEOUT_MARKER)"));
    assert!(bm_src.contains("job.terminate(1);"));
    let job_src = include_str!("../windows_job.rs");
    assert!(job_src.contains("TerminateJobObject(self.0, exit_code)"));
}

#[test]
fn active_render_heartbeat_defers_watchdog_kill_with_bounded_cap() {
    let dir = std::env::temp_dir().join(format!(
        "autoclip-active-hb-{}",
        new_instance_id().unwrap()
    ));
    let instance = new_instance_id().unwrap();
    let markers = shutdown_marker_dir(&dir);
    std::fs::create_dir_all(&markers).unwrap();

    // Missing heartbeat -> false
    assert!(!super::has_fresh_active_heartbeat(
        &markers,
        &instance,
        Duration::from_secs(45)
    ));

    // Fresh idle heartbeat -> false
    std::fs::write(
        markers.join(format!("{instance}.hb")),
        r#"{"stage":"idle","ffmpeg_children":0}"#,
    )
    .unwrap();
    assert!(!super::has_fresh_active_heartbeat(
        &markers,
        &instance,
        Duration::from_secs(45)
    ));

    // Fresh render heartbeat -> true
    std::fs::write(
        markers.join(format!("{instance}.hb")),
        r#"{"stage":"render","ffmpeg_children":1}"#,
    )
    .unwrap();
    assert!(super::has_fresh_active_heartbeat(
        &markers,
        &instance,
        Duration::from_secs(45)
    ));

    // Watchdog defers past 6 failures during active render, but still terminates at bounded cap (36)
    let start = std::time::Instant::now();
    let mut state = super::HealthMonitorState::new(start, Duration::from_secs(90), 6);
    state.record_success();
    for i in 1..6 {
        assert_eq!(
            state.record_failure_with_activity(start + Duration::from_secs(i * 10), true),
            super::HealthFailureAction::Retry
        );
    }
    for i in 6..36 {
        assert_eq!(
            state.record_failure_with_activity(start + Duration::from_secs(i * 10), true),
            super::HealthFailureAction::WaitActiveWork
        );
    }
    assert_eq!(
        state.record_failure_with_activity(start + Duration::from_secs(360), true),
        super::HealthFailureAction::TerminateAndRecover
    );

    // If heartbeat goes stale (active=false) once >= 6 failures, terminate immediately
    let mut stale_state = super::HealthMonitorState::new(start, Duration::from_secs(90), 6);
    stale_state.record_success();
    for i in 1..=6 {
        let _ = stale_state.record_failure_with_activity(start + Duration::from_secs(i * 10), true);
    }
    assert_eq!(
        stale_state.record_failure_with_activity(start + Duration::from_secs(70), false),
        super::HealthFailureAction::TerminateAndRecover
    );

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn active_pipeline_stages_defer_watchdog_while_idle_unknown_and_stale_still_terminate_at_6() {
    let dir = std::env::temp_dir().join(format!(
        "autoclip-pipeline-hb-{}",
        new_instance_id().unwrap()
    ));
    let instance = new_instance_id().unwrap();
    let markers = shutdown_marker_dir(&dir);
    std::fs::create_dir_all(&markers).unwrap();
    let hb_path = markers.join(format!("{instance}.hb"));

    // All 5 active pipeline stages count as active even with 0 ffmpeg children
    for stage in ["screening", "download", "subtitle", "analyze", "render"] {
        std::fs::write(
            &hb_path,
            format!(r#"{{"stage":"{stage}","ffmpeg_children":0}}"#),
        )
        .unwrap();
        assert!(
            super::has_fresh_active_heartbeat(&markers, &instance, Duration::from_secs(90)),
            "expected stage={stage} to defer watchdog"
        );
    }

    // Idle, empty, and unknown stages with 0 ffmpeg children do NOT defer watchdog
    for stage in ["idle", "", "unknown", "bogus"] {
        std::fs::write(
            &hb_path,
            format!(r#"{{"stage":"{stage}","ffmpeg_children":0}}"#),
        )
        .unwrap();
        assert!(
            !super::has_fresh_active_heartbeat(&markers, &instance, Duration::from_secs(90)),
            "expected stage={stage} NOT to defer watchdog"
        );
    }

    // Stale heartbeat (max_age=0) returns false even for analyze stage
    std::fs::write(&hb_path, r#"{"stage":"analyze","ffmpeg_children":0}"#).unwrap();
    std::thread::sleep(Duration::from_millis(15));
    assert!(!super::has_fresh_active_heartbeat(
        &markers,
        &instance,
        Duration::from_millis(1)
    ));

    // Idle / stale hits TerminateAndRecover strictly at failure 6
    let start = std::time::Instant::now();
    let mut idle_state = super::HealthMonitorState::new(start, Duration::from_secs(90), 6);
    idle_state.record_success();
    for i in 1..6 {
        assert_eq!(
            idle_state.record_failure_with_activity(start + Duration::from_secs(i * 10), false),
            super::HealthFailureAction::Retry
        );
    }
    assert_eq!(
        idle_state.record_failure_with_activity(start + Duration::from_secs(60), false),
        super::HealthFailureAction::TerminateAndRecover
    );

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn record_crash_stderr_writes_bounded_sidecar() {
    let dir = std::env::temp_dir().join(format!(
        "autoclip-crash-stderr-{}",
        new_instance_id().unwrap()
    ));
    let instance = new_instance_id().unwrap();
    let markers = shutdown_marker_dir(&dir);
    let lines: Vec<String> = (0..40)
        .map(|i| format!("line-{i}: native crash trace detail 0xC0000409"))
        .collect();
    super::record_crash_stderr(&markers, &instance, &lines).unwrap();
    let written = std::fs::read_to_string(markers.join(format!("{instance}.stderr"))).unwrap();
    assert!(written.len() <= 1500);
    assert!(written.contains("line-39: native crash trace detail 0xC0000409"));
    let _ = std::fs::remove_dir_all(&dir);
}
