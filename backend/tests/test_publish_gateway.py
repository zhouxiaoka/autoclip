"""Unit tests for PublishGateway, Zernio, Bluesky ATProto, and /publish/connectors."""
from __future__ import annotations

import json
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


def _account(account_id: str, platform: str, **fields) -> dict:
    return {
        "id": account_id, "platform": platform, "username": "", "displayName": None,
        "status": "connected", "isActive": True, "needsReconnection": False, **fields,
    }


def _accounts_page(*accounts: dict, next_cursor: str | None = None) -> _FakeResp:
    return _FakeResp(200, {
        "data": list(accounts),
        "pagination": {"nextCursor": next_cursor, "hasMore": next_cursor is not None},
    })


def _upload_responses() -> list[_FakeResp]:
    media_url = "https://cdn.zernio.com/media/clip.mp4"
    return [
        _FakeResp(201, {"id": "upl_1", "uploadUrl": "https://storage.zernio.com/upload/abc", "url": media_url, "expiresIn": 3600}),
        _FakeResp(200, text=""),
        _FakeResp(200, {"id": "upl_1", "url": media_url, "status": "completed"}),
    ]


def _error(status_code: int, code: str, message: str) -> _FakeResp:
    return _FakeResp(status_code, {"error": {"code": code, "message": message, "param": None, "retryable": False}})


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
        _accounts_page(
            _account("acc_yt", "youtube", displayName="YT Chan"),
            _account("acc_tt", "tiktok", username="tt_creator"),
            _account("acc_x", "twitter", username="old_x", status="disconnected"),
        ),
        *_upload_responses(),
        _FakeResp(201, {
            "id": "post_987",
            "status": "scheduled",
            "platforms": [
                {"platform": "youtube", "status": "pending", "platformPostUrl": None, "error": None},
                {"platform": "tiktok", "status": "pending", "platformPostUrl": None, "error": None},
            ],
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
    # Both writes that create something carry their own Idempotency-Key
    upload_key = fake.calls[1]["headers"]["Idempotency-Key"]
    post_key = fake.calls[4]["headers"]["Idempotency-Key"]
    assert upload_key and post_key and upload_key != post_key
    # Verify POST /posts includes privacy fields, TikTok options, and schedule
    complete_call = fake.calls[3]
    assert complete_call["url"] == "https://api.zernio.com/v2/media/uploads/upl_1/complete"
    post_body = fake.calls[4]["json"]
    assert post_body["publishNow"] is False
    assert post_body["scheduledFor"] == sched
    assert post_body["mediaItems"] == [{"type": "video", "url": "https://cdn.zernio.com/media/clip.mp4"}]
    yt_entry = next(p for p in post_body["platforms"] if p["platform"] == "youtube")
    tt_entry = next(p for p in post_body["platforms"] if p["platform"] == "tiktok")
    assert yt_entry["platformOptions"] == {"title": "Launch Demo", "visibility": "private"}
    assert tt_entry["platformOptions"] == {
        "privacyLevel": "SELF_ONLY",
        "allowComment": True,
        "allowDuet": True,
        "allowStitch": True,
        "contentPreviewConfirmed": True,
        "expressConsentGiven": True,
    }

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
    not_found_sess = _RecordingSession([_error(404, "post_not_found", "Post not found.")])
    with pytest.raises(zernio.ZernioError, match="404"):
        up.cancel_record("proj-1", "zernio_post_987", session=not_found_sess)

    # A confirmed delete marks the record cancelled; second retry is idempotent without network
    cancel_sess = _RecordingSession([_FakeResp(200, {"id": "post_987", "deleted": True})])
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
    monkeypatch.setenv("ZERNIO_API_BASE", "http://insecure.example.com/v2")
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
        _accounts_page(_account("acc_x", "twitter", username="xuser")),
        *_upload_responses(),
        _FakeResp(202, {"status": "publishing"}),  # missing id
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
    assert fake.calls[4]["json"]["platforms"][0]["platform"] == "twitter"


@pytest.mark.parametrize("v1_base", [
    "https://zernio.com/api/v1", "https://zernio.com/api/v1/", "https://api.zernio.com/v1", "https://getlate.dev/api/v1", "https://www.zernio.com/api/v1",
])
def test_zernio_saved_v1_address_moves_to_v2(isolated_data_dir: Path, monkeypatch, v1_base: str):
    zernio.config_path().write_text(json.dumps({"api_key": "sk_live_old", "base_url": v1_base}), encoding="utf-8")
    assert zernio.load_config().base_url == zernio.DEFAULT_API_BASE
    monkeypatch.setenv("LATE_API_BASE", v1_base)
    assert zernio.load_config().base_url == zernio.DEFAULT_API_BASE
    monkeypatch.setenv("ZERNIO_API_BASE", "https://proxy.example.com/zernio/")
    assert zernio.load_config().base_url == "https://proxy.example.com/zernio"


def test_zernio_accounts_read_every_page_and_keep_the_oldest_first(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_pages")
    sess = _RecordingSession([
        _accounts_page(_account("65c0", "youtube", displayName="Newer"), _account("65a0", "youtube", displayName="Oldest"), next_cursor="cur_2"),
        _accounts_page(
            _account("65b0", "twitter", username="parked_x", status="parked"),
            _account("65d0", "tiktok", username="gone", status="disconnected", isActive=False),
            _account("65e0", "instagram", username="flagged", needsReconnection=True),
        ),
    ])
    accounts = {acc["account_id"]: acc for acc in zernio.list_accounts(config=cfg, session=sess)}

    assert list(accounts) == ["65a0", "65b0", "65c0", "65d0", "65e0"]
    assert accounts["65a0"]["active"] and accounts["65a0"]["display_name"] == "Oldest"
    assert not accounts["65b0"]["active"] and not accounts["65b0"]["needs_reconnect"]
    assert not accounts["65d0"]["active"] and accounts["65d0"]["needs_reconnect"]
    # needsReconnection is a hint: Zernio still accepts posts for the account while it stays connected
    assert accounts["65e0"]["active"]
    assert "cursor" not in sess.calls[0]["params"]
    assert sess.calls[1]["params"]["cursor"] == "cur_2"
    assert "twitter" in sess.calls[0]["params"]["platforms"].split(",")


def test_zernio_accounts_reject_a_v1_shaped_answer(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_proxy")
    with pytest.raises(zernio.ZernioError, match="v2"):
        zernio.list_accounts(config=cfg, session=_RecordingSession([_FakeResp(200, {"accounts": []})]))


@pytest.mark.parametrize(("sent", "expected"), [
    ("{day} 09:30", "{day}T09:30:00"),
    ("{day}T09:30", "{day}T09:30:00"),
    ("{day}T09:30:15.250000", "{day}T09:30:15"),
    ("{day}T09:30:00Z", "{day}T09:30:00+00:00"),
    ("{day}T09:30:00+0800", "{day}T09:30:00+08:00"),
])
def test_zernio_schedule_is_sent_in_the_format_v2_takes(sent: str, expected: str):
    day = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%d")
    assert zernio._validate_schedule_window(sent.format(day=day), "Asia/Shanghai") == expected.format(day=day)


def test_zernio_post_status_follows_a_publish_to_its_end(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_status")

    def status_of(resp: _FakeResp) -> dict:
        return zernio.get_post_status("post_1", config=cfg, session=_RecordingSession([resp]))

    yt_done = {"platform": "youtube", "status": "published", "platformPostUrl": "https://youtu.be/abc", "error": None}
    tt_failed = {
        "platform": "tiktok", "status": "failed", "platformPostUrl": None,
        "error": {"message": "TikTok refused the video.", "category": "platform", "source": "tiktok"},
    }

    publishing = status_of(_FakeResp(200, {"id": "post_1", "status": "publishing", "platforms": [
        {"platform": "youtube", "status": "uploading", "platformPostUrl": None, "error": None},
    ]}))
    assert (publishing["status"], publishing["final"]) == ("submitted", False)
    assert publishing["results"][0]["status"] == "pending"

    published = status_of(_FakeResp(200, {"id": "post_1", "status": "published", "platforms": [yt_done]}))
    assert (published["status"], published["final"], published["message"]) == ("completed", True, None)
    assert published["results"][0]["url"] == "https://youtu.be/abc"

    partial = status_of(_FakeResp(200, {"id": "post_1", "status": "partial", "platforms": [yt_done, tt_failed]}))
    assert (partial["status"], partial["final"]) == ("partial", True)
    assert [r["success"] for r in partial["results"]] == [True, False]
    assert partial["results"][1]["error"] == "TikTok refused the video."

    failed = status_of(_FakeResp(200, {"id": "post_1", "status": "failed", "platforms": [tt_failed]}))
    assert not failed["ok"] and failed["message"] == "TikTok refused the video."

    missing = status_of(_error(404, "post_not_found", "Post not found."))
    assert missing["status"] == "not_found" and missing["final"]


def _publish_youtube(sess, **kw) -> dict:
    return zernio.publish_clip(
        zernio.ZernioPublishRequest(project_id="p1", clip_id="c1", platforms=["youtube"], **kw),
        config=zernio.ZernioConfig(api_key="sk_live_flow"), session=sess,
    )


@pytest.fixture
def exported_clip(tmp_path: Path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00" * 32)
    monkeypatch.setattr("backend.services.publish_export.load_clip_meta", lambda *a, **k: {"id": "c1", "title": "Clip"})
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda *a, **k: {"ok": True, "path": str(video)})


def test_zernio_instant_publish_record_keeps_syncing_until_published(isolated_data_dir: Path, monkeypatch, exported_clip):
    from backend.services import publish_records

    def post(status: str, leg: str) -> dict:
        return {
            "id": "post_now", "status": status, "scheduledFor": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "platforms": [{"platform": "youtube", "status": leg, "platformPostUrl": None, "error": None}],
        }

    sess = _RecordingSession([
        _accounts_page(_account("acc_yt", "youtube")), *_upload_responses(), _FakeResp(202, post("scheduled", "pending")),
    ])
    assert _publish_youtube(sess)["status"] == "submitted"
    assert sess.calls[4]["json"]["publishNow"] is True

    zernio.save_config("sk_live_flow")
    seen = []
    for answer in (post("scheduled", "pending"), post("publishing", "processing"), post("publishing", "uploading"), post("published", "published")):
        monkeypatch.setattr(zernio.requests, "Session", lambda answer=answer: _RecordingSession([_FakeResp(200, answer)]))
        synced = publish_records.sync_records(project_id="p1")
        assert synced["synced_count"] == 1
        seen.append((synced["records"][0]["status"], synced["records"][0]["results"][0]["status"]))
    assert seen == [("submitted", "pending"), ("submitted", "pending"), ("submitted", "pending"), ("completed", "completed")]


def test_zernio_future_schedule_stays_scheduled(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_status")
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    sess = _RecordingSession([_FakeResp(200, {"id": "post_1", "status": "scheduled", "scheduledFor": later, "platforms": []})])
    assert zernio.get_post_status("post_1", config=cfg, session=sess)["status"] == "scheduled"


def test_zernio_schedule_within_a_minute_can_still_be_cancelled(isolated_data_dir: Path, monkeypatch):
    from backend.services import publish_records

    zernio.save_config("sk_live_status")
    now = datetime.now(UTC)
    due = (now + timedelta(seconds=40)).isoformat()
    zernio._write_record("p1", {
        "request_id": "zernio_post_1", "provider": "zernio", "post_id": "post_1", "platforms": ["youtube"],
        "scheduled_date": due, "status": "scheduled",
    })
    post = {"id": "post_1", "status": "scheduled", "scheduledFor": due, "createdAt": now.isoformat(), "platforms": []}
    monkeypatch.setattr(zernio.requests, "Session", lambda: _RecordingSession([_FakeResp(200, post)]))
    synced = publish_records.sync_records(project_id="p1", record_ids=["zernio_post_1"])
    assert synced["records"][0]["status"] == "scheduled"


def test_zernio_instant_publish_is_not_a_schedule_when_the_local_clock_is_slow(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_status")
    server_now = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
    sess = _RecordingSession([_FakeResp(200, {
        "id": "post_1", "status": "scheduled", "scheduledFor": server_now, "createdAt": server_now, "platforms": [],
    })])
    assert zernio.get_post_status("post_1", config=cfg, session=sess)["status"] == "submitted"


class _FlakySession(_RecordingSession):
    """Loses the answer of the first POST to each path in `flaky`."""

    def __init__(self, responses, flaky: set[str]):
        super().__init__(responses)
        self.flaky = set(flaky)
        self.sent: list[tuple[str, str | None, dict | None]] = []

    def post(self, url, **kw):
        path = url.removeprefix(zernio.DEFAULT_API_BASE)
        self.sent.append((path, kw["headers"].get("Idempotency-Key"), kw.get("json")))
        if path in self.flaky:
            self.flaky.discard(path)
            raise zernio.requests.exceptions.ReadTimeout("answer lost")
        return super().post(url, **kw)


def test_zernio_lost_answers_are_retried_with_the_same_key(isolated_data_dir: Path, exported_clip):
    paths = ["/media/uploads", "/media/uploads/upl_1/complete", "/posts"]
    sess = _FlakySession([
        _accounts_page(_account("acc_yt", "youtube")), *_upload_responses(), _FakeResp(202, {"id": "post_1", "status": "scheduled"}),
    ], flaky=set(paths))
    assert _publish_youtube(sess)["post_id"] == "post_1"
    assert [path for path, _, _ in sess.sent] == [p for p in paths for _ in range(2)]
    assert sess.sent[0] == sess.sent[1] and sess.sent[4] == sess.sent[5]
    assert sess.sent[4][1] and sess.sent[4][1] != sess.sent[0][1]


def _still_running() -> _FakeResp:
    resp = _error(409, "idempotency_conflict", "A request with this Idempotency-Key is still in progress.")
    resp.headers = {"Retry-After": "2"}
    return resp


def test_zernio_retry_waits_for_the_first_request_to_finish(isolated_data_dir: Path, monkeypatch, exported_clip):
    waits: list[float] = []
    monkeypatch.setattr(zernio.time, "sleep", waits.append)
    sess = _FlakySession([
        _accounts_page(_account("acc_yt", "youtube")), *_upload_responses(),
        _still_running(), _still_running(), _FakeResp(202, {"id": "post_1", "status": "scheduled"}),
    ], flaky={"/posts"})
    assert _publish_youtube(sess)["post_id"] == "post_1"
    assert waits == [2.0, 2.0]
    assert len({key for path, key, _ in sess.sent if path == "/posts"}) == 1


@pytest.mark.parametrize(("lookup", "post_id"), [
    (_FakeResp(200, {"data": [{"id": "post_1", "status": "publishing"}]}), "post_1"),
    (_FakeResp(200, {"data": []}), None),
    (_error(503, "temporarily_unavailable", "Try again."), None),
])
def test_zernio_retry_stops_waiting_after_a_limit(isolated_data_dir: Path, monkeypatch, exported_clip, lookup, post_id):
    waits: list[float] = []
    monkeypatch.setattr(zernio.time, "sleep", waits.append)
    sess = _FlakySession([
        _accounts_page(_account("acc_yt", "youtube")), *_upload_responses(), *[_still_running() for _ in range(1 + zernio._IN_FLIGHT_MAX_WAITS)], lookup,
    ], flaky={"/posts"})
    if post_id is None:
        with pytest.raises(zernio.ZernioError, match="尚未确认") as failure:
            _publish_youtube(sess)
        assert failure.value.status_code == 409
    else:
        assert _publish_youtube(sess)["post_id"] == post_id
    assert len(waits) == zernio._IN_FLIGHT_MAX_WAITS
    creates = [(key, body) for path, key, body in sess.sent if path == "/posts"]
    assert {body["externalId"] for _, body in creates} == {key for key, _ in creates}
    assert sess.calls[-1]["params"]["externalId"] == creates[0][0]


class _BrokenAnswers(_RecordingSession):
    """Fails each POST to /posts in turn: an exception is raised, a response is returned."""

    def __init__(self, answers: list, lookup: _FakeResp):
        super().__init__([_accounts_page(_account("acc_yt", "youtube")), *_upload_responses(), lookup])
        self.answers = list(answers)
        self.keys: list[str] = []

    def post(self, url, **kw):
        if not url.endswith("/posts"):
            return super().post(url, **kw)
        self.keys.append(kw["headers"]["Idempotency-Key"])
        assert kw["json"]["externalId"] == self.keys[-1]
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


_LOST = zernio.requests.exceptions


@pytest.mark.parametrize("answers", [
    [_LOST.ReadTimeout("lost"), _LOST.ReadTimeout("lost")],
    [_LOST.ChunkedEncodingError("cut"), _LOST.ConnectionError("reset")],
    [_LOST.ReadTimeout("lost"), _error(503, "temporarily_unavailable", "Try again.")],
    [_error(502, "platform_api_error", "Bad gateway")],
    [_LOST.ReadTimeout("lost"), _error(429, "rate_limited", "Too many requests.")],
    [
        _LOST.ReadTimeout("lost"),
        _error(409, "idempotency_conflict", "Still in progress."),
        _error(429, "rate_limited", "Too many requests."),
    ],
])
def test_zernio_publish_without_a_clear_answer_looks_for_the_post(
    isolated_data_dir: Path, monkeypatch, exported_clip, answers,
):
    monkeypatch.setattr(zernio, "_retry_after_seconds", lambda resp: 0)
    found = _BrokenAnswers(answers, _FakeResp(200, {"data": [{"id": "post_1", "status": "publishing"}]}))
    result = _publish_youtube(found)
    assert (result["post_id"], result["status"]) == ("post_1", "submitted")
    assert found.answers == [] and found.calls[-1]["params"]["externalId"] == found.keys[0]
    assert len(set(found.keys)) == 1

    with pytest.raises(zernio.ZernioError, match="尚未确认"):
        _publish_youtube(_BrokenAnswers(answers, _FakeResp(200, {"data": []})))


def test_zernio_job_shows_why_a_found_post_failed(isolated_data_dir: Path, monkeypatch, exported_clip):
    zernio.save_config("sk_live_flow")
    leg = {
        "platform": "youtube", "status": "failed", "platformPostUrl": None,
        "error": {"message": "YouTube refused the video.", "category": "platform", "source": "youtube"},
    }
    lookup = _FakeResp(200, {"data": [{"id": "post_1", "status": "failed", "platforms": [leg]}]})
    sess = _BrokenAnswers([_LOST.ReadTimeout("lost"), _LOST.ReadTimeout("lost")], lookup)
    monkeypatch.setattr(zernio.requests, "Session", lambda: sess)
    zernio._run_job("job_1", zernio.ZernioPublishRequest(project_id="p1", clip_id="c1", platforms=["youtube"]))
    job = zernio._read_job("job_1")
    assert (job["status"], job["post_id"], job["error"]) == ("failed", "post_1", "YouTube refused the video.")


def test_zernio_clear_refusal_is_not_looked_up(isolated_data_dir: Path, exported_clip):
    sess = _BrokenAnswers([_error(400, "invalid_request", "Video is too long.")], _FakeResp(200, {"data": []}))
    with pytest.raises(zernio.ZernioError, match="Video is too long") as failure:
        _publish_youtube(sess)
    assert "尚未确认" not in str(failure.value)
    assert sess.calls[-1]["method"] == "POST"


def test_zernio_publish_without_an_answer_is_a_zernio_error(isolated_data_dir: Path, exported_clip):
    class _DeadPosts(_RecordingSession):
        def post(self, url, **kw):
            if url.endswith("/posts"):
                raise zernio.requests.exceptions.ReadTimeout("no answer")
            return super().post(url, **kw)

        def get(self, url, **kw):
            if url.endswith("/posts"):
                raise zernio.requests.exceptions.ReadTimeout("no answer")
            return super().get(url, **kw)

    with pytest.raises(zernio.ZernioError, match="no answer"):
        _publish_youtube(_DeadPosts([_accounts_page(_account("acc_yt", "youtube")), *_upload_responses()]))


def test_zernio_schedule_is_normalised_in_the_request(isolated_data_dir: Path, exported_clip):
    day = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%d")
    sess = _RecordingSession([
        _accounts_page(_account("acc_yt", "youtube")), *_upload_responses(), _FakeResp(201, {"id": "post_1", "status": "scheduled"}),
    ])
    assert _publish_youtube(sess, scheduled_date=f"{day} 09:30", timezone="UTC")["status"] == "scheduled"
    assert sess.calls[0]["params"]["excludeHidden"] == "true"
    assert sess.calls[4]["json"]["scheduledFor"] == f"{day}T09:30:00"
    assert sess.calls[4]["json"]["publishNow"] is False


def test_zernio_unconfirmed_upload_never_creates_a_post(isolated_data_dir: Path, exported_clip):
    start, put, _ = _upload_responses()
    sess = _RecordingSession([_accounts_page(_account("acc_yt", "youtube")), start, put, _error(404, "invalid_field_value", "No uploaded file.")])
    with pytest.raises(zernio.ZernioError, match="No uploaded file"):
        _publish_youtube(sess)
    assert not any(call["url"].endswith("/posts") for call in sess.calls)


def test_zernio_accounts_stop_when_the_cursor_repeats(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_loop")
    page = _accounts_page(_account("acc_yt", "youtube"), next_cursor="same")
    with pytest.raises(zernio.ZernioError):
        zernio.list_accounts(config=cfg, session=_RecordingSession([page, page]))


def test_zernio_errors_show_the_v2_message(isolated_data_dir: Path):
    cfg = zernio.save_config("sk_live_errors")
    refused = _RecordingSession([_error(400, "invalid_resource_state", "A published post cannot be deleted.")])
    with pytest.raises(zernio.ZernioError, match="A published post cannot be deleted") as exc_info:
        zernio.cancel_post("post_1", config=cfg, session=refused)
    assert zernio.classify_zernio_error_code(exc_info.value.status_code, str(exc_info.value)) == "validation"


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
        _accounts_page(_account("acc_yt", "youtube", username="@demo")),
        *_upload_responses(),
        _FakeResp(202, {"id": "post_disk_err", "status": "publishing", "platforms": [{"platform": "youtube", "status": "processing"}]}),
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
