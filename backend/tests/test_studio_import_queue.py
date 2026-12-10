"""Durable Studio batch queue: metadata, source custody, serial state and restart repair."""

from __future__ import annotations

# Re-export the shared Studio fixtures; pytest resolves them by name.
# ruff: noqa: F401, F811
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services.studio import import_queue, preflight, source_resolver, store
from backend.tests.test_studio import client, root, source


def payload(item_id: str = "item-one", *, second: bool = False, start: bool = False):
    items = [
        {
            "id": item_id,
            "name": "fixture.mp4",
            "extension": ".mp4",
            "size": None,
            "duration": 3,
            "source_window": "full",
        }
    ]
    if second:
        items.append(
            {
                "id": "item-two",
                "name": "second.mp4",
                "extension": ".mp4",
                "size": None,
                "duration": 4,
                "source_window": "first",
            }
        )
    return {
        "batch_key": "batch-key-" + item_id,
        "name": "Batch",
        "options": {
            "goal": "auto",
            "language": "source",
            "platforms": ["douyin"],
            "auto_start": True,
            "source_window": None,
        },
        "items": items,
        "start_immediately": start,
    }


@pytest.fixture
def desktop_client(client, monkeypatch):
    client.app.state.mode = "desktop"
    # Queue behavior is asserted synchronously. A real background coordinator
    # here would race process_one() and leak into the next test in this process.
    monkeypatch.setattr(import_queue, "_coordinator_alive", lambda: True)
    return client


def create(desktop_client, body=None):
    response = desktop_client.post(
        "/studio/import-queue/batches", json=body or payload()
    )
    assert response.status_code == 200, response.text
    return response.json()


def mark_ready(item_id: str):
    directory = import_queue.item_directory(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "source.mp4"
    source.write_bytes(b"queue fixture")
    with import_queue._transaction() as conn:
        conn.execute(
            "UPDATE items SET status='ready',source_rel='source.mp4',updated_at=? WHERE id=?",
            (import_queue._now(), item_id),
        )


def test_metadata_is_persisted_before_source_upload_and_reselection_is_idempotent(
    desktop_client, source
):
    batch = create(desktop_client)
    assert batch["items"][0]["status"] == "needs_source"
    assert (
        desktop_client.get("/studio/import-queue").json()["counts"]["needs_source"] == 1
    )

    first_bytes = source.read_bytes()
    response = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", first_bytes, "video/mp4")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["item"]["status"] == "ready"
    stored = import_queue.get_item("item-one")
    managed = import_queue.item_directory("item-one") / stored["source_rel"]
    assert managed.read_bytes() == first_bytes

    # Managed custody starts at successful upload, so deleting the source that
    # was selected in the picker cannot break the queued copy.
    source.unlink()
    assert managed.read_bytes() == first_bytes
    queue = desktop_client.get("/studio/import-queue").json()
    assert queue["batches"][0]["items"][0]["has_managed_source"] is True


def test_upload_disk_guard_uses_the_actual_multipart_size_before_writing(
    desktop_client, monkeypatch
):
    body = payload()
    body["items"][0]["size"] = 1
    create(desktop_client, body)
    reserve = 2 * 1024**3
    monkeypatch.setattr(
        "backend.api.v1.studio.shutil.disk_usage",
        lambda _directory: SimpleNamespace(free=reserve + 2),
    )

    def should_not_open(*_args, **_kwargs):
        raise AssertionError("the oversized upload must be rejected before staging")

    monkeypatch.setattr("backend.api.v1.studio.aiofiles.open", should_not_open)
    response = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"abc", "video/mp4")},
    )
    assert response.status_code == 507
    assert response.json()["detail"]["code"] == "queue_disk_low"
    assert import_queue.get_item("item-one")["status"] == "needs_source"


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("invalid.txt", b"not a subtitle"),
        ("oversized.srt", b"x" * (2 * 1024 * 1024 + 1)),
    ],
    ids=["invalid-extension", "oversized"],
)
def test_invalid_queue_subtitle_is_rejected_before_video_staging(
    desktop_client, monkeypatch, filename, payload
):
    create(desktop_client)

    def should_not_open(*_args, **_kwargs):
        raise AssertionError(
            "invalid subtitles must be rejected before staging the video"
        )

    monkeypatch.setattr("backend.api.v1.studio.aiofiles.open", should_not_open)
    response = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={
            "video": ("fixture.mp4", b"video bytes", "video/mp4"),
            "subtitle": (filename, payload, "text/plain"),
        },
    )
    assert response.status_code == 422
    assert import_queue.get_item("item-one")["status"] == "needs_source"


def test_batch_upload_rejects_case_ambiguous_item_ids(desktop_client):
    response = desktop_client.post(
        "/studio/import-queue/batches",
        json=payload("Item-One"),
    )
    assert response.status_code == 422
    with pytest.raises(import_queue.QueueInvalid):
        import_queue.item_directory("Item-One")


@pytest.mark.parametrize("extension", [".3gp", ".ogv", ".vob"])
def test_native_queue_accepts_every_desktop_video_extension(
    desktop_client, extension
):
    body = payload()
    body["items"][0]["name"] = f"fixture{extension}"
    body["items"][0]["extension"] = extension
    batch = create(desktop_client, body)
    assert batch["items"][0]["name"] == f"fixture{extension}"


def test_delayed_upload_cannot_attach_to_a_recreated_item_id(desktop_client, tmp_path):
    old = create(desktop_client)
    old_item = import_queue.get_item("item-one")
    desktop_client.delete("/studio/import-queue/items/item-one")
    replacement = payload()
    replacement["batch_key"] = "new-batch-key"
    create(desktop_client, replacement)
    staged = tmp_path / ".upload-delayed.mp4"
    staged.write_bytes(b"delayed old upload")

    with pytest.raises(import_queue.QueueConflict):
        import_queue.commit_source(
            "item-one",
            staged,
            ".mp4",
            staged.stat().st_size,
            "delayed-sha",
            expected_batch_id=old_item["batch_id"],
        )
    assert old["id"] != import_queue.get_item("item-one")["batch_id"]
    assert import_queue.get_item("item-one")["status"] == "needs_source"


def test_delayed_subtitle_cannot_attach_to_a_recreated_item_id(desktop_client):
    create(desktop_client)
    old_item = import_queue.get_item("item-one")
    desktop_client.delete("/studio/import-queue/items/item-one")
    replacement = payload()
    replacement["batch_key"] = "new-subtitle-batch-key"
    create(desktop_client, replacement)

    with pytest.raises(import_queue.QueueConflict):
        import_queue.commit_subtitle(
            "item-one",
            b"1\n00:00:00,000 --> 00:00:01,000\nstale\n",
            expected_batch_id=old_item["batch_id"],
        )
    assert import_queue.get_item("item-one")["status"] == "needs_source"


def test_start_refuses_to_mark_running_when_the_scheduler_cannot_recover(
    desktop_client, monkeypatch
):
    create(desktop_client)
    monkeypatch.setattr(import_queue, "_coordinator_alive", lambda: False)
    monkeypatch.setattr(
        import_queue,
        "reconcile_startup",
        lambda **_kwargs: (_ for _ in ()).throw(OSError("temporary queue I/O failure")),
    )
    response = desktop_client.post(
        "/studio/import-queue/control", json={"action": "start"}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "queue_unavailable"
    assert import_queue.read_queue()["desired_state"] == "paused"


def test_explicit_recovery_starts_the_worker_without_resuming_a_paused_queue(
    desktop_client, monkeypatch
):
    create(desktop_client)
    state = {"alive": False}
    monkeypatch.setattr(import_queue, "_coordinator_alive", lambda: state["alive"])
    seen = []
    monkeypatch.setattr(
        import_queue,
        "reconcile_startup",
        lambda **kwargs: seen.append(kwargs) or {},
    )
    monkeypatch.setattr(
        import_queue, "start_background", lambda: state.update(alive=True)
    )
    response = desktop_client.post(
        "/studio/import-queue/control", json={"action": "recover"}
    )
    assert response.status_code == 200, response.text
    assert state["alive"] is True
    assert seen == [{"cleanup_uploads": False}]
    assert response.json()["desired_state"] == "paused"
    assert response.json()["coordinator"] == "running"


def test_runtime_recovery_preserves_an_active_upload_temporary_file(desktop_client):
    create(desktop_client)
    directory = import_queue.item_directory("item-one")
    directory.mkdir(parents=True, exist_ok=True)
    active = directory / ".upload-active.mp4"
    active.write_bytes(b"still uploading")

    import_queue.reconcile_startup(cleanup_uploads=False)
    assert active.read_bytes() == b"still uploading"

    import_queue.reconcile_startup()
    assert not active.exists()


def test_disable_auto_resume_pauses_a_running_queue(desktop_client, monkeypatch):
    create(desktop_client, payload(start=True))
    monkeypatch.setenv("AUTOCLIP_DISABLE_AUTO_RESUME", "1")
    import_queue.reconcile_startup()
    queue = import_queue.read_queue()
    assert queue["desired_state"] == "paused"
    assert queue["last_error"] == "restart_paused"


def test_start_immediately_batch_is_rejected_before_persistence_without_a_scheduler(
    desktop_client, monkeypatch
):
    monkeypatch.setattr(import_queue, "_coordinator_alive", lambda: False)
    monkeypatch.setattr(
        import_queue,
        "reconcile_startup",
        lambda **_kwargs: (_ for _ in ()).throw(OSError("temporary queue I/O failure")),
    )
    response = desktop_client.post(
        "/studio/import-queue/batches", json=payload(start=True)
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "queue_unavailable"
    assert import_queue.read_queue()["batches"] == []


def test_same_batch_key_is_idempotent_but_changed_items_conflict(desktop_client):
    body = payload()
    first = create(desktop_client, body)
    second = create(desktop_client, body)
    assert first["id"] == second["id"]
    changed = payload()
    changed["items"][0]["duration"] = 9
    response = desktop_client.post("/studio/import-queue/batches", json=changed)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "queue_conflict"


def test_new_batch_does_not_resume_a_paused_backlog(desktop_client):
    create(desktop_client, payload("item-old", start=True))
    import_queue.control("pause")
    second = payload("item-new", start=True)
    second["batch_key"] = "batch-key-two"
    create(desktop_client, second)
    queue = import_queue.read_queue()
    assert queue["desired_state"] == "paused"
    assert queue["counts"]["ready"] + queue["counts"]["needs_source"] == 2


def test_initialized_marker_without_ledger_is_never_recreated(desktop_client):
    path = import_queue.ledger_path()
    marker = import_queue.initialized_marker(path)
    marker.write_bytes(import_queue._INITIALIZED)
    with pytest.raises(import_queue.QueueCorrupt):
        import_queue.connect()
    assert not path.exists()
    assert marker.read_bytes() == import_queue._INITIALIZED


def test_explicit_first_window_is_valid_for_long_and_unknown_duration(desktop_client):
    body = payload()
    body["items"][0]["duration"] = 3600
    body["items"][0]["source_window"] = "first"
    create(desktop_client, body)
    prefs = import_queue._preferences(import_queue.get_item("item-one"))
    assert prefs.source_window is not None
    assert prefs.source_window.start == 0 and prefs.source_window.end == 1800


def test_replacement_source_is_content_addressed_and_requests_a_retry(desktop_client):
    create(desktop_client)
    first = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"first source", "video/mp4")},
    )
    assert first.status_code == 200, first.text
    import_queue._update_item(
        "item-one", status="failed", project_id="existing-project", issue="failed"
    )
    second = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"replacement source", "video/mp4")},
    )
    assert second.status_code == 200, second.text
    item = import_queue.get_item("item-one")
    assert item["status"] == "ready" and item["retry_requested"] == 1
    managed = import_queue.item_directory("item-one") / item["source_rel"]
    assert managed.read_bytes() == b"replacement source"


def test_corrected_subtitle_uses_its_own_digest_for_the_same_video(desktop_client):
    create(desktop_client)
    first_srt = b"1\n00:00:00,000 --> 00:00:01,000\nfirst\n"
    first = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={
            "video": ("fixture.mp4", b"same video", "video/mp4"),
            "subtitle": ("first.srt", first_srt, "text/plain"),
        },
    )
    assert first.status_code == 200, first.text
    first_item = import_queue.get_item("item-one")
    import_queue._update_item("item-one", status="failed")
    second_srt = b"1\n00:00:00,000 --> 00:00:01,000\ncorrected\n"
    second = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={
            "video": ("fixture.mp4", b"same video", "video/mp4"),
            "subtitle": ("corrected.srt", second_srt, "text/plain"),
        },
    )
    assert second.status_code == 200, second.text
    second_item = import_queue.get_item("item-one")
    assert second_item["subtitle_rel"] != first_item["subtitle_rel"]
    corrected = import_queue.item_directory("item-one") / second_item["subtitle_rel"]
    assert corrected.read_bytes() == second_srt


def test_failed_project_retry_installs_the_replacement_bytes_before_dispatch(
    desktop_client, monkeypatch
):
    from backend.core import database
    from backend.models.project import Project
    from backend.services.studio import jobs, preflight, readiness, store

    create(desktop_client, payload(start=True))
    first_upload = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"first bytes", "video/mp4")},
    )
    assert first_upload.status_code == 200
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(preflight, "check", lambda _inputs: None)
    dispatches = []
    dispatched_bytes = []

    def inspect(project_id, _preferences, *args, **kwargs):
        dispatches.append((project_id, kwargs.get("retry")))
        with database.session_scope() as db:
            project = db.get(Project, project_id)
            dispatched_bytes.append(Path(project.video_path).read_bytes())
        status = "failed" if len(dispatches) == 1 else "completed"
        store.write(
            project_id,
            {
                "generation": {
                    "status": status,
                    "auto_start": True,
                    "error": "first run failed",
                },
                "analysis": {"status": status},
            },
        )
        return f"run-{len(dispatches)}"

    monkeypatch.setattr(jobs, "inspect_project", inspect)
    assert import_queue.process_one() is True
    failed = import_queue.get_item("item-one")
    assert failed["status"] == "failed"
    assert failed["source_rel"] is None
    assert import_queue.public_item(failed)["has_managed_source"] is False
    with pytest.raises(import_queue.QueueConflict):
        import_queue.commit_subtitle(
            "item-one", b"1\n00:00:00,000 --> 00:00:01,000\nlate\n"
        )

    replacement = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"replacement bytes", "video/mp4")},
    )
    assert replacement.status_code == 200
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    assert item["status"] == "completed"
    assert len(dispatches) == 2 and dispatches[1][1]
    assert dispatched_bytes == [b"first bytes", b"replacement bytes"]
    with database.session_scope() as db:
        project = db.get(Project, item["project_id"])
        assert Path(project.video_path).read_bytes() == b"replacement bytes"


def test_corrupt_ledger_is_preserved_and_never_replaced(desktop_client):
    path = import_queue.ledger_path()
    path.write_bytes(b"not a queue database")
    response = desktop_client.post("/studio/import-queue/batches", json=payload())
    assert response.status_code == 503
    assert response.json()["detail"]["code"] in {"queue_corrupt", "queue_io_failed"}
    assert path.read_bytes() == b"not a queue database"


def test_worker_processes_exactly_one_item_at_a_time_and_continues_after_failure(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(second=True, start=True))
    mark_ready("item-one")
    mark_ready("item-two")
    order = []
    monkeypatch.setattr(
        import_queue, "_preferences", lambda _item: SimpleNamespace(goal="auto")
    )
    monkeypatch.setattr(
        import_queue.readiness, "ensure_analysis_usable", lambda: None
    ) if hasattr(import_queue, "readiness") else None

    def ensure(item, _prefs):
        order.append(("ensure", item["id"]))
        return "project-" + item["id"], Path("unused.mp4")

    def wait(item, _prefs, _project_id, _features):
        order.append(("wait", item["id"]))
        return (
            ("failed", "known failure")
            if item["id"] == "item-one"
            else ("completed", "")
        )

    monkeypatch.setattr(import_queue, "_ensure_project", ensure)
    monkeypatch.setattr(import_queue, "_wait_for_project", wait)
    monkeypatch.setattr(
        "backend.services.studio.readiness.ensure_analysis_usable", lambda: None
    )
    monkeypatch.setattr("backend.services.studio.preflight.check", lambda _inputs: None)

    assert import_queue.process_one() is True
    assert order == [("ensure", "item-one"), ("wait", "item-one")]
    assert import_queue.get_item("item-one")["status"] == "failed"
    assert import_queue.get_item("item-two")["status"] == "ready"

    assert import_queue.process_one() is True
    assert order[-2:] == [("ensure", "item-two"), ("wait", "item-two")]
    assert import_queue.get_item("item-two")["status"] == "completed"
    assert import_queue.process_one() is False


def test_dispatch_moves_managed_source_into_one_project_and_keeps_project_after_queue_cleanup(
    desktop_client, source, monkeypatch
):
    from backend.core import database
    from backend.models.project import Project
    from backend.services.studio import jobs, readiness, store

    create(desktop_client, payload(start=True))
    desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", source.read_bytes(), "video/mp4")},
    )
    stored = import_queue.get_item("item-one")
    managed = import_queue.item_directory("item-one") / stored["source_rel"]
    calls = []
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)

    def inspect(project_id, preferences, *args, **kwargs):
        calls.append((project_id, preferences.auto_start))
        store.write(
            project_id,
            {
                "generation": {"status": "completed", "auto_start": True},
                "analysis": {"status": "completed"},
            },
        )
        return "run-one"

    monkeypatch.setattr(jobs, "inspect_project", inspect)
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    assert item["status"] == "completed"
    assert len(calls) == 1 and calls[0][0] == item["project_id"] and calls[0][1] is True
    with database.session_scope() as db:
        project = db.get(Project, item["project_id"])
        assert project is not None
        assert Path(project.video_path).read_bytes() == source.read_bytes()
    assert not managed.exists()
    desktop_client.delete("/studio/import-queue/terminal")
    with database.session_scope() as db:
        kept = db.get(Project, item["project_id"])
        assert kept is not None
        kept_video = Path(kept.video_path)
    assert kept_video.read_bytes() == source.read_bytes()


def test_unknown_result_pauses_queue_and_is_not_retried_automatically(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(start=True))
    mark_ready("item-one")
    monkeypatch.setattr(
        import_queue, "_preferences", lambda _item: SimpleNamespace(goal="auto")
    )
    monkeypatch.setattr(
        "backend.services.studio.readiness.ensure_analysis_usable", lambda: None
    )
    monkeypatch.setattr("backend.services.studio.preflight.check", lambda _inputs: None)

    def broken(_item, _prefs):
        raise RuntimeError("private provider response")

    monkeypatch.setattr(import_queue, "_ensure_project", broken)
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    queue = import_queue.read_queue()
    assert item["status"] == "unknown"
    assert "private provider response" not in json.dumps(item)
    assert queue["desired_state"] == "paused"
    assert import_queue.process_one() is False


def test_unknown_item_blocks_every_later_claim_even_after_manual_start(desktop_client):
    create(desktop_client, payload(second=True, start=True))
    mark_ready("item-one")
    mark_ready("item-two")
    import_queue._update_item(
        "item-one", status="unknown", issue="queue_result_unknown"
    )
    import_queue.control("start")
    assert import_queue.process_one() is False
    assert import_queue.get_item("item-two")["status"] == "ready"


def test_readiness_failure_blocks_current_item_and_pauses_without_creating_project(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(start=True))
    mark_ready("item-one")
    monkeypatch.setattr(
        "backend.services.studio.readiness.ensure_analysis_usable",
        lambda: (_ for _ in ()).throw(RuntimeError("shared settings broken")),
    )
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    assert item["status"] == "blocked" and item["project_id"] is None
    assert import_queue.read_queue()["desired_state"] == "paused"


def test_local_transcription_gate_is_retryable_not_unknown(desktop_client, monkeypatch):
    from backend.services.studio import preflight, readiness

    create(desktop_client, payload(start=True))
    mark_ready("item-one")
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)

    def missing(_inputs):
        raise readiness.TranscriptionNotReady("whisper_not_installed")

    monkeypatch.setattr(preflight, "check", missing)
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    assert item["status"] == "blocked" and item["project_id"] is None
    assert import_queue.read_queue()["desired_state"] == "paused"
    assert import_queue.retry_item("item-one")["status"] == "ready"


def test_source_preflight_refusal_happens_before_project_promotion(
    desktop_client, monkeypatch
):
    from backend.core import database
    from backend.models.project import Project
    from backend.pipeline.failures import PipelineFailure
    from backend.services.studio import preflight, readiness

    create(desktop_client, payload(start=True))
    desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", b"not media", "video/mp4")},
    )
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)

    def reject(_inputs):
        raise preflight.SourceRejected(
            PipelineFailure("INGEST", "source unreadable", code="source_unreadable")
        )

    monkeypatch.setattr(preflight, "check", reject)
    assert import_queue.process_one() is True
    item = import_queue.get_item("item-one")
    assert item["status"] == "failed" and item["project_id"] is None
    with database.session_scope() as db:
        assert db.query(Project).filter(Project.id != "p1").count() == 0


def test_wait_releases_the_lane_when_the_user_deleted_the_active_project(monkeypatch):
    item = {"id": "item-one", "retry_requested": 0, "recoveries": 0}
    monkeypatch.setattr(import_queue, "_generation_state", lambda _pid: ("", {}, {}))
    monkeypatch.setattr(import_queue, "_dispatch", lambda *a, **k: "run")
    monkeypatch.setattr(import_queue, "_project_exists", lambda _pid: False)
    assert import_queue._wait_for_project(item, object(), "deleted-project", {}) == (
        "cancelled",
        "",
    )


def test_manual_retry_requeues_only_a_stopped_item(desktop_client, monkeypatch):
    create(desktop_client, payload())
    import_queue._update_item("item-one", status="failed", issue="retry me")
    retried = import_queue.retry_item("item-one")
    assert retried["status"] == "ready" and retried["retry_requested"] == 1
    import_queue._update_item("item-one", status="processing")
    with pytest.raises(import_queue.QueueConflict):
        import_queue.retry_item("item-one")


def test_linked_subtitle_must_be_durable_before_claim_and_commit_releases_it(
    desktop_client, tmp_path
):
    video = tmp_path / "deferred.flv"
    video.write_bytes(b"video")
    body = payload(start=True)
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    linked = import_queue.link_source("item-one", video, defer_ready=True)
    assert linked["status"] == "uploading"
    assert import_queue._claim_next() is None

    subtitle = b"1\n00:00:00,000 --> 00:00:01,000\nhello\n"
    import_queue.commit_subtitle("item-one", subtitle, origin="attached_sibling")
    item = import_queue.get_item("item-one")
    assert item["status"] == "ready"
    stored = import_queue.item_directory("item-one") / item["subtitle_rel"]
    assert stored.read_bytes() == subtitle


def test_managed_source_rel_is_authoritative_over_a_stale_link(
    desktop_client, tmp_path
):
    create(desktop_client)
    temporary = tmp_path / ".upload-source.mp4"
    temporary.write_bytes(b"managed bytes")
    import_queue.commit_source(
        "item-one",
        temporary,
        ".mp4",
        temporary.stat().st_size,
        "a" * 64,
    )
    stale = tmp_path / "stale.flv"
    stale.write_bytes(b"stale linked bytes")
    import_queue._atomic_json(
        import_queue._item_source_link_path("item-one"),
        {
            "schema_version": import_queue._SOURCE_LINK_SCHEMA,
            "kind": "linked",
            "path": str(stale),
            **source_resolver.fingerprint(stale),
        },
    )

    source, _subtitle, link = import_queue._item_source(
        import_queue.get_item("item-one")
    )
    assert source is not None and source.is_file()
    assert link is None
    assert not import_queue._item_source_link_path("item-one").exists()


def test_linked_handoff_rejects_a_source_changed_after_queue_link(
    desktop_client, tmp_path
):
    video = tmp_path / "changes.flv"
    video.write_bytes(b"before")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    video.write_bytes(b"after with a different size")
    with pytest.raises(import_queue._QueueSourceUnavailable, match="source_changed"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )


def test_linked_project_fallback_rejects_a_missing_queue_sidecar(
    desktop_client, tmp_path
):
    video = tmp_path / "identity.flv"
    video.write_bytes(b"video")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    item = import_queue.get_item("item-one")
    import_queue._ensure_project(item, import_queue._preferences(item))
    import_queue._item_source_link_path("item-one").unlink()
    import_queue._update_item("item-one", status="blocked")

    with pytest.raises(import_queue._QueueSourceUnavailable, match="source_unavailable"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )

    assert video.read_bytes() == b"video"


def test_relinking_a_projects_own_managed_video_is_rejected_without_deleting_it(
    desktop_client, tmp_path
):
    create(desktop_client)
    upload = tmp_path / ".upload.mp4"
    upload.write_bytes(b"only managed copy")
    import_queue.commit_source(
        "item-one",
        upload,
        ".mp4",
        upload.stat().st_size,
        "b" * 64,
    )
    item = import_queue.get_item("item-one")
    project_id, managed_video = import_queue._ensure_project(
        item,
        import_queue._preferences(item),
    )
    assert managed_video.is_file()
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked',source_rel=NULL WHERE id='item-one'")
    import_queue.link_source("item-one", managed_video)

    with pytest.raises(import_queue._QueueSourceUnavailable, match="source_inside_project"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )

    assert managed_video.read_bytes() == b"only managed copy"
    assert store.directory(project_id) / "raw" / "input.mp4" == managed_video


def test_rejected_link_replacement_preserves_project_subtitle_and_cache(
    desktop_client, monkeypatch, tmp_path
):
    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    subtitle = tmp_path / "first.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nkeep\n", encoding="utf-8")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", first)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    project_raw = store.directory(project_id) / "raw"
    project_subtitle = project_raw / "input.srt"
    cache_marker = store.directory(project_id) / "metadata" / "step4_titles.json"
    cache_marker.parent.mkdir(parents=True, exist_ok=True)
    cache_marker.write_text("[]", encoding="utf-8")
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked',claim_instance=NULL WHERE id='item-one'")
    import_queue.link_source("item-one", second)
    monkeypatch.setattr(
        source_resolver,
        "write_source_link",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("link write denied")),
    )

    with pytest.raises(OSError, match="link write denied"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )

    assert project_subtitle.is_file()
    assert cache_marker.is_file()
    assert source_resolver.read_source_link(project_id)["path"] == str(first.resolve())


def test_source_switch_failure_after_link_write_rolls_back_pair(
    desktop_client, monkeypatch, tmp_path
):
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services.studio import pipeline_resume

    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    first_srt = tmp_path / "first.srt"
    second_srt = tmp_path / "second.srt"
    first_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nfirst\n", encoding="utf-8")
    second_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nsecond\n", encoding="utf-8")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", first)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    project_raw = store.directory(project_id) / "raw"
    project_subtitle = project_raw / "input.srt"
    metadata = store.directory(project_id) / "metadata"
    stamp = metadata / pipeline_resume.STAMP_NAME
    stamp.write_text('{"srt_origin":"attached"}', encoding="utf-8")
    cache_marker = metadata / "step4_titles.json"
    cache_marker.write_text("[]", encoding="utf-8")
    old_link = source_resolver.read_source_link(project_id)
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked' WHERE id='item-one'")
    import_queue.link_source("item-one", second, second_srt.read_bytes())

    original_atomic = source_resolver.atomic_write_bytes

    def fail_subtitle_write(path, data, **kwargs):
        if Path(path) == project_subtitle:
            raise OSError("subtitle write denied")
        return original_atomic(path, data, **kwargs)

    monkeypatch.setattr(source_resolver, "atomic_write_bytes", fail_subtitle_write)
    with pytest.raises(OSError, match="subtitle write denied"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )

    assert source_resolver.read_source_link(project_id)["path"] == old_link["path"]
    assert project_subtitle.read_text(encoding="utf-8").strip().endswith("first")
    assert json.loads(stamp.read_text(encoding="utf-8"))["srt_origin"] == "attached"
    assert cache_marker.is_file()
    assert not source_resolver.source_transition_path(project_id).exists()
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        assert project.video_path == str(first.resolve())


def test_source_switch_cleanup_failure_remains_recoverable(
    desktop_client, monkeypatch, tmp_path
):
    from backend.services.studio import pipeline_resume

    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    second_srt = tmp_path / "second.srt"
    second_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nsecond\n", encoding="utf-8")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", first)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked' WHERE id='item-one'")
    import_queue.link_source("item-one", second, second_srt.read_bytes())
    monkeypatch.setattr(
        pipeline_resume,
        "clear_pipeline_cache",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("cleanup denied")),
    )

    import_queue._ensure_project(
        import_queue.get_item("item-one"),
        import_queue._preferences(import_queue.get_item("item-one")),
    )

    assert source_resolver.read_source_link(project_id)["path"] == str(second.resolve())
    marker = source_resolver.source_transition_path(project_id)
    marker_text = marker.read_text(encoding="utf-8")
    assert json.loads(marker_text)["phase"] == "db_committed"
    assert str(tmp_path) not in marker_text
    monkeypatch.setattr(pipeline_resume, "clear_pipeline_cache", lambda *_args, **_kwargs: None)
    import_queue._recover_source_transition(project_id)
    assert not marker.exists()


def test_adoption_rejects_source_switch_while_project_is_processing(
    desktop_client, tmp_path
):
    from backend.core.database import SessionLocal
    from backend.models.project import Project, ProjectStatus

    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", first)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        project.status = ProjectStatus.PROCESSING
        db.commit()
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked' WHERE id='item-one'")
    import_queue.link_source("item-one", second)

    with pytest.raises(import_queue.QueueConflict, match="running"):
        import_queue._ensure_project(
            import_queue.get_item("item-one"),
            import_queue._preferences(import_queue.get_item("item-one")),
        )

    assert source_resolver.read_source_link(project_id)["path"] == str(first.resolve())


def test_adoption_allows_source_switch_for_a_pending_project(desktop_client, tmp_path):
    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", first)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    store.write(project_id, {
        "drafts": [],
        "events": [],
        "jobs": [],
        "output_variants": [],
        "analysis": {"status": "awaiting_confirmation", "phase": "screening"},
    })
    with import_queue._transaction() as conn:
        conn.execute("UPDATE items SET status='blocked' WHERE id='item-one'")
    import_queue.link_source("item-one", second)

    _, target = import_queue._ensure_project(
        import_queue.get_item("item-one"),
        import_queue._preferences(import_queue.get_item("item-one")),
    )

    assert target == second.resolve()
    assert source_resolver.read_source_link(project_id)["path"] == str(second.resolve())


def test_linked_retry_reuses_project_subtitle_for_the_same_link(
    desktop_client, monkeypatch, tmp_path
):
    video = tmp_path / "retry.flv"
    video.write_bytes(b"video")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    item = import_queue.get_item("item-one")
    project_id, _ = import_queue._ensure_project(item, import_queue._preferences(item))
    generated = store.directory(project_id) / "metadata" / "resume.srt"
    generated.parent.mkdir(parents=True, exist_ok=True)
    generated.write_text("1\n00:00:00,000 --> 00:00:01,000\nresume\n", encoding="utf-8")
    seen = []
    from backend.services.studio import readiness

    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(preflight, "check", lambda inputs: seen.append(inputs))
    monkeypatch.setattr(
        import_queue,
        "_ensure_project",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(import_queue._QueueStopped()),
    )
    import_queue._update_item("item-one", status="importing")

    import_queue._run_claimed(import_queue.get_item("item-one"))

    assert seen and seen[0].subtitle == generated


def test_competing_linked_requests_commit_one_consistent_winner(
    desktop_client, tmp_path
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    first = tmp_path / "first.flv"
    second = tmp_path / "second.flv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    body = payload()
    body["items"][0]["name"] = first.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    barrier = threading.Barrier(2)

    def compete(path):
        barrier.wait(timeout=5)
        try:
            return path, import_queue.link_source("item-one", path), None
        except import_queue.QueueConflict as error:
            return path, None, error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(compete, (first, second)))

    winners = [item for item in results if item[1] is not None]
    assert len(winners) == 1
    winner_path = winners[0][0].resolve()
    item = import_queue.get_item("item-one")
    assert item["status"] == "ready"
    link = import_queue._read_item_source_link("item-one")
    assert link is not None
    assert Path(link["path"]).resolve() == winner_path


def test_startup_recovery_restores_a_valid_linked_claim_to_ready(
    desktop_client, monkeypatch, tmp_path
):
    video = tmp_path / "recover.flv"
    video.write_bytes(b"video")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    import_queue._update_item(
        "item-one",
        status="importing",
        claim_instance="dead-instance",
    )
    monkeypatch.setattr(import_queue, "_is_instance_alive", lambda _instance: False)
    monkeypatch.setattr(import_queue, "_project_exists", lambda _project: False)
    monkeypatch.setattr(import_queue, "_generation_state", lambda _project: None)
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda _instance: "crash",
    )

    import_queue.reconcile_startup(cleanup_uploads=False)

    recovered = import_queue.get_item("item-one")
    assert recovered["status"] == "ready"
    assert recovered["claim_instance"] is None


def test_startup_recovery_never_clears_a_live_local_linked_claim(
    desktop_client, monkeypatch, tmp_path
):
    video = tmp_path / "live.flv"
    video.write_bytes(b"video")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    import_queue._update_item(
        "item-one",
        status="importing",
        claim_instance=store.INSTANCE,
    )
    monkeypatch.setattr(import_queue, "_local_claims_active", lambda: True)
    monkeypatch.setattr(import_queue, "_is_instance_alive", lambda _instance: False)

    import_queue.reconcile_startup(cleanup_uploads=False)

    live = import_queue.get_item("item-one")
    assert live["status"] == "importing"
    assert live["claim_instance"] == store.INSTANCE


def test_startup_recovery_keeps_a_changed_linked_source_out_of_ready(
    desktop_client, monkeypatch, tmp_path
):
    video = tmp_path / "changed.flv"
    video.write_bytes(b"before")
    body = payload()
    body["items"][0]["name"] = video.name
    body["items"][0]["extension"] = ".flv"
    create(desktop_client, body)
    import_queue.link_source("item-one", video)
    import_queue._update_item(
        "item-one",
        status="importing",
        claim_instance="dead-instance",
    )
    video.write_bytes(b"after and longer")
    monkeypatch.setattr(import_queue, "_is_instance_alive", lambda _instance: False)
    monkeypatch.setattr(import_queue, "_project_exists", lambda _project: False)
    monkeypatch.setattr(import_queue, "_generation_state", lambda _project: None)
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda _instance: "crash",
    )

    import_queue.reconcile_startup(cleanup_uploads=False)

    item = import_queue.get_item("item-one")
    assert item["status"] == "missing_source"
    assert item["claim_instance"] is None


def test_delete_and_clear_recheck_live_status_inside_the_write(desktop_client):
    create(desktop_client, payload(second=True))
    mark_ready("item-one")
    mark_ready("item-two")
    import_queue._update_item("item-one", status="importing")
    with pytest.raises(import_queue.QueueConflict):
        import_queue.delete_item("item-one")
    import_queue._update_item("item-one", status="completed")
    import_queue._update_item("item-two", status="ready")
    assert import_queue.clear_terminal() == 1
    assert import_queue.get_item("item-two")["status"] == "ready"


def test_startup_recovery_requeues_interrupted_project_once_and_pauses_after_clean_quit(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(second=True, start=True))
    import_queue._update_item(
        "item-one",
        status="processing",
        project_id="project-one",
        claim_instance="dead-instance",
    )
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda _instance: "crash",
    )
    monkeypatch.setattr(import_queue, "_project_exists", lambda _pid: True)
    monkeypatch.setattr(
        import_queue, "_generation_state", lambda _pid: ("production", {}, {})
    )
    import_queue.reconcile_startup()
    assert import_queue.get_item("item-one")["status"] == "ready"
    assert import_queue.read_queue()["desired_state"] == "running"

    import_queue._update_item(
        "item-one", status="processing", claim_instance="dead-instance"
    )
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda _instance: "user_quit",
    )
    import_queue.reconcile_startup()
    assert import_queue.get_item("item-one")["status"] == "ready"
    assert import_queue.read_queue()["desired_state"] == "paused"
    assert import_queue.get_item("item-one")["issue"] == "restart_paused"


def test_clean_quit_pauses_running_queue_even_when_it_was_between_items(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(start=True))
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda _instance: "user_quit",
    )
    import_queue.reconcile_startup()
    queue = import_queue.read_queue()
    assert queue["desired_state"] == "paused"
    assert queue["last_error"] == "restart_paused"


def test_crash_resume_rebinds_the_next_shutdown_to_the_current_backend_instance(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(start=True))
    with import_queue._transaction() as conn:
        conn.execute(
            "UPDATE control SET last_instance='dead-instance' WHERE singleton=1"
        )
    monkeypatch.setattr("backend.services.studio.store.INSTANCE", "current-instance")
    seen = []
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda instance: seen.append(instance) or "crash",
    )
    import_queue.reconcile_startup()
    with import_queue.connect() as conn:
        assert (
            conn.execute(
                "SELECT last_instance FROM control WHERE singleton=1"
            ).fetchone()[0]
            == "current-instance"
        )
    monkeypatch.setattr(
        "backend.services.studio.shutdown_marker.restart_reason",
        lambda instance: seen.append(instance) or "user_quit",
    )
    import_queue.reconcile_startup()
    assert seen == ["dead-instance", "current-instance"]
    assert import_queue.read_queue()["desired_state"] == "paused"


def test_clear_terminal_removes_only_queue_state_and_managed_files(
    desktop_client, source, tmp_path
):
    create(desktop_client)
    desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", source.read_bytes(), "video/mp4")},
    )
    import_queue._update_item("item-one", status="completed", project_id="kept-project")
    project_marker = tmp_path / "kept-project.txt"
    project_marker.write_text("project survives")
    response = desktop_client.delete("/studio/import-queue/terminal")
    assert response.status_code == 200 and response.json()["deleted"] == 1
    assert import_queue.read_queue()["batches"] == []
    assert not import_queue.item_directory("item-one").exists()
    assert project_marker.read_text() == "project survives"


def test_readiness_advertises_durable_queue_across_desktop_and_web_modes(
    desktop_client,
):
    assert (
        desktop_client.get("/studio/readiness").json()["persistent_batch_import"]
        is True
    )
    assert desktop_client.get("/studio/import-queue").status_code == 200
    desktop_client.app.state.mode = "web"
    assert (
        desktop_client.get("/studio/readiness").json()["persistent_batch_import"]
        is True
    )
    assert desktop_client.get("/studio/import-queue").status_code == 200


def test_web_single_kernel_multi_task_queue_executes_sequentially_with_pause_resume(
    client, source, monkeypatch
):
    import threading
    import time
    from backend.services.studio import jobs, readiness, store

    client.app.state.mode = "web"
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)

    active_lock = threading.Lock()
    active_workers = 0
    max_concurrent = 0
    executed_order: list[str] = []
    first_done = threading.Event()
    allow_first_finish = threading.Event()

    def fake_inspect(project_id, preferences, *args, **kwargs):
        nonlocal active_workers, max_concurrent
        item_row = next(
            row
            for batch in import_queue.read_queue()["batches"]
            for row in batch["items"]
            if row["project_id"] == project_id
        )
        with active_lock:
            active_workers += 1
            if active_workers > max_concurrent:
                max_concurrent = active_workers
            executed_order.append(item_row["id"])

        def _finish():
            nonlocal active_workers
            if item_row["id"] == "video-1":
                first_done.set()
                allow_first_finish.wait(timeout=5.0)
            else:
                time.sleep(0.03)
            with active_lock:
                try:
                    store.write(
                        project_id,
                        {
                            "generation": {"status": "completed", "auto_start": True},
                            "analysis": {"status": "completed"},
                        },
                    )
                finally:
                    active_workers -= 1

        store.write(
            project_id,
            {
                "generation": {"status": "production", "auto_start": True},
                "analysis": {"status": "running", "instance": store.INSTANCE},
            },
        )
        threading.Thread(target=_finish, daemon=True).start()
        return f"run-{item_row['id']}"

    monkeypatch.setattr(jobs, "inspect_project", fake_inspect)

    import_queue.reconcile_startup()
    import_queue.start_background()
    try:
        batch_body = {
            "batch_key": "web-multi-task-e2e",
            "name": "Web Multi-Task Sequential Queue",
            "options": {
                "goal": "auto",
                "language": "source",
                "platforms": ["douyin"],
                "auto_start": True,
                "source_window": None,
            },
            "items": [
                {
                    "id": item_id,
                    "name": f"{item_id}.mp4",
                    "extension": ".mp4",
                    "size": None,
                    "duration": 5,
                    "source_window": "full",
                }
                for item_id in ("video-1", "video-2", "video-3")
            ],
            "start_immediately": False,
        }
        resp = client.post("/studio/import-queue/batches", json=batch_body)
        assert resp.status_code == 200, resp.text

        raw_bytes = source.read_bytes()
        for item_id in ("video-1", "video-2", "video-3"):
            up = client.put(
                f"/studio/import-queue/items/{item_id}/source",
                files={"video": (f"{item_id}.mp4", raw_bytes, "video/mp4")},
            )
            assert up.status_code == 200, up.text

        # Start queue in Web mode; pause while video-1 is running so video-2 & video-3 wait.
        assert (
            client.post(
                "/studio/import-queue/control", json={"action": "start"}
            ).status_code
            == 200
        )
        assert first_done.wait(timeout=5.0), "video-1 never started"
        assert (
            client.post(
                "/studio/import-queue/control", json={"action": "pause"}
            ).status_code
            == 200
        )
        allow_first_finish.set()

        for _ in range(100):
            if import_queue.get_item("video-1")["status"] == "completed":
                break
            time.sleep(0.02)
        time.sleep(0.08)
        paused_snapshot = client.get("/studio/import-queue").json()
        assert paused_snapshot["desired_state"] == "paused"
        assert executed_order == ["video-1"]
        assert import_queue.get_item("video-2")["status"] == "ready"
        assert import_queue.get_item("video-3")["status"] == "ready"

        # Resume queue and verify video-2 then video-3 execute strictly sequentially.
        assert (
            client.post(
                "/studio/import-queue/control", json={"action": "start"}
            ).status_code
            == 200
        )
        for _ in range(200):
            counts = client.get("/studio/import-queue").json()["counts"]
            if counts["completed"] == 3:
                break
            time.sleep(0.02)

        final_queue = client.get("/studio/import-queue").json()
        assert final_queue["counts"]["completed"] == 3
        assert final_queue["counts"]["failed"] == 0
        assert executed_order == ["video-1", "video-2", "video-3"]
        assert max_concurrent == 1
    finally:
        allow_first_finish.set()
        import_queue.stop_background()


def test_queue_ledger_is_local_and_contains_no_source_path(desktop_client, source):
    body = payload()
    body["options"]["instruction"] = "private instruction"
    create(desktop_client, body)
    desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", source.read_bytes(), "video/mp4")},
    )
    raw = import_queue.ledger_path().read_bytes()
    assert str(source).encode() not in raw
    # The instruction is a local project setting, not telemetry or a provider
    # secret; it is expected in the local settings column.
    assert b"private instruction" in raw


def test_stop_background_clears_stop_flag_once_worker_exits(monkeypatch):
    import_queue.stop_background()
    item = {"id": "item-one", "retry_requested": 0, "recoveries": 0}
    monkeypatch.setattr(import_queue, "_generation_state", lambda _pid: ("", {}, {}))
    monkeypatch.setattr(import_queue, "_dispatch", lambda *a, **k: "run")
    monkeypatch.setattr(import_queue, "_project_exists", lambda _pid: False)
    assert import_queue._wait_for_project(item, object(), "deleted-project", {}) == (
        "cancelled",
        "",
    )
