"""Durable Studio batch queue: metadata, source custody, serial state and restart repair."""
from __future__ import annotations

# Re-export the shared Studio fixtures; pytest resolves them by name.
# ruff: noqa: F401, F811
import json
from pathlib import Path

import pytest

from backend.services.studio import import_queue
from backend.tests.test_studio import client, root, source


def payload(item_id: str = "item-one", *, second: bool = False, start: bool = False):
    items = [{
        "id": item_id,
        "name": "fixture.mp4",
        "extension": ".mp4",
        "size": None,
        "duration": 3,
        "source_window": "full",
    }]
    if second:
        items.append({
            "id": "item-two",
            "name": "second.mp4",
            "extension": ".mp4",
            "size": None,
            "duration": 4,
            "source_window": "first",
        })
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
def desktop_client(client):
    client.app.state.mode = "desktop"
    return client


def create(desktop_client, body=None):
    response = desktop_client.post("/studio/import-queue/batches", json=body or payload())
    assert response.status_code == 200, response.text
    return response.json()


def test_metadata_is_persisted_before_source_upload_and_reselection_is_idempotent(desktop_client, source):
    batch = create(desktop_client)
    assert batch["items"][0]["status"] == "needs_source"
    assert desktop_client.get("/studio/import-queue").json()["counts"]["needs_source"] == 1

    first_bytes = source.read_bytes()
    response = desktop_client.put(
        "/studio/import-queue/items/item-one/source",
        files={"video": ("fixture.mp4", first_bytes, "video/mp4")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["item"]["status"] == "ready"
    managed = import_queue.source_path("item-one", ".mp4")
    assert managed.read_bytes() == first_bytes

    # Managed custody starts at successful upload, so deleting the source that
    # was selected in the picker cannot break the queued copy.
    source.unlink()
    assert managed.read_bytes() == first_bytes
    queue = desktop_client.get("/studio/import-queue").json()
    assert queue["batches"][0]["items"][0]["has_managed_source"] is True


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


def test_corrupt_ledger_is_preserved_and_never_replaced(desktop_client):
    path = import_queue.ledger_path()
    path.write_bytes(b"not a queue database")
    response = desktop_client.post("/studio/import-queue/batches", json=payload())
    assert response.status_code == 503
    assert response.json()["detail"]["code"] in {"queue_corrupt", "queue_io_failed"}
    assert path.read_bytes() == b"not a queue database"


def test_worker_processes_exactly_one_item_at_a_time_and_continues_after_failure(desktop_client, monkeypatch):
    create(desktop_client, payload(second=True, start=True))
    import_queue._update_item("item-one", status="ready")
    import_queue._update_item("item-two", status="ready")
    order = []
    monkeypatch.setattr(import_queue, "_preferences", lambda _item: object())
    monkeypatch.setattr(import_queue.readiness, "ensure_analysis_usable", lambda: None) if hasattr(import_queue, "readiness") else None

    def ensure(item, _prefs):
        order.append(("ensure", item["id"]))
        return "project-" + item["id"], Path("unused.mp4")

    def wait(item, _prefs, _project_id, _features):
        order.append(("wait", item["id"]))
        return ("failed", "known failure") if item["id"] == "item-one" else ("completed", "")

    monkeypatch.setattr(import_queue, "_ensure_project", ensure)
    monkeypatch.setattr(import_queue, "_wait_for_project", wait)
    monkeypatch.setattr("backend.services.studio.readiness.ensure_analysis_usable", lambda: None)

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
    managed = import_queue.source_path("item-one", ".mp4")
    calls = []
    monkeypatch.setattr(readiness, "ensure_analysis_usable", lambda: None)

    def inspect(project_id, preferences, *args, **kwargs):
        calls.append((project_id, preferences.auto_start))
        store.write(project_id, {
            "generation": {"status": "completed", "auto_start": True},
            "analysis": {"status": "completed"},
        })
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
        assert db.get(Project, item["project_id"]) is not None


def test_unknown_result_pauses_queue_and_is_not_retried_automatically(desktop_client, monkeypatch):
    create(desktop_client, payload(start=True))
    import_queue._update_item("item-one", status="ready")
    monkeypatch.setattr(import_queue, "_preferences", lambda _item: object())
    monkeypatch.setattr("backend.services.studio.readiness.ensure_analysis_usable", lambda: None)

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


def test_manual_retry_requeues_only_a_stopped_item(desktop_client, monkeypatch):
    create(desktop_client, payload())
    import_queue._update_item("item-one", status="failed", issue="retry me")
    retried = import_queue.retry_item("item-one")
    assert retried["status"] == "ready" and retried["retry_requested"] == 1
    import_queue._update_item("item-one", status="processing")
    with pytest.raises(import_queue.QueueConflict):
        import_queue.retry_item("item-one")


def test_startup_recovery_requeues_interrupted_project_once_and_pauses_after_clean_quit(
    desktop_client, monkeypatch
):
    create(desktop_client, payload(second=True, start=True))
    import_queue._update_item("item-one", status="processing", project_id="project-one", claim_instance="dead-instance")
    monkeypatch.setattr("backend.services.studio.shutdown_marker.restart_reason", lambda _instance: "crash")
    monkeypatch.setattr(import_queue, "_project_exists", lambda _pid: True)
    monkeypatch.setattr(import_queue, "_generation_state", lambda _pid: ("production", {}, {}))
    import_queue.reconcile_startup()
    assert import_queue.get_item("item-one")["status"] == "ready"
    assert import_queue.read_queue()["desired_state"] == "running"

    import_queue._update_item("item-one", status="processing", claim_instance="dead-instance")
    monkeypatch.setattr("backend.services.studio.shutdown_marker.restart_reason", lambda _instance: "user_quit")
    import_queue.reconcile_startup()
    assert import_queue.get_item("item-one")["status"] == "ready"
    assert import_queue.read_queue()["desired_state"] == "paused"
    assert import_queue.get_item("item-one")["issue"] == "restart_paused"


def test_clean_quit_pauses_running_queue_even_when_it_was_between_items(desktop_client, monkeypatch):
    create(desktop_client, payload(start=True))
    monkeypatch.setattr("backend.services.studio.shutdown_marker.restart_reason", lambda _instance: "user_quit")
    import_queue.reconcile_startup()
    queue = import_queue.read_queue()
    assert queue["desired_state"] == "paused"
    assert queue["last_error"] == "restart_paused"


def test_crash_resume_rebinds_the_next_shutdown_to_the_current_backend_instance(desktop_client, monkeypatch):
    create(desktop_client, payload(start=True))
    with import_queue._transaction() as conn:
        conn.execute("UPDATE control SET last_instance='dead-instance' WHERE singleton=1")
    monkeypatch.setattr("backend.services.studio.store.INSTANCE", "current-instance")
    monkeypatch.setattr("backend.services.studio.shutdown_marker.restart_reason", lambda _instance: "crash")
    import_queue.reconcile_startup()
    with import_queue.connect() as conn:
        assert conn.execute("SELECT last_instance FROM control WHERE singleton=1").fetchone()[0] == "current-instance"
    monkeypatch.setattr("backend.services.studio.shutdown_marker.restart_reason", lambda _instance: "user_quit")
    import_queue.reconcile_startup()
    assert import_queue.read_queue()["desired_state"] == "paused"


def test_clear_terminal_removes_only_queue_state_and_managed_files(desktop_client, source, tmp_path):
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


def test_readiness_advertises_durable_queue_only_in_desktop_mode(desktop_client):
    assert desktop_client.get("/studio/readiness").json()["persistent_batch_import"] is True
    desktop_client.app.state.mode = "web"
    assert desktop_client.get("/studio/readiness").json()["persistent_batch_import"] is False
    assert desktop_client.get("/studio/import-queue").status_code == 503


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
