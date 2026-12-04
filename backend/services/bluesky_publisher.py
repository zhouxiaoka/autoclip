"""
Bluesky ATProto 原生直连发布（零第三方网关、零额外 SDK 依赖）。

使用 Bluesky Handle + App Password（https://bsky.app/settings/app-passwords）
通过纯 HTTP XRPC 完成视频上传与发帖：
    1. POST {pds}/xrpc/com.atproto.server.createSession
    2. GET  {pds}/xrpc/com.atproto.server.getServiceAuth?aud=did:web:{pds_host}&lxm=com.atproto.repo.uploadBlob
    3. POST https://video.bsky.app/xrpc/app.bsky.video.uploadVideo?did={did}&name={filename}
    4. GET  https://video.bsky.app/xrpc/app.bsky.video.getJobStatus?jobId={jobId}
    5. POST {pds}/xrpc/com.atproto.repo.createRecord  (app.bsky.feed.post + app.bsky.embed.video)

凭证仅保存在本机数据目录 bluesky.json（权限 0600），支持环境变量 BLUESKY_HANDLE / BLUESKY_APP_PASSWORD。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from backend.services.upload_post_publisher import _write_record

logger = logging.getLogger(__name__)

DEFAULT_PDS_URL = "https://bsky.social"
VIDEO_SERVICE_URL = "https://video.bsky.app"
CONFIG_FILENAME = "bluesky.json"
POST_TEXT_LIMIT = 300
VIDEO_POLL_INTERVAL_SEC = 2.0
VIDEO_POLL_TIMEOUT_SEC = 300.0


class BlueskyError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


@dataclass
class BlueskyConfig:
    handle: str = ""
    app_password: str = ""
    did: str = ""
    pds_url: str = DEFAULT_PDS_URL
    source: str = "none"  # env / file / none

    @property
    def configured(self) -> bool:
        return bool(self.handle and self.app_password)

    def public(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "source": self.source,
            "handle": self.handle,
            "did": self.did,
            "pds_url": self.pds_url,
        }


def config_path() -> Path:
    from backend.core.path_utils import get_data_directory
    return get_data_directory() / CONFIG_FILENAME


def _validate_pds_url(url: str | None) -> str:
    cleaned = (url or DEFAULT_PDS_URL).strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise BlueskyError("PDS 地址必须是合法的 https:// 域名", 400)
    return cleaned


def normalize_handle(raw: str) -> str:
    handle = (raw or "").strip().lstrip("@")
    if handle and "." not in handle:
        handle = f"{handle}.bsky.social"
    return handle


def load_config() -> BlueskyConfig:
    env_handle = normalize_handle(os.getenv("BLUESKY_HANDLE") or "")
    env_pass = (os.getenv("BLUESKY_APP_PASSWORD") or "").strip()
    env_pds = (os.getenv("BLUESKY_PDS_URL") or "").strip()
    file_data: dict[str, Any] = {}
    path = config_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                file_data = raw
        except (OSError, ValueError) as exc:
            logger.warning("读取 %s 失败: %s", path, exc)

    if env_handle and env_pass:
        try:
            env_pds_url = _validate_pds_url(env_pds) if env_pds else DEFAULT_PDS_URL
        except BlueskyError:
            env_pds_url = DEFAULT_PDS_URL
        return BlueskyConfig(
            handle=env_handle,
            app_password=env_pass,
            did="",
            pds_url=env_pds_url,
            source="env",
        )
    file_handle = normalize_handle(str(file_data.get("handle") or ""))
    file_pass = str(file_data.get("app_password") or "").strip()
    if file_handle and file_pass:
        raw_file_pds = env_pds or str(file_data.get("pds_url") or DEFAULT_PDS_URL)
        try:
            file_pds_url = _validate_pds_url(raw_file_pds)
        except BlueskyError:
            file_pds_url = DEFAULT_PDS_URL
        return BlueskyConfig(
            handle=file_handle,
            app_password=file_pass,
            did=str(file_data.get("did") or ""),
            pds_url=file_pds_url,
            source="file",
        )
    return BlueskyConfig(pds_url=DEFAULT_PDS_URL, source="none")


def save_config(handle: str, app_password: str, did: str = "", pds_url: str = DEFAULT_PDS_URL) -> BlueskyConfig:
    cleaned_handle = normalize_handle(handle)
    cleaned_pass = (app_password or "").strip()
    if not cleaned_handle or not cleaned_pass:
        raise BlueskyError("Bluesky Handle 与 App Password 不能为空", 400)
    validated_pds = _validate_pds_url(pds_url)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "handle": cleaned_handle,
        "app_password": cleaned_pass,
        "did": did,
        "pds_url": validated_pds,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return load_config()


def clear_config() -> None:
    path = config_path()
    if path.exists():
        path.unlink()


def _user_agent() -> str:
    version = os.getenv("AUTOCLIP_APP_VERSION", "dev")
    return f"autoclip/{version} (+https://github.com/zhouxiaoka/autoclip)"


def _raise_for_response(resp: requests.Response, what: str) -> dict[str, Any]:
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": (resp.text or "")[:400]}
    if resp.status_code >= 400:
        msg = payload.get("message") or payload.get("error") if isinstance(payload, dict) else None
        if resp.status_code == 401:
            msg = msg or "Bluesky Handle 或 App Password 无效"
        raise BlueskyError(f"{what}失败（HTTP {resp.status_code}）: {msg or payload}", resp.status_code, payload)
    return payload if isinstance(payload, dict) else {"data": payload}


def _extract_pds_from_diddoc(did_doc: Any, fallback: str) -> str:
    if not isinstance(did_doc, dict):
        return fallback
    for svc in did_doc.get("service") or []:
        if not isinstance(svc, dict):
            continue
        if svc.get("id") == "#atproto_pds" or svc.get("type") == "AtprotoPersonalDataServer":
            endpoint = str(svc.get("serviceEndpoint") or "").strip().rstrip("/")
            if endpoint.startswith("https://"):
                return endpoint
    return fallback


def create_session(
    handle: str,
    app_password: str,
    pds_url: str = DEFAULT_PDS_URL,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """向 PDS 申请 ATProto session，并解析账号真实 PDS 端点。"""
    cleaned_handle = normalize_handle(handle)
    cleaned_pass = (app_password or "").strip()
    if not cleaned_handle or not cleaned_pass:
        raise BlueskyError("Bluesky Handle 与 App Password 不能为空", 400)
    base_pds = _validate_pds_url(pds_url)
    http = session or requests.Session()
    resp = http.post(
        f"{base_pds}/xrpc/com.atproto.server.createSession",
        headers={"Content-Type": "application/json", "User-Agent": _user_agent()},
        json={"identifier": cleaned_handle, "password": cleaned_pass},
        timeout=20,
    )
    data = _raise_for_response(resp, "Bluesky 登录")
    access_jwt = str(data.get("accessJwt") or "").strip()
    did = str(data.get("did") or "").strip()
    resolved_handle = str(data.get("handle") or cleaned_handle).strip()
    if not access_jwt or not did:
        raise BlueskyError("Bluesky 登录响应缺少 accessJwt 或 did")
    resolved_pds = _extract_pds_from_diddoc(data.get("didDoc"), base_pds)
    return {
        "access_jwt": access_jwt,
        "did": did,
        "handle": resolved_handle,
        "pds_url": resolved_pds,
    }


def verify_credentials(
    handle: str,
    app_password: str,
    pds_url: str = DEFAULT_PDS_URL,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    auth = create_session(handle, app_password, pds_url=pds_url, session=session)
    return {
        "ok": True,
        "handle": auth["handle"],
        "did": auth["did"],
        "pds_url": auth["pds_url"],
    }


def build_post_text(title: str | None, description: str | None) -> str:
    parts = [p.strip() for p in (title, description) if p and p.strip()]
    if len(parts) == 2 and parts[0] in parts[1]:
        text = parts[1]
    else:
        text = "\n\n".join(parts)
    if len(text) > POST_TEXT_LIMIT:
        text = text[: POST_TEXT_LIMIT - 1].rstrip() + "…"
    return text


def _get_service_auth(
    http: requests.Session,
    pds_url: str,
    access_jwt: str,
) -> str:
    pds_host = urlparse(pds_url).hostname or "bsky.social"
    exp = int(time.time()) + 1800
    resp = http.get(
        f"{pds_url}/xrpc/com.atproto.server.getServiceAuth",
        headers={"Authorization": f"Bearer {access_jwt}", "User-Agent": _user_agent()},
        params={
            "aud": f"did:web:{pds_host}",
            "lxm": "com.atproto.repo.uploadBlob",
            "exp": exp,
        },
        timeout=20,
    )
    data = _raise_for_response(resp, "获取 Bluesky 视频上传授权")
    token = str(data.get("token") or "").strip()
    if not token:
        raise BlueskyError("Bluesky getServiceAuth 未返回 token")
    return token


def _upload_video_to_service(
    http: requests.Session,
    service_token: str,
    did: str,
    video_path: Path,
    *,
    poll_interval_sec: float = VIDEO_POLL_INTERVAL_SEC,
    poll_timeout_sec: float = VIDEO_POLL_TIMEOUT_SEC,
) -> dict[str, Any]:
    with video_path.open("rb") as handle:
        resp = http.post(
            f"{VIDEO_SERVICE_URL}/xrpc/app.bsky.video.uploadVideo",
            headers={
                "Authorization": f"Bearer {service_token}",
                "Content-Type": "video/mp4",
                "User-Agent": _user_agent(),
            },
            params={"did": did, "name": video_path.name},
            data=handle,
            timeout=(30, 600),
        )
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": (resp.text or "")[:400]}
    # HTTP 409 already_exists 可能直接带可用 blob，或带 jobId 供继续轮询
    if resp.status_code == 409 and isinstance(payload, dict):
        nested = payload.get("jobStatus") if isinstance(payload.get("jobStatus"), dict) else {}
        existing_blob = payload.get("blob") or nested.get("blob")
        if isinstance(existing_blob, dict):
            return existing_blob
        if payload.get("jobId") or nested.get("jobId"):
            job_status: dict[str, Any] = {
                "jobId": payload.get("jobId") or nested.get("jobId"),
                "state": "JOB_STATE_CREATED",
            }
        else:
            msg = payload.get("message") or payload.get("error")
            raise BlueskyError(f"上传视频到 Bluesky 失败（HTTP 409）: {msg or payload}", 409, payload)
    elif resp.status_code >= 400:
        msg = payload.get("message") or payload.get("error") if isinstance(payload, dict) else None
        raise BlueskyError(f"上传视频到 Bluesky 失败（HTTP {resp.status_code}）: {msg or payload}", resp.status_code, payload)
    else:
        job_status = payload.get("jobStatus") if isinstance(payload.get("jobStatus"), dict) else payload

    if isinstance(job_status, dict) and isinstance(job_status.get("blob"), dict):
        return job_status["blob"]

    job_id = str(job_status.get("jobId") or "").strip() if isinstance(job_status, dict) else ""
    if not job_id:
        raise BlueskyError("Bluesky 视频服务未返回 jobId")

    deadline = time.monotonic() + poll_timeout_sec
    while True:
        status_resp = http.get(
            f"{VIDEO_SERVICE_URL}/xrpc/app.bsky.video.getJobStatus",
            headers={"Authorization": f"Bearer {service_token}", "User-Agent": _user_agent()},
            params={"jobId": job_id},
            timeout=20,
        )
        try:
            raw_status = status_resp.json()
        except ValueError:
            raw_status = {"raw": (status_resp.text or "")[:400]}
        info = raw_status.get("jobStatus") if isinstance(raw_status, dict) and isinstance(raw_status.get("jobStatus"), dict) else (raw_status if isinstance(raw_status, dict) else {})
        # Bluesky 文档：already_exists 在 getJobStatus 中仍可携带可用 blob
        if isinstance(info.get("blob"), dict):
            return info["blob"]
        if status_resp.status_code >= 400:
            msg = info.get("message") or info.get("error")
            raise BlueskyError(f"查询 Bluesky 视频处理状态失败（HTTP {status_resp.status_code}）: {msg or raw_status}", status_resp.status_code, raw_status)
        state = str(info.get("state") or "").upper()
        if state in ("JOB_STATE_FAILED", "FAILED"):
            raise BlueskyError(f"Bluesky 视频转码失败: {info.get('error') or info.get('message') or '未知错误'}")
        if time.monotonic() >= deadline:
            raise BlueskyError("等待 Bluesky 视频转码超时，请稍后重试。")
        time.sleep(poll_interval_sec)


@dataclass
class BlueskyPublishRequest:
    project_id: str
    clip_id: str
    preset: str | None = None
    output_variant_id: str | None = None
    title: str | None = None
    description: str | None = None
    subtitles: bool = True
    title_card: bool = True
    scheduled_date: str | None = None
    timezone: str | None = None
    visibility: str = "public"


def publish_clip(
    req: BlueskyPublishRequest,
    config: BlueskyConfig | None = None,
    session: requests.Session | None = None,
    *,
    poll_interval_sec: float = VIDEO_POLL_INTERVAL_SEC,
    poll_timeout_sec: float = VIDEO_POLL_TIMEOUT_SEC,
) -> dict[str, Any]:
    """导出（或复用成品变体）并通过 ATProto 直发到 Bluesky。"""
    from backend.services.publish_export import (
        ExportRequest,
        export_clip,
        load_clip_meta,
    )

    if req.visibility != "public":
        raise BlueskyError("Bluesky 帖子固定公开，无法设为「仅自己可见」。请将可见范围切为「公开」后再发布。", 400)
    if req.scheduled_date:
        raise BlueskyError("Bluesky 直连暂不支持定时发布，请选择「现在发」或通过海外聚合通道排期。", 400)

    cfg = config or load_config()
    if not cfg.configured:
        raise BlueskyError("还没有配置 Bluesky 账号（Handle + App Password）。", 400)

    preset = req.preset or "douyin"
    if req.output_variant_id:
        from backend.services.studio.publishing import output_variant_meta
        clip = output_variant_meta(req.project_id, req.output_variant_id)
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
    title = (req.title or post_meta.get("title") or clip.get("generated_title") or clip.get("title") or clip.get("outline") or f"Clip {req.clip_id}").strip()
    post_text = build_post_text(title, req.description)

    video_path = Path(export["path"])
    if not video_path.exists() or video_path.stat().st_size == 0:
        raise BlueskyError(f"成片不存在或为空: {video_path}")

    http = session or requests.Session()
    auth = create_session(cfg.handle, cfg.app_password, pds_url=cfg.pds_url, session=http)
    service_token = _get_service_auth(http, auth["pds_url"], auth["access_jwt"])
    blob_ref = _upload_video_to_service(
        http,
        service_token,
        auth["did"],
        video_path,
        poll_interval_sec=poll_interval_sec,
        poll_timeout_sec=poll_timeout_sec,
    )

    is_landscape = str(export.get("preset") or "") in ("bilibili", "youtube_long", "x", "linkedin", "original")
    aspect_ratio = {"width": 16, "height": 9} if is_landscape else {"width": 9, "height": 16}

    created_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    record_body = {
        "repo": auth["did"],
        "collection": "app.bsky.feed.post",
        "record": {
            "$type": "app.bsky.feed.post",
            "text": post_text,
            "createdAt": created_at,
            "embed": {
                "$type": "app.bsky.embed.video",
                "video": blob_ref,
                "aspectRatio": aspect_ratio,
            },
        },
    }
    post_resp = http.post(
        f"{auth['pds_url']}/xrpc/com.atproto.repo.createRecord",
        headers={
            "Authorization": f"Bearer {auth['access_jwt']}",
            "Content-Type": "application/json",
            "User-Agent": _user_agent(),
        },
        json=record_body,
        timeout=30,
    )
    created = _raise_for_response(post_resp, "发布 Bluesky 帖子")
    uri = str(created.get("uri") or "")
    rkey = uri.rsplit("/", 1)[-1] if "/" in uri else str(uuid.uuid4())
    post_url = f"https://bsky.app/profile/{auth['handle']}/post/{rkey}"
    request_id = f"bluesky_{rkey}"

    results = [{
        "platform": "bluesky",
        "success": True,
        "status": "completed",
        "url": post_url,
        "message": None,
        "error": None,
        "skipped": False,
        "fallback_to_inbox": False,
    }]
    record = {
        "request_id": request_id,
        "provider": "bluesky",
        "uri": uri,
        "cid": created.get("cid"),
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": ["bluesky"],
        "user": auth["handle"],
        "title": title,
        "preset": export.get("preset", preset),
        "path": str(video_path),
        **({"output_variant_id": req.output_variant_id, "strategy_id": clip["strategy_id"]} if req.output_variant_id else {}),
        **({"studio_job_id": clip["studio_job_id"], "revision": clip["revision"]} if clip.get("source_type") == "studio" else {}),
        "scheduled_date": None,
        "submitted_at": datetime.now(UTC).isoformat(),
        "status": "completed",
        "results": results,
    }
    record_warning: str | None = None
    try:
        _write_record(req.project_id, record)
    except OSError as exc:
        logger.warning("Bluesky 已发布（%s），但本地写入记录失败: %s", post_url, exc)
        record_warning = f"Bluesky 已发布（{post_url}），但本地写入记录失败：{exc}。请勿重复提交。"
    out = {
        "ok": True,
        "provider": "bluesky",
        "request_id": request_id,
        "uri": uri,
        "url": post_url,
        "handle": auth["handle"],
        "project_id": req.project_id,
        "clip_id": req.clip_id,
        "platforms": ["bluesky"],
        "title": title,
        "status": "completed",
        "results": results,
    }
    if record_warning:
        out["warning"] = record_warning
    return out


_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def _jobs_dir() -> Path:
    from backend.core.path_utils import get_data_directory
    directory = get_data_directory() / "publish_jobs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _remember_job(job: dict[str, Any], *, suppress_disk_error: bool = False) -> None:
    stored = dict(job)
    with _jobs_lock:
        _jobs[stored["job_id"]] = stored
        try:
            path = _jobs_dir() / f"bluesky_{stored['job_id']}.json"
            path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
        except OSError:
            if not suppress_disk_error:
                raise


def _read_job(job_id: str) -> dict[str, Any] | None:
    with _jobs_lock:
        cached = _jobs.get(job_id)
        if cached is not None:
            return dict(cached)
    path = _jobs_dir() / f"bluesky_{job_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def start_publish(req: BlueskyPublishRequest) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    _remember_job({
        "job_id": job_id,
        "provider": "bluesky",
        "status": "queued",
        "project_id": req.project_id,
        "clip_id": req.clip_id,
    })
    threading.Thread(
        target=_run_job,
        args=(job_id, req),
        daemon=True,
        name=f"bluesky-publish-{job_id[:8]}",
    ).start()
    return {"ok": True, "job_id": job_id, "status": "queued"}


def _run_job(job_id: str, req: BlueskyPublishRequest) -> None:
    job = _read_job(job_id) or {"job_id": job_id, "provider": "bluesky", "project_id": req.project_id, "clip_id": req.clip_id}
    try:
        job.update(status="running", stage="export")
        _remember_job(job)
        result = publish_clip(req)
        job.update(
            status="completed",
            stage="completed",
            request_id=result["request_id"],
            url=result["url"],
            results=result["results"],
            result=result,
        )
        if result.get("warning"):
            job["warning"] = result["warning"]
        _remember_job(job, suppress_disk_error=True)
    except Exception as exc:
        logger.exception("Bluesky 发布失败")
        job.update(status="failed", error=str(exc)[:500])
        _remember_job(job, suppress_disk_error=True)


def get_publish_job(job_id: str) -> dict[str, Any] | None:
    job = _read_job(job_id)
    if not job:
        return None
    with _jobs_lock:
        alive = job_id in _jobs
    if not alive and job.get("status") in {"queued", "running"}:
        job["status"] = "failed"
        job["error"] = "发布进程已中断，请再发一次。"
        _remember_job(job, suppress_disk_error=True)
    return job
