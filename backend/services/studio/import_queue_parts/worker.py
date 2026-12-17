"""Single-lane item claiming, project handoff, liveness probes, startup recovery, and worker loop."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any


def _iq():
    from backend.services.studio import import_queue as m
    return m


def _claim_next() -> dict[str, Any] | None:
    iq = _iq()
    conn = iq.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        state = conn.execute("SELECT desired_state FROM control WHERE singleton=1").fetchone()[0]
        if state != "running":
            conn.rollback()
            return None
        row = conn.execute(
            """
            SELECT i.* FROM items i
            JOIN batches b ON b.id=i.batch_id
            WHERE i.status='ready'
              AND NOT EXISTS (
                  SELECT 1 FROM items active
                  WHERE active.status IN ('importing','processing','unknown')
              )
            ORDER BY b.created_at,i.position
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        now = iq._now()
        from backend.services.studio import store

        updated = conn.execute(
            """
            UPDATE items SET status='importing',issue='',claim_instance=?,updated_at=?
            WHERE id=? AND status='ready'
            """,
            (store.INSTANCE, now, row["id"]),
        ).rowcount
        if updated != 1:
            conn.rollback()
            return None
        conn.commit()
        claimed = dict(row)
        claimed.update(status="importing", claim_instance=store.INSTANCE, updated_at=now)
        return claimed
    finally:
        conn.close()


def _project_id(item_id: str) -> str:
    from backend.services.studio.import_receipts import operation_project_id

    return operation_project_id(f"studio-import-queue:{item_id}")


def _project_exists(project_id: str) -> bool:
    from backend.core.database import SessionLocal
    from backend.models.project import Project

    with SessionLocal() as db:
        return db.get(Project, project_id) is not None


def _raw_video(project_id: str) -> Path | None:
    iq = _iq()
    from backend.services.studio import store

    try:
        raw = store.get_projects_directory() / project_id / "raw"
    except (FileNotFoundError, ValueError):
        return None
    if not raw.is_dir():
        return None
    videos = sorted(
        path for path in raw.glob("input.*")
        if path.is_file() and path.suffix.lower() in iq._VIDEO_EXTENSIONS
    )
    return videos[0] if videos else None


def _preferences(item: dict[str, Any]):
    iq = _iq()
    from backend.services.studio.models import ImportOptions

    options = iq._batch_options(item)
    options = {**options, "auto_start": True, "source_window": None}
    window = item["source_window"]
    duration = item["duration"]
    if window == "review" and duration is not None and duration <= 1800:
        window = "full"
    if window == "review" and (duration is None or duration > 1800):
        raise iq.QueueInvalid("source window must be chosen for a long or unknown video")
    if window == "first":
        options["source_window"] = {"start": 0, "end": 1800}
    return ImportOptions.model_validate(options)


def _ensure_project(item: dict[str, Any], prefs) -> tuple[str, Path]:
    iq = _iq()
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services.project_service import ProjectService
    from backend.services.studio import pipeline_resume, store
    from backend.services.studio.models import import_project_data

    project_id = iq._project_id(item["id"])
    source = iq.item_directory(item["id"]) / item["source_rel"] if item.get("source_rel") else None
    source = source if source is not None and source.is_file() else None
    raw_existing = iq._raw_video(project_id)
    stale_source_claim = bool(item.get("source_rel")) and source is None and raw_existing is not None
    if not raw_existing and source is None:
        raise iq.QueueInvalid("managed source is missing")

    source_moved = subtitle_moved = False
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        if project is None:
            if store.directory(project_id).exists():
                raise iq.QueueConflict("queue project directory exists without a durable ownership record")
            data = import_project_data(Path(item["name"]).stem[:200] or "智能剪辑", prefs)
            data.settings["batch_import_queue"] = {
                "item_id": item["id"],
                "batch_id": item["batch_id"],
            }
            project = ProjectService(db).create_project(data, project_id=project_id)
        else:
            ownership = (project.processing_config or {}).get("batch_import_queue")
            if (not isinstance(ownership, dict)
                    or ownership.get("item_id") != item["id"]
                    or ownership.get("batch_id") != item["batch_id"]):
                raise iq.QueueConflict("queue project identity belongs to a different operation")
        raw = store.directory(project_id) / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        target = raw / f"input{item['extension']}"
        if source is not None:
            previous_video = Path(project.video_path) if project.video_path else None
            if target.resolve() != source.resolve():
                try:
                    iq.os.replace(source, target)
                except OSError:
                    iq.shutil.move(str(source), str(target))
            source_moved = True
            if previous_video is not None and previous_video != target:
                previous_video.unlink(missing_ok=True)
            for candidate in raw.glob("input.*"):
                if candidate != target and candidate.suffix.lower() in iq._VIDEO_EXTENSIONS:
                    candidate.unlink(missing_ok=True)
            # A replacement video invalidates checkpoints and an old subtitle
            # derived from the previous bytes.
            pipeline_resume.clear_pipeline_cache(store.directory(project_id) / "metadata", raw_dir=raw)
        elif raw_existing is not None:
            target = raw_existing
        if not target.is_file():
            raise iq.QueueInvalid("project source could not be prepared")
        subtitle = iq.item_directory(item["id"]) / item["subtitle_rel"] if item.get("subtitle_rel") else None
        subtitle = subtitle if subtitle is not None and subtitle.is_file() else None
        project_subtitle = raw / "input.srt"
        if subtitle is not None:
            try:
                iq.os.replace(subtitle, project_subtitle)
            except OSError:
                iq.shutil.move(str(subtitle), str(project_subtitle))
            subtitle_moved = True
        elif source_moved:
            project_subtitle.unlink(missing_ok=True)
        project.video_path = str(target)
        db.commit()
    stale_subtitle_claim = bool(item.get("subtitle_rel")) and not (iq.item_directory(item["id"]) / item["subtitle_rel"]).is_file()
    if source_moved or subtitle_moved or stale_source_claim or stale_subtitle_claim:
        try:
            with iq._transaction() as conn:
                conn.execute(
                    """
                    UPDATE items SET source_rel=CASE WHEN ? THEN NULL ELSE source_rel END,
                        subtitle_rel=CASE WHEN ? THEN NULL ELSE subtitle_rel END,
                        updated_at=? WHERE id=?
                    """,
                    (
                        source_moved or stale_source_claim,
                        subtitle_moved or source_moved or stale_subtitle_claim,
                        iq._now(),
                        item["id"],
                    ),
                )
        except Exception:  # noqa: BLE001 - project custody is already durable
            iq.logger.warning("Could not clear queue custody after project handoff")
    directory = iq.item_directory(item["id"])
    if directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()
    return project_id, target


_DISK_FULL_HINTS = (
    "磁盘可用空间不足",
    "磁盘空间不足",
    "no space left",
    "disk_full",
    "enospc",
)


def _is_disk_full_failure(project_id: str, issue: str) -> bool:
    """Detect disk-full terminal failures so the batch import queue pauses immediately."""
    iq = _iq()
    low = (issue or "").lower()
    if any(tok in low for tok in _DISK_FULL_HINTS):
        return True
    state = iq._generation_state(project_id)
    if state:
        _, generation, analysis = state
        for bucket in (generation, analysis):
            code = str(bucket.get("error_code") or bucket.get("code") or "").strip().lower()
            if code in ("disk", "disk_full", "enospc"):
                return True
    return False


def _generation_state(project_id: str) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    from backend.services.studio import store

    try:
        state = store.read(project_id)
    except (FileNotFoundError, ValueError):
        return None
    generation = state.get("generation") if isinstance(state.get("generation"), dict) else {}
    analysis = state.get("analysis") if isinstance(state.get("analysis"), dict) else {}
    status = generation.get("status") or analysis.get("status") or ""
    return str(status), generation, analysis


def _dispatch(
    item: dict[str, Any],
    prefs,
    project_id: str,
    features: dict[str, Any] | None,
    *,
    retry: bool = False,
) -> str | None:
    iq = _iq()
    from backend.services.studio import jobs

    if retry:
        return jobs.inspect_project(
            project_id,
            prefs,
            url=None,
            browser=None,
            retry={
                "key": f"batch-queue-{item['id']}-{int(iq.time.time())}",
                "fresh": False,
                "scope": "project",
            },
            features=features,
        )
    return jobs.inspect_project(project_id, prefs, url=None, browser=None, features=features)


def _wait_for_project(
    item: dict[str, Any],
    prefs,
    project_id: str,
    features: dict[str, Any] | None,
) -> tuple[str, str]:
    """Run one project and return its terminal queue status plus user issue."""
    iq = _iq()
    from backend.services.studio import store

    state = iq._generation_state(project_id)
    status = state[0] if state else ""
    generation = state[1] if state else {}
    retry_sent = False
    retry_requested = bool(item.get("retry_requested"))
    if status in iq._PROJECT_TERMINAL:
        if (
            status == "failed"
            and generation.get("error_code") == store.RESTART_CODE
            and generation.get("restart_reason") == "crash"
            and generation.get("crash_exit") != "watchdog_timeout"
            and int(item.get("recoveries") or 0) < 1
        ):
            iq._update_item(item["id"], status="importing", recoveries=1)
            item["recoveries"] = 1
            iq.logger.info(
                "Studio import queue auto-resuming crashed project %s (auto_resumed=true, recoveries=1)",
                project_id,
            )
            iq._dispatch(item, prefs, project_id, features, retry=True)
            retry_sent = True
        elif status in {"failed", "partial"} and retry_requested:
            iq._update_item(item["id"], retry_requested=0)
            iq._dispatch(item, prefs, project_id, features, retry=True)
            retry_sent = True
        else:
            return status, str(generation.get("error") or "")
    elif status in {"", "queued"}:
        iq._dispatch(item, prefs, project_id, features, retry=bool(item.get("project_id")))
        retry_sent = True

    while True:
        if iq._STOP.is_set():
            raise iq._QueueStopped()
        current = iq._generation_state(project_id)
        if current and current[0]:
            current_status, current_generation, _analysis = current
            if current_status in iq._PROJECT_TERMINAL:
                if (
                    not retry_sent
                    and current_status == "failed"
                    and current_generation.get("error_code") == store.RESTART_CODE
                    and current_generation.get("restart_reason") == "crash"
                    and current_generation.get("crash_exit") != "watchdog_timeout"
                    and int(item.get("recoveries") or 0) < 1
                ):
                    iq._update_item(item["id"], status="importing", recoveries=1)
                    item["recoveries"] = 1
                    iq.logger.info(
                        "Studio import queue auto-resuming crashed project %s (auto_resumed=true, recoveries=1)",
                        project_id,
                    )
                    iq._dispatch(item, prefs, project_id, features, retry=True)
                    retry_sent = True
                    continue
                return current_status, str(current_generation.get("error") or "")
        elif not iq._project_exists(project_id):
            # The user deliberately deleted the project. Clear the lane rather
            # than treating an empty workspace as a transient read failure.
            return "cancelled", ""
        iq._WAKE.wait(2)
        iq._WAKE.clear()


def _run_claimed(item: dict[str, Any]) -> None:
    iq = _iq()
    from backend.services.studio import preflight, readiness

    project_id = item.get("project_id") or iq._project_id(item["id"])
    try:
        prefs = iq._preferences(item)
        features = iq._batch_features(item)
    except iq.QueueInvalid as error:
        iq._update_item(item["id"], status="blocked", issue=str(error))
        iq._set_paused("source_window_required")
        return
    try:
        readiness.ensure_analysis_usable()
    except iq._QueueStopped:
        return
    except Exception as error:  # noqa: BLE001 - shared configuration failure pauses the lane
        iq._mark_item_and_pause(item["id"], "blocked", str(error), "readiness_failed")
        return
    try:
        source = iq.item_directory(item["id"]) / item["source_rel"] if item.get("source_rel") else None
        if source is None or not source.is_file():
            source = iq._raw_video(project_id)
        if source is None:
            raise iq.QueueInvalid("managed source is missing")
        subtitle = iq.item_directory(item["id"]) / item["subtitle_rel"] if item.get("subtitle_rel") else None
        if subtitle is None or not subtitle.is_file():
            subtitle = source.parent / "input.srt" if (source.parent / "input.srt").is_file() else None
        preflight.check(preflight.ResolvedInputs(source, subtitle, entry='studio', goal=prefs.goal))
        project_id, _video = iq._ensure_project(item, prefs)
        iq._update_item(item["id"], status="processing", project_id=project_id, issue="")
        status, issue = iq._wait_for_project(item, prefs, project_id, features)
        if status == "failed" and _is_disk_full_failure(project_id, issue):
            iq._mark_item_and_pause(
                item["id"],
                "blocked",
                (issue or "磁盘可用空间不足，队列已自动暂停，请清理空间后恢复。")[:1000],
                "disk_full",
            )
            return
        iq._update_item(item["id"], status=status, issue=issue[:1000], project_id=project_id, claim_instance=None)
    except iq._QueueStopped:
        # The active claim stays in the ledger. Startup recovery will decide
        # whether this was a crash, update, or an intentional quit.
        return
    except Exception as error:  # noqa: BLE001 - one bad item must not kill the queue worker
        import errno as _errno
        from backend.core.failure_codes import UserFacingError
        from backend.services.studio.preflight import SourceRejected

        if isinstance(error, OSError) and getattr(error, "errno", None) in (_errno.ENOSPC, _errno.EDQUOT):
            iq._mark_item_and_pause(item["id"], "blocked", str(error)[:1000], "disk_full")
            return
        known_source_error = isinstance(error, (iq.QueueInvalid, SourceRejected))
        if known_source_error:
            iq._update_item(item["id"], status="failed", issue=str(error)[:1000], claim_instance=None)
        elif isinstance(error, readiness.TranscriptionNotReady):
            iq._mark_item_and_pause(item["id"], "blocked", str(error), "readiness_failed")
        elif isinstance(error, UserFacingError):
            iq._mark_item_and_pause(item["id"], "blocked", str(error), "queue_blocked")
        else:
            detail = str(error) if isinstance(error, iq.QueueConflict) else ""
            iq.logger.warning("Studio import queue item did not complete (%s%s)",
                              type(error).__name__, f": {detail}" if detail else "")
            iq._mark_item_and_pause(item["id"], "unknown", "queue_result_unknown", "queue_result_unknown")


def _instance_claim_lock_path(instance: str) -> Path | None:
    iq = _iq()
    if not isinstance(instance, str) or not iq._INSTANCE_ID_PATTERN.fullmatch(instance):
        return None
    return iq.get_data_directory() / ".studio-import-queue-claims" / f"{instance}.lock"


def _probe_claim_lock_held(path: Path) -> bool:
    """Return True if another process currently holds an exclusive OS lock on ``path``."""
    if not path.is_file():
        return False
    from backend.core import file_lock

    handle = None
    try:
        handle = open(path, "r+b")
    except OSError as error:
        return file_lock._is_transient_open_error(error)
    try:
        if file_lock._try_lock(handle):
            file_lock._unlock(handle)
            return False
        return True
    except OSError:
        return False
    finally:
        handle.close()


def _pid_is_alive(pid: int) -> bool:
    iq = _iq()
    try:
        import psutil

        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except Exception as error:  # noqa: BLE001
        name = type(error).__name__
        if name == "AccessDenied":
            return True
        if name == "NoSuchProcess":
            return False
    if iq.os.name == "nt":
        return False
    try:
        iq.os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _is_instance_alive(instance: str) -> bool:
    """Best-effort cross-process liveness check for another backend instance on the same data dir."""
    iq = _iq()
    if not isinstance(instance, str) or not instance:
        return False
    lock_path = iq._instance_claim_lock_path(instance)
    if lock_path is not None and iq._probe_claim_lock_held(lock_path):
        return True
    try:
        from backend.services.studio import run_heartbeat, shutdown_marker

        root = shutdown_marker._root()
        # A persisted shutdown marker means this instance has already exited or initiated shutdown.
        if (root / instance).exists():
            return False
        hb_path = root / f"{instance}.hb"
        if not hb_path.is_file():
            return False
        payload = json.loads(hb_path.read_text(encoding="ascii"))
        if not isinstance(payload, dict):
            return False
        pid = payload.get("pid")
        ts = payload.get("ts")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or pid == iq.os.getpid():
            return False
        if not isinstance(ts, (int, float)) or iq.time.time() - float(ts) > run_heartbeat._STALE_S:
            return False
        return iq._pid_is_alive(pid)
    except Exception:  # noqa: BLE001 - liveness probe must never break startup
        return False


def _local_claims_active() -> bool:
    iq = _iq()
    with iq._LOCAL_CLAIMS_LOCK:
        return iq._ACTIVE_LOCAL_CLAIMS > 0


def process_one() -> bool:
    """Claim and fully process one item. Returns whether work was claimed."""
    iq = _iq()
    from backend.core import file_lock
    from backend.services.studio import store as _studio_store

    claim_handle = None
    with iq._QUEUE_PROCESS_LOCK:
        item = iq._claim_next()
        if item is not None:
            owner = item.get("claim_instance") or _studio_store.INSTANCE
            lock_path = iq._instance_claim_lock_path(owner)
            if lock_path is not None:
                try:
                    claim_handle = file_lock.acquire(lock_path, timeout=0)
                except OSError:
                    claim_handle = None
            with iq._LOCAL_CLAIMS_LOCK:
                iq._ACTIVE_LOCAL_CLAIMS += 1
    if item is None:
        return False
    try:
        iq._run_claimed(item)
    finally:
        with iq._LOCAL_CLAIMS_LOCK:
            iq._ACTIVE_LOCAL_CLAIMS = max(0, iq._ACTIVE_LOCAL_CLAIMS - 1)
        if claim_handle is not None:
            file_lock.release(claim_handle)
    return True


def cleanup_orphans(*, remove_uploads: bool = True) -> int:
    """Remove only queue-owned partial uploads and folders with no ledger row."""
    iq = _iq()
    conn = iq.connect()
    try:
        known = {row[0] for row in conn.execute("SELECT id FROM items").fetchall()}
    finally:
        conn.close()
    root = iq.queue_root()
    if not root.is_dir():
        return 0
    removed = 0
    for child in root.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        if child.name not in known:
            try:
                iq.shutil.rmtree(child)
                removed += 1
            except OSError:
                iq.logger.warning("Could not remove an orphaned Studio queue folder")
            continue
        if remove_uploads:
            for partial in child.glob(".upload-*"):
                partial.unlink(missing_ok=True)
            for partial in child.glob(".subtitle-*.part"):
                partial.unlink(missing_ok=True)
    return removed


def reconcile_startup(*, cleanup_uploads: bool = True) -> dict[str, Any]:
    """Repair claims and honor crash vs intentional shutdown after a restart."""
    iq = _iq()
    with iq._QUEUE_PROCESS_LOCK:
        return iq._reconcile_startup_locked(cleanup_uploads=cleanup_uploads)


def _reconcile_startup_locked(*, cleanup_uploads: bool = True) -> dict[str, Any]:
    iq = _iq()
    from backend.services.studio import shutdown_marker

    iq.cleanup_orphans(remove_uploads=cleanup_uploads)
    conn = iq.connect()
    try:
        control_row = conn.execute("SELECT * FROM control WHERE singleton=1").fetchone()
        active = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM items WHERE status IN ('importing','processing') ORDER BY position,created_at"
            ).fetchall()
        ]
        has_unknown = conn.execute("SELECT 1 FROM items WHERE status='unknown' LIMIT 1").fetchone() is not None
    finally:
        conn.close()
    from backend.services.studio import store as _studio_store

    worker_running = bool(iq._WORKER is not None and iq._WORKER.is_alive() and not iq._STOP.is_set())
    local_active = worker_running or iq._local_claims_active()
    if local_active:
        active = [item for item in active if item.get("claim_instance") != _studio_store.INSTANCE]
    live_instances: set[str] = set()
    filtered_active: list[dict[str, Any]] = []
    for item in active:
        owner = item.get("claim_instance")
        if owner and owner != _studio_store.INSTANCE and iq._is_instance_alive(owner):
            live_instances.add(owner)
            continue
        filtered_active.append(item)
    active = filtered_active
    reasons: dict[str, str] = {}
    last_instance = control_row["last_instance"]
    if (
        last_instance
        and not (local_active and last_instance == _studio_store.INSTANCE)
        and last_instance not in live_instances
        and not (last_instance != _studio_store.INSTANCE and iq._is_instance_alive(last_instance))
    ):
        reasons[last_instance] = shutdown_marker.restart_reason(last_instance)
    for item in active:
        instance = item.get("claim_instance")
        if instance and instance not in reasons:
            reasons[instance] = shutdown_marker.restart_reason(instance)
    crashed = any(reason == "crash" for reason in reasons.values())
    intentional = any(reason != "crash" for reason in reasons.values())
    if intentional and not crashed:
        iq._set_paused("restart_paused")
    elif has_unknown:
        iq._set_paused("queue_result_unknown")
    elif iq.os.getenv("AUTOCLIP_DISABLE_AUTO_RESUME") == "1" and control_row["desired_state"] == "running":
        iq._set_paused("restart_paused")
    elif not reasons and control_row["desired_state"] == "running":
        # An interrupted upload has no project claim. Its metadata survives and the
        # row remains needs_source until the user re-selects the file.
        pass
    for item in active:
        project_id = item.get("project_id") or iq._project_id(item["id"])
        state = iq._generation_state(project_id)
        if state and state[0] in iq._PROJECT_TERMINAL:
            term_status, term_gen, _term_analysis = state
            can_auto_resume = (
                term_status == "failed"
                and term_gen.get("error_code") == _studio_store.RESTART_CODE
                and term_gen.get("restart_reason") == "crash"
                and term_gen.get("crash_exit") != "watchdog_timeout"
                and int(item.get("recoveries") or 0) < 1
                and iq.os.getenv("AUTOCLIP_DISABLE_AUTO_RESUME") != "1"
            )
            if can_auto_resume:
                iq.logger.info(
                    "Studio import queue startup recovery requeuing crashed project %s for 1x auto-resume (auto_resumed=true)",
                    project_id,
                )
                iq._update_item(
                    item["id"],
                    status="ready",
                    project_id=project_id,
                    issue="",
                    claim_instance=None,
                )
            else:
                iq._update_item(
                    item["id"],
                    status=term_status,
                    issue=str(term_gen.get("error") or "")[:1000],
                    claim_instance=None,
                )
        elif item["status"] == "importing":
            if iq._project_exists(project_id) or state:
                iq._update_item(
                    item["id"],
                    status="ready",
                    project_id=project_id,
                    claim_instance=None,
                )
            else:
                source = iq.item_directory(item["id"]) / item["source_rel"] if item.get("source_rel") else None
                iq._update_item(
                    item["id"],
                    status="ready" if source and source.is_file() else "needs_source",
                    claim_instance=None,
                )
        else:
            # The project worker died with this process. Re-enter the single lane;
            # ready + its stored project_id resumes that project instead of reimporting.
            iq._update_item(
                item["id"],
                status="ready",
                issue="restart_paused" if intentional else "",
                project_id=project_id if state or iq._project_exists(project_id) else None,
                claim_instance=None,
                retry_requested=1 if intentional and (state or iq._project_exists(project_id)) else 0,
            )
    current = iq.read_queue()
    if current["desired_state"] == "running" and not live_instances:
        from backend.services.studio import store

        with iq._transaction() as conn:
            conn.execute(
                "UPDATE control SET last_instance=?,updated_at=? WHERE singleton=1",
                (store.INSTANCE, iq._now()),
            )
    return iq.read_queue()


def wake() -> None:
    _iq()._WAKE.set()


def _worker_loop() -> None:
    iq = _iq()
    while not iq._STOP.is_set():
        try:
            did_work = iq.process_one()
        except Exception:
            iq.logger.exception("Studio import queue worker failed")
            try:
                iq._set_paused("queue_worker_failed")
            except Exception:
                iq.logger.exception("Could not pause the failed Studio import queue")
            did_work = False
        if did_work:
            continue
        iq._WAKE.wait(2)
        iq._WAKE.clear()


def start_background() -> threading.Thread | None:
    iq = _iq()
    with iq._WORKER_LOCK:
        if iq._WORKER and iq._WORKER.is_alive():
            iq.wake()
            return iq._WORKER
        iq._STOP.clear()
        iq._WORKER = iq.threading.Thread(target=iq._worker_loop, name="studio-import-queue", daemon=True)
        iq._WORKER.start()
        return iq._WORKER


def _coordinator_alive() -> bool:
    iq = _iq()
    worker = iq._WORKER
    return bool(worker and worker.is_alive() and not iq._STOP.is_set())


def stop_background() -> None:
    iq = _iq()
    with iq._WORKER_LOCK:
        iq._STOP.set()
        iq.wake()
        worker = iq._WORKER
    if worker and worker.is_alive():
        worker.join(timeout=5)
    with iq._WORKER_LOCK:
        if iq._WORKER is worker and (not worker or not worker.is_alive()):
            iq._WORKER = None
            iq._STOP.clear()
