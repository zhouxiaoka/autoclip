"""Regression tests for fail-closed Upload-Post private + X (Twitter) privacy guard.

Covers BOTH instant publish and scheduled publish paths using mocked transport only
(zero real outbound network requests).
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api.v1 import publish as publish_api
from backend.services import upload_post_publisher as up


class _MockResponse:
    status_code = 200
    text = '{"success": true, "request_id": "req-mock-1", "job_id": "job-mock-1"}'

    def json(self):
        return {"success": True, "request_id": "req-mock-1", "job_id": "job-mock-1"}


class _RecordingSession:
    def __init__(self):
        self.calls: list[dict] = []

    def post(self, url, *, headers=None, data=None, files=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "data": dict(data or {})})
        return _MockResponse()


def _setup_publish_env(monkeypatch, tmp_path: Path):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"fake-mp4-bytes")
    cfg = up.UploadPostConfig(api_key="up-test-key", user="testuser", base_url="https://api.upload-post.test", source="file")
    monkeypatch.setattr(up, "load_config", lambda: cfg)
    monkeypatch.setattr(up, "records_dir", lambda _pid: tmp_path)
    monkeypatch.setattr("backend.services.publish_export.load_clip_meta", lambda _pid, _cid: {"title": "Test Clip"})
    monkeypatch.setattr(
        "backend.services.publish_export.export_clip",
        lambda _req: {"ok": True, "path": str(mp4), "preset": "shorts", "warnings": []},
    )
    return cfg


@pytest.mark.parametrize("scheduled_date", [None, "2026-12-20T09:00:00"])
@pytest.mark.parametrize(
    "platforms",
    [["x"], ["twitter"], ["youtube", "x"], ["instagram"], ["linkedin"], ["threads"], ["youtube", "instagram"]],
)
def test_publish_clip_blocks_private_unsupported_platforms_with_zero_outbound_requests(
    monkeypatch, tmp_path: Path, scheduled_date, platforms
):
    """Fail-closed: ANY private submission containing non-private-capable platforms (X, Instagram, LinkedIn, Threads...) MUST be blocked with 0 outbound HTTP calls."""
    cfg = _setup_publish_env(monkeypatch, tmp_path)
    sess = _RecordingSession()
    req = up.PublishRequest(
        project_id="proj-1",
        clip_id="clip-1",
        platforms=platforms,
        user="testuser",
        visibility="private",
        scheduled_date=scheduled_date,
        timezone="Asia/Shanghai" if scheduled_date else None,
        extra={"privacyStatus": "private"} if "youtube" in platforms else {},
    )
    with pytest.raises(up.UploadPostError) as exc_info:
        up.publish_clip(req, config=cfg, session=sess)
    assert exc_info.value.status_code == 400
    assert (exc_info.value.payload or {}).get("code") == up.PRIVATE_UNSUPPORTED_ERROR_CODE
    assert sess.calls == [], "Must emit ZERO outbound Upload-Post requests when blocked"


@pytest.mark.parametrize("scheduled_date", [None, "2026-12-20T09:00:00"])
def test_publish_clip_allows_private_youtube_and_sends_privacy_status(monkeypatch, tmp_path: Path, scheduled_date):
    """private + [youtube] MUST remain allowed (instant & scheduled) and send privacyStatus=private."""
    cfg = _setup_publish_env(monkeypatch, tmp_path)
    sess = _RecordingSession()
    req = up.PublishRequest(
        project_id="proj-1",
        clip_id="clip-1",
        platforms=["youtube"],
        user="testuser",
        visibility="private",
        scheduled_date=scheduled_date,
        timezone="Asia/Shanghai" if scheduled_date else None,
    )
    res = up.publish_clip(req, config=cfg, session=sess)
    assert res["ok"] is True
    assert len(sess.calls) == 1
    assert sess.calls[0]["data"]["platform[]"] == ["youtube"]
    assert sess.calls[0]["data"]["privacyStatus"] == "private"
    if scheduled_date:
        assert sess.calls[0]["data"]["scheduled_date"] == scheduled_date


@pytest.mark.parametrize("scheduled_date", [None, "2026-12-20T09:00:00"])
def test_publish_clip_allows_private_youtube_and_tiktok_with_privacy_params(monkeypatch, tmp_path: Path, scheduled_date):
    """private + [youtube, tiktok] MUST remain allowed (instant & scheduled) and send both privacy parameters."""
    cfg = _setup_publish_env(monkeypatch, tmp_path)
    sess = _RecordingSession()
    req = up.PublishRequest(
        project_id="proj-1",
        clip_id="clip-1",
        platforms=["youtube", "tiktok"],
        user="testuser",
        visibility="private",
        scheduled_date=scheduled_date,
        timezone="Asia/Shanghai" if scheduled_date else None,
    )
    res = up.publish_clip(req, config=cfg, session=sess)
    assert res["ok"] is True
    assert len(sess.calls) == 1
    assert sess.calls[0]["data"]["platform[]"] == ["youtube", "tiktok"]
    assert sess.calls[0]["data"]["privacyStatus"] == "private"
    assert sess.calls[0]["data"]["privacy_level"] == "SELF_ONLY"


@pytest.mark.parametrize("scheduled_date", [None, "2026-12-20T09:00:00"])
@pytest.mark.parametrize("platforms", [["x"], ["instagram"]])
def test_publish_clip_allows_public_platforms_normally(monkeypatch, tmp_path: Path, scheduled_date, platforms):
    """public + [x] / [instagram] MUST pass normally (instant & scheduled) with no privacyStatus leak."""
    cfg = _setup_publish_env(monkeypatch, tmp_path)
    sess = _RecordingSession()
    req = up.PublishRequest(
        project_id="proj-1",
        clip_id="clip-1",
        platforms=platforms,
        user="testuser",
        visibility="public",
        scheduled_date=scheduled_date,
        timezone="Asia/Shanghai" if scheduled_date else None,
    )
    res = up.publish_clip(req, config=cfg, session=sess)
    assert res["ok"] is True
    assert len(sess.calls) == 1
    assert sess.calls[0]["data"]["platform[]"] == platforms
    assert "privacyStatus" not in sess.calls[0]["data"]


@pytest.mark.anyio
@pytest.mark.parametrize("scheduled_date", [None, "2026-12-20T09:00:00"])
@pytest.mark.parametrize("platforms", [["x"], ["youtube", "x"]])
async def test_api_start_upload_post_publish_rejects_private_x_http_400_before_job_start(
    monkeypatch, scheduled_date, platforms
):
    """API endpoint rejects private + X (instant & scheduled) with HTTP 400 before spawning any publish job."""
    monkeypatch.setattr(publish_api, "_require_clip_meta", lambda _p, _c: {"title": "Clip"})
    monkeypatch.setattr(up, "load_config", lambda: SimpleNamespace(configured=True, user="testuser"))
    started_jobs: list[object] = []
    monkeypatch.setattr(up, "start_publish", lambda req: started_jobs.append(req) or {"job_id": "should-not-run"})

    body = publish_api.PublishBody(
        platforms=platforms,
        user="testuser",
        visibility="private",
        scheduled_date=scheduled_date,
        timezone="Asia/Shanghai" if scheduled_date else None,
        extra={"privacyStatus": "private"} if "youtube" in platforms else {},
    )
    with pytest.raises(HTTPException) as exc_info:
        await publish_api.start_upload_post_publish("proj-1", "clip-1", body)
    assert exc_info.value.status_code == 400
    assert isinstance(exc_info.value.detail, dict)
    assert exc_info.value.detail.get("code") == up.PRIVATE_UNSUPPORTED_ERROR_CODE
    assert started_jobs == []
