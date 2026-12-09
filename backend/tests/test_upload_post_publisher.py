"""Upload-Post 发布：配置优先级、表单拼装、错误映射、状态归一化、CLI / MCP / API 注册（不联网、不跑 ffmpeg）"""
import json
import os
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "data"
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(d))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(d))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{d / 'test.db'}")
    for name in ("UPLOAD_POST_API_KEY", "UPLOAD_POST_USER", "UPLOAD_POST_API_BASE"):
        monkeypatch.delenv(name, raising=False)
    d.mkdir()
    return d


class _Resp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _Session:
    """记录请求、按顺序返回预设响应"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _take(self):
        return self.responses.pop(0) if self.responses else _Resp(200, {})

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self._take()

    def post(self, url, **kw):
        # 文件句柄在 with 里会被关掉，先把表单快照下来
        self.calls.append(("POST", url, {k: v for k, v in kw.items() if k != "files"} | {"files": list(kw.get("files", {}).keys())}))
        return self._take()

    def delete(self, url, **kw):
        self.calls.append(("DELETE", url, kw))
        return self._take()


def _fake_clip(data_dir: Path, project_id="p1", clip_id="2", title="高分片段") -> Path:
    from backend.core.path_utils import get_project_directory
    pdir = get_project_directory(project_id)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "metadata" / "clips_metadata.json").write_text(json.dumps([
        {"id": clip_id, "generated_title": title, "start_time": "00:00:01,000", "end_time": "00:00:20,000"}
    ], ensure_ascii=False), encoding="utf-8")
    exports = pdir / "output" / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    out = exports / f"{clip_id}_shorts.mp4"
    out.write_bytes(b"\x00" * 1024)
    return out


# ---------------------------------------------------------------- config ---
def test_config_env_overrides_file(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    assert up.load_config().configured is False and up.load_config().source == "none"

    cfg = up.save_config(api_key="file-key-1234567890", user="file-profile")
    assert cfg.source == "file" and cfg.user == "file-profile" and cfg.masked_key() == "file…7890"
    if os.name != "nt":
        assert (up.config_path().stat().st_mode & 0o777) == 0o600

    monkeypatch.setenv("UPLOAD_POST_API_KEY", "env-key-0987654321")
    cfg = up.load_config()
    assert cfg.source == "env" and cfg.api_key == "env-key-0987654321"
    # 环境变量没给 user 时，沿用文件里的
    assert cfg.user == "file-profile"

    monkeypatch.setenv("UPLOAD_POST_USER", "env-profile")
    assert up.load_config().user == "env-profile"

    up.clear_config()
    monkeypatch.delenv("UPLOAD_POST_API_KEY")
    assert up.load_config().configured is False


def test_save_config_keeps_untouched_fields(data_dir):
    from backend.services import upload_post_publisher as up

    up.save_config(api_key="k1-abcdefghij", user="u1")
    cfg = up.save_config(user="u2")
    assert cfg.api_key == "k1-abcdefghij" and cfg.user == "u2"


def test_requires_key_before_any_call(data_dir):
    from backend.services import upload_post_publisher as up

    with pytest.raises(up.UploadPostError, match="UPLOAD_POST_API_KEY"):
        up.list_profiles()
    with pytest.raises(up.UploadPostError):
        up.get_status("abc")


# ---------------------------------------------------------------- platforms / preset ---
def test_normalize_platforms_and_pick_preset():
    from backend.services import upload_post_publisher as up

    assert up.normalize_platforms(["TikTok", "youtube,instagram", "twitter", "tiktok"]) == ["tiktok", "youtube", "instagram", "x"]
    with pytest.raises(ValueError, match="不支持的平台"):
        up.normalize_platforms(["douyin"])
    with pytest.raises(ValueError):
        up.normalize_platforms([])
    assert up.pick_preset(["tiktok", "linkedin"]) == "shorts"
    assert up.pick_preset(["linkedin", "x"]) == "original"


# ---------------------------------------------------------------- publish ---
def test_publish_clip_builds_multipart_and_writes_record(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    exported = _fake_clip(data_dir)
    calls = {}

    def fake_export(req):
        calls["export"] = req
        return {"ok": True, "path": str(exported), "cached": True, "warnings": ["没找到中文字体，已跳过标题卡"]}

    monkeypatch.setattr("backend.services.publish_export.export_clip", fake_export)
    session = _Session([_Resp(200, {"success": True, "request_id": "srv-req-1", "total_platforms": 2})])
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="default-profile", base_url="https://api.example.test")

    r = up.publish_clip(up.PublishRequest(
        project_id="p1", clip_id="2", platforms=["tiktok", "youtube"], description="desc",
        extra={"privacy_level": "SELF_ONLY", "youtube_notify_subscribers": False, "user": "should-be-ignored"},
    ), config=cfg, session=session)

    # 预设按平台自动选，导出走的是既有 export_clip
    assert calls["export"].preset == "shorts" and calls["export"].clip_id == "2"

    method, url, kw = session.calls[0]
    assert method == "POST" and url == "https://api.example.test/api/upload"
    assert kw["headers"]["Authorization"] == "Apikey k-1234567890"
    assert kw["headers"]["Idempotency-Key"] == kw["data"]["request_id"]
    assert kw["files"] == ["video"]
    form = kw["data"]
    assert form["user"] == "default-profile"                      # extra 里的 user 不能覆盖
    assert form["platform[]"] == ["tiktok", "youtube"]              # 重复字段按 list 传
    assert form["title"] == "高分片段" and form["description"] == "desc"
    assert form["async_upload"] == "true"
    assert form["external_id"] == "autoclip:p1:2"
    assert form["privacy_level"] == "SELF_ONLY" and form["youtube_notify_subscribers"] == "false"
    assert "scheduled_date" not in form

    assert r["ok"] and r["request_id"] == "srv-req-1" and r["preset"] == "shorts" and r["export_warnings"]
    records = up.list_records("p1")
    assert len(records) == 1 and records[0]["request_id"] == "srv-req-1" and records[0]["platforms"] == ["tiktok", "youtube"]


def test_publish_clip_scheduled_and_explicit_user(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    exported = _fake_clip(data_dir, clip_id="3")
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: {"ok": True, "path": str(exported)})
    session = _Session([_Resp(202, {"success": True, "request_id": "r2", "job_id": "job-9"})])
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="")

    r = up.publish_clip(up.PublishRequest(
        project_id="p1", clip_id="3", platforms=["linkedin"], user="brand", preset="original",
        title="自定义标题", scheduled_date="2026-10-01T09:00:00", timezone="Asia/Shanghai",
    ), config=cfg, session=session)
    form = session.calls[0][2]["data"]
    assert form["user"] == "brand" and form["title"] == "自定义标题"
    assert form["scheduled_date"] == "2026-10-01T09:00:00" and form["timezone"] == "Asia/Shanghai"
    assert r["job_id"] == "job-9" and r["status"] == "scheduled"


def test_publish_clip_without_user_fails_before_export(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    _fake_clip(data_dir)
    called = []
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: called.append(req))
    with pytest.raises(up.UploadPostError, match="profile"):
        up.publish_clip(up.PublishRequest("p1", "2", ["tiktok"]), config=up.UploadPostConfig(api_key="k-1234567890"))
    assert not called


def test_publish_clip_maps_http_errors(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    exported = _fake_clip(data_dir)
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: {"ok": True, "path": str(exported)})
    cfg = up.UploadPostConfig(api_key="bad", user="u")

    session = _Session([_Resp(401, {"success": False, "message": "Invalid or expired token"})])
    with pytest.raises(up.UploadPostError) as exc:
        up.publish_clip(up.PublishRequest("p1", "2", ["tiktok"]), config=cfg, session=session)
    assert exc.value.status_code == 401 and "Invalid or expired token" in str(exc.value)

    session = _Session([_Resp(200, {"success": False, "error": "tiktok_privacy_unavailable"})])
    with pytest.raises(up.UploadPostError, match="tiktok_privacy_unavailable"):
        up.publish_clip(up.PublishRequest("p1", "2", ["tiktok"]), config=cfg, session=session)
    for redirect_status in (307, 308):
        session = _Session([_Resp(redirect_status, None, text="")])
        with pytest.raises(up.UploadPostError, match=f"HTTP {redirect_status}") as redir_exc:
            up.publish_clip(up.PublishRequest("p1", "2", ["tiktok"]), config=cfg, session=session)
        assert redir_exc.value.status_code == redirect_status
    assert up.list_records("p1") == []  # 失败不落记录


# ---------------------------------------------------------------- status / profiles ---
def test_get_status_normalizes_results_and_updates_record(data_dir):
    from backend.services import upload_post_publisher as up

    up._write_record("p1", {"request_id": "req-1", "clip_id": "2", "status": "submitted", "submitted_at": "2026-09-21T00:00:00+00:00"})
    session = _Session([_Resp(200, {
        "request_id": "req-1", "status": "completed", "completed": 4, "total": 4,
        "results": [
            {"platform": "tiktok", "success": True, "url": "https://www.tiktok.com/@a/video/1", "fallback_to_inbox": True},
            {"platform": "youtube", "success": False, "error": "quota"},
            {"platform": "instagram", "success": True, "url": "Post uploaded as Private. No public URL available."},
            {"platform": "linkedin", "success": True, "skipped": True, "skip_reason": "profile_platform_not_configured"},
        ],
    })])
    st = up.get_status("req-1", config=up.UploadPostConfig(api_key="k-1234567890"), session=session, project_id="p1")
    assert st["final"] is True and st["ok"] is True and st["completed"] == 4
    by = {r["platform"]: r for r in st["results"]}
    assert by["tiktok"]["url"].startswith("https://www.tiktok.com") and by["tiktok"]["fallback_to_inbox"] is True
    assert by["youtube"]["success"] is False and by["youtube"]["error"] == "quota"
    assert by["linkedin"]["skipped"] is True
    assert by["instagram"]["url"] is None and by["instagram"]["message"].startswith("Post uploaded as Private")
    assert session.calls[0][2]["params"] == {"request_id": "req-1"}
    assert up.list_records("p1")[0]["status"] == "completed"

    session = _Session([_Resp(404, {"status": "not_found"})])
    st = up.get_status("nope", config=up.UploadPostConfig(api_key="k-1234567890"), session=session)
    assert st["status"] == "not_found" and st["final"] is True and st["ok"] is False


def test_list_profiles_marks_connected_platforms(data_dir):
    from backend.services import upload_post_publisher as up

    session = _Session([_Resp(200, {"success": True, "profiles": [
        {"username": "brand", "social_accounts": {"tiktok": {"display_name": "Brand"}, "youtube": ""}},
        {"username": "empty", "social_accounts": {}},
        {"username": "stale", "social_accounts": {
            "instagram": {"display_name": "Old", "reauth_required": True},
            "linkedin": {},
        }},
    ]})])
    profiles = up.list_profiles(up.UploadPostConfig(api_key="k-1234567890"), session=session)
    assert profiles[0]["username"] == "brand" and profiles[0]["connected_platforms"] == ["tiktok"]
    assert profiles[0]["reconnect_platforms"] == []
    assert profiles[1]["connected_platforms"] == []
    assert profiles[2]["connected_platforms"] == [] and profiles[2]["reconnect_platforms"] == ["instagram"]
    assert session.calls[0][1].endswith("/api/uploadposts/users")


def test_platforms_follow_video_enum():
    from backend.services import upload_post_publisher as up

    assert up.PLATFORMS == [
        "tiktok", "instagram", "youtube", "facebook", "linkedin", "x", "threads",
        "pinterest", "bluesky", "discord", "telegram", "google_business",
    ]
    assert up.normalize_platforms(["twitter"]) == ["x"]
    with pytest.raises(ValueError, match="不支持的平台"):
        up.normalize_platforms(["mastodon"])
    with pytest.raises(ValueError, match="不支持的平台"):
        up.normalize_platforms(["wordpress"])


def test_interrupted_job_fails_when_worker_is_gone(data_dir):
    from backend.services import upload_post_publisher as up

    up._remember_job({"job_id": "job-dead", "status": "running", "project_id": "p1", "clip_id": "2"})
    up._jobs.clear()
    job = up.get_publish_job("job-dead", refresh_remote=False)
    assert job["status"] == "failed" and "中断" in job["error"]
    again = up.get_publish_job("job-dead", refresh_remote=False)
    assert again["status"] == "failed"


def test_cancel_scheduled_record(data_dir):
    from backend.services import upload_post_publisher as up

    up._write_record("p1", {
        "request_id": "req-sched",
        "job_id": "job-9",
        "status": "scheduled",
        "title": "明天发",
        "platforms": ["tiktok"],
    })
    session = _Session([_Resp(200, {"success": True})])
    out = up.cancel_record("p1", "req-sched", config=up.UploadPostConfig(api_key="k-1234567890"), session=session)
    assert out["status"] == "cancelled"
    assert session.calls[0][0] == "DELETE"
    assert session.calls[0][1].endswith("/api/uploadposts/schedule/job-9")
    again = up.list_records("p1")[0]
    assert again["status"] == "cancelled"
    with pytest.raises(up.UploadPostError, match="还没发出"):
        up.cancel_record("p1", "req-sched", config=up.UploadPostConfig(api_key="k-1234567890"), session=session)


def test_reddit_is_refused_and_long_youtube_titles_are_capped():
    from backend.services import upload_post_publisher as up

    with pytest.raises(ValueError, match="reddit_unavailable"):
        up.normalize_platforms(["reddit"])
    long_title = "标" * 120
    form = up.build_form(
        up.PublishRequest("p", "1", ["youtube"], title="t"),
        ["youtube"], "main", long_title, "req-1",
    )
    assert form["title"] == long_title
    assert len(form["youtube_title"]) == up.YOUTUBE_TITLE_LIMIT
    short = up.build_form(up.PublishRequest("p", "1", ["tiktok"]), ["tiktok"], "main", "短标题", "req-2")
    assert "youtube_title" not in short


def test_publish_job_is_reloaded_from_disk(data_dir, monkeypatch):
    import time
    from backend.services import upload_post_publisher as up

    monkeypatch.setattr(up, "publish_clip", lambda req: {"ok": True, "request_id": "disk-req", "preset": "shorts"})
    started = up.start_publish(up.PublishRequest("p1", "2", ["tiktok"], user="main"))
    job = None
    for _ in range(50):
        job = up.get_publish_job(started["job_id"], refresh_remote=False)
        if job and job.get("status") == "submitted":
            break
        time.sleep(0.02)
    assert job and job["request_id"] == "disk-req"
    up._jobs.clear()
    again = up.get_publish_job(started["job_id"], refresh_remote=False)
    assert again["status"] == "submitted" and again["request_id"] == "disk-req"


def test_real_http_client_against_local_upload_post(data_dir, monkeypatch):
    """用真实 requests 打一个按文档回包的本地服务，确认 multipart、鉴权头和状态解析。"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from backend.services import upload_post_publisher as up

    exported = _fake_clip(data_dir)
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: {"ok": True, "path": str(exported), "warnings": []})

    class Handler(BaseHTTPRequestHandler):
        def _json(self, code, payload):
            raw = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.startswith("/api/uploadposts/me"):
                return self._json(200, {"success": True, "email": "a@b.c", "plan": "Basic"})
            if self.path.startswith("/api/uploadposts/users"):
                return self._json(200, {"success": True, "profiles": [
                    {"username": "main", "social_accounts": {"tiktok": {"display_name": "Brand"}, "youtube": ""}},
                ]})
            if self.path.startswith("/api/uploadposts/status"):
                return self._json(200, {
                    "request_id": "server-req", "status": "completed", "completed": 1, "total": 1,
                    "results": [{"platform": "tiktok", "success": True, "post_url": "https://www.tiktok.com/@a/video/1"}],
                })
            return self._json(404, {"message": self.path})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            Handler.body = body
            Handler.auth = self.headers.get("Authorization")
            Handler.idem = self.headers.get("Idempotency-Key")
            self._json(200, {"success": True, "request_id": "server-req"})

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="main", base_url=base)
    try:
        assert up.verify_api_key(cfg)["email"] == "a@b.c"
        assert up.list_profiles(cfg)[0]["connected_platforms"] == ["tiktok"]
        published = up.publish_clip(up.PublishRequest("p1", "2", ["tiktok", "youtube"]), config=cfg)
        assert published["request_id"] == "server-req"
        assert Handler.auth == "Apikey k-1234567890"
        assert Handler.idem
        assert Handler.body.count(b'name="platform[]"') == 2
        assert b"tiktok" in Handler.body and b"youtube" in Handler.body
        status = up.get_status("server-req", config=cfg, project_id="p1")
        assert status["final"] is True
        assert status["results"][0]["url"] == "https://www.tiktok.com/@a/video/1"
    finally:
        server.shutdown()


@pytest.mark.skipif(os.environ.get('AUTOCLIP_LIVE_NETWORK_TESTS') != '1',
                    reason='External Upload-Post smoke is opt-in; offline source gate uses loopback fixtures')
def test_live_upload_post_rejects_unknown_key():
    import requests
    from backend.services import upload_post_publisher as up

    try:
        up.verify_api_key(up.UploadPostConfig(api_key="invalid-key-for-probe", base_url="https://api.upload-post.com"))
    except up.UploadPostError as exc:
        assert exc.status_code == 401
        assert "Invalid API key" in str(exc)
        return
    except requests.RequestException as exc:
        pytest.skip(f"Upload-Post 连不上: {exc}")
    raise AssertionError("线上接口接受了无效 key")


def test_verify_api_key(data_dir):
    from backend.services import upload_post_publisher as up

    session = _Session([_Resp(200, {"success": True, "email": "a@b.c", "plan": "Basic"})])
    assert up.verify_api_key(up.UploadPostConfig(api_key="k-1234567890"), session=session) == {"ok": True, "email": "a@b.c", "plan": "Basic"}
    session = _Session([_Resp(401, None, text="Unauthorized")])
    with pytest.raises(up.UploadPostError, match="401"):
        up.verify_api_key(up.UploadPostConfig(api_key="k-1234567890"), session=session)


# ---------------------------------------------------------------- cli / mcp / api ---
def test_cli_parser_publish():
    from backend.cli import build_parser

    a = build_parser().parse_args(["publish", "pid", "--clip", "2", "--platform", "tiktok", "--platform", "youtube",
                                   "--extra", "privacy_level=SELF_ONLY", "--wait", "--json"])
    assert a.cmd == "publish" and a.clip == ["2"] and a.platform == ["tiktok", "youtube"] and a.wait and a.json
    assert a.extra == ["privacy_level=SELF_ONLY"] and a.preset is None
    a = build_parser().parse_args(["publish", "--list-profiles"])
    assert a.project_id is None and a.list_profiles is True
    a = build_parser().parse_args(["publish", "--status", "req-1"])
    assert a.status == "req-1"


def test_cli_publish_status_wait_respects_short_polling_timeout(data_dir, capsys, monkeypatch):
    from types import SimpleNamespace

    from backend.cli import main
    from backend.services import upload_post_publisher as up

    elapsed = 0.0
    status_checks = []

    def get_status(request_id, *, timeout_sec, **kwargs):
        status_checks.append((request_id, timeout_sec))
        return {"request_id": request_id, "status": "processing", "final": False}

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds
        assert elapsed <= 2, "status polling slept past the requested deadline"

    monkeypatch.setattr(up, "get_status", get_status)
    monkeypatch.setattr(up, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))

    assert main(["publish", "--status", "req-1", "--wait", "--timeout", "2", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "processing"
    assert status_checks == [("req-1", 2)]
    assert elapsed == 2


def test_publish_wait_keeps_last_processing_status_when_final_poll_times_out(data_dir, monkeypatch):
    from types import SimpleNamespace

    import requests

    from backend.services import upload_post_publisher as up

    elapsed = 0.0
    timeouts = []
    processing = {"request_id": "req-1", "status": "processing", "final": False}

    def get_status(request_id, *, timeout_sec, **kwargs):
        timeouts.append(timeout_sec)
        if len(timeouts) == 1:
            return processing
        raise requests.ReadTimeout

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    monkeypatch.setattr(up, "get_status", get_status)
    monkeypatch.setattr(up, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))

    assert up.wait_for_status("req-1", timeout_sec=4, poll_sec=3) == processing
    assert timeouts == [4, 1]


@pytest.mark.parametrize(
    ("transport_error", "expected_error"),
    [(requests.ReadTimeout, "查询发布状态超时"), (requests.ConnectionError, "ConnectionError")],
)
def test_cli_publish_wait_keeps_receipts_after_poll_error(data_dir, capsys, monkeypatch, transport_error, expected_error):
    from backend.cli import main
    from backend.services import upload_post_publisher as up

    up.save_config(api_key="mock-key-1234567890", user="u")
    polled = []
    transport_detail = "transport reset by mock peer at a private endpoint"

    def publish_clip(req, **kwargs):
        return {"ok": True, "clip_id": req.clip_id, "request_id": f"req-{req.clip_id}", "status": "submitted"}

    def get(_session, _url, *, params, **kwargs):
        request_id = params["request_id"]
        polled.append(request_id)
        if request_id == "req-1":
            raise transport_error(transport_detail)
        return _Resp(payload={"status": "completed", "results": []})

    monkeypatch.setattr(up, "publish_clip", publish_clip)
    monkeypatch.setattr(requests.Session, "get", get)

    assert main(["publish", "p1", "--clip", "1", "--clip", "2", "--platform", "tiktok",
                 "--wait", "--timeout", "2", "--json"]) == 1
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    first, second = output["published"]
    assert polled == ["req-1", "req-2"]
    assert output["ok"] is False
    assert (first["request_id"], first["status"], first["ok"]) == ("req-1", "submitted", False)
    assert expected_error in first["error"]
    assert transport_detail not in captured.out and transport_detail not in captured.err
    assert (second["request_id"], second["status"], second["ok"]) == ("req-2", "completed", True)


def test_cli_publish_refuses_bulk_without_yes(data_dir, capsys):
    from backend.cli import main
    from backend.core.path_utils import get_project_directory
    from backend.services import upload_post_publisher as up

    up.save_config(api_key="k-1234567890", user="u")
    pdir = get_project_directory("p1")
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    (pdir / "metadata" / "clips_metadata.json").write_text(json.dumps([
        {"id": "1", "generated_title": "a", "final_score": 1}, {"id": "2", "generated_title": "b", "final_score": 2}]), encoding="utf-8")
    (pdir / "project.json").write_text("{}", encoding="utf-8")
    rc = main(["publish", "p1", "--platform", "tiktok"])
    assert rc == 2 and "--yes" in capsys.readouterr().err


def test_mcp_registers_publish_tools(data_dir):
    pytest.importorskip("mcp")
    import asyncio

    from backend import mcp_server

    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"publish_clip", "get_publish_status", "list_publish_profiles"} <= names
    r = mcp_server.list_publish_profiles()
    assert r["configured"] is False and "hint" in r
    r = mcp_server.publish_clip("p1", "2", ["tiktok"])
    assert r["ok"] is False and "UPLOAD_POST_API_KEY" in r["error"]


def test_api_config_roundtrip_and_publish_validation(data_dir, monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from backend.api.v1 import publish as api
    from backend.services import upload_post_publisher as up

    cfg = asyncio.run(api.get_upload_post_config())
    assert cfg["configured"] is False and "tiktok" in cfg["platforms"]

    monkeypatch.setattr(up, "verify_api_key", lambda config=None, session=None: {"ok": True, "email": "a@b.c", "plan": "Basic"})
    r = asyncio.run(api.put_upload_post_config(api.UploadPostConfigBody(api_key="k-1234567890", user="brand")))
    assert r["configured"] and r["user"] == "brand" and r["account"]["email"] == "a@b.c" and r["api_key_masked"] == "k-12…7890"

    def bad_verify(config=None, session=None):
        raise up.UploadPostError("校验 API Key失败（HTTP 401）: Invalid", 401)
    monkeypatch.setattr(up, "verify_api_key", bad_verify)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.put_upload_post_config(api.UploadPostConfigBody(api_key="wrong")))
    assert exc.value.status_code == 401
    assert up.load_config().api_key == "k-1234567890"  # 坏 key 不覆盖好 key

    _fake_clip(data_dir)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.start_upload_post_publish("p1", "2", api.PublishBody(platforms=["douyin"])))
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.start_upload_post_publish("p1", "404", api.PublishBody(platforms=["tiktok"])))
    assert exc.value.status_code == 404

    started = []
    monkeypatch.setattr(up, "start_publish", lambda req: started.append(req) or {"ok": True, "job_id": "j1", "status": "queued"})
    r = asyncio.run(api.start_upload_post_publish("p1", "2", api.PublishBody(platforms=["TikTok", "youtube"], extra={"privacyStatus": "unlisted"})))
    assert r["job_id"] == "j1" and started[0].platforms == ["tiktok", "youtube"] and started[0].extra == {"privacyStatus": "unlisted"}

    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.get_upload_post_job("missing"))
    assert exc.value.status_code == 404


def test_api_router_is_mounted():
    from backend.api.v1 import api_router

    def walk(router):
        for r in router.routes:
            if getattr(r, "path", None):
                yield r.path
            sub = getattr(r, "router", None) or getattr(r, "original_router", None)
            if sub is not None:
                yield from walk(sub)

    paths = set(walk(api_router))
    assert "/publish/upload-post/config" in paths
    assert "/publish/upload-post/{project_id}/clips/{clip_id}" in paths
    assert "/publish/upload-post/jobs/{job_id}" in paths
    assert "/publish/bilibili/config" in paths
    assert "/publish/bilibili/{project_id}/clips/{clip_id}" in paths
    assert "/publish/bilibili/jobs/{job_id}" in paths


# --------------------------------------------------------- output variants ---
def _variant_meta(path, strategy_id, title="Auto version"):
    return {"id": "studio-" + "a" * 32, "title": title, "generated_title": title, "source_type": "studio",
            "studio_job_id": "a" * 32, "revision": 1, "video_path": str(path), "warnings": [],
            "output_variant_id": "v1", "strategy_id": strategy_id, "branding": {"outro_enabled": True}}


def test_publish_variant_uses_completed_file_without_reexport(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    video = _fake_clip(data_dir)
    monkeypatch.setattr("backend.services.studio.publishing.output_variant_meta",
                        lambda _p, _v: _variant_meta(video, "tiktok"))
    monkeypatch.setattr("backend.services.publish_export.export_clip",
                        lambda req: pytest.fail("variant publish must not re-export"))
    session = _Session([_Resp(200, {"success": True, "request_id": "v-req"})])
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="me", base_url="https://api.example.test")

    r = up.publish_clip(up.PublishRequest("p1", "studio-" + "a" * 32, ["tiktok", "instagram"], output_variant_id="v1"),
                        config=cfg, session=session)
    assert r["output_variant_id"] == "v1" and r["strategy_id"] == "tiktok" and r["preset"] == "tiktok"
    assert r["path"] == str(video)
    record = up.list_records("p1")[0]
    assert record["output_variant_id"] == "v1" and record["strategy_id"] == "tiktok"


def test_an_english_platform_version_is_never_posted_with_a_chinese_title(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    video = _fake_clip(data_dir)
    monkeypatch.setattr("backend.services.studio.publishing.output_variant_meta",
                        lambda _p, _v: _variant_meta(video, "tiktok", title="自动版本"))
    session = _Session([])
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="me", base_url="https://api.example.test")
    with pytest.raises(up.UploadPostError, match="英文"):
        up.publish_clip(up.PublishRequest("p1", "studio-" + "a" * 32, ["tiktok"], output_variant_id="v1"),
                        config=cfg, session=session)
    assert not session.calls


def test_publish_landscape_variant_refuses_vertical_only_targets(data_dir, monkeypatch):
    from backend.services import upload_post_publisher as up

    video = _fake_clip(data_dir)
    monkeypatch.setattr("backend.services.studio.publishing.output_variant_meta",
                        lambda _p, _v: _variant_meta(video, "youtube_long"))
    session = _Session([])
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="me", base_url="https://api.example.test")
    with pytest.raises(up.UploadPostError, match="竖版"):
        up.publish_clip(up.PublishRequest("p1", "studio-" + "a" * 32, ["youtube", "tiktok"], output_variant_id="v1"),
                        config=cfg, session=session)
    assert not session.calls


def test_output_variant_meta_requires_completed_variant(data_dir):
    from backend.services.studio import publishing, store

    _fake_clip(data_dir)
    store.write("p1", {"jobs": [], "drafts": [], "output_variants": [
        {"id": "v1", "strategy_id": "douyin", "status": "rendering", "render_job_id": "b" * 32},
    ]})
    with pytest.raises(FileNotFoundError):
        publishing.output_variant_meta("p1", "v1")
    with pytest.raises(FileNotFoundError):
        publishing.output_variant_meta("p1", "missing")


def test_publish_clip_uses_independent_write_timeout_for_slow_upload(data_dir, monkeypatch):
    """Regression for #977 / PYTHON-FASTAPI-37: slow video upload exceeding connect timeout must succeed."""
    import socket
    import threading
    import time
    import httpx
    from backend.services import upload_post_publisher as up

    # Verify default production timeout contract: independent connect/write/read/pool budgets.
    default_timeout = up._upload_timeout()
    assert isinstance(default_timeout, httpx.Timeout)
    assert default_timeout.connect == 30.0
    assert default_timeout.write == 900.0
    assert default_timeout.read == 900.0
    assert default_timeout.pool == 30.0

    # Create a 4 MiB video so the kernel TCP send buffer fills and blocks write() when server reads slowly.
    exported = _fake_clip(data_dir, clip_id="slow1")
    exported.write_bytes(b"\x55" * (4 * 1024 * 1024))
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: {"ok": True, "path": str(exported)})

    # Clear proxy env vars so loopback 127.0.0.1 traffic never routes through a developer proxy.
    for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(proxy_var, raising=False)
    # Shrink connect timeout to 0.2s while keeping write/read timeout generous (10s).
    monkeypatch.setattr(up, "UPLOAD_CONNECT_TIMEOUT", 0.2)
    monkeypatch.setattr(up, "UPLOAD_WRITE_TIMEOUT", 10.0)
    monkeypatch.setattr(up, "UPLOAD_READ_TIMEOUT", 10.0)
    monkeypatch.setattr(up, "UPLOAD_POOL_TIMEOUT", 5.0)

    received: dict[str, object] = {}
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(1)

    def _slow_receiver() -> None:
        conn, _ = srv.accept()
        try:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
            conn.settimeout(10.0)
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            head, rest = buf.split(b"\r\n\r\n", 1)
            cl = 0
            for line in head.decode("latin-1").split("\r\n"):
                if line.lower().startswith("content-length:"):
                    cl = int(line.split(":", 1)[1].strip())
            # Sleep longer than connect_timeout (0.2s) before draining body to simulate slow uplink.
            time.sleep(0.45)
            total = len(rest)
            sample = rest[:4096]
            while total < cl:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                total += len(chunk)
                if len(sample) < 4096:
                    sample += chunk[: 4096 - len(sample)]
            received["head"] = head.decode("latin-1")
            received["body_bytes"] = total
            received["sample"] = sample
            payload = json.dumps({"success": True, "request_id": "slow-upload-ok"}).encode("utf-8")
            resp = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + payload
            )
            conn.sendall(resp)
        finally:
            conn.close()
            srv.close()

    t = threading.Thread(target=_slow_receiver, daemon=True)
    t.start()

    cfg = up.UploadPostConfig(api_key="k-1234567890", user="me", base_url=f"http://127.0.0.1:{port}")
    res = up.publish_clip(up.PublishRequest("p1", "slow1", ["tiktok", "youtube"]), config=cfg)
    t.join(timeout=5.0)

    assert res["ok"] is True
    assert res["request_id"] == "slow-upload-ok"
    assert received["body_bytes"] >= 4 * 1024 * 1024
    assert b'name="platform[]"' in received["sample"]
    assert b'filename="slow1_shorts.mp4"' in received["sample"]


def test_publish_clip_wraps_httpx_transport_errors(data_dir, monkeypatch):
    """httpx timeout and transport failures surface as UploadPostError with original cause."""
    import httpx
    from backend.services import upload_post_publisher as up

    exported = _fake_clip(data_dir, clip_id="err1")
    monkeypatch.setattr("backend.services.publish_export.export_clip", lambda req: {"ok": True, "path": str(exported)})
    cfg = up.UploadPostConfig(api_key="k-1234567890", user="me", base_url="https://api.example.test")

    class _TimeoutClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **kw):
            raise httpx.WriteTimeout("write timed out")

    monkeypatch.setattr(up.httpx, "Client", _TimeoutClient)
    with pytest.raises(up.UploadPostError, match="上传成片超时") as exc_info:
        up.publish_clip(up.PublishRequest("p1", "err1", ["tiktok"]), config=cfg)
    assert isinstance(exc_info.value.__cause__, httpx.WriteTimeout)

    class _ReadTimeoutClient(_TimeoutClient):
        def post(self, *a, **kw):
            raise httpx.ReadTimeout("read timed out")

    monkeypatch.setattr(up.httpx, "Client", _ReadTimeoutClient)
    with pytest.raises(up.UploadPostError, match="可能已提交") as exc_read:
        up.publish_clip(up.PublishRequest("p1", "err1", ["tiktok"]), config=cfg)
    assert isinstance(exc_read.value.__cause__, httpx.ReadTimeout)

    class _ConnErrClient(_TimeoutClient):
        def post(self, *a, **kw):
            raise httpx.ConnectError("network down")

    monkeypatch.setattr(up.httpx, "Client", _ConnErrClient)
    with pytest.raises(up.UploadPostError, match="ConnectError") as exc_info2:
        up.publish_clip(up.PublishRequest("p1", "err1", ["tiktok"]), config=cfg)
    assert isinstance(exc_info2.value.__cause__, httpx.ConnectError)
