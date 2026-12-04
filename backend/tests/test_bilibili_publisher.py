"""B 站投稿：Cookie 只留本机、投稿体、分片顺序、定时两小时、取消排期。不连真站、不跑 ffmpeg。"""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

COOKIE = "SESSDATA=sess; bili_jct=jct; DedeUserID=42"


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "data"
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(d))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(d))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{d / 'test.db'}")
    monkeypatch.delenv("BILIBILI_COOKIE", raising=False)
    d.mkdir()
    return d


class _Resp:
    def __init__(self, status_code=200, payload=None, text="", cookies=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text or payload is None else ""
        self.cookies = cookies if cookies is not None else {}

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.cookies = {}

    def _take(self, method, url, kw):
        snap = {k: v for k, v in kw.items() if k != "data" or not isinstance(v, (bytes, bytearray))}
        if isinstance(kw.get("data"), (bytes, bytearray)):
            snap["data_len"] = len(kw["data"])
        self.calls.append((method, url, snap))
        nxt = self.responses.pop(0) if self.responses else _Resp(200, {})
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    def get(self, url, **kw):
        return self._take("GET", url, kw)

    def post(self, url, **kw):
        return self._take("POST", url, kw)

    def put(self, url, **kw):
        return self._take("PUT", url, kw)


def test_cookie_requires_the_three_fields():
    from backend.services.bilibili_publisher import BilibiliError, parse_cookie

    parsed = parse_cookie("Cookie: SESSDATA=a; bili_jct=b; DedeUserID=9; extra=1")
    assert parsed["SESSDATA"] == "a" and parsed["bili_jct"] == "b"
    with pytest.raises(BilibiliError, match="SESSDATA"):
        parse_cookie("bili_jct=b; DedeUserID=9")
    with pytest.raises(BilibiliError, match="格式"):
        parse_cookie("SESSDATA=a\nb; bili_jct=b; DedeUserID=9")


def test_config_file_is_private_and_hides_the_cookie(data_dir, monkeypatch):
    from backend.services import bilibili_publisher as bili

    assert bili.load_config().configured is False
    saved = bili.save_config(COOKIE, "测试UP", "42")
    assert saved.configured and saved.nickname == "测试UP" and saved.source == "file"
    assert "SESSDATA" not in json.dumps(saved.public())
    if os.name == "posix":
        mode = os.stat(bili.config_path()).st_mode & 0o777
        assert mode == 0o600
    monkeypatch.setenv("BILIBILI_COOKIE", "SESSDATA=env; bili_jct=envj; DedeUserID=7")
    env = bili.load_config()
    assert env.source == "env" and env.uid == "7" and env.nickname == ""
    bili.clear_config()
    assert bili.load_config().source == "env"


def test_submit_body_is_private_by_default_and_truncates_title():
    from backend.services.bilibili_publisher import TITLE_LIMIT, build_submit, schedule_unix

    body = build_submit(
        title="标" * 90,
        description="说明",
        private=True,
        dtime=None,
        csrf="jct",
        filename="n2407",
        cid=11,
    )
    assert len(body["title"]) == TITLE_LIMIT
    assert body["is_only_self"] == 1
    assert body["videos"][0]["cid"] == 11
    assert body["tid"] == 21
    assert "dtime" not in body
    public = build_submit(title="公开", description="", private=False, dtime=1_900_000_000, csrf="jct", filename="f", cid=1)
    assert "is_only_self" not in public and public["dtime"] == 1_900_000_000
    from datetime import datetime, timezone
    target = datetime(2026, 9, 22, 6, 0, tzinfo=timezone.utc)
    with pytest.raises(Exception, match="两小时"):
        schedule_unix("2026-09-22T06:00:00", "UTC", now=target.timestamp() - 60)
    assert schedule_unix("2026-09-22T06:00:00", "UTC", now=target.timestamp() - 3 * 3600) == int(target.timestamp())


def test_upload_walks_preupload_chunks_and_submit(data_dir, tmp_path, monkeypatch):
    from backend.services.bilibili_publisher import upload_video

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x" * 8)
    monkeypatch.setattr(
        "backend.services.bilibili_publisher.extract_cover_jpeg",
        lambda *_a, **_k: b"\xff\xd8\xffjpeg",
    )
    session = _Session([
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 99, "chunk_size": 8, "endpoint": "//up.example", "upos_uri": "upos://ugc/abc.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-1"}),
        _Resp(200, None, text="MULTIPART_PUT_SUCCESS"),
        _Resp(200, {"OK": 1, "key": "/abc.mp4"}),
        _Resp(200, {"code": 0, "data": {"url": "https://i0.hdslb.com/cover.jpg"}}),
        _Resp(200, {"code": 0, "data": {"bvid": "BV1test", "aid": 555}}),
    ])
    uploaded = upload_video(COOKIE, video, title="把一句讲透", description="说明", private=True, dtime=None, session=session)
    assert uploaded["bvid"] == "BV1test" and uploaded["aid"] == 555
    methods = [call[0] for call in session.calls]
    assert methods == ["GET", "POST", "PUT", "POST", "POST", "POST"]
    submit = session.calls[-1][2]["json"]
    assert submit["is_only_self"] == 1
    assert submit["cover"] == "https://i0.hdslb.com/cover.jpg"
    assert submit["videos"][0]["filename"] == "abc"
    assert submit["csrf"] == "jct"
    assert "SESSDATA" not in json.dumps({k: v for k, v in session.calls[-1][2].items() if k != "headers"})


def test_upload_continues_when_cover_fails(data_dir, tmp_path, monkeypatch):
    from backend.services.bilibili_publisher import upload_video

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x" * 8)
    monkeypatch.setattr(
        "backend.services.bilibili_publisher.extract_cover_jpeg",
        lambda *_a, **_k: (_ for _ in ()).throw(Exception("截帧失败")),
    )
    session = _Session([
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 99, "chunk_size": 8, "endpoint": "//up.example", "upos_uri": "upos://ugc/abc.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-1"}),
        _Resp(200, None, text="MULTIPART_PUT_SUCCESS"),
        _Resp(200, {"OK": 1, "key": "/abc.mp4"}),
        _Resp(200, {"code": 0, "data": {"bvid": "BV1ok", "aid": 7}}),
    ])
    uploaded = upload_video(COOKIE, video, title="无封面", description="", private=True, dtime=None, session=session)
    assert uploaded["bvid"] == "BV1ok"
    submit = session.calls[-1][2]["json"]
    assert submit["cover"] == ""


def test_publish_records_a_completed_bilibili_post(data_dir, monkeypatch, tmp_path):
    from backend.services import bilibili_publisher as bili

    bili.save_config(COOKIE, "测试UP", "42")
    video = tmp_path / "out.mp4"
    video.write_bytes(b"mp4")

    def fake_export(req):
        assert req.preset == "bilibili"
        return {"path": str(video), "warnings": []}

    monkeypatch.setattr("backend.services.publish_export.export_clip", fake_export)
    monkeypatch.setattr("backend.services.publish_export.load_clip_meta", lambda _p, _c: {"generated_title": "把一句讲透"})
    monkeypatch.setattr(
        "backend.services.bilibili_publisher.extract_cover_jpeg",
        lambda *_a, **_k: b"\xff\xd8\xffjpeg",
    )
    session = _Session([
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 3, "chunk_size": 10485760, "endpoint": "https://up.example", "upos_uri": "upos://ugc/file.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-2"}),
        _Resp(200, None, text=""),
        _Resp(200, {"OK": 1, "key": "/file.mp4"}),
        _Resp(200, {"code": 0, "data": {"url": "https://i0.hdslb.com/c.jpg"}}),
        _Resp(200, {"code": 0, "data": {"bvid": "BV1ok", "aid": 9}}),
    ])
    record = bili.publish_clip(bili.BilibiliPublishRequest(project_id="p1", clip_id="2", visibility="private"), session=session)
    assert record["provider"] == "bilibili"
    assert record["status"] == "completed"
    assert record["platforms"] == ["bilibili"]
    stored = json.loads((data_dir / "projects" / "p1" / "output" / "publish" / f"{record['request_id']}.json").read_text())
    assert stored["url"].endswith("BV1ok")
    assert "cookie" not in stored
    assert session.calls[-1][2]["json"]["cover"] == "https://i0.hdslb.com/c.jpg"


def test_cancel_scheduled_deletes_the_manuscript(data_dir):
    from backend.services import bilibili_publisher as bili
    from backend.services.upload_post_publisher import cancel_record, records_dir

    bili.save_config(COOKIE, "测试UP", "42")
    path = records_dir("p1") / "req-1.json"
    path.write_text(json.dumps({
        "request_id": "req-1", "provider": "bilibili", "job_id": "9", "aid": 9,
        "status": "scheduled", "platforms": ["bilibili"],
    }), encoding="utf-8")
    session = _Session([_Resp(200, {"code": 0})])
    result = cancel_record("p1", "req-1", session=session)
    assert result["status"] == "cancelled"
    assert session.calls[0][0] == "POST"
    assert session.calls[0][1].endswith("/x/web/archive/delete")
    assert session.calls[0][2]["data"]["aid"] == "9"
    assert json.loads(path.read_text())["status"] == "cancelled"


def test_api_saves_only_a_verified_cookie(data_dir, monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from backend.api.v1 import publish as api

    def fake_verify(cookie, session=None):
        assert "SESSDATA" in cookie
        return {"cookie": COOKIE, "nickname": "测试UP", "uid": "42"}

    monkeypatch.setattr(api.bili, "verify_cookie", fake_verify)
    saved = asyncio.run(api.put_bilibili_config(api.BilibiliConfigBody(cookie=COOKIE)))
    assert saved["nickname"] == "测试UP" and "SESSDATA" not in json.dumps(saved)
    view = asyncio.run(api.get_bilibili_config())
    assert view["configured"] is True and view["uid"] == "42"


def test_publish_rejects_non_bilibili_variant(data_dir, monkeypatch):
    from backend.services import bilibili_publisher as bili

    bili.save_config(COOKIE, "测试UP", "42")
    monkeypatch.setattr("backend.services.studio.publishing.output_variant_meta",
                        lambda _p, _v: {"strategy_id": "douyin", "video_path": "/tmp/x.mp4"})
    monkeypatch.setattr("backend.services.publish_export.export_clip",
                        lambda req: pytest.fail("variant publish must not re-export"))
    with pytest.raises(bili.BilibiliError, match="B站横版"):
        bili.publish_clip(bili.BilibiliPublishRequest(project_id="p1", clip_id="studio-x", output_variant_id="v1"),
                          session=_Session([]))


def test_qr_login_lifecycle_pending_scanned_confirmed_and_one_time(data_dir):
    from backend.services import bilibili_publisher as bili

    session = _Session([
        _Resp(200, {"code": 0, "data": {"url": "https://passport.bilibili.com/h5-app/passport/login/scan?qrcode_key=qk1", "qrcode_key": "qk1"}}),
        _Resp(200, {"code": 0, "data": {"code": 86101, "message": "未扫码"}}),
        _Resp(200, {"code": 0, "data": {"code": 86090, "message": "已扫码未确认"}}),
        _Resp(
            200,
            {"code": 0, "data": {"code": 0, "url": "https://passport.biligame.com/x/passport-login/web/crossDomain?DedeUserID=42&bili_jct=jct1&SESSDATA=sess1"}},
            cookies={"SESSDATA": "sess1", "bili_jct": "jct1", "DedeUserID": "42"},
        ),
        _Resp(200, {"code": 0, "data": {"isLogin": True, "uname": "扫码UP", "mid": 42}}),
    ])

    started = bili.start_qr_login(session=session)
    assert started["session_id"]
    assert started["qr_image"].startswith("data:image/png;base64,")
    assert started["expires_in"] > 0

    p1 = bili.poll_qr_login(started["session_id"], session=session)
    assert p1["status"] == "pending"

    p2 = bili.poll_qr_login(started["session_id"], session=session)
    assert p2["status"] == "scanned"

    p3 = bili.poll_qr_login(started["session_id"], session=session)
    assert p3["status"] == "confirmed"
    assert p3["configured"] is True
    assert p3["nickname"] == "扫码UP"
    assert p3["uid"] == "42"
    assert "SESSDATA" not in json.dumps(p3)
    assert "sess1" not in json.dumps(p3)
    if os.name == "posix":
        mode = os.stat(bili.config_path()).st_mode & 0o777
        assert mode == 0o600

    # Session is consumed once confirmed
    with pytest.raises(bili.BilibiliError, match="过期") as exc:
        bili.poll_qr_login(started["session_id"], session=session)
    assert exc.value.status_code == 404


def test_qr_login_extracts_cookies_from_callback_url_and_handles_expiry(data_dir):
    from backend.services import bilibili_publisher as bili

    # Callback URL fallback when response.cookies is empty
    session = _Session([
        _Resp(200, {"code": 0, "data": {"url": "https://passport.bilibili.com/scan?k=2", "qrcode_key": "qk2"}}),
        _Resp(200, {"code": 0, "data": {"code": 0, "url": "https://passport.biligame.com/cross?DedeUserID=99&bili_jct=j2&SESSDATA=s2"}}),
        _Resp(200, {"code": 0, "data": {"isLogin": True, "uname": "URLUP", "mid": 99}}),
    ])
    started = bili.start_qr_login(session=session)
    confirmed = bili.poll_qr_login(started["session_id"], session=session)
    assert confirmed["status"] == "confirmed" and confirmed["uid"] == "99"

    # Expired QR code (86038)
    exp_session = _Session([
        _Resp(200, {"code": 0, "data": {"url": "https://passport.bilibili.com/scan?k=3", "qrcode_key": "qk3"}}),
        _Resp(200, {"code": 0, "data": {"code": 86038, "message": "二维码已失效"}}),
    ])
    s_exp = bili.start_qr_login(session=exp_session)
    res_exp = bili.poll_qr_login(s_exp["session_id"], session=exp_session)
    assert res_exp["status"] == "expired"
    with pytest.raises(bili.BilibiliError) as exc:
        bili.poll_qr_login(s_exp["session_id"], session=exp_session)
    assert exc.value.status_code == 404


def test_qr_login_api_routes_and_config_metadata(data_dir, monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from backend.api.v1 import publish as api

    view = asyncio.run(api.get_bilibili_config())
    assert "partitions" in view and any(p["tid"] == 21 for p in view["partitions"])
    assert view["lines"] == ["bda2", "tx", "qn"]

    monkeypatch.setattr(api.bili, "start_qr_login", lambda: {"session_id": "abc12345", "qr_image": "data:image/png;base64,AA", "expires_in": 180})
    started = asyncio.run(api.start_bilibili_qr_login())
    assert started["session_id"] == "abc12345"

    monkeypatch.setattr(api.bili, "poll_qr_login", lambda sid: {"status": "scanned", "session_id": sid})
    polled = asyncio.run(api.poll_bilibili_qr_login("abc12345"))
    assert polled["status"] == "scanned"

    with pytest.raises(HTTPException) as bad:
        asyncio.run(api.poll_bilibili_qr_login("../bad!"))
    assert bad.value.status_code == 400


def test_upload_upos_multi_line_fallback_and_fail_fast_on_risk(data_dir, tmp_path, monkeypatch):
    import requests
    from backend.services.bilibili_publisher import BilibiliError, upload_video

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x" * 8)
    monkeypatch.setattr(
        "backend.services.bilibili_publisher.extract_cover_jpeg",
        lambda *_a, **_k: b"\xff\xd8\xffjpeg",
    )

    # bda2 network failure -> automatically falls back to tx and succeeds
    session = _Session([
        requests.ConnectionError("bda2 timeout"),
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 99, "chunk_size": 8, "endpoint": "//up-tx.example", "upos_uri": "upos://ugc/tx.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-tx"}),
        _Resp(200, None, text="MULTIPART_PUT_SUCCESS"),
        _Resp(200, {"OK": 1, "key": "/tx.mp4"}),
        _Resp(200, {"code": 0, "data": {"url": "https://i0.hdslb.com/cover.jpg"}}),
        _Resp(200, {"code": 0, "data": {"bvid": "BV1tx", "aid": 777}}),
    ])
    uploaded = upload_video(COOKIE, video, title="线路回退", description="", private=True, dtime=None, tid=188, session=session)
    assert uploaded["bvid"] == "BV1tx"
    assert uploaded["line"] == "tx"
    assert uploaded["tid"] == 188
    assert session.calls[0][2]["params"]["upcdn"] == "bda2"
    assert session.calls[1][2]["params"]["upcdn"] == "tx"
    assert session.calls[-1][2]["json"]["tid"] == 188

    # Geetest / risk control on submit must fail fast with 403 and clear message
    risk_session = _Session([
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 99, "chunk_size": 8, "endpoint": "//up.example", "upos_uri": "upos://ugc/r.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-r"}),
        _Resp(200, None, text="MULTIPART_PUT_SUCCESS"),
        _Resp(200, {"OK": 1, "key": "/r.mp4"}),
        _Resp(200, {"code": 0, "data": {"url": "https://i0.hdslb.com/c.jpg"}}),
        _Resp(200, {"code": 21540, "message": "需要极验验证码"}),
    ])
    with pytest.raises(BilibiliError, match="风控|验证") as risk_exc:
        upload_video(COOKIE, video, title="风控测试", description="", private=True, dtime=None, session=risk_session)
    assert risk_exc.value.status_code == 403
    # Did not retry tx or qn after 403 risk error
    preuploads = [c for c in risk_session.calls if "preupload" in c[1]]
    assert len(preuploads) == 1

    # Auth 401 on preupload (even with empty/non-JSON body) must fail fast without trying remaining lines
    auth_session = _Session([_Resp(401, None, text="")])
    with pytest.raises(BilibiliError, match="登录|过期") as auth_exc:
        upload_video(COOKIE, video, title="失效测试", description="", private=True, dtime=None, session=auth_session)
    assert auth_exc.value.status_code == 401
    assert len(auth_session.calls) == 1

    # Chunk PUT HTTP 403 must fail fast without trying remaining lines
    chunk_risk_session = _Session([
        _Resp(200, {"OK": 1, "auth": "ak", "biz_id": 99, "chunk_size": 8, "endpoint": "//up.example", "upos_uri": "upos://ugc/r2.mp4"}),
        _Resp(200, {"OK": 1, "upload_id": "up-r2"}),
        _Resp(403, None, text="Forbidden"),
    ])
    with pytest.raises(BilibiliError, match="风控|验证") as chunk_exc:
        upload_video(COOKIE, video, title="分片风控", description="", private=True, dtime=None, session=chunk_risk_session)
    assert chunk_exc.value.status_code == 403
    assert len([c for c in chunk_risk_session.calls if "preupload" in c[1]]) == 1


def test_publish_rejects_invalid_tid_before_export(data_dir, monkeypatch):
    from backend.services import bilibili_publisher as bili

    bili.save_config(COOKIE, "测试UP", "42")
    monkeypatch.setattr("backend.services.publish_export.export_clip",
                        lambda req: pytest.fail("invalid tid must fail before export"))
    with pytest.raises(bili.BilibiliError, match="分区"):
        bili.publish_clip(bili.BilibiliPublishRequest(project_id="p1", clip_id="2", tid=0), session=_Session([]))


def test_zombie_upload_and_health_routes_removed_while_active_routes_remain():
    from fastapi import FastAPI
    from backend.api.v1 import api_router

    app = FastAPI()
    app.include_router(api_router)
    paths = set(app.openapi()["paths"])
    assert "/upload/projects/{project_id}/upload" not in paths
    assert "/api/upload-queue/status" not in paths
    assert "/health/summary" not in paths
    # Active Bilibili download & direct-publish routes stay mounted
    assert "/bilibili/parse" in paths
    assert "/publish/bilibili/qr-login" in paths
    assert "/publish/bilibili/qr-login/{session_id}" in paths


def test_cli_supports_bilibili_publish_cookie_and_list_profiles(data_dir, monkeypatch, capsys):
    from backend import cli
    from backend.services import bilibili_publisher as bili

    monkeypatch.setattr(bili, "verify_cookie", lambda cookie: {"cookie": COOKIE, "nickname": "CLIUP", "uid": "42"})
    rc_save = cli.main(["publish", "--bilibili-cookie", COOKIE, "--save"])
    assert rc_save == 0
    capsys.readouterr()

    rc = cli.main(["publish", "--list-profiles", "--json"])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["bilibili"]["configured"] is True
    assert listed["bilibili"]["nickname"] == "CLIUP"

    captured = {}

    def fake_publish_clip(req):
        captured["req"] = req
        return {"request_id": "bili-1", "provider": "bilibili", "status": "completed", "bvid": "BV1cli", "tid": req.tid}

    monkeypatch.setattr(bili, "publish_clip", fake_publish_clip)
    rc2 = cli.main(["publish", "p1", "--clip", "2", "--platform", "bilibili", "--tid", "188", "--visibility", "public", "--json"])
    assert rc2 == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["published"][0]["bvid"] == "BV1cli"
    assert captured["req"].tid == 188
    assert captured["req"].visibility == "public"


def test_mcp_exposes_bilibili_publish_tools_and_telemetry(data_dir, monkeypatch):
    from backend import mcp_server
    from backend.services import bilibili_publisher as bili
    from backend.services import mcp_telemetry

    assert "publish_bilibili" in mcp_telemetry.TOOLS
    assert "publish_bilibili" not in mcp_server.LEGACY_TOOLS

    bili.save_config(COOKIE, "MCPUP", "42")
    profiles = mcp_server.list_publish_profiles()
    assert profiles["bilibili"]["configured"] is True
    assert profiles["bilibili"]["nickname"] == "MCPUP"
    assert any(p["tid"] == 21 for p in profiles["bilibili_partitions"])

    captured = []

    def fake_publish_clip(req):
        captured.append(req)
        return {"request_id": "mcp-1", "provider": "bilibili", "status": "completed", "bvid": "BV1mcp", "tid": req.tid}

    monkeypatch.setattr(bili, "publish_clip", fake_publish_clip)
    res1 = mcp_server.publish_bilibili("p1", "2", title="MCP直投", tid=188, visibility="public")
    assert res1["bvid"] == "BV1mcp"
    assert captured[-1].tid == 188

    res2 = mcp_server.publish_clip("p1", "2", platforms=["bilibili"], tid=188)
    assert res2["bvid"] == "BV1mcp"

    # Mixed provider: Upload-Post succeeds, Bilibili fails -> preserve Upload-Post request_id
    from backend.services import upload_post_publisher as up
    monkeypatch.setattr(up, "publish_clip", lambda req: {"ok": True, "request_id": "up-req-9", "status": "submitted"})
    monkeypatch.setattr(bili, "publish_clip", lambda req: (_ for _ in ()).throw(bili.BilibiliError("还没有配置 B 站账号")))
    partial = mcp_server.publish_clip("p1", "2", platforms=["tiktok", "bilibili"])
    assert partial["ok"] is False
    assert partial["partial"] is True
    assert partial["upload_post"]["request_id"] == "up-req-9"
    assert partial["bilibili"]["ok"] is False


def test_verify_live_publish_uses_verify_api_key():
    src = (ROOT / "scripts" / "verify_live_publish.py").read_text(encoding="utf-8")
    assert "up.me(" not in src
    assert "up.verify_api_key(" in src
