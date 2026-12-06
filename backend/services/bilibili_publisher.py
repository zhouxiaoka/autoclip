"""
把成片投稿到 B 站。配置方式和 Upload-Post 一样：密钥只留在本机，发布页直接选。

上传步骤对齐公开的创作中心流程（preupload → upos 分片 → web/add/v3）。
仅自己可见用 is_only_self，定时用 dtime（须晚于现在两小时）。
抖音 / 小红书 / 快手没有这条投稿接口，不在这里假装能发。
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import threading
import time
import urllib.parse
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

CONFIG_FILENAME = "bilibili.json"
REQUIRED_COOKIE_FIELDS = ("SESSDATA", "bili_jct", "DedeUserID")
TITLE_LIMIT = 80
DEFAULT_TID = 21  # 生活 · 日常
SCHEDULE_LEAD_SEC = 2 * 60 * 60
UPOS_LINES: tuple[str, ...] = ("bda2", "tx", "qn")
PARTITIONS: tuple[dict[str, Any], ...] = (
    {"tid": 21, "name": "生活 · 日常"},
    {"tid": 188, "name": "科技 · 数码"},
    {"tid": 201, "name": "知识 · 科学科普"},
    {"tid": 207, "name": "知识 · 财经商业"},
    {"tid": 17, "name": "游戏 · 单机游戏"},
    {"tid": 171, "name": "游戏 · 电子竞技"},
    {"tid": 181, "name": "影视 · 影视杂谈"},
    {"tid": 5, "name": "娱乐"},
    {"tid": 3, "name": "音乐"},
    {"tid": 160, "name": "生活 · 综合"},
)
QR_GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
QR_SESSION_TTL_SEC = 240
_QR_MAX_SESSIONS = 32
_AUTH_CODES = frozenset({-101, -111, -102})
_RISK_CODES = frozenset({21540, 21541, 21542, -352, -412})
_RISK_KEYWORDS = ("验证码", "极验", "风控", "安全验证", "geetest", "captcha", "操作频繁", "请求过于频繁")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_qr_sessions: dict[str, dict[str, Any]] = {}
_qr_lock = threading.Lock()


class BilibiliError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class BilibiliConfig:
    cookie: str = ""
    nickname: str = ""
    uid: str = ""
    source: str = "none"  # env / file / none

    @property
    def configured(self) -> bool:
        return bool(self.cookie)

    def public(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "source": self.source,
            "nickname": self.nickname,
            "uid": self.uid,
        }


@dataclass
class BilibiliPublishRequest:
    project_id: str
    clip_id: str
    output_variant_id: str | None = None
    title: str | None = None
    description: str | None = None
    subtitles: bool = True
    title_card: bool = True
    scheduled_date: str | None = None
    timezone: str | None = None
    visibility: str = "private"
    tid: int = DEFAULT_TID


def config_path() -> Path:
    from backend.core.path_utils import get_data_directory
    return get_data_directory() / CONFIG_FILENAME


def parse_cookie(raw: str) -> dict[str, str]:
    """从请求头里的 Cookie 串取出投稿必需的三项。不接受换行，避免写进请求头。"""
    text = (raw or "").strip()
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    parsed: dict[str, str] = {}
    for part in text.split(";"):
        piece = part.strip()
        if not piece or "=" not in piece:
            continue
        key, value = piece.split("=", 1)
        key, value = key.strip(), value.strip()
        if not key or any(ch in key or ch in value for ch in "\r\n"):
            raise BilibiliError("Cookie 格式不正确")
        parsed[key] = value
    missing = [name for name in REQUIRED_COOKIE_FIELDS if not parsed.get(name)]
    if missing:
        raise BilibiliError("Cookie 缺少 " + "、".join(missing))
    return parsed


def cookie_header(parsed: dict[str, str]) -> str:
    return "; ".join(f"{key}={value}" for key, value in parsed.items())


def load_config() -> BilibiliConfig:
    """环境变量 BILIBILI_COOKIE 优先于数据目录里的 bilibili.json。"""
    env_cookie = (os.getenv("BILIBILI_COOKIE") or "").strip()
    path = config_path()
    file_cookie, nickname, uid = "", "", ""
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                file_cookie = str(data.get("cookie") or "").strip()
                nickname = str(data.get("nickname") or "").strip()
                uid = str(data.get("uid") or "").strip()
        except (OSError, ValueError) as exc:
            logger.warning("读取 %s 失败: %s", path, exc)
    if env_cookie:
        try:
            parsed = parse_cookie(env_cookie)
        except BilibiliError:
            logger.warning("环境变量 BILIBILI_COOKIE 缺少投稿所需字段")
            return BilibiliConfig(source="none")
        env_uid = parsed.get("DedeUserID", "")
        env_nickname = nickname if (uid and env_uid and uid == env_uid) else ""
        return BilibiliConfig(cookie=cookie_header(parsed), nickname=env_nickname, uid=env_uid, source="env")
    if file_cookie:
        return BilibiliConfig(cookie=file_cookie, nickname=nickname, uid=uid, source="file")
    return BilibiliConfig(source="none")


def save_config(cookie: str, nickname: str, uid: str) -> BilibiliConfig:
    """写入 bilibili.json，权限 0600。cookie 必须已经是校验过的请求头串。"""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "cookie": cookie,
        "nickname": nickname,
        "uid": uid,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return load_config()


def clear_config() -> None:
    with _qr_lock:
        _qr_sessions.clear()
    path = config_path()
    if path.exists():
        path.unlink()


def _headers(cookie: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": "https://member.bilibili.com/",
    }
    if extra:
        headers.update(extra)
    return headers


def normalize_tid(tid: int | str | None) -> int:
    """校验 B 站分区编号。空值回退到默认生活分区。"""
    if tid is None or tid == "":
        return DEFAULT_TID
    try:
        value = int(tid)
    except (TypeError, ValueError) as exc:
        raise BilibiliError(f"无效的 B 站分区编号: {tid}", 400) from exc
    if value <= 0 or value > 99999:
        raise BilibiliError(f"无效的 B 站分区编号: {tid}", 400)
    return value


def resolve_upos_lines(lines: Sequence[str] | None = None) -> tuple[str, ...]:
    """返回本次投稿依次尝试的 UPOS CDN 线路列表。"""
    candidates: list[str] = []
    if lines:
        raw_items = list(lines)
    else:
        env_line = (os.getenv("BILIBILI_UPCDN") or "").strip().lower()
        raw_items = ([env_line] if env_line else []) + list(UPOS_LINES)
    for item in raw_items:
        line = str(item or "").strip().lower()
        if line and line not in candidates:
            candidates.append(line)
    return tuple(candidates) or UPOS_LINES


def _api_error(code: Any, message: Any, what: str) -> BilibiliError:
    """把 B 站接口错误码映射成可读提示，明确识别登录过期与极验/风控拦截。"""
    msg = str(message or "").strip()
    lower = msg.lower()
    if code in _AUTH_CODES or "未登录" in msg or "csrf" in lower:
        return BilibiliError("B 站登录状态已过期，请重新扫码登录或更新 Cookie。", 401)
    if code in _RISK_CODES or any(keyword in lower for keyword in _RISK_KEYWORDS):
        detail = f"（{msg}）" if msg else ""
        return BilibiliError(
            f"B 站触发了安全验证（极验滑块/风控限制）{detail}。"
            "请先在本机浏览器打开 B 站创作中心（member.bilibili.com）完成验证，或稍后重试、重新扫码登录。",
            403,
        )
    if code == 21070 or ("重复" in msg and "稿件" in msg):
        return BilibiliError(f"{what}失败：B 站提示稿件标题或内容重复，请修改标题后重试。", 400)
    if code == 21015:
        return BilibiliError("B 站定时发布时间无效，请确保晚于当前时间至少两小时。", 400)
    return BilibiliError(msg or f"{what}失败")


def _json_body(resp: requests.Response, what: str) -> dict[str, Any]:
    if resp.status_code == 412:
        raise BilibiliError(
            "B 站触发了请求风控（HTTP 412）。请先在浏览器打开 member.bilibili.com，或更换网络/稍后重试。",
            403,
        )
    if resp.status_code == 429:
        raise BilibiliError("B 站请求过于频繁（HTTP 429），请稍后再试。", 429)
    try:
        data = resp.json()
    except ValueError as exc:
        if resp.status_code == 401:
            raise BilibiliError("B 站登录状态已过期，请重新扫码登录或更新 Cookie。", 401) from exc
        if resp.status_code == 403:
            raise _api_error(-352, f"HTTP {resp.status_code}", what) from exc
        raise BilibiliError(f"{what}失败（HTTP {resp.status_code}）") from exc
    if not isinstance(data, dict):
        if resp.status_code == 401:
            raise BilibiliError("B 站登录状态已过期，请重新扫码登录或更新 Cookie。", 401)
        if resp.status_code == 403:
            raise _api_error(-352, f"HTTP {resp.status_code}", what)
        raise BilibiliError(f"{what}失败")
    if resp.status_code >= 400:
        if resp.status_code == 401:
            raise BilibiliError(str(data.get("message") or "B 站登录状态已过期，请重新扫码登录或更新 Cookie。"), 401)
        if resp.status_code == 403:
            raise _api_error(-352, data.get("message") or f"HTTP {resp.status_code}", what)
        raise BilibiliError(str(data.get("message") or f"{what}失败（HTTP {resp.status_code}）"))
    return data


def _prune_qr_sessions(now: float) -> None:
    expired = [sid for sid, item in _qr_sessions.items() if now - item["created_at"] > QR_SESSION_TTL_SEC]
    for sid in expired:
        _qr_sessions.pop(sid, None)
    if len(_qr_sessions) >= _QR_MAX_SESSIONS:
        oldest = sorted(_qr_sessions.items(), key=lambda pair: pair[1]["created_at"])
        for sid, _ in oldest[: len(_qr_sessions) - _QR_MAX_SESSIONS + 1]:
            _qr_sessions.pop(sid, None)


def make_qr_data_url(qr_url: str) -> str:
    """把登录链接编码为本地 PNG data URL，不依赖任何第三方二维码服务。"""
    import qrcode

    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(qr_url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def start_qr_login(session: requests.Session | None = None) -> dict[str, Any]:
    """向 B 站申请 Web 扫码登录二维码，会话保存在本机内存中。"""
    http = session or requests.Session()
    try:
        resp = http.get(
            QR_GENERATE_URL,
            headers={"User-Agent": UA, "Referer": "https://passport.bilibili.com/login"},
            timeout=15,
        )
    except requests.RequestException as exc:
        raise BilibiliError(f"获取 B 站登录二维码失败（{type(exc).__name__}）") from exc
    data = _json_body(resp, "获取登录二维码")
    if data.get("code") != 0:
        raise _api_error(data.get("code"), data.get("message"), "获取登录二维码")
    info = data.get("data") if isinstance(data.get("data"), dict) else {}
    qr_url = str(info.get("url") or "").strip()
    qrcode_key = str(info.get("qrcode_key") or "").strip()
    if not qr_url or not qrcode_key:
        raise BilibiliError("获取登录二维码失败：B 站未返回有效二维码数据")
    qr_image = make_qr_data_url(qr_url)
    session_id = uuid.uuid4().hex
    now = time.monotonic()
    with _qr_lock:
        _prune_qr_sessions(now)
        _qr_sessions[session_id] = {"qrcode_key": qrcode_key, "created_at": now}
    return {
        "ok": True,
        "session_id": session_id,
        "qr_url": qr_url,
        "qr_image": qr_image,
        "expires_in": 180,
    }


def _extract_qr_cookies(resp: requests.Response, info: dict[str, Any], session: requests.Session | None = None) -> dict[str, str]:
    """从 Set-Cookie 响应头、Session CookieJar 与回调 URL 参数提取投稿所需的三个 Cookie 字段。"""
    merged: dict[str, str] = {}
    url_text = str(info.get("url") or "").strip()
    if url_text:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url_text).query)
        for key, values in query.items():
            if values and values[0]:
                merged[key] = values[0]
    for source in (getattr(session, "cookies", None), getattr(resp, "cookies", None)):
        if source is None:
            continue
        if hasattr(source, "get_dict"):
            for key, value in source.get_dict().items():
                if value:
                    merged[str(key)] = str(value)
        elif isinstance(source, dict):
            for key, value in source.items():
                if value:
                    merged[str(key)] = str(value)
    return parse_cookie(cookie_header(merged))


def poll_qr_login(session_id: str, session: requests.Session | None = None) -> dict[str, Any]:
    """轮询 B 站扫码状态；确认后自动校验并持久化 Cookie（不把 Cookie 返给前端）。"""
    sid = (session_id or "").strip()
    with _qr_lock:
        entry = _qr_sessions.get(sid)
    if not entry:
        raise BilibiliError("扫码会话不存在或已过期，请重新生成二维码。", 404)
    if time.monotonic() - entry["created_at"] > QR_SESSION_TTL_SEC:
        with _qr_lock:
            _qr_sessions.pop(sid, None)
        return {"ok": True, "status": "expired", "message": "二维码已过期，请刷新重试。"}
    http = session or requests.Session()
    try:
        resp = http.get(
            QR_POLL_URL,
            params={"qrcode_key": entry["qrcode_key"]},
            headers={"User-Agent": UA, "Referer": "https://passport.bilibili.com/login"},
            timeout=15,
        )
    except requests.RequestException as exc:
        raise BilibiliError(f"查询扫码状态失败（{type(exc).__name__}）") from exc
    data = _json_body(resp, "查询扫码状态")
    if data.get("code") != 0:
        raise _api_error(data.get("code"), data.get("message"), "查询扫码状态")
    info = data.get("data") if isinstance(data.get("data"), dict) else {}
    poll_code = info.get("code")
    if poll_code == 86101:
        return {"ok": True, "status": "pending", "message": "等待 B 站 App 扫码"}
    if poll_code == 86090:
        return {"ok": True, "status": "scanned", "message": "已扫码，请在手机 B 站 App 确认登录"}
    if poll_code == 86038:
        with _qr_lock:
            _qr_sessions.pop(sid, None)
        return {"ok": True, "status": "expired", "message": "二维码已过期，请刷新重试。"}
    if poll_code == 0:
        with _qr_lock:
            _qr_sessions.pop(sid, None)
        parsed = _extract_qr_cookies(resp, info, session=http)
        account = verify_cookie(cookie_header(parsed), session=http)
        cfg = save_config(account["cookie"], account["nickname"], account["uid"])
        payload: dict[str, Any] = {"ok": True, "status": "confirmed", **cfg.public()}
        if cfg.source == "env":
            payload["note"] = "已保存到文件，但当前进程用的是环境变量 BILIBILI_COOKIE"
            payload["saved_fallback"] = {"nickname": account["nickname"], "uid": account["uid"]}
        return payload
    raise _api_error(poll_code, info.get("message"), "扫码登录")


def verify_cookie(raw: str, session: requests.Session | None = None) -> dict[str, str]:
    """向 B 站 nav 接口确认登录态，返回昵称。不把 cookie 写进日志。"""
    parsed = parse_cookie(raw)
    header = cookie_header(parsed)
    resp = (session or requests.Session()).get(
        "https://api.bilibili.com/x/web-interface/nav",
        headers=_headers(header, {"Referer": "https://www.bilibili.com/"}),
        timeout=15,
    )
    data = _json_body(resp, "校验 Cookie")
    info = data.get("data") if isinstance(data.get("data"), dict) else {}
    if data.get("code") != 0 or not info.get("isLogin"):
        raise BilibiliError("Cookie 无效或已过期", 401)
    nickname = str(info.get("uname") or "").strip() or "B站"
    uid = str(info.get("mid") or parsed["DedeUserID"])
    return {"cookie": header, "nickname": nickname, "uid": uid}


def schedule_unix(scheduled_date: str | None, timezone_name: str | None, now: float | None = None) -> int | None:
    """本地时间转 Unix 秒。B 站定时发布要晚于现在两小时。"""
    if not scheduled_date:
        return None
    text = scheduled_date.strip()
    if len(text) == 16:
        text += ":00"
    try:
        when = datetime.fromisoformat(text)
    except ValueError as exc:
        raise BilibiliError("选择发出的时间") from exc
    if when.tzinfo is None:
        try:
            zone = ZoneInfo(timezone_name or "UTC")
        except Exception as exc:
            raise BilibiliError(f"不认识的时区: {timezone_name or ''}") from exc
        when = when.replace(tzinfo=zone)
    stamp = int(when.timestamp())
    current = time.time() if now is None else now
    if stamp < current + SCHEDULE_LEAD_SEC:
        raise BilibiliError("B 站定时要晚于现在两小时。")
    return stamp


def build_submit(
    *,
    title: str,
    description: str,
    private: bool,
    dtime: int | None,
    csrf: str,
    filename: str,
    cid: int,
    tid: int = DEFAULT_TID,
    cover: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    text = title.strip()[:TITLE_LIMIT].rstrip() or "切片"
    cover_url = (cover or "").strip()
    body: dict[str, Any] = {
        "copyright": 1,
        "videos": [{"filename": filename, "title": text, "desc": "", "cid": cid}],
        "cover": cover_url,
        "cover43": cover_url,
        "title": text,
        "tid": tid,
        "tag": ",".join(tag.replace(",", " ") for tag in (tags or [])[:10]) or "日常",
        "desc_format_id": 9999,
        "desc": (description or "")[:2000],
        "recreate": -1,
        "dynamic": "",
        "interactive": 0,
        "act_reserve_create": 0,
        "no_disturbance": 0,
        "no_reprint": 1,
        "subtitle": {"open": 0, "lan": ""},
        "dolby": 0,
        "lossless_music": 0,
        "up_selection_reply": False,
        "up_close_reply": False,
        "up_close_danmu": False,
        "web_os": 3,
        "csrf": csrf,
    }
    if private:
        body["is_only_self"] = 1
    if dtime:
        body["dtime"] = dtime
    return body


def extract_cover_jpeg(video_path: Path, at_sec: float = 0.5) -> bytes:
    """从成片截一帧 JPEG。投稿要用这张图上传封面，空封面在创作中心会被拦。"""
    from backend.services.cover import extract_frame_jpeg

    try:
        return extract_frame_jpeg(Path(video_path), at_sec=at_sec)
    except Exception as exc:  # noqa: BLE001
        raise BilibiliError(str(exc) or "从成片截封面失败") from exc


def upload_cover(
    cookie: str,
    jpeg: bytes,
    *,
    session: requests.Session | None = None,
) -> str:
    """POST /x/vu/web/cover/up，返回封面 URL。"""
    if not jpeg:
        raise BilibiliError("封面是空的")
    parsed = parse_cookie(cookie)
    header = cookie_header(parsed)
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    resp = (session or requests.Session()).post(
        "https://member.bilibili.com/x/vu/web/cover/up",
        headers=_headers(header, {"Content-Type": "application/x-www-form-urlencoded"}),
        params={"ts": int(time.time() * 1000)},
        data={"csrf": parsed["bili_jct"], "cover": data_uri},
        timeout=60,
    )
    result = _json_body(resp, "上传封面")
    if result.get("code") != 0:
        raise _api_error(result.get("code"), result.get("message"), "上传封面")
    info = result.get("data") if isinstance(result.get("data"), dict) else {}
    url = str(info.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise BilibiliError("上传封面没有返回地址")
    return url


def _upload_url(preupload: dict[str, Any]) -> str:
    endpoint = str(preupload.get("endpoint") or "")
    if endpoint.startswith("//"):
        endpoint = "https:" + endpoint
    endpoint = endpoint.rstrip("/")
    upos = str(preupload.get("upos_uri") or "").removeprefix("upos://").lstrip("/")
    if not endpoint or not upos:
        raise BilibiliError("预上传没有返回上传地址")
    return f"{endpoint}/{upos}"


def _upload_via_line(
    http: requests.Session,
    header: str,
    path: Path,
    size: int,
    upcdn: str,
) -> tuple[str, int]:
    """通过单条 UPOS CDN 线路完成 preupload + 分片上传 + 合并，返回 (filename, biz_id)。"""
    pre = http.get(
        "https://member.bilibili.com/preupload",
        headers=_headers(header),
        params={
            "name": path.name,
            "size": size,
            "r": "upos",
            "profile": "ugcfx/bup",
            "ssl": 0,
            "version": "2.14.0",
            "build": "2140000",
            "upcdn": upcdn,
            "probe_version": "20221109",
        },
        timeout=30,
    )
    preupload = _json_body(pre, "预上传")
    if preupload.get("code") not in (None, 0):
        raise _api_error(preupload.get("code"), preupload.get("message"), "预上传")
    if preupload.get("OK") != 1:
        raise _api_error(preupload.get("code"), preupload.get("message"), "预上传")
    url = _upload_url(preupload)
    auth = str(preupload.get("auth") or "")
    if not auth:
        raise BilibiliError("预上传没有返回凭证")
    chunk_size = int(preupload.get("chunk_size") or 10485760)
    biz_id = int(preupload["biz_id"])
    init = http.post(
        url,
        headers=_headers(header, {"X-Upos-Auth": auth}),
        params={
            "uploads": "",
            "output": "json",
            "profile": "ugcfx/bup",
            "filesize": size,
            "partsize": chunk_size,
            "biz_id": biz_id,
        },
        timeout=30,
    )
    started = _json_body(init, "开始上传")
    if started.get("OK") != 1 or not started.get("upload_id"):
        raise BilibiliError(str(started.get("message") or "开始上传失败"))
    upload_id = started["upload_id"]
    chunks = max(1, (size + chunk_size - 1) // chunk_size)
    with path.open("rb") as handle:
        for index in range(chunks):
            blob = handle.read(chunk_size)
            offset = index * chunk_size
            put = http.put(
                url,
                headers={"X-Upos-Auth": auth},
                params={
                    "partNumber": index + 1,
                    "uploadId": upload_id,
                    "chunk": index,
                    "chunks": chunks,
                    "size": len(blob),
                    "start": offset,
                    "end": offset + len(blob),
                    "total": size,
                },
                data=blob,
                timeout=120,
            )
            text = (put.text or "").strip()
            if put.status_code == 401:
                raise BilibiliError("B 站登录状态已过期，请重新扫码登录或更新 Cookie。", 401)
            if put.status_code in (403, 412):
                raise _api_error(-352, text or f"HTTP {put.status_code}", "分片上传")
            if put.status_code == 429:
                raise BilibiliError("B 站请求过于频繁（HTTP 429），请稍后再试。", 429)
            if put.status_code >= 400 or (text and text != "MULTIPART_PUT_SUCCESS"):
                raise BilibiliError(f"分片上传失败: {text or put.status_code}")
    merged = http.post(
        url,
        headers=_headers(header, {"X-Upos-Auth": auth, "Content-Type": "application/json"}),
        params={
            "output": "json",
            "name": path.name,
            "profile": "ugcfx/bup",
            "uploadId": upload_id,
            "biz_id": biz_id,
        },
        json={"parts": [{"partNumber": i, "eTag": "etag"} for i in range(1, chunks + 1)]},
        timeout=60,
    )
    done = _json_body(merged, "合并分片")
    if done.get("OK") != 1:
        raise BilibiliError(str(done.get("message") or "合并分片失败"))
    key = str(done.get("key") or preupload.get("upos_uri") or "")
    filename = os.path.splitext(key.removeprefix("upos://").lstrip("/"))[0]
    if not filename:
        raise BilibiliError("合并分片没有返回文件名")
    return filename, biz_id


def upload_video(
    cookie: str,
    video_path: Path,
    *,
    title: str,
    description: str,
    private: bool,
    dtime: int | None,
    session: requests.Session | None = None,
    cover_jpeg: bytes | None = None,
    project_id: str | None = None,
    clip_id: str | None = None,
    tags: list[str] | None = None,
    tid: int = DEFAULT_TID,
    lines: Sequence[str] | None = None,
) -> dict[str, Any]:
    """把一个 mp4 投稿到 B 站，返回 bvid / aid / line / tid。

    UPOS 线路按 bda2 → tx → qn 自动容灾切换（鉴权失效或风控拦截直接报错不盲试）。
    封面：优先调用方传入的设计封面 / 已落盘封面；没有就成片截帧。
    封面任一环节失败都不挡投稿。
    """
    parsed = parse_cookie(cookie)
    header = cookie_header(parsed)
    target_tid = normalize_tid(tid)
    path = Path(video_path)
    size = path.stat().st_size
    if size <= 0:
        raise BilibiliError("成片是空的")
    http = session or requests.Session()
    filename = ""
    biz_id = 0
    used_line = ""
    line_errors: list[str] = []
    for upcdn in resolve_upos_lines(lines):
        try:
            filename, biz_id = _upload_via_line(http, header, path, size, upcdn)
            used_line = upcdn
            break
        except BilibiliError as exc:
            if exc.status_code in (401, 403, 429):
                raise
            logger.warning("B 站 UPOS 线路 %s 上传失败，尝试切换线路: %s", upcdn, exc)
            line_errors.append(f"{upcdn}: {exc}")
        except requests.RequestException as exc:
            logger.warning("B 站 UPOS 线路 %s 网络异常，尝试切换线路: %s", upcdn, type(exc).__name__)
            line_errors.append(f"{upcdn}: {type(exc).__name__}")
    if not used_line:
        raise BilibiliError(f"B 站视频上传失败，已尝试所有线路（{'；'.join(line_errors)}）")
    cover_url = ""
    try:
        jpeg = cover_jpeg
        if not jpeg and project_id and clip_id:
            from backend.services.cover import ensure_publish_cover_jpeg
            jpeg = ensure_publish_cover_jpeg(project_id, clip_id, platform="bilibili", video_path=path)
        if not jpeg:
            jpeg = extract_cover_jpeg(path)
        cover_url = upload_cover(cookie, jpeg, session=http)
    except BilibiliError as exc:
        # 封面失败不挡投稿：创作中心多数账号仍接受空封面，由平台自动截帧。
        logger.warning("B 站封面未上传，继续投稿: %s", exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("B 站封面未上传，继续投稿: %s", exc)
    body = build_submit(
        title=title,
        description=description,
        private=private,
        dtime=dtime,
        csrf=parsed["bili_jct"],
        filename=filename,
        cid=biz_id,
        tid=target_tid,
        cover=cover_url,
        tags=tags,
    )
    submitted = http.post(
        "https://member.bilibili.com/x/vu/web/add/v3",
        headers=_headers(header, {"Content-Type": "application/json"}),
        params={"csrf": parsed["bili_jct"], "ts": int(time.time() * 1000)},
        json=body,
        timeout=60,
    )
    result = _json_body(submitted, "投稿")
    if result.get("code") != 0:
        raise _api_error(result.get("code"), result.get("message"), "投稿")
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    bvid = str(data.get("bvid") or "")
    aid = data.get("aid")
    if not bvid:
        raise BilibiliError("投稿没有返回 BV 号")
    return {"bvid": bvid, "aid": aid, "url": f"https://www.bilibili.com/video/{bvid}", "line": used_line, "tid": target_tid}


def _write_record(project_id: str, record: dict[str, Any]) -> None:
    from backend.services.upload_post_publisher import records_dir
    path = records_dir(project_id) / f"{record['request_id']}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def publish_clip(req: BilibiliPublishRequest, session: requests.Session | None = None) -> dict[str, Any]:
    """渲成 B 站横屏成片（命中缓存则不重渲）再投稿。"""
    from backend.services.publish_export import ExportRequest, export_clip, load_clip_meta

    cfg = load_config()
    if not cfg.configured:
        raise BilibiliError("还没有配置 B 站账号")
    target_tid = normalize_tid(req.tid)
    dtime = schedule_unix(req.scheduled_date, req.timezone)
    variant_cover = None
    if req.output_variant_id:
        from backend.services.studio import publish_kit
        from backend.services.studio.publishing import output_variant_meta
        clip = output_variant_meta(req.project_id, req.output_variant_id)
        if clip.get('strategy_id') != 'bilibili':
            raise BilibiliError('请选择 B站横版成片版本后再投稿')
        variant_cover,_ = publish_kit.cover_file(req.project_id,clip['studio_job_id'],clip['strategy_id'],req.output_variant_id)
        export = {'ok': True, 'path': clip['video_path'], 'preset': clip['strategy_id']}
    else:
        clip = load_clip_meta(req.project_id, req.clip_id)
        export = export_clip(ExportRequest(
            project_id=req.project_id,
            clip_id=req.clip_id,
            preset="bilibili",
            subtitles=req.subtitles,
            title_card=req.title_card,
        ))
    post = clip.get("post") or {}
    title = (req.title or post.get("title") or clip.get("generated_title") or clip.get("title") or clip.get("outline") or f"切片 {req.clip_id}").strip()
    if not title:
        title = f"切片 {req.clip_id}"
    description = req.description if req.description is not None else post.get("description", "")
    video_path = Path(export["path"])
    dtime = schedule_unix(req.scheduled_date, req.timezone)
    uploaded = upload_video(
        cfg.cookie,
        video_path,
        title=title,
        description=description or "",
        private=req.visibility != "public",
        dtime=dtime,
        session=session,
        project_id=req.project_id,
        clip_id=None if req.output_variant_id else req.clip_id,
        cover_jpeg=variant_cover.read_bytes() if variant_cover else None,
        tags=post.get("tags") or None,
        tid=target_tid,
    )
    request_id = str(uuid.uuid4())
    record = {
        "request_id": request_id,
        "provider": "bilibili",
        "job_id": str(uploaded.get("aid") or ""),
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": ["bilibili"],
        "title": title[:TITLE_LIMIT],
        "tid": uploaded.get("tid", normalize_tid(req.tid)),
        "line": uploaded.get("line"),
        "preset": export.get("preset", "bilibili"),
        "path": str(video_path),
        **({"studio_job_id": clip["studio_job_id"], "revision": clip["revision"]} if clip.get("source_type") == "studio" else {}),
        "scheduled_date": req.scheduled_date,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "status": "scheduled" if dtime else "completed",
        "bvid": uploaded["bvid"],
        "aid": uploaded.get("aid"),
        "url": uploaded["url"],
    }
    _write_record(req.project_id, record)
    return record


def cancel_record(project_id: str, request_id: str, session: requests.Session | None = None) -> dict[str, Any]:
    """取消还没到点的 B 站定时稿。已经公开的不从这里删。"""
    from backend.services.upload_post_publisher import records_dir

    path = records_dir(project_id) / f"{request_id}.json"
    if not path.exists():
        raise BilibiliError("没有这条发布记录", 404)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BilibiliError(f"读不到这条发布记录: {exc}") from exc
    if not isinstance(record, dict) or record.get("provider") != "bilibili":
        raise BilibiliError("没有这条发布记录", 404)
    if record.get("status") != "scheduled":
        raise BilibiliError("只有还没发出的排期可以取消")
    aid = str(record.get("aid") or record.get("job_id") or "").strip()
    if not aid:
        raise BilibiliError("这条排期没有远端编号，不能取消")
    cfg = load_config()
    if not cfg.configured:
        raise BilibiliError("还没有配置 B 站账号")
    parsed = parse_cookie(cfg.cookie)
    resp = (session or requests.Session()).post(
        "https://member.bilibili.com/x/web/archive/delete",
        headers=_headers(cookie_header(parsed)),
        data={"aid": aid, "csrf": parsed["bili_jct"]},
        timeout=30,
    )
    data = _json_body(resp, "取消排期")
    if data.get("code") not in (0, None):
        raise _api_error(data.get("code"), data.get("message"), "取消排期")
    record["status"] = "cancelled"
    record["cancelled_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "request_id": request_id, "status": "cancelled"}


def _jobs_dir() -> Path:
    from backend.core.path_utils import get_data_directory
    directory = get_data_directory() / "bilibili_jobs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _remember_job(job: dict[str, Any]) -> None:
    stored = dict(job)
    with _jobs_lock:
        _jobs[stored["job_id"]] = stored
        path = _jobs_dir() / f"{stored['job_id']}.json"
        path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")


def _read_job(job_id: str) -> dict[str, Any] | None:
    with _jobs_lock:
        cached = _jobs.get(job_id)
        if cached is not None:
            return dict(cached)
    path = _jobs_dir() / f"{job_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def start_publish(req: BilibiliPublishRequest) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    _remember_job({
        "job_id": job_id, "status": "queued", "project_id": req.project_id, "clip_id": req.clip_id,
        "provider": "bilibili",
    })
    threading.Thread(target=_run_job, args=(job_id, req), daemon=True, name=f"bilibili-{job_id[:8]}").start()
    return {"ok": True, "job_id": job_id, "status": "queued"}


def _run_job(job_id: str, req: BilibiliPublishRequest) -> None:
    job = _read_job(job_id) or {"job_id": job_id, "project_id": req.project_id, "clip_id": req.clip_id}
    job.update(status="running", stage="export")
    _remember_job(job)
    try:
        record = publish_clip(req)
        status = record["status"]
        job.update(
            status=status,
            stage="submitted",
            request_id=record["request_id"],
            results=[{
                "platform": "bilibili",
                "success": True,
                "url": record.get("url"),
                "message": record.get("bvid"),
            }],
        )
    except BilibiliError as exc:
        from backend.core.log_redaction import redact_text
        logger.warning("B 站投稿未完成: status=%s reason=%s", exc.status_code, redact_text(str(exc))[:200])
        job.update(status="failed", error=str(exc)[:500])
    except Exception as exc:
        logger.exception("B 站投稿失败")
        job.update(status="failed", error=str(exc)[:500])
    _remember_job(job)


def get_publish_job(job_id: str) -> dict[str, Any] | None:
    job = _read_job(job_id)
    if not job or job.get("provider") != "bilibili":
        return None
    with _jobs_lock:
        alive = job_id in _jobs
    if not alive and job.get("status") in {"queued", "running"}:
        job["status"] = "failed"
        job["error"] = "发布进程已中断，请再发一次。"
        _remember_job(job)
    return job
