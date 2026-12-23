"""
海外多平台统一发布网关 — Zernio (getlate.dev)。

免费档自带 2 个社交账号（含 TikTok），使用单 API Key 通过统一 REST API
分发到 YouTube / TikTok / Instagram / X / LinkedIn / Threads / Bluesky 等。

接口契约（https://api.zernio.com/v2，Authorization: Bearer <key>）：
    GET    /accounts                     按 cursor 分页读取已连接的海外账号
    POST   /media/uploads                申请直传预签名 URL（id / uploadUrl / url）
    PUT    <uploadUrl>                   直接上传本地 mp4（不带 Authorization 头）
    POST   /media/uploads/{id}/complete  确认文件已写入存储
    POST   /posts                        立即发布（publishNow=true）或定时排期（scheduledFor）
    GET    /posts/{id}                   查询各平台最终状态与链接
    DELETE /posts/{id}                   取消已排期任务

/media/uploads 与 /posts 必须携带 Idempotency-Key。

视频剪辑仍在本地完成，仅上传成片 mp4。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from backend.services.platform_strategy import default_strategy_for_transport
from backend.services.publish_common import (
    PublishJobStore,
    clear_secret_json,
    read_secret_json,
    write_secret_json,
)
from backend.services.upload_post_publisher import (
    _write_record,
    mask_key,
    pick_preset,
)

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "https://api.zernio.com/v2"
# 旧版本用户可能在 ZERNIO_API_BASE / zernio.json 里写着 v1 地址；v2 的路径与字段不兼容 v1，需改指 v2
_V1_API_BASES: frozenset[str] = frozenset({
    "https://zernio.com/api/v1",
    "https://www.zernio.com/api/v1",
    "https://api.zernio.com/v1",
    "https://getlate.dev/api/v1",
    "https://www.getlate.dev/api/v1",
})
ACCOUNTS_PAGE_SIZE = 100
CONFIG_FILENAME = "zernio.json"
YOUTUBE_TITLE_LIMIT = 100
MAX_PRESIGNED_SCHEDULE_WINDOW = timedelta(days=6, hours=23)

PLATFORMS: list[str] = [
    "youtube", "tiktok", "instagram", "x", "linkedin", "threads", "bluesky",
    "facebook", "pinterest",
]

# Zernio / 平台本身支持「仅自己可见（private）」的目的地集合；其余平台发帖即公开
PRIVATE_SUPPORTED_PLATFORMS: frozenset[str] = frozenset({"youtube", "tiktok"})

_PLATFORM_ALIASES: dict[str, str] = {
    "twitter": "x",
    "x.com": "x",
    "yt": "youtube",
    "youtube_shorts": "youtube",
    "youtube_long": "youtube",
    "ig": "instagram",
    "instagram_reels": "instagram",
    "bsky": "bluesky",
}

# Zernio POST /posts 平台枚举将 X 命名为 "twitter"
_OUTBOUND_PLATFORM_MAP: dict[str, str] = {
    "x": "twitter",
}

_IN_FLIGHT_PLATFORM_STATUSES = {"processing", "uploading"}
_IN_FLIGHT_MAX_WAITS = 12
_FINAL_POST_STATUSES = {"published", "completed", "failed", "partial", "cancelled", "not_found"}


class ZernioError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


@dataclass
class ZernioConfig:
    api_key: str = ""
    base_url: str = DEFAULT_API_BASE
    source: str = "none"  # env / file / none

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def masked_key(self) -> str:
        return mask_key(self.api_key)

    def key_fingerprint(self) -> str:
        if not self.api_key:
            return ""
        return hashlib.sha256(self.api_key.encode("utf-8")).hexdigest()[:12]

    def public(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "source": self.source,
            "api_key_masked": self.masked_key(),
            "base_url": self.base_url,
            "platforms": list(PLATFORMS),
        }


def config_path() -> Path:
    from backend.core.path_utils import get_data_directory
    return get_data_directory() / CONFIG_FILENAME


def _validate_base_url(url: str, *, strict: bool = False) -> str:
    cleaned = (url or DEFAULT_API_BASE).strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        if strict:
            raise ZernioError("Zernio API 地址必须使用 HTTPS 协议，禁止明文传输密钥。", 400)
        return ""
    return cleaned


def _current_base_url(url: str) -> str:
    cleaned = (url or DEFAULT_API_BASE).strip().rstrip("/")
    return DEFAULT_API_BASE if cleaned.lower() in _V1_API_BASES else cleaned


def load_config() -> ZernioConfig:
    """环境变量（ZERNIO_API_KEY / LATE_API_KEY）优先于本地 zernio.json。"""
    env_base = (os.getenv("ZERNIO_API_BASE") or os.getenv("LATE_API_BASE") or "").strip()
    env_key = (os.getenv("ZERNIO_API_KEY") or os.getenv("LATE_API_KEY") or "").strip()
    data = read_secret_json(config_path())
    file_key = str(data.get("api_key") or "").strip()
    file_base = str(data.get("base_url") or "").strip()
    if env_key:
        return ZernioConfig(api_key=env_key, base_url=_current_base_url(env_base), source="env")
    if file_key:
        return ZernioConfig(api_key=file_key, base_url=_current_base_url(env_base or file_base), source="file")
    return ZernioConfig(base_url=_current_base_url(env_base), source="none")


def save_config(api_key: str) -> ZernioConfig:
    """保存 Zernio API Key 到 zernio.json（权限 0600）。"""
    cleaned = api_key.strip()
    if not cleaned:
        raise ZernioError("API Key 不能为空", 400)
    current = read_secret_json(config_path())
    current["api_key"] = cleaned
    write_secret_json(config_path(), current)
    return load_config()


def clear_config() -> None:
    clear_secret_json(config_path())


def normalize_platform(raw: str) -> str:
    key = str(raw or "").strip().lower()
    return _PLATFORM_ALIASES.get(key, key)


def normalize_platforms(raw: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for item in raw:
        for part in str(item).replace(";", ",").split(","):
            name = normalize_platform(part)
            if not name:
                continue
            if name not in PLATFORMS:
                raise ValueError(f"Zernio 不支持的平台: {name}（可选 {', '.join(PLATFORMS)}）")
            if name not in seen:
                seen.append(name)
    if not seen:
        raise ValueError("至少指定一个海外发布平台")
    return seen


def _headers(config: ZernioConfig) -> dict[str, str]:
    version = os.getenv("AUTOCLIP_APP_VERSION", "dev")
    return {
        "Authorization": f"Bearer {config.api_key}",
        "User-Agent": f"autoclip/{version} (+https://github.com/zhouxiaoka/autoclip)",
    }


def _write_headers(config: ZernioConfig) -> dict[str, str]:
    return {
        **_headers(config),
        "Content-Type": "application/json",
        "Idempotency-Key": str(uuid.uuid4()),
    }


def _post_with_retry(http: requests.Session, url: str, *, what: str, **kwargs: Any) -> tuple[requests.Response, bool]:
    """网络中断时用同一个请求（含同一个 Idempotency-Key）重试一次，Zernio 不会重复执行。

    第二个返回值表示第一次请求没有收到响应：此时重试的拒绝不能说明第一次请求的结果。
    """
    try:
        return http.post(url, **kwargs), False
    except (
        requests.exceptions.Timeout,
        requests.exceptions.ConnectionError,
        requests.exceptions.ChunkedEncodingError,
    ) as exc:
        logger.warning("%s没有收到响应，使用同一请求重试: %s", what, type(exc).__name__)
    except requests.exceptions.RequestException as exc:
        raise ZernioError(f"{what}失败，请检查网络后重试: {exc}") from None
    try:
        resp = http.post(url, **kwargs)
        for _ in range(_IN_FLIGHT_MAX_WAITS):
            if not _first_request_still_running(resp):
                break
            time.sleep(_retry_after_seconds(resp))
            resp = http.post(url, **kwargs)
        return resp, True
    except requests.exceptions.RequestException as exc:
        raise ZernioError(f"{what}网络超时或连接失败，请检查网络: {exc}") from None


def _first_request_still_running(resp: requests.Response) -> bool:
    """第一次请求仍在 Zernio 处理中时返回 409；此时判为失败会让用户重试并重复发布，应等待其结果。"""
    if resp.status_code != 409:
        return False
    try:
        error = resp.json().get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and error.get("code") == "idempotency_conflict"


def _submit_post(http: requests.Session, cfg: ZernioConfig, payload: dict[str, Any]) -> Any:
    headers = _write_headers(cfg)
    submission_id = headers["Idempotency-Key"]
    resp: requests.Response | None = None
    first_answer_lost = True
    try:
        resp, first_answer_lost = _post_with_retry(
            http,
            f"{cfg.base_url}/posts",
            what="Zernio 提交发布",
            headers=headers,
            json={**payload, "externalId": submission_id},
            timeout=(15, 60),
        )
        return _raise_for_response(resp, "Zernio 提交发布")
    except ZernioError as exc:
        if not first_answer_lost and resp is not None and resp.status_code < 500:
            raise
        # 没有收到明确结果时帖子可能已经创建；直接判为失败会让用户重新发布，造成重复
        post = _find_submitted_post(http, cfg, submission_id)
        if post is None:
            raise ZernioError(
                "Zernio 尚未确认本次提交的结果，帖子稍后仍可能发布。"
                f"请先在 Zernio 后台确认，再决定是否重新发布，以免重复。（{exc}）",
                exc.status_code,
                exc.payload,
            ) from None
        return post


def _find_submitted_post(http: requests.Session, cfg: ZernioConfig, submission_id: str) -> dict[str, Any] | None:
    try:
        resp = http.get(
            f"{cfg.base_url}/posts",
            headers=_headers(cfg),
            params={"externalId": submission_id, "sort": "created-desc", "limit": 1},
            timeout=30,
        )
        payload = _raise_for_response(resp, "查询 Zernio 提交结果")
    except (requests.exceptions.RequestException, ZernioError) as exc:
        logger.warning("无法确认 Zernio 提交结果: %s", type(exc).__name__)
        return None
    rows = payload.get("data") if isinstance(payload, dict) else None
    return rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None


def _retry_after_seconds(resp: requests.Response) -> float:
    try:
        seconds = float(resp.headers.get("Retry-After") or 5)
    except ValueError:
        seconds = 5.0
    return min(max(seconds, 1.0), 10.0)


def _require(config: ZernioConfig | None) -> ZernioConfig:
    cfg = config or load_config()
    if not cfg.configured:
        raise ZernioError(
            "还没有配置 Zernio API Key：在发布连接器中填写，或设置环境变量 ZERNIO_API_KEY。",
            400,
        )
    valid_base = _validate_base_url(cfg.base_url, strict=True)
    if valid_base != cfg.base_url:
        cfg = replace(cfg, base_url=valid_base)
    return cfg


def _extract_message(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    for key in ("message", "error", "detail"):
        val = payload.get(key)
        if isinstance(val, dict):
            nested = val.get("message") or val.get("error")
            if nested:
                return str(nested)
        elif val:
            return str(val)
    return None


def classify_zernio_error_code(status_code: int | None, message: str = "") -> str:
    """Map Zernio HTTP status / failure text to a canonical catalog error_code."""
    if status_code == 401:
        return "authentication"
    if status_code == 403:
        return "permission_denied"
    if status_code == 402:
        return "insufficient_quota"
    if status_code == 404:
        return "missing_resource"
    if status_code in (400, 409, 422):
        return "validation"
    if status_code == 429:
        return "rate_limited"
    if isinstance(status_code, int) and 500 <= status_code <= 599:
        return "http_5xx"
    lower = (message or "").lower()
    if any(tok in lower for tok in ("timeout", "timed out", "超时")):
        return "timeout"
    if any(tok in lower for tok in ("connection", "network", "dns", "连接", "网络")):
        return "network"
    if any(tok in lower for tok in ("unauthorized", "expired", "重新授权", "无效或已过期")):
        return "authentication"
    return "provider_error"


def _raise_for_response(resp: requests.Response, what: str) -> Any:
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": (resp.text or "")[:500]}
    if resp.status_code >= 400:
        msg = _extract_message(payload)
        if resp.status_code == 401:
            detail = f"（{msg}）" if msg else ""
            msg = f"Zernio API Key 无效或已过期{detail}，请在「发布设置 → Zernio」重新填写 API Key 或重新授权账号。"
        raise ZernioError(f"{what}失败（HTTP {resp.status_code}）: {msg or payload}", resp.status_code, payload)
    if isinstance(payload, dict) and payload.get("success") is False:
        raise ZernioError(f"{what}失败: {_extract_message(payload) or payload}", resp.status_code, payload)
    return payload


def _parse_account(row: dict[str, Any]) -> dict[str, Any] | None:
    account_id = str(row.get("id") or "").strip()
    platform = normalize_platform(str(row.get("platform") or ""))
    if not account_id or not platform:
        return None
    username = str(row.get("username") or "").strip()
    display_name = str(row.get("displayName") or username).strip()
    status = str(row.get("status") or "").strip().lower()
    needs_reconnect = status == "disconnected" or row.get("isActive") is False
    return {
        "account_id": account_id,
        "platform": platform,
        "username": username,
        "display_name": display_name or platform,
        # 已暂停（parked）的账号仍保持连接，但 Zernio 会拒绝向其发布
        "active": not needs_reconnect and status != "parked",
        "needs_reconnect": needs_reconnect,
    }


def list_accounts(
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """GET /accounts 读取所有可发布的海外社交账号。"""
    cfg = _require(config)
    http = session or requests.Session()
    params: dict[str, Any] = {
        "limit": ACCOUNTS_PAGE_SIZE,
        "platforms": ",".join(_OUTBOUND_PLATFORM_MAP.get(p, p) for p in PLATFORMS),
        "excludeHidden": "true",
    }
    rows: list[dict[str, Any]] = []
    while True:
        resp = http.get(
            f"{cfg.base_url}/accounts",
            headers=_headers(cfg),
            params=dict(params),
            timeout=30,
        )
        payload = _raise_for_response(resp, "读取 Zernio 账号列表")
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ZernioError("Zernio 账号列表返回格式异常，请检查 API 地址是否为 v2。", 502)
        rows.extend(row for row in payload["data"] if isinstance(row, dict))
        cursor = (payload.get("pagination") or {}).get("nextCursor")
        if not cursor:
            break
        if cursor == params.get("cursor"):
            raise ZernioError("Zernio 账号列表分页异常，请检查 API 地址是否正确。", 502)
        params["cursor"] = cursor
    # 同一平台有多个账号时发布到最早绑定的那个；v2 按平台用户 ID 排序，id 则随绑定时间递增
    rows.sort(key=lambda row: str(row.get("id") or ""))
    return [account for account in map(_parse_account, rows) if account]


def verify_api_key(
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """通过 GET /accounts 校验 API Key，并返回已绑定的海外平台列表。"""
    accounts = list_accounts(config=config, session=session)
    connected = sorted({acc["platform"] for acc in accounts if acc["active"]})
    reconnect = sorted({acc["platform"] for acc in accounts if acc["needs_reconnect"]})
    return {
        "ok": True,
        "accounts": accounts,
        "connected_platforms": connected,
        "reconnect_platforms": reconnect,
    }


def _http_url(value: Any) -> str | None:
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return value
    return None


def _parse_post_results(payload: dict[str, Any], requested: Sequence[str] = ()) -> list[dict[str, Any]]:
    raw_platforms = payload.get("platforms") if isinstance(payload.get("platforms"), list) else []
    results: list[dict[str, Any]] = []
    for row in raw_platforms:
        if not isinstance(row, dict):
            continue
        platform = normalize_platform(str(row.get("platform") or ""))
        if not platform:
            continue
        status = str(row.get("status") or "").strip().lower()
        url = _http_url(row.get("platformPostUrl"))
        error = _extract_message(row)
        success = status in ("published", "completed", "scheduled", "success") or (bool(url) and not error)
        if not status:
            status = "completed" if success else ("failed" if error else "pending")
        elif status == "published":
            status = "completed"
        elif status in _IN_FLIGHT_PLATFORM_STATUSES:
            status = "pending"
        results.append({
            "platform": platform,
            "success": success,
            "status": status,
            "url": url,
            "message": row.get("message"),
            "error": str(error) if error else None,
            "skipped": status == "skipped",
            "fallback_to_inbox": False,
        })
    if not results and requested:
        top_status = str(payload.get("status") or "submitted").lower()
        ok = top_status in ("published", "completed", "scheduled")
        for p in requested:
            results.append({
                "platform": normalize_platform(p),
                "success": ok,
                "status": "completed" if top_status == "published" else top_status,
                "url": None,
                "message": None,
                "error": None,
                "skipped": False,
                "fallback_to_inbox": False,
            })
    return results


@dataclass
class ZernioPublishRequest:
    project_id: str
    clip_id: str
    platforms: Sequence[str]
    preset: str | None = None
    output_variant_id: str | None = None
    title: str | None = None
    description: str | None = None
    subtitles: bool = True
    title_card: bool = True
    scheduled_date: str | None = None
    timezone: str | None = None
    visibility: str = "private"
    tiktok_consent: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def _validate_schedule_window(scheduled_date: str, tz_name: str | None) -> str:
    """校验排期窗口，并返回 v2 接受的 ISO 8601 写法（v2 会拒绝空格分隔、紧凑格式等写法）。"""
    raw = scheduled_date.strip()
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ZernioError(f"定时时间格式无效: {scheduled_date}", 400) from exc
    scheduled_for = dt.isoformat(timespec="seconds")
    if dt.tzinfo is None:
        tz = UTC
        if tz_name:
            try:
                tz = ZoneInfo(tz_name)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ZernioError(f"不认识的时区: {tz_name}", 400) from exc
        dt = dt.replace(tzinfo=tz)
    now = datetime.now(UTC)
    target_utc = dt.astimezone(UTC)
    if target_utc <= now:
        raise ZernioError("定时发布时间必须晚于当前时间。", 400)
    if target_utc - now > MAX_PRESIGNED_SCHEDULE_WINDOW:
        raise ZernioError(
            "Zernio 预签名视频临时存储有效期为 7 天，定时发布时间不能超过未来 7 天。",
            400,
        )
    return scheduled_for


def _upload_presigned_video(
    http: requests.Session,
    cfg: ZernioConfig,
    video_path: Path,
) -> str:
    presign_resp, _ = _post_with_retry(
        http,
        f"{cfg.base_url}/media/uploads",
        what="申请 Zernio 上传地址",
        headers=_write_headers(cfg),
        json={"filename": video_path.name, "contentType": "video/mp4"},
        timeout=(15, 30),
    )
    presign_data = _raise_for_response(presign_resp, "申请 Zernio 上传地址")
    if not isinstance(presign_data, dict):
        raise ZernioError("Zernio 预签名接口返回格式异常")
    upload_id = str(presign_data.get("id") or "").strip()
    upload_url = _http_url(presign_data.get("uploadUrl"))
    public_url = _http_url(presign_data.get("url"))
    if not upload_id or not upload_url or not upload_url.startswith("https://") or not public_url:
        raise ZernioError("Zernio 未返回有效的上传编号或 HTTPS uploadUrl / url")
    put_resp = None
    last_net_exc: requests.exceptions.RequestException | None = None
    for attempt in range(2):
        try:
            with video_path.open("rb") as handle:
                put_resp = http.put(
                    upload_url,
                    headers={"Content-Type": "video/mp4"},
                    data=handle,
                    timeout=(30, 900),
                )
            break
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            last_net_exc = exc
            if attempt == 0:
                continue
        except requests.exceptions.RequestException as exc:
            last_net_exc = exc
            break
    if put_resp is None:
        raise ZernioError(f"上传视频到 Zernio 存储超时或连接中断，请检查网络后重试: {last_net_exc}") from None
    if put_resp.status_code >= 400:
        raise ZernioError(
            f"上传视频到 Zernio 存储失败（HTTP {put_resp.status_code}）: {(put_resp.text or '')[:300]}",
            put_resp.status_code,
        )
    complete_resp, _ = _post_with_retry(
        http,
        f"{cfg.base_url}/media/uploads/{quote(upload_id, safe='')}/complete",
        what="确认 Zernio 视频上传",
        headers=_headers(cfg),
        timeout=(15, 30),
    )
    _raise_for_response(complete_resp, "确认 Zernio 视频上传")
    return public_url


def _platform_entry(
    platform: str,
    account: dict[str, Any],
    title: str,
    visibility: str,
) -> dict[str, Any]:
    outbound_platform = _OUTBOUND_PLATFORM_MAP.get(platform, platform)
    options: dict[str, Any] = {}
    if platform == "youtube":
        options["title"] = title[:YOUTUBE_TITLE_LIMIT]
        options["visibility"] = "private" if visibility == "private" else "public"
    elif platform == "tiktok":
        options.update(
            privacyLevel="SELF_ONLY" if visibility == "private" else "PUBLIC_TO_EVERYONE",
            allowComment=True,
            allowDuet=True,
            allowStitch=True,
            contentPreviewConfirmed=True,
            expressConsentGiven=True,
        )
    entry: dict[str, Any] = {"platform": outbound_platform, "accountId": account["account_id"]}
    if options:
        entry["platformOptions"] = options
    return entry


def publish_clip(
    req: ZernioPublishRequest,
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """导出（或复用成品变体）并通过 Zernio 发布到目标海外平台。"""
    from backend.services.publish_export import (
        ExportRequest,
        export_clip,
        load_clip_meta,
    )

    cfg = _require(config)
    platforms = normalize_platforms(req.platforms)

    if req.visibility == "private":
        public_only = [p for p in platforms if p not in PRIVATE_SUPPORTED_PLATFORMS]
        if public_only:
            raise ZernioError(
                f"{', '.join(public_only)} 暂不支持「仅自己可见」，请切为「公开」或取消勾选这些平台。",
                400,
            )

    if "tiktok" in platforms and not req.tiktok_consent:
        raise ZernioError(
            "发布到 TikTok 前需要先确认视频预览并授权 TikTok 发布条款。",
            400,
        )

    scheduled_for = _validate_schedule_window(req.scheduled_date, req.timezone) if req.scheduled_date else None

    http = session or requests.Session()
    accounts = list_accounts(config=cfg, session=http)
    active_by_platform: dict[str, dict[str, Any]] = {}
    reconnect_platforms: set[str] = set()
    for acc in accounts:
        if acc["active"] and acc["platform"] not in active_by_platform:
            active_by_platform[acc["platform"]] = acc
        elif acc.get("needs_reconnect"):
            reconnect_platforms.add(acc["platform"])
    needs_reauth = [p for p in platforms if p not in active_by_platform and p in reconnect_platforms]
    if needs_reauth:
        raise ZernioError(
            f"Zernio 中以下平台账号授权已过期，请前往 Zernio 后台重新授权后再发布：{', '.join(needs_reauth)}。",
            401,
        )
    missing = [p for p in platforms if p not in active_by_platform]
    if missing:
        raise ZernioError(
            f"Zernio 中尚未连接以下平台账号：{', '.join(missing)}。请先在 Zernio 后台绑定后刷新。",
            400,
        )

    preset = req.preset or pick_preset(platforms)
    if req.output_variant_id:
        from backend.services.platform_strategy import incompatible_transport_platforms
        from backend.services.studio.publishing import output_variant_meta
        clip = output_variant_meta(req.project_id, req.output_variant_id)
        blocked = incompatible_transport_platforms(clip["strategy_id"], platforms)
        if blocked:
            raise ZernioError(f"横版成片不能发布到 {', '.join(blocked)}，请选择竖版版本", 400)
        export = {"ok": True, "path": clip["video_path"], "preset": clip["strategy_id"], "warnings": clip["warnings"]}
    else:
        clip = load_clip_meta(req.project_id, req.clip_id)
        export = export_clip(ExportRequest(
            project_id=req.project_id, clip_id=req.clip_id, preset=preset,
            subtitles=req.subtitles, title_card=req.title_card,
        ))

    post_meta = clip.get("post") or {}
    if not req.description and post_meta:
        from backend.services.studio.publish_kit import caption_text
        req = replace(
            req,
            description=caption_text({"description": post_meta.get("description", ""), "tags": post_meta.get("tags", [])}) or None,
        )
    title = (req.title or post_meta.get("title") or clip.get("generated_title") or clip.get("title") or clip.get("outline") or f"切片 {req.clip_id}").strip()
    if not title:
        title = f"切片 {req.clip_id}"
    if clip.get("strategy_id"):
        from backend.services.platform_strategy import platform_strategy
        from backend.services.studio.packaging import foreign_for
        audience = clip.get("audience_language") or platform_strategy(clip["strategy_id"]).audience_language
        if audience == "en" and foreign_for("en", title):
            raise ZernioError("这个平台的标题需要是英文，请在发布页填写英文标题后再发布", 400)

    video_path = Path(export["path"])
    if not video_path.exists() or video_path.stat().st_size == 0:
        raise ZernioError(f"成片不存在或为空: {video_path}")

    public_url = _upload_presigned_video(http, cfg, video_path)
    content = (req.description or title).strip() or title
    payload: dict[str, Any] = {
        "content": content,
        "title": title,
        "mediaItems": [{"type": "video", "url": public_url}],
        "platforms": [
            _platform_entry(p, active_by_platform[p], title, req.visibility)
            for p in platforms
        ],
    }
    if scheduled_for:
        payload["scheduledFor"] = scheduled_for
        if req.timezone:
            payload["timezone"] = req.timezone
        payload["publishNow"] = False
    else:
        payload["publishNow"] = True

    data = _submit_post(http, cfg, payload)
    if not isinstance(data, dict):
        raise ZernioError("Zernio 提交发布返回格式异常，缺少帖子编号（post_id）。")
    post_id = str(data.get("id") or "").strip()
    if not post_id:
        raise ZernioError(
            "Zernio 未返回有效的帖子编号（post_id），已中止本地记录以避免错乱，请前往 Zernio 后台确认是否已创建帖子。",
            502,
            data,
        )
    request_id = f"zernio_{post_id}"
    results = _parse_post_results(data, platforms)
    raw_status = str(data.get("status") or "").lower()
    if req.scheduled_date:
        status = "scheduled"
    elif raw_status in ("published", "completed"):
        status = "completed"
    elif raw_status == "failed":
        status = "failed"
    else:
        status = "submitted"

    record = {
        "request_id": request_id,
        "provider": "zernio",
        "post_id": post_id,
        "api_key_hash": cfg.key_fingerprint(),
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": platforms,
        "title": title,
        "preset": export.get("preset", preset),
        "path": str(video_path),
        **({"output_variant_id": req.output_variant_id, "strategy_id": clip["strategy_id"]} if req.output_variant_id else {}),
        **({"studio_job_id": clip["studio_job_id"], "revision": clip["revision"]} if clip.get("source_type") == "studio" else {}),
        "scheduled_date": req.scheduled_date,
        "submitted_at": datetime.now(UTC).isoformat(),
        "status": status,
        "results": results,
    }
    record_warning: str | None = None
    try:
        _write_record(req.project_id, record)
    except OSError as exc:
        logger.warning("Zernio 已受理发布（post_id=%s），但本地写入记录失败: %s", post_id, exc)
        record_warning = f"Zernio 已受理发布（post_id={post_id}），但本地写入记录失败：{exc}。请勿重复提交。"

    out = {
        "ok": True,
        "provider": "zernio",
        "request_id": request_id,
        "post_id": post_id,
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": platforms,
        "title": title,
        "preset": export.get("preset", preset),
        "status": status,
        "results": results,
        "strategy_id": clip.get("strategy_id") or default_strategy_for_transport(platforms).id,
    }
    if record_warning:
        out["warning"] = record_warning
    return out


def _overall_status(post: dict[str, Any], *, scheduled: bool) -> str:
    """立即发布的帖子在 v2 中会先排队（scheduled）再发布（publishing），本地统一记为 submitted 才会继续同步。"""
    raw_status = str(post.get("status") or "processing").lower()
    if raw_status == "published":
        return "completed"
    if raw_status == "publishing":
        return "submitted"
    if raw_status == "scheduled" and _is_due(post, scheduled=scheduled):
        return "submitted"
    return raw_status


def _is_due(post: dict[str, Any], *, scheduled: bool) -> bool:
    due_at = _parse_utc(post.get("scheduledFor"))
    if due_at is None:
        return False
    if scheduled:
        return due_at <= datetime.now(UTC)
    # 立即发布的 scheduledFor 等于创建时间；与服务器时间比较，本机时钟偏慢时也不会误判为未来排期
    created_at = _parse_utc(post.get("createdAt"))
    return due_at <= datetime.now(UTC) or (created_at is not None and due_at <= created_at + timedelta(minutes=1))


def _parse_utc(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def get_post_status(
    post_id: str,
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
    project_id: str | None = None,
    *,
    scheduled: bool = False,
) -> dict[str, Any]:
    """scheduled 表示本地记录是定时排期，而不是立即发布。"""
    cfg = _require(config)
    resp = (session or requests.Session()).get(
        f"{cfg.base_url}/posts/{post_id}",
        headers=_headers(cfg),
        timeout=30,
    )
    if resp.status_code == 404:
        return {
            "ok": False,
            "request_id": f"zernio_{post_id}",
            "status": "not_found",
            "final": True,
            "results": [],
            "message": "Zernio 没有这条发布记录",
        }
    data = _raise_for_response(resp, "查询 Zernio 发布状态")
    if not isinstance(data, dict):
        data = {}
    raw_status = str(data.get("status") or "processing").lower()
    results = _parse_post_results(data)
    status = _overall_status(data, scheduled=scheduled)
    final = raw_status in _FINAL_POST_STATUSES or (
        bool(results) and all(r.get("status") in ("completed", "failed", "scheduled", "skipped") for r in results)
    )
    out = {
        "ok": status != "failed",
        "request_id": f"zernio_{post_id}",
        "status": status,
        "final": final,
        "results": results,
        "message": next((r["error"] for r in results if r["error"]), None),
    }
    if project_id:
        from backend.services.upload_post_publisher import records_dir
        path = records_dir(project_id) / f"zernio_{post_id}.json"
        if path.exists():
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                record.update(status=status, results=results)
                path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            except (OSError, ValueError):
                pass
    return out


def cancel_post(
    post_id: str,
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
    *,
    expected_key_hash: str | None = None,
) -> dict[str, Any]:
    cfg = _require(config)
    if expected_key_hash and cfg.key_fingerprint() != expected_key_hash:
        raise ZernioError(
            "当前 Zernio 密钥与创建该排期时的账号不一致，无法自动取消；请切回原密钥或前往 Zernio 后台取消。",
            403,
        )
    resp = (session or requests.Session()).delete(
        f"{cfg.base_url}/posts/{post_id}",
        headers=_headers(cfg),
        timeout=30,
    )
    if resp.status_code in (200, 204):
        return {"ok": True, "post_id": post_id, "status": "cancelled"}
    if resp.status_code == 404:
        raise ZernioError(
            "Zernio 返回 404，无法确认排期已取消（可能是密钥权限不匹配或已被外部修改），请前往 Zernio 后台确认。",
            404,
        )
    _raise_for_response(resp, "取消 Zernio 排期")
    return {"ok": True, "post_id": post_id, "status": "cancelled"}


_job_store = PublishJobStore(subdir="publish_jobs", file_prefix="zernio_", provider="zernio")
_jobs = _job_store.jobs
_jobs_lock = _job_store.lock
_remember_job = _job_store.remember
_read_job = _job_store.read


def start_publish(req: ZernioPublishRequest) -> dict[str, Any]:
    return _job_store.start(req, _run_job, _remember_job, "zernio-publish")


def _run_job(job_id: str, req: ZernioPublishRequest) -> None:
    job = _read_job(job_id) or {
        "job_id": job_id,
        "provider": "zernio",
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": list(req.platforms),
    }
    if not job.get("platforms"):
        job["platforms"] = list(req.platforms)
    try:
        job.update(status="running", stage="export")
        _remember_job(job)
        result = publish_clip(req)
        job.update(
            status=result["status"],
            stage=result["status"],
            request_id=result["request_id"],
            post_id=result["post_id"],
            results=result.get("results") or [],
            result=result,
        )
        if result["status"] == "failed":
            job["error"] = next((r["error"] for r in job["results"] if r.get("error")), "Zernio 发布失败")[:500]
        if result.get("warning"):
            job["warning"] = result["warning"]
        _remember_job(job, suppress_disk_error=True)
    except ZernioError as exc:
        from backend.core.log_redaction import redact_text

        logger.warning("Zernio 发布未完成: status=%s reason=%s", exc.status_code, redact_text(str(exc))[:200])
        job.update(
            status="failed",
            error=str(exc)[:500],
            error_code=classify_zernio_error_code(exc.status_code, str(exc)),
        )
        if isinstance(exc.status_code, int) and 400 <= exc.status_code <= 599:
            job["http_status"] = exc.status_code
        if isinstance(exc.payload, dict) and exc.payload.get("accepted_post_id"):
            job["accepted_post_id"] = exc.payload["accepted_post_id"]
        _remember_job(job, suppress_disk_error=True)
    except Exception as exc:
        logger.exception("Zernio 发布失败")
        job.update(status="failed", error=str(exc)[:500], error_code="unexpected")
        _remember_job(job, suppress_disk_error=True)


def get_publish_job(job_id: str, refresh_remote: bool = True) -> dict[str, Any] | None:
    job, interrupted = _job_store.get_with_restart_guard(job_id, _read_job, _remember_job, suppress_disk_error=True)
    if not job or interrupted:
        return job
    if refresh_remote and job.get("status") == "submitted" and job.get("post_id"):
        try:
            remote = get_post_status(job["post_id"], project_id=job.get("project_id"))
            job["remote"] = remote
            if remote.get("results"):
                job["results"] = remote["results"]
        except (ZernioError, requests.RequestException, ValueError, OSError) as exc:
            job["remote"] = {"ok": False, "status": "unknown", "message": str(exc)[:300]}
    return job
