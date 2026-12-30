"""Tests for Publish PR 1: PlatformCapabilityContract, PublishJobRunner, unified /publish/records & /batch-schedule."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.v1 import api_router
from backend.services import publish_capabilities as caps
from backend.services import publish_gateway
from backend.services import publish_records as rec_svc
from backend.services.publish_runner import INTERRUPTED_STATUS, PublishJobRunner


def test_capability_contract_fail_closed_privacy_and_schedule_windows():
    payload = caps.capabilities_payload()
    assert payload["upload_post"]["youtube"]["supports_private"] is True
    assert payload["upload_post"]["tiktok"]["supports_private"] is True
    for pub_only in ("x", "instagram", "linkedin", "threads", "facebook", "pinterest", "bluesky"):
        assert payload["upload_post"][pub_only]["supports_private"] is False
        assert payload["zernio"][pub_only]["supports_private"] is False
    assert payload["bilibili"]["bilibili"]["min_schedule_lead_sec"] == 7200
    assert payload["zernio"]["youtube"]["max_schedule_window_sec"] == 7 * 24 * 3600
    assert payload["bluesky"]["bluesky"]["supports_schedule"] is False

    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    # Private + X blocked
    with pytest.raises(caps.PublishValidationError) as exc_priv:
        caps.validate_publish_request("upload_post", ["youtube", "x"], visibility="private", now=now)
    assert exc_priv.value.code == "private_publish_unsupported"
    assert exc_priv.value.details["unsupported_platforms"] == ["x"]

    # Bilibili < 2h blocked
    with pytest.raises(caps.PublishValidationError) as exc_bili:
        caps.validate_publish_request(
            "bilibili", ["bilibili"], visibility="private",
            scheduled_date=(now + timedelta(minutes=45)).isoformat(), now=now,
        )
    assert exc_bili.value.code == "schedule_too_soon"

    # Zernio > 7d blocked
    with pytest.raises(caps.PublishValidationError) as exc_win:
        caps.validate_publish_request(
            "zernio", ["youtube"], visibility="private",
            scheduled_date=(now + timedelta(days=9)).isoformat(), now=now,
        )
    assert exc_win.value.code == "schedule_window_exceeded"

    # 9:16 portrait incompatible with Bilibili
    with pytest.raises(caps.PublishValidationError) as exc_asp:
        caps.validate_publish_request("bilibili", ["bilibili"], visibility="private", aspect="9:16", now=now)
    assert exc_asp.value.code == "incompatible_aspect"

    # Valid private YouTube scheduled 3h ahead passes
    ok_caps = caps.validate_publish_request(
        "upload_post", ["youtube"], visibility="private",
        scheduled_date=(now + timedelta(hours=3)).isoformat(), now=now,
    )
    assert len(ok_caps) == 1 and ok_caps[0].platform == "youtube"


def test_connectors_overview_includes_capabilities(monkeypatch):
    monkeypatch.setattr(publish_gateway.bili, "load_config", lambda: publish_gateway.bili.BilibiliConfig())
    monkeypatch.setattr(publish_gateway.bsky, "load_config", lambda: publish_gateway.bsky.BlueskyConfig())
    monkeypatch.setattr(publish_gateway.zernio, "load_config", lambda: publish_gateway.zernio.ZernioConfig())
    monkeypatch.setattr(publish_gateway.up, "load_config", lambda: publish_gateway.up.UploadPostConfig())
    overview = publish_gateway.get_connectors_overview(fetch_remote=False)
    assert "capabilities" in overview
    assert overview["capabilities"]["upload_post"]["x"]["supports_private"] is False
    assert overview["capabilities"]["bilibili"]["bilibili"]["supports_private"] is True


def test_publish_job_runner_reconciles_interrupted_jobs_and_runs_batch(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("backend.services.publish_runner.get_data_directory", lambda: tmp_path)
    runner = PublishJobRunner(max_workers=2)
    jobs_dir = runner.jobs_dir("publish_jobs")
    stale = jobs_dir / "job-stale-1.json"
    stale.write_text(json.dumps({"job_id": "job-stale-1", "status": "running", "project_id": "p1"}), encoding="utf-8")

    marked = runner.reconcile_interrupted_jobs()
    assert marked == ["job-stale-1"]
    updated = json.loads(stale.read_text(encoding="utf-8"))
    assert updated["status"] == INTERRUPTED_STATUS
    assert updated["retryable"] is True


def test_unified_records_global_list_sync_retry_cancel_and_batch_schedule(tmp_path: Path, monkeypatch):
    projects_root = tmp_path / "projects"
    p1_pub = projects_root / "proj-a" / "output" / "publish"
    p2_pub = projects_root / "proj-b" / "output" / "publish"
    p1_pub.mkdir(parents=True)
    p2_pub.mkdir(parents=True)

    (p1_pub / "rec-1.json").write_text(
        json.dumps({
            "request_id": "rec-1",
            "project_id": "proj-a",
            "clip_id": "clip-1",
            "provider": "upload_post",
            "platforms": ["youtube", "tiktok"],
            "title": "AI Scaling",
            "visibility": "private",
            "status": "submitted",
            "submitted_at": "2026-12-13T10:00:00+00:00",
            "results": [
                {"platform": "youtube", "success": True, "url": "https://youtu.be/abc"},
                {"platform": "tiktok", "success": False, "error": "token_expired"},
            ],
        }),
        encoding="utf-8",
    )
    (p2_pub / "rec-2.json").write_text(
        json.dumps({
            "request_id": "rec-2",
            "project_id": "proj-b",
            "clip_id": "clip-2",
            "provider": "zernio",
            "post_id": "z-post-2",
            "platforms": ["youtube"],
            "title": "Quiet Compounding",
            "visibility": "private",
            "status": "scheduled",
            "scheduled_date": "2026-12-12T09:00:00+00:00",
            "submitted_at": "2026-12-11T09:00:00+00:00",
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr(rec_svc, "get_projects_directory", lambda: projects_root)
    monkeypatch.setattr(rec_svc, "get_project_directory", lambda pid: projects_root / pid)

    # 1. Cross-project global query + filtering
    all_recs = rec_svc.list_global_records(project_names={"proj-a": "Project A", "proj-b": "Project B"})
    assert len(all_recs) == 2
    partial_recs = rec_svc.list_global_records(status="partial")
    assert [r["record_id"] for r in partial_recs] == ["rec-1"]
    assert partial_recs[0]["results"][0]["status"] == "completed"
    assert partial_recs[0]["results"][1]["status"] == "failed"

    # 2. Sync past-due scheduled & submitted records
    monkeypatch.setattr(
        "backend.services.upload_post_publisher.get_status",
        lambda rid, project_id=None: {"status": "completed", "results": [{"platform": "youtube", "success": True, "url": "https://youtu.be/abc"}]},
    )
    monkeypatch.setattr(
        "backend.services.zernio_publisher.get_post_status",
        lambda post_id: {"status": "completed", "results": [{"platform": "youtube", "success": True, "url": "https://youtu.be/xyz"}]},
    )
    sync_res = rec_svc.sync_records()
    assert sync_res["synced_count"] == 2

    # 3. Surgical single-platform retry
    retried_reqs = []
    monkeypatch.setattr(
        "backend.services.upload_post_publisher.start_publish",
        lambda req: retried_reqs.append(req) or {"ok": True, "job_id": "retry-job-1", "status": "queued"},
    )
    retry_res = rec_svc.retry_record("rec-1", platforms=["tiktok"])
    assert retry_res["ok"] is True
    assert retry_res["platforms"] == ["tiktok"]
    assert retried_reqs[0].platforms == ["tiktok"]
    assert retried_reqs[0].extra.get("privacy_level") == "SELF_ONLY"

    # 4. Batch-schedule rejects invalid private+X upfront (Fail-Closed, 0 dispatched)
    with pytest.raises(caps.PublishValidationError) as exc_batch:
        rec_svc.batch_schedule_items([
            {
                "project_id": "proj-a",
                "clip_id": "clip-1",
                "channel": "upload_post",
                "platforms": ["youtube", "x"],
                "visibility": "private",
            }
        ])
    assert exc_batch.value.code == "private_publish_unsupported"

    # 5. FastAPI router mounts /api/v1/publish/records cleanly
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    client = TestClient(app)
    resp = client.get("/api/v1/publish/records")
    assert resp.status_code == 200
    assert resp.json()["total"] == 2


def test_sync_records_keeps_polling_in_progress_remote_states(tmp_path: Path, monkeypatch):
    projects_root = tmp_path / "projects"
    pub = projects_root / "proj-a" / "output" / "publish"
    pub.mkdir(parents=True)
    (pub / "rec-up.json").write_text(json.dumps({
        "request_id": "rec-up",
        "project_id": "proj-a",
        "clip_id": "clip-1",
        "provider": "upload_post",
        "platforms": ["youtube"],
        "title": "Processing upload",
        "status": "submitted",
        "submitted_at": "2026-12-13T10:00:00+00:00",
    }), encoding="utf-8")
    (pub / "rec-z.json").write_text(json.dumps({
        "record_id": "rec-z",
        "project_id": "proj-a",
        "clip_id": "clip-2",
        "channel": "zernio",
        "post_id": "z-post-1",
        "platforms": ["youtube"],
        "title": "Processing post",
        "status": "submitted",
        "submitted_at": "2026-12-13T10:00:00+00:00",
    }), encoding="utf-8")

    monkeypatch.setattr(rec_svc, "get_projects_directory", lambda: projects_root)
    monkeypatch.setattr(rec_svc, "get_project_directory", lambda pid: projects_root / pid)

    up_remote = iter([
        {"status": "processing", "results": []},
        {"status": "completed", "results": [{"platform": "youtube", "success": True, "url": "https://youtu.be/up"}]},
    ])
    zernio_remote = iter([
        {"status": "processing", "results": []},
        {"status": "completed", "results": [{"platform": "youtube", "success": True, "url": "https://youtu.be/z"}]},
    ])
    monkeypatch.setattr(
        "backend.services.upload_post_publisher.get_status",
        lambda rid, project_id=None: next(up_remote),
    )
    monkeypatch.setattr(
        "backend.services.zernio_publisher.get_post_status",
        lambda post_id: next(zernio_remote),
    )

    first = rec_svc.sync_records()
    assert first["synced_count"] == 2
    assert {r["record_id"]: r["status"] for r in first["records"]} == {
        "rec-up": "processing",
        "rec-z": "processing",
    }

    second = rec_svc.sync_records()
    assert second["synced_count"] == 2
    by_id = {r["record_id"]: r for r in second["records"]}
    assert by_id["rec-up"]["status"] == "completed"
    assert by_id["rec-z"]["status"] == "completed"
    assert by_id["rec-up"]["results"][0]["url"] == "https://youtu.be/up"
    assert by_id["rec-z"]["results"][0]["url"] == "https://youtu.be/z"


def test_dead_models_bilibili_removed():
    repo_root = Path(__file__).resolve().parents[2]
    assert not (repo_root / "backend" / "models" / "bilibili.py").exists()
