"""Unit tests for PublishGateway, Zernio, Bluesky ATProto, and /publish/connectors."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import publish as publish_api
from backend.services import bluesky_publisher as bsky
from backend.services import publish_gateway as gateway
from backend.services import upload_post_publisher as up
from backend.services import zernio_publisher as zernio


class _FakeResp:
    def __init__(self, status_code: int = 200, json_data=None, text: str = ""):
        self.status_code = status_code
        self._json = json_data
        self.text = text

    def json(self):
        if isinstance(self._json, Exception):
            raise self._json
        return self._json


class _RecordingSession:
    def __init__(self, responses: list[_FakeResp]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def _next(self, method: str, url: str, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        assert self._responses, f"Unexpected {method} {url}"
        return self._responses.pop(0)

    def get(self, url: str, **kwargs):
        return self._next("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self._next("POST", url, **kwargs)

    def put(self, url: str, **kwargs):
        return self._next("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs):
        return self._next("DELETE", url, **kwargs)


@pytest.fixture
def isolated_data_dir(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    for var in (
        "ZERNIO_API_KEY",
        "LATE_API_KEY",
        "ZERNIO_API_BASE",
        "LATE_API_BASE",
        "BLUESKY_HANDLE",
        "BLUESKY_APP_PASSWORD",
        "BLUESKY_PDS_URL",
        "UPLOAD_POST_API_KEY",
        "UPLOAD_POST_USER",
        "BILIBILI_COOKIE",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("backend.core.path_utils.get_data_directory", lambda: tmp_path)
    return tmp_path


def test_zernio_config_save_env_and_clear(isolated_data_dir: Path, monkeypatch):
    assert not zernio.load_config().configured
    saved = zernio.save_config("sk_live_test_123456")
    assert saved.configured
    assert saved.source == "file"
    assert saved.masked_key() == "sk_l…3456"

    monkeypatch.setenv("ZERNIO_API_KEY", "sk_env_override_9999")
    env_cfg = zernio.load_config()
    assert env_cfg.source == "env"
    assert env_cfg.api_key == "sk_env_override_9999"

    monkeypatch.delenv("ZERNIO_API_KEY")
    zernio.clear_config()
    assert not zernio.load_config().configured


def test_zernio_verify_and_publish_presigned_flow(isolated_data_dir: Path, tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"a" * 64)
    cfg = zernio.save_config("sk_live_abc123")

    fake = _RecordingSession([
        _FakeResp(200, {
            "accounts": [
                {"_id": "acc_yt", "platform": "youtube", "displayName": "YT Chan", "isActive": True},
                {"_id": "acc_tt", "platform": "tiktok", "username": "tt_creator", "isActive": True},
                {"_id": "acc_x", "platform": "twitter", "username": "old_x", "reauthRequired": True},
            ]
        }),
        _FakeResp(200, {
            "uploadUrl": "https://storage.zernio.com/upload/abc",
            "publicUrl": "https://cdn.zernio.com/media/clip.mp4",
        }),
        _FakeResp(200, text=""),
        _FakeResp(201, {
            "post": {
                "_id": "post_987",
                "status": "scheduled",
                "platforms": [
                    {"platform": "youtube", "status": "scheduled"},
                    {"platform": "tiktok", "status": "scheduled"},
                ],
            }
        }),
    ])

    sched = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S")
    with (
        patch("backend.services.publish_export.load_clip_meta", return_value={"id": "c1", "title": "Launch Demo"}),
        patch("backend.services.publish_export.export_clip", return_value={"ok": True, "path": str(video), "preset": "shorts"}),
    ):
        res = zernio.publish_clip(
            zernio.ZernioPublishRequest(
                project_id="proj-1",
                clip_id="c1",
                platforms=["youtube", "tiktok"],
                scheduled_date=sched,
                timezone="UTC",
                visibility="private",
                tiktok_consent=True,
            ),
            config=cfg,
            session=fake,
        )

    assert res["ok"] is True
    assert res["request_id"] == "zernio_post_987"
    assert res["status"] == "scheduled"
    assert isinstance(res["strategy_id"], str)
    assert res["strategy_id"] == "youtube_shorts"
    # Verify presign PUT omits Authorization header
    put_call = fake.calls[2]
    assert put_call["method"] == "PUT"
    assert "Authorization" not in (put_call.get("headers") or {})
    # Verify POST /posts includes privacy fields, TikTok tiktokSettings, and schedule
    post_body = fake.calls[3]["json"]
    assert post_body["publishNow"] is False
    assert post_body["scheduledFor"] == sched
    assert post_body["mediaItems"] == [{"type": "video", "url": "https://cdn.zernio.com/media/clip.mp4"}]
    yt_entry = next(p for p in post_body["platforms"] if p["platform"] == "youtube")
    tt_entry = next(p for p in post_body["platforms"] if p["platform"] == "tiktok")
    assert yt_entry["platformSpecificData"]["visibility"] == "private"
    tt_settings = tt_entry["platformSpecificData"]["tiktokSettings"]
    assert tt_settings["privacy_level"] == "SELF_ONLY"
    assert tt_settings["content_preview_confirmed"] is True
    assert tt_settings["express_consent_given"] is True
    assert tt_settings["allow_comment"] is True

    # Verify unified records + cancel_record dispatch & idempotency + key-mismatch guard
    records = up.list_records("proj-1")
    assert len(records) == 1
    assert records[0]["provider"] == "zernio"
    assert records[0]["request_id"] == "zernio_post_987"
    assert records[0]["api_key_hash"] == cfg.key_fingerprint()

    # Mismatched key must be refused before calling DELETE
    zernio.save_config("sk_live_other_account_999")
    with pytest.raises(zernio.ZernioError, match="不一致") as mismatch_exc:
        up.cancel_record("proj-1", "zernio_post_987")
    assert mismatch_exc.value.status_code == 403

    # Restore original key: HTTP 404 must NOT mark cancelled
    zernio.save_config("sk_live_abc123")
    not_found_sess = _RecordingSession([_FakeResp(404, {"error": "not_found"})])
    with pytest.raises(zernio.ZernioError, match="404"):
        up.cancel_record("proj-1", "zernio_post_987", session=not_found_sess)

    # HTTP 204 cancels and marks record cancelled; second retry is idempotent without network
    cancel_sess = _RecordingSession([_FakeResp(204, text="")])
    cancelled = up.cancel_record("proj-1", "zernio_post_987", session=cancel_sess)
    assert cancelled["status"] == "cancelled"
    assert cancel_sess.calls[0]["method"] == "DELETE"
    assert cancel_sess.calls[0]["url"].endswith("/posts/post_987")
    retry_cancelled = up.cancel_record("proj-1", "zernio_post_987", session=_RecordingSession([]))
    assert retry_cancelled["status"] == "cancelled"


def test_zernio_safety_guards_https_non_dict_twitter_visibility_retention_and_missing_id(
    isolated_data_dir: Path, tmp_path: Path, monkeypatch
):
    # Non-dict zernio.json must not crash load_config or save_config
    zernio.config_path().write_text("[]", encoding="utf-8")
    assert not zernio.load_config().configured
    cfg = zernio.save_config("sk_live_guard_test")
    assert cfg.configured

    # Non-HTTPS base URL rejected before sending Bearer token
    monkeypatch.setenv("ZERNIO_API_BASE", "http://insecure.example.com/api/v1")
    with pytest.raises(zernio.ZernioError, match="HTTPS"):
        zernio.list_accounts()
    monkeypatch.delenv("ZERNIO_API_BASE")

    # Private visibility rejected for public-only platforms (bluesky, x)
    with pytest.raises(zernio.ZernioError, match="仅自己可见"):
        zernio.publish_clip(
            zernio.ZernioPublishRequest(project_id="p", clip_id="c", platforms=["bluesky"], visibility="private"),
            config=cfg,
        )

    # TikTok without consent rejected before upload
    with pytest.raises(zernio.ZernioError, match="TikTok"):
        zernio.publish_clip(
            zernio.ZernioPublishRequest(project_id="p", clip_id="c", platforms=["tiktok"], visibility="private", tiktok_consent=False),
            config=cfg,
        )

    # Schedule beyond 7-day presigned retention rejected before upload
    too_far = (datetime.now(UTC) + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S")
    with pytest.raises(zernio.ZernioError, match="7 天"):
        zernio.publish_clip(
            zernio.ZernioPublishRequest(project_id="p", clip_id="c", platforms=["youtube"], scheduled_date=too_far, timezone="UTC"),
            config=cfg,
        )

    # Outbound 'x' maps to 'twitter' and missing post_id fails instead of fabricating UUID
    video = tmp_path / "xclip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"z" * 32)
    fake = _RecordingSession([
        _FakeResp(200, {"accounts": [{"_id": "acc_x", "platform": "twitter", "username": "xuser", "isActive": True}]}),
        _FakeResp(200, {"uploadUrl": "https://storage.zernio.com/up/x", "publicUrl": "https://cdn.zernio.com/x.mp4"}),
        _FakeResp(200, text=""),
        _FakeResp(201, {"post": {"status": "published"}}),  # missing _id / id / postId
    ])
    with (
        patch("backend.services.publish_export.load_clip_meta", return_value={"id": "c", "title": "X Post"}),
        patch("backend.services.publish_export.export_clip", return_value={"ok": True, "path": str(video), "preset": "original"}),
        pytest.raises(zernio.ZernioError, match="post_id"),
    ):
        zernio.publish_clip(
            zernio.ZernioPublishRequest(project_id="p", clip_id="c", platforms=["x"], visibility="public"),
            config=cfg,
            session=fake,
        )
    assert fake.calls[3]["json"]["platforms"][0]["platform"] == "twitter"


def test_bluesky_config_and_atproto_video_publish(isolated_data_dir: Path, tmp_path: Path):
    assert bsky.normalize_handle("@alice") == "alice.bsky.social"
    assert len(bsky.build_post_text("Title", "x" * 400)) <= bsky.POST_TEXT_LIMIT

    video = tmp_path / "short.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"b" * 48)
    cfg = bsky.save_config("alice.bsky.social", "abcd-efgh-ijkl-mnop", did="did:plc:alice123")

    # Direct Bluesky rejects private visibility and scheduled_date clearly
    with pytest.raises(bsky.BlueskyError, match="公开"):
        bsky.publish_clip(
            bsky.BlueskyPublishRequest(project_id="proj-2", clip_id="c2", visibility="private"),
            config=cfg,
        )
    with pytest.raises(bsky.BlueskyError, match="定时发布"):
        bsky.publish_clip(
            bsky.BlueskyPublishRequest(
                project_id="proj-2",
                clip_id="c2",
                scheduled_date="2026-12-10T09:00:00",
            ),
            config=cfg,
        )

    blob = {"$type": "blob", "ref": {"$link": "bafkreitest"}, "mimeType": "video/mp4", "size": 60}
    fake = _RecordingSession([
        _FakeResp(200, {
            "accessJwt": "jwt-access",
            "did": "did:plc:alice123",
            "handle": "alice.bsky.social",
            "didDoc": {
                "service": [{"id": "#atproto_pds", "serviceEndpoint": "https://morel.us-east.host.bsky.network"}]
            },
        }),
        _FakeResp(200, {"token": "svc-jwt-1"}),
        _FakeResp(409, {"error": "already_exists", "jobId": "job-409"}),
        _FakeResp(200, {"jobStatus": {"jobId": "job-409", "state": "JOB_STATE_COMPLETED", "blob": blob}}),
        _FakeResp(200, {"uri": "at://did:plc:alice123/app.bsky.feed.post/3kxyz", "cid": "bafycid"}),
    ])

    with (
        patch("backend.services.publish_export.load_clip_meta", return_value={"id": "c2", "title": "Hello Bluesky"}),
        patch("backend.services.publish_export.export_clip", return_value={"ok": True, "path": str(video), "preset": "douyin"}),
    ):
        res = bsky.publish_clip(
            bsky.BlueskyPublishRequest(project_id="proj-2", clip_id="c2"),
            config=cfg,
            session=fake,
            poll_interval_sec=0.0,
        )

    assert res["ok"] is True
    assert res["request_id"] == "bluesky_3kxyz"
    assert res["url"] == "https://bsky.app/profile/alice.bsky.social/post/3kxyz"
    # Confirm getServiceAuth used user's actual PDS host from didDoc
    svc_call = fake.calls[1]
    assert svc_call["url"].startswith("https://morel.us-east.host.bsky.network/")
    assert svc_call["params"]["aud"] == "did:web:morel.us-east.host.bsky.network"
    assert svc_call["params"]["lxm"] == "com.atproto.repo.uploadBlob"
    # Confirm createRecord embeds the uploaded video blob
    rec_body = fake.calls[4]["json"]
    assert rec_body["record"]["embed"]["$type"] == "app.bsky.embed.video"
    assert rec_body["record"]["embed"]["video"] == blob


def test_connectors_overview_aggregates_all_modes_and_isolates_errors(isolated_data_dir: Path):
    zernio.save_config("sk_live_multi")
    bsky.save_config("creator.bsky.social", "app-pass-123", did="did:plc:1")
    up.save_config(api_key="up_expired_key", user="main")

    with (
        patch.object(
            zernio,
            "list_accounts",
            return_value=[
                {"account_id": "a1", "platform": "youtube", "username": "yt1", "display_name": "My YT", "active": True, "needs_reconnect": False},
                {"account_id": "a2", "platform": "tiktok", "username": "tt1", "display_name": "My TT", "active": True, "needs_reconnect": False},
            ],
        ),
        patch.object(up, "list_profiles", side_effect=up.UploadPostError("Invalid API key", 401)),
    ):
        overview = gateway.get_connectors_overview(fetch_remote=True)

    # 3 authorized platforms: Bluesky + YouTube + TikTok (domestic local launchers excluded from authorized count)
    assert overview["connected_count"] == 3
    assert set(overview["connected_strategy_ids"]) == {"bluesky", "youtube_shorts", "youtube_long", "tiktok"}
    assert overview["overseas_preferred"] == "zernio"
    assert overview["channels"]["upload_post"]["error"]
    cards = {c["platform"]: c for c in overview["platforms"]}
    assert cards["youtube"]["connected"] is True
    assert cards["youtube"]["gateway"] == "zernio"
    assert cards["tiktok"]["connected"] is True
    assert cards["bluesky"]["connected"] is True
    assert cards["bluesky"]["gateway"] == "bluesky"
    assert cards["bilibili"]["connected"] is False
    for dom in ("douyin", "xiaohongshu", "wechat_channels", "kuaishou"):
        assert cards[dom]["mode"] == "local_launcher"
        assert cards[dom]["connected"] is True
        assert cards[dom]["creator_upload_url"]


def test_publish_api_connectors_zernio_and_bluesky_routes(isolated_data_dir: Path):
    app = FastAPI()
    app.include_router(publish_api.router, prefix="/api/v1")
    client = TestClient(app)

    r0 = client.get("/api/v1/publish/connectors")
    assert r0.status_code == 200
    body = r0.json()
    assert body["connected_count"] == 0
    assert len(body["platforms"]) == 12

    with patch.object(
        zernio,
        "verify_api_key",
        return_value={"ok": True, "accounts": [], "connected_platforms": ["youtube", "tiktok"], "reconnect_platforms": []},
    ):
        r1 = client.put("/api/v1/publish/zernio/config", json={"api_key": "sk_live_route_test"})
    assert r1.status_code == 200
    assert r1.json()["connected_platforms"] == ["youtube", "tiktok"]

    with patch.object(
        bsky,
        "verify_credentials",
        return_value={"ok": True, "handle": "demo.bsky.social", "did": "did:plc:demo", "pds_url": "https://bsky.social"},
    ):
        r2 = client.put(
            "/api/v1/publish/bluesky/config",
            json={"handle": "demo", "app_password": "xxxx-yyyy-zzzz-wwww"},
        )
    assert r2.status_code == 200
    assert r2.json()["handle"] == "demo.bsky.social"

    assert client.delete("/api/v1/publish/zernio/config").status_code == 200
    assert client.delete("/api/v1/publish/bluesky/config").status_code == 200


def test_bluesky_env_credentials_never_inherit_file_pds(isolated_data_dir: Path, monkeypatch):
    bsky.save_config("fileuser.bsky.social", "file-pass", did="did:plc:file", pds_url="https://custom.pds.example")
    monkeypatch.setenv("BLUESKY_HANDLE", "envuser.bsky.social")
    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "env-secret-pass")
    cfg = bsky.load_config()
    assert cfg.source == "env"
    assert cfg.pds_url == bsky.DEFAULT_PDS_URL
    assert cfg.did == ""


def test_local_record_write_error_after_remote_acceptance_preserves_non_failed_status(
    isolated_data_dir: Path, tmp_path: Path
):
    video = tmp_path / "accepted.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"a" * 32)

    # Zernio accepted post_id, then local _write_record raises OSError -> still ok/submitted with warning
    z_cfg = zernio.save_config("sk_live_disk_err")
    z_sess = _RecordingSession([
        _FakeResp(200, {"accounts": [{"_id": "acc_yt", "platform": "youtube", "username": "@demo", "isActive": True}]}),
        _FakeResp(200, {"uploadUrl": "https://storage.zernio.com/up/1", "publicUrl": "https://cdn.zernio.com/1.mp4"}),
        _FakeResp(200, text=""),
        _FakeResp(201, {"post": {"_id": "post_disk_err", "status": "processing", "platforms": [{"platform": "youtube", "status": "processing"}]}}),
    ])
    with (
        patch("backend.services.publish_export.load_clip_meta", return_value={"id": "c1", "title": "Disk Err"}),
        patch("backend.services.publish_export.export_clip", return_value={"ok": True, "path": str(video), "preset": "original"}),
        patch.object(zernio, "_write_record", side_effect=OSError("disk full")),
    ):
        z_res = zernio.publish_clip(
            zernio.ZernioPublishRequest(project_id="p1", clip_id="c1", platforms=["youtube"]),
            config=z_cfg,
            session=z_sess,
        )
    assert z_res["ok"] is True
    assert z_res["post_id"] == "post_disk_err"
    assert z_res["status"] == "submitted"
    assert "warning" in z_res

    # Bluesky created record, then local _write_record raises OSError -> still ok/completed with url & warning
    b_cfg = bsky.save_config("alice.bsky.social", "abcd-efgh-ijkl-mnop", did="did:plc:alice123")
    blob = {"$type": "blob", "ref": {"$link": "bafkreitest"}, "mimeType": "video/mp4", "size": 44}
    b_sess = _RecordingSession([
        _FakeResp(200, {"accessJwt": "jwt-1", "did": "did:plc:alice123", "handle": "alice.bsky.social"}),
        _FakeResp(200, {"token": "svc-jwt"}),
        _FakeResp(200, {"jobStatus": {"jobId": "job-1", "state": "JOB_STATE_COMPLETED", "blob": blob}}),
        _FakeResp(200, {"uri": "at://did:plc:alice123/app.bsky.feed.post/3kdisk", "cid": "bafycid"}),
    ])
    with (
        patch("backend.services.publish_export.load_clip_meta", return_value={"id": "c1", "title": "Bsky Disk Err"}),
        patch("backend.services.publish_export.export_clip", return_value={"ok": True, "path": str(video), "preset": "douyin"}),
        patch.object(bsky, "_write_record", side_effect=OSError("disk full")),
    ):
        b_res = bsky.publish_clip(
            bsky.BlueskyPublishRequest(project_id="p1", clip_id="c1", visibility="public"),
            config=b_cfg,
            session=b_sess,
            poll_interval_sec=0.0,
        )
    assert b_res["ok"] is True
    assert b_res["status"] == "completed"
    assert b_res["url"].endswith("/post/3kdisk")
    assert "warning" in b_res
