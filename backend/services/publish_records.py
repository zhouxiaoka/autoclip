"""Unified cross-project publish records store, remote status sync, surgical retry & batch-schedule."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from backend.core.path_utils import get_project_directory, get_projects_directory
from backend.services.publish_capabilities import PublishValidationError, validate_publish_request
from backend.services.publish_runner import get_publish_runner

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _infer_channel(raw: dict[str, Any]) -> str:
    prov = str(raw.get("channel") or raw.get("provider") or "").strip().lower()
    if prov in {"upload_post", "zernio", "bilibili", "bluesky", "local_launcher"}:
        return prov
    plats = [str(p).lower() for p in (raw.get("platforms") or [])]
    if plats == ["bilibili"]:
        return "bilibili"
    if plats == ["bluesky"] and raw.get("uri"):
        return "bluesky"
    if raw.get("post_id") and not raw.get("job_id"):
        return "zernio"
    return "upload_post"


def _normalize_results(raw: dict[str, Any]) -> list[dict[str, Any]]:
    raw_results = raw.get("results")
    out: list[dict[str, Any]] = []
    if isinstance(raw_results, list) and raw_results:
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            plat = str(item.get("platform") or "").strip().lower()
            if not plat:
                continue
            if item.get("status") in {"completed", "failed", "scheduled", "pending", "cancelled"}:
                st = str(item["status"])
            elif item.get("skipped"):
                st = "cancelled"
            elif item.get("success") is True:
                st = "completed"
            elif item.get("success") is False:
                st = "failed"
            else:
                st = str(raw.get("status") or "pending")
            out.append({
                "platform": plat,
                "status": st,
                "url": item.get("url") or None,
                "error": item.get("error") or (item.get("message") if st == "failed" else None),
            })
        return out

    # Synthesize per-platform rows from legacy records without explicit results list.
    raw_status = str(raw.get("status") or "submitted")
    url = raw.get("url") or (raw.get("response") or {}).get("url") if isinstance(raw.get("response"), dict) else raw.get("url")
    for plat in raw.get("platforms") or []:
        p = str(plat).strip().lower()
        if p:
            out.append({
                "platform": p,
                "status": raw_status,
                "url": url,
                "error": raw.get("error") if raw_status == "failed" else None,
            })
    return out


def _derive_overall_status(raw_status: str, results: list[dict[str, Any]]) -> str:
    if raw_status in {"cancelled", "interrupted"}:
        return raw_status
    if not results:
        return raw_status or "submitted"
    statuses = {r["status"] for r in results}
    if "failed" in statuses and ("completed" in statuses or "scheduled" in statuses):
        return "partial"
    if statuses == {"failed"}:
        return "failed"
    if statuses == {"completed"}:
        return "completed"
    return raw_status or "submitted"


def normalize_record(raw: dict[str, Any], *, project_id: str, project_name: str = "") -> dict[str, Any]:
    """Normalize any legacy or new publish record JSON into the unified calendar/detail schema."""
    record_id = str(raw.get("record_id") or raw.get("request_id") or "")
    channel = _infer_channel(raw)
    scheduled_at = raw.get("scheduled_at") or raw.get("scheduled_date") or None
    mode = str(raw.get("mode") or ("scheduled" if scheduled_at else "instant"))
    visibility = str(raw.get("visibility") or "private")
    results = _normalize_results(raw)
    status = _derive_overall_status(str(raw.get("status") or ("scheduled" if scheduled_at else "submitted")), results)
    platforms = [r["platform"] for r in results] or [str(p).lower() for p in (raw.get("platforms") or [])]

    return {
        "record_id": record_id,
        "request_id": record_id,  # legacy alias preserved
        "project_id": str(raw.get("project_id") or project_id),
        "project_name": project_name or str(raw.get("project_name") or ""),
        "clip_id": str(raw.get("clip_id") or ""),
        "output_variant_id": raw.get("output_variant_id") or None,
        "channel": channel,
        "provider": channel,  # legacy alias preserved
        "platforms": platforms,
        "title": str(raw.get("title") or ""),
        "visibility": visibility,
        "mode": mode,
        "scheduled_at": scheduled_at,
        "scheduled_date": scheduled_at,  # legacy alias preserved
        "status": status,
        "created_at": str(raw.get("created_at") or raw.get("submitted_at") or ""),
        "submitted_at": str(raw.get("submitted_at") or raw.get("created_at") or ""),
        "last_synced_at": raw.get("last_synced_at") or raw.get("last_update") or None,
        "results": results,
    }


def _iter_project_record_files(project_id: str | None = None) -> list[tuple[str, Path]]:
    pairs: list[tuple[str, Path]] = []
    if project_id:
        pub_dir = get_project_directory(project_id) / "output" / "publish"
        if pub_dir.is_dir():
            for path in pub_dir.glob("*.json"):
                pairs.append((project_id, path))
        return pairs

    root = get_projects_directory()
    if not root.is_dir():
        return pairs
    for proj_dir in root.iterdir():
        if not proj_dir.is_dir():
            continue
        pub_dir = proj_dir / "output" / "publish"
        if not pub_dir.is_dir():
            continue
        for path in pub_dir.glob("*.json"):
            pairs.append((proj_dir.name, path))
    return pairs


def _parse_iso_prefix(value: str | None) -> str:
    return str(value or "").strip()


def list_global_records(
    *,
    project_id: str | None = None,
    platform: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    project_names: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Query unified publish records across all projects (or one project) with optional filters."""
    names_map = project_names or {}
    plat_filter = platform.strip().lower() if platform else None
    if plat_filter == "twitter":
        plat_filter = "x"
    status_filter = status.strip().lower() if status else None
    from_key = _parse_iso_prefix(date_from)
    to_key = _parse_iso_prefix(date_to)

    out: list[dict[str, Any]] = []
    for pid, path in _iter_project_record_files(project_id):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        rec = normalize_record(raw, project_id=pid, project_name=names_map.get(pid, ""))
        if plat_filter and plat_filter not in rec["platforms"]:
            continue
        if status_filter and rec["status"].lower() != status_filter:
            continue
        pivot = _parse_iso_prefix(rec["scheduled_at"] or rec["created_at"])
        if from_key and pivot and pivot < from_key:
            continue
        if to_key and pivot and pivot[: len(to_key)] > to_key:
            continue
        out.append(rec)

    out.sort(key=lambda r: (r.get("scheduled_at") or r.get("created_at") or ""), reverse=True)
    return out


def find_record_file(record_id: str, project_id: str | None = None) -> tuple[Path, str, dict[str, Any]] | None:
    """Locate a publish record JSON file by `record_id` (`request_id`)."""
    rid = record_id.strip()
    if not rid or "/" in rid or "\\" in rid or ".." in rid:
        return None
    for pid, path in _iter_project_record_files(project_id):
        if path.stem == rid:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            if isinstance(raw, dict):
                return path, pid, raw
    return None


# Providers report in-progress work with their own status names. Storing one must not
# disqualify the record from the next sync, or it stays on that status forever.
_TERMINAL_SYNC_STATUSES = frozenset({
    "completed", "partial", "failed", "interrupted", "cancelled", "not_found",
})


def _is_past_due(iso_ts: str | None, now: datetime) -> bool:
    if not iso_ts:
        return False
    try:
        text = iso_ts.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc) <= now
    except ValueError:
        return False


def sync_records(
    *,
    project_id: str | None = None,
    record_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Refresh remote provider status for non-terminal or past-due `scheduled` records."""
    from backend.services import upload_post_publisher as up
    from backend.services import zernio_publisher as zernio

    now = datetime.now(timezone.utc)
    wanted = set(record_ids or [])
    synced: list[dict[str, Any]] = []

    for pid, path in _iter_project_record_files(project_id):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("record_id") or raw.get("request_id") or path.stem)
        if wanted and rid not in wanted:
            continue
        status = str(raw.get("status") or "").strip().lower()
        sched = raw.get("scheduled_at") or raw.get("scheduled_date")
        if status == "scheduled":
            eligible = _is_past_due(sched, now)
        else:
            eligible = bool(status) and status not in _TERMINAL_SYNC_STATUSES
        needs_sync = eligible or bool(wanted)
        if not needs_sync:
            continue

        channel = _infer_channel(raw)
        try:
            if channel == "upload_post" and rid:
                remote = up.get_status(rid, project_id=pid)
                raw["status"] = remote.get("status") or raw.get("status")
                if remote.get("results"):
                    raw["results"] = remote["results"]
                raw["last_synced_at"] = _now_iso()
                path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                synced.append(normalize_record(raw, project_id=pid))
            elif channel == "zernio" and raw.get("post_id"):
                remote = zernio.get_post_status(str(raw["post_id"]))
                raw["status"] = remote.get("status") or raw.get("status")
                if remote.get("results"):
                    raw["results"] = remote["results"]
                raw["last_synced_at"] = _now_iso()
                path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                synced.append(normalize_record(raw, project_id=pid))
        except Exception as exc:  # noqa: BLE001
            logger.debug("Publish record sync skipped for %s (%s)", rid, type(exc).__name__)

    return {"ok": True, "synced_count": len(synced), "records": synced}


def cancel_unified_record(record_id: str, *, project_id: str | None = None) -> dict[str, Any]:
    """Cancel a scheduled publish record or delete a failed/partial/cancelled local record."""
    found = find_record_file(record_id, project_id=project_id)
    if found is None:
        raise PublishValidationError("record_not_found", "没有找到这条发布记录", status_code=404)
    path, pid, raw = found
    status = str(raw.get("status") or "").lower()
    if status in {"failed", "partial", "partial_failed", "interrupted", "cancelled"}:
        path.unlink(missing_ok=True)
        return {"ok": True, "record_id": record_id, "status": "deleted"}
    channel = _infer_channel(raw)
    if channel == "bilibili":
        from backend.services import bilibili_publisher as bili
        return bili.cancel_record(pid, record_id)
    if channel == "zernio":
        from backend.services import zernio_publisher as zernio
        if raw.get("status") == "cancelled":
            return {"ok": True, "record_id": record_id, "status": "cancelled"}
        if raw.get("status") != "scheduled":
            raise PublishValidationError("not_cancellable", "只有还没发出的排期可以取消")
        post_id = str(raw.get("post_id") or "").strip()
        if not post_id:
            raise PublishValidationError("missing_remote_id", "这条排期没有远端编号，不能取消")
        zernio.cancel_post(post_id, expected_key_hash=raw.get("api_key_hash") or None)
        raw["status"] = "cancelled"
        raw["cancelled_at"] = _now_iso()
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "record_id": record_id, "status": "cancelled"}
    if channel == "upload_post":
        from backend.services import upload_post_publisher as up
        return up.cancel_record(pid, record_id)
    raise PublishValidationError("cancel_unsupported", f"通道 {channel} 不支持取消排期")


def retry_record(
    record_id: str,
    *,
    platforms: list[str] | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Retry a failed/partial/interrupted publish record for failed (or specified) platforms only."""
    found = find_record_file(record_id, project_id=project_id)
    if found is None:
        raise PublishValidationError("record_not_found", "没有找到这条发布记录", status_code=404)
    _path, pid, raw = found
    norm = normalize_record(raw, project_id=pid)
    channel = norm["channel"]

    if platforms:
        target_platforms = [str(p).strip().lower() for p in platforms if str(p).strip()]
    else:
        failed_only = [r["platform"] for r in norm["results"] if r["status"] == "failed"]
        target_platforms = failed_only or list(norm["platforms"])
    if not target_platforms:
        raise PublishValidationError("no_retry_platforms", "没有可重试的目标平台")

    validate_publish_request(
        channel,
        target_platforms,
        visibility=norm["visibility"],
        scheduled_date=None,  # retry dispatches immediately
        tiktok_consent=True,  # already consented on original submission
    )

    if channel == "upload_post":
        from backend.services import upload_post_publisher as up
        extra = {}
        if norm["visibility"] == "private":
            if "youtube" in target_platforms:
                extra["privacyStatus"] = "private"
            if "tiktok" in target_platforms:
                extra["privacy_level"] = "SELF_ONLY"
        started = up.start_publish(
            up.PublishRequest(
                project_id=pid,
                clip_id=norm["clip_id"],
                platforms=target_platforms,
                user=raw.get("user") or None,
                preset=raw.get("preset") or None,
                output_variant_id=norm["output_variant_id"],
                title=norm["title"] or None,
                extra=extra,
            )
        )
        return {"ok": True, "record_id": record_id, "channel": channel, "platforms": target_platforms, **started}

    if channel == "zernio":
        from backend.services import zernio_publisher as zernio
        started = zernio.start_publish(
            zernio.ZernioPublishRequest(
                project_id=pid,
                clip_id=norm["clip_id"],
                platforms=target_platforms,
                preset=raw.get("preset") or None,
                output_variant_id=norm["output_variant_id"],
                title=norm["title"] or None,
                visibility=norm["visibility"],
                tiktok_consent="tiktok" in target_platforms,
            )
        )
        return {"ok": True, "record_id": record_id, "channel": channel, "platforms": target_platforms, **started}

    if channel == "bilibili":
        from backend.services import bilibili_publisher as bili
        started = bili.start_publish(
            bili.BilibiliPublishRequest(
                project_id=pid,
                clip_id=norm["clip_id"],
                output_variant_id=norm["output_variant_id"],
                title=norm["title"] or None,
                visibility=norm["visibility"],
            )
        )
        return {"ok": True, "record_id": record_id, "channel": channel, "platforms": ["bilibili"], **started}

    if channel == "bluesky":
        from backend.services import bluesky_publisher as bsky
        started = bsky.start_publish(
            bsky.BlueskyPublishRequest(
                project_id=pid,
                clip_id=norm["clip_id"],
                output_variant_id=norm["output_variant_id"],
                title=norm["title"] or None,
            )
        )
        return {"ok": True, "record_id": record_id, "channel": channel, "platforms": ["bluesky"], **started}

    raise PublishValidationError("retry_unsupported", f"通道 {channel} 不支持自动重试")


def batch_schedule_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate every batch-schedule item upfront (Fail-Closed), then enqueue on PublishJobRunner."""
    if not items:
        raise PublishValidationError("empty_batch", "批量排期清单不能为空")

    # 1. Preflight ALL items before dispatching ANY outbound request
    for idx, item in enumerate(items):
        try:
            validate_publish_request(
                str(item.get("channel") or "upload_post"),
                list(item.get("platforms") or []),
                visibility=str(item.get("visibility") or "private"),
                scheduled_date=item.get("scheduled_date"),
                aspect=item.get("aspect"),
                title=item.get("title"),
                tiktok_consent=bool(item.get("tiktok_consent", False)),
            )
        except PublishValidationError as exc:
            raise PublishValidationError(
                exc.code,
                f"第 {idx + 1} 条排期校验失败：{exc.message}",
                status_code=exc.status_code,
                details={"index": idx, **exc.details},
            ) from exc

    # 2. Dispatch sequentially inside bounded PublishJobRunner
    def _dispatch_one(item: dict[str, Any]) -> dict[str, Any]:
        channel = str(item.get("channel") or "upload_post").strip().lower()
        platforms = list(item.get("platforms") or [])
        visibility = str(item.get("visibility") or "private")
        if channel == "upload_post":
            from backend.services import upload_post_publisher as up
            extra = dict(item.get("extra") or {})
            if visibility == "private":
                if "youtube" in platforms:
                    extra.setdefault("privacyStatus", "private")
                if "tiktok" in platforms:
                    extra.setdefault("privacy_level", "SELF_ONLY")
            return up.publish_clip(
                up.PublishRequest(
                    project_id=str(item["project_id"]),
                    clip_id=str(item["clip_id"]),
                    platforms=platforms,
                    user=item.get("user"),
                    preset=item.get("preset"),
                    output_variant_id=item.get("output_variant_id"),
                    title=item.get("title"),
                    description=item.get("description"),
                    scheduled_date=item.get("scheduled_date"),
                    timezone=item.get("timezone"),
                    extra=extra,
                )
            )
        if channel == "zernio":
            from backend.services import zernio_publisher as zernio
            return zernio.publish_clip(
                zernio.ZernioPublishRequest(
                    project_id=str(item["project_id"]),
                    clip_id=str(item["clip_id"]),
                    platforms=platforms,
                    preset=item.get("preset"),
                    output_variant_id=item.get("output_variant_id"),
                    title=item.get("title"),
                    description=item.get("description"),
                    scheduled_date=item.get("scheduled_date"),
                    timezone=item.get("timezone"),
                    visibility=visibility,
                    tiktok_consent=bool(item.get("tiktok_consent", False)),
                )
            )
        if channel == "bilibili":
            from backend.services import bilibili_publisher as bili
            return bili.publish_clip(
                bili.BilibiliPublishRequest(
                    project_id=str(item["project_id"]),
                    clip_id=str(item["clip_id"]),
                    output_variant_id=item.get("output_variant_id"),
                    title=item.get("title"),
                    description=item.get("description"),
                    scheduled_date=item.get("scheduled_date"),
                    timezone=item.get("timezone"),
                    visibility=visibility,
                    tid=int(item.get("tid") or 21),
                )
            )
        raise PublishValidationError("unsupported_channel", f"不支持批量排期通道: {channel}")

    return get_publish_runner().start_batch_schedule(items, _dispatch_one)
