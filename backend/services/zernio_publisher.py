"""
海外多平台统一发布网关 — Zernio (getlate.dev)。

免费档自带 2 个社交账号（含 TikTok），使用单 API Key 通过统一 REST API
分发到 YouTube / TikTok / Instagram / X / LinkedIn / Threads / Bluesky 等。

接口契约（https://zernio.com/api/v1，Authorization: Bearer <key>）：
    GET    /accounts        读取已连接的海外账号及 accountId
    POST   /media/presign   申请直传预签名 URL（uploadUrl / publicUrl）
    PUT    <uploadUrl>      直接上传本地 mp4（不带 Authorization 头）
    POST   /posts           立即发布（publishNow=true）或定时排期（scheduledFor）
    GET    /posts/{id}      查询各平台最终状态与链接
    DELETE /posts/{id}      取消已排期任务

视频剪辑仍在本地完成，仅上传成片 mp4。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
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

DEFAULT_API_BASE = "https://zernio.com/api/v1"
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


def _is_desktop_mode() -> bool:
    return os.getenv("AUTOCLIP_DESKTOP_MODE", "").strip().lower() in ("1", "true", "yes")


def load_config() -> ZernioConfig:
    """加载 Zernio 配置。

    桌面端模式下用户通过 UI 显式保存到本地 zernio.json 的 Key 优先于残留环境变量；
    非桌面端（CLI / Docker / Web 源码）维持环境变量（ZERNIO_API_KEY / LATE_API_KEY）优先。
    """
    env_base = (os.getenv("ZERNIO_API_BASE") or os.getenv("LATE_API_BASE") or "").strip()
    env_key = (os.getenv("ZERNIO_API_KEY") or os.getenv("LATE_API_KEY") or "").strip()
    data = read_secret_json(config_path())
    file_key = str(data.get("api_key") or "").strip()
    file_base = str(data.get("base_url") or "").strip()
    if _is_desktop_mode():
        if file_key:
            return ZernioConfig(api_key=file_key, base_url=(file_base or env_base or DEFAULT_API_BASE).rstrip("/"), source="file")
        if env_key:
            return ZernioConfig(api_key=env_key, base_url=(env_base or DEFAULT_API_BASE).rstrip("/"), source="env")
        return ZernioConfig(base_url=(file_base or env_base or DEFAULT_API_BASE).rstrip("/"), source="none")
    if env_key:
        return ZernioConfig(api_key=env_key, base_url=(env_base or DEFAULT_API_BASE).rstrip("/"), source="env")
    if file_key:
        return ZernioConfig(api_key=file_key, base_url=(env_base or file_base or DEFAULT_API_BASE).rstrip("/"), source="file")
    return ZernioConfig(base_url=(env_base or DEFAULT_API_BASE).rstrip("/"), source="none")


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


def _extract_privacy_options(row: dict[str, Any]) -> list[str]:
    candidates = [
        row.get("privacy_level_options"),
        row.get("allowedPrivacyLevels"),
    ]
    for nested_key in ("creatorInfo", "creator_info", "metadata"):
        nested = row.get(nested_key)
        if isinstance(nested, dict):
            candidates.append(nested.get("privacy_level_options"))
            candidates.append(nested.get("allowedPrivacyLevels"))
    for raw in candidates:
        if isinstance(raw, list) and raw:
            opts = [str(item).strip() for item in raw if str(item).strip()]
            if opts:
                return opts
    return []


def _parse_accounts(payload: Any) -> list[dict[str, Any]]:
    raw_list: list[Any] = []
    if isinstance(payload, list):
        raw_list = payload
    elif isinstance(payload, dict):
        for key in ("accounts", "data", "items"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                raw_list = candidate
                break
    out: list[dict[str, Any]] = []
    for row in raw_list:
        if not isinstance(row, dict):
            continue
        account_id = str(row.get("_id") or row.get("id") or row.get("accountId") or "").strip()
        platform = normalize_platform(str(row.get("platform") or row.get("provider") or ""))
        if not account_id or not platform:
            continue
        username = str(
            row.get("username") or row.get("handle") or row.get("screenName") or ""
        ).strip()
        display_name = str(
            row.get("displayName") or row.get("display_name") or row.get("name") or username
        ).strip()
        status_str = str(row.get("status") or "").strip().lower()
        is_active = row.get("isActive")
        needs_reconnect = bool(
            row.get("reauthRequired")
            or row.get("needsReconnect")
            or status_str in ("expired", "disconnected", "error", "reconnect_required")
            or is_active is False
        )
        privacy_options = _extract_privacy_options(row)
        out.append({
            "account_id": account_id,
            "platform": platform,
            "username": username,
            "display_name": display_name or platform,
            "active": not needs_reconnect,
            "needs_reconnect": needs_reconnect,
            **({"privacy_options": privacy_options} if privacy_options else {}),
        })
    return out


def list_accounts(
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """GET /accounts 读取所有已绑定的海外社交账号。"""
    cfg = _require(config)
    resp = (session or requests.Session()).get(
        f"{cfg.base_url}/accounts",
        headers=_headers(cfg),
        timeout=30,
    )
    payload = _raise_for_response(resp, "读取 Zernio 账号列表")
    return _parse_accounts(payload)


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
    post = payload.get("post") if isinstance(payload.get("post"), dict) else payload
    raw_platforms = post.get("platforms") if isinstance(post.get("platforms"), list) else []
    results: list[dict[str, Any]] = []
    for row in raw_platforms:
        if not isinstance(row, dict):
            continue
        platform = normalize_platform(str(row.get("platform") or ""))
        if not platform:
            continue
        status = str(row.get("status") or "").strip().lower()
        url = _http_url(row.get("platformPostUrl") or row.get("postUrl") or row.get("url"))
        error = row.get("errorMessage") or row.get("error")
        success = status in ("published", "completed", "scheduled", "success") or (bool(url) and not error)
        if not status:
            status = "completed" if success else ("failed" if error else "pending")
        elif status == "published":
            status = "completed"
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
        top_status = str(post.get("status") or "submitted").lower()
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


def _validate_schedule_window(scheduled_date: str, tz_name: str | None) -> None:
    raw = scheduled_date.strip()
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ZernioError(f"定时时间格式无效: {scheduled_date}", 400) from exc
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


def _upload_presigned_video(
    http: requests.Session,
    cfg: ZernioConfig,
    video_path: Path,
) -> str:
    try:
        presign_resp = http.post(
            f"{cfg.base_url}/media/presign",
            headers={**_headers(cfg), "Content-Type": "application/json"},
            json={"filename": video_path.name, "contentType": "video/mp4"},
            timeout=(15, 30),
        )
    except requests.exceptions.RequestException as exc:
        raise ZernioError(f"申请 Zernio 上传地址网络超时或连接失败，请检查网络后重试: {exc}") from None
    presign_data = _raise_for_response(presign_resp, "申请 Zernio 上传地址")
    if not isinstance(presign_data, dict):
        raise ZernioError("Zernio 预签名接口返回格式异常")
    upload_url = _http_url(presign_data.get("uploadUrl") or presign_data.get("upload_url"))
    public_url = _http_url(presign_data.get("publicUrl") or presign_data.get("public_url") or presign_data.get("url"))
    if not upload_url or not upload_url.startswith("https://") or not public_url:
        raise ZernioError("Zernio 未返回有效的 HTTPS uploadUrl / publicUrl")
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
    return public_url


def _resolve_tiktok_privacy(visibility: str, allowed_options: Sequence[str] | None) -> str:
    desired = "SELF_ONLY" if visibility == "private" else "PUBLIC_TO_EVERYONE"
    if not allowed_options:
        return desired
    normalized = [str(opt).strip() for opt in allowed_options if str(opt).strip()]
    if desired in normalized:
        return desired
    raise ZernioError(
        f"当前 TikTok 账号不支持可见范围 {desired}（仅允许：{', '.join(normalized)}）。",
        400,
    )


def _platform_entry(
    platform: str,
    account: dict[str, Any],
    title: str,
    visibility: str,
) -> dict[str, Any]:
    outbound_platform = _OUTBOUND_PLATFORM_MAP.get(platform, platform)
    specific: dict[str, Any] = {}
    if platform == "youtube":
        specific["title"] = title[:YOUTUBE_TITLE_LIMIT]
        specific["visibility"] = "private" if visibility == "private" else "public"
    elif platform == "tiktok":
        privacy = _resolve_tiktok_privacy(visibility, account.get("privacy_options"))
        specific["tiktokSettings"] = {
            "privacy_level": privacy,
            "allow_comment": True,
            "allow_duet": True,
            "allow_stitch": True,
            "content_preview_confirmed": True,
            "express_consent_given": True,
        }
    entry: dict[str, Any] = {"platform": outbound_platform, "accountId": account["account_id"]}
    if specific:
        entry["platformSpecificData"] = specific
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

    if req.scheduled_date:
        _validate_schedule_window(req.scheduled_date, req.timezone)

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

    # Pre-validate platform-specific entries (e.g. TikTok allowed privacy levels) before uploading video
    if "tiktok" in platforms:
        _resolve_tiktok_privacy(req.visibility, active_by_platform["tiktok"].get("privacy_options"))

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
    if req.scheduled_date:
        payload["scheduledFor"] = req.scheduled_date
        if req.timezone:
            payload["timezone"] = req.timezone
        payload["publishNow"] = False
    else:
        payload["publishNow"] = True

    resp = http.post(
        f"{cfg.base_url}/posts",
        headers={**_headers(cfg), "Content-Type": "application/json"},
        json=payload,
        timeout=(15, 60),
    )
    data = _raise_for_response(resp, "Zernio 提交发布")
    if not isinstance(data, dict):
        raise ZernioError("Zernio 提交发布返回格式异常，缺少帖子编号（post_id）。")
    post_obj = data.get("post") if isinstance(data.get("post"), dict) else data
    post_id = str(post_obj.get("_id") or post_obj.get("id") or data.get("postId") or "").strip()
    if not post_id:
        raise ZernioError(
            "Zernio 未返回有效的帖子编号（post_id），已中止本地记录以避免错乱，请前往 Zernio 后台确认是否已创建帖子。",
            502,
            data,
        )
    request_id = f"zernio_{post_id}"
    results = _parse_post_results(data, platforms)
    raw_status = str(post_obj.get("status") or "").lower()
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


def get_post_status(
    post_id: str,
    config: ZernioConfig | None = None,
    session: requests.Session | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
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
    post_obj = data.get("post") if isinstance(data.get("post"), dict) else data
    raw_status = str(post_obj.get("status") or "processing").lower()
    results = _parse_post_results(data)
    status = "completed" if raw_status == "published" else raw_status
    final = raw_status in _FINAL_POST_STATUSES or (
        bool(results) and all(r.get("status") in ("completed", "failed", "scheduled", "skipped") for r in results)
    )
    out = {
        "ok": status != "failed",
        "request_id": f"zernio_{post_id}",
        "status": status,
        "final": final,
        "results": results,
        "message": post_obj.get("errorMessage") or post_obj.get("message"),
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
