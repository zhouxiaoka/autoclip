"""Read-only local Creator Wrapped aggregation & pure-local SVG QR generator (v1.8.0).

Privacy invariant:
- Never exposes file paths, video titles, usernames, API keys, or any PII.
- Never fabricates global percentile rankings (only truthful local milestones).
- Share hash payload contains strictly bounded numbers and public template slugs.
"""

from __future__ import annotations

import base64
from collections import Counter
from datetime import datetime, timedelta, timezone, tzinfo
import io
import json
import re
from typing import Any
import zlib
from zoneinfo import ZoneInfo

import qrcode
import qrcode.image.svg
from sqlalchemy.orm import Session

from backend.models.clip import Clip, ClipStatus
from backend.models.project import Project
from backend.services.studio.templates.spec import is_valid_template_slug

ALLOWED_PERIODS = ("all", "year", "month")
_REF_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_WRAPPED_PREFIX = "v1."


def milestone_for_clips(total_clips: int) -> str:
    """Map real local clip count to an honest milestone code (never fake global rank)."""
    if total_clips >= 100:
        return "clips_100"
    if total_clips >= 40:
        return "clips_40"
    if total_clips >= 20:
        return "clips_20"
    if total_clips >= 10:
        return "clips_10"
    if total_clips >= 5:
        return "clips_5"
    if total_clips >= 1:
        return "first_clip"
    return "none"


def encode_wrapped_payload(compact: dict[str, Any]) -> str:
    """Encode compact wrapped JSON into `v1.<base64url(raw-deflate)>`."""
    raw_json = json.dumps(compact, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    compressor = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
    compressed = compressor.compress(raw_json) + compressor.flush()
    b64 = base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
    return f"{_WRAPPED_PREFIX}{b64}"


def decode_wrapped_payload(payload: str) -> dict[str, Any]:
    """Decode `v1.<base64url(raw-deflate)>` back into the compact dict."""
    if not isinstance(payload, str) or not payload.startswith(_WRAPPED_PREFIX):
        raise ValueError("Unsupported wrapped payload version")
    encoded = payload[len(_WRAPPED_PREFIX):]
    padding = "=" * (-len(encoded) % 4)
    compressed = base64.urlsafe_b64decode(encoded + padding)
    raw = zlib.decompress(compressed, wbits=-15)
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Invalid wrapped payload object")
    return parsed


def _viewer_zone(timezone_name: str | None) -> tzinfo:
    """Zone of the browser showing the card; UTC when it sent none or one we cannot resolve."""
    if not timezone_name:
        return timezone.utc
    try:
        return ZoneInfo(timezone_name)
    except (KeyError, OSError, ValueError):  # unknown name, a folder such as "Asia", unsafe path
        return timezone.utc


def _in_zone(dt: datetime | None, zone: tzinfo) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:  # SQLite drops the offset of the stored UTC time
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(zone)


def _extract_template_slug(clip: Clip, project: Project | None) -> str | None:
    candidates: list[Any] = []
    if isinstance(clip.clip_metadata, dict):
        candidates.extend([
            clip.clip_metadata.get("html_template"),
            clip.clip_metadata.get("template_id"),
        ])
    if project is not None and isinstance(project.processing_config, dict):
        cfg = project.processing_config
        candidates.append(cfg.get("html_template"))
        creative = cfg.get("creative")
        if isinstance(creative, dict):
            candidates.append(creative.get("html_template"))
    for raw in candidates:
        if isinstance(raw, str):
            slug = raw.strip().lower()
            if is_valid_template_slug(slug):
                return slug
    return None


def _longest_streak(day_ordinals: set[int]) -> int:
    if not day_ordinals:
        return 0
    longest = 0
    for day in day_ordinals:
        if (day - 1) not in day_ordinals:
            cur = day
            length = 1
            while (cur + 1) in day_ordinals:
                cur += 1
                length += 1
            if length > longest:
                longest = length
    return longest


def build_creator_wrapped(
    db: Session,
    *,
    period: str = "year",
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> dict[str, Any]:
    """Aggregate read-only local creator stats for `all`, `year`, or `month`.

    Hours and days are counted on the viewer's clock: the server often runs in UTC (Docker).
    """
    norm_period = period if period in ALLOWED_PERIODS else "year"
    zone = _viewer_zone(timezone_name)
    ref_now = _in_zone(now or datetime.now(timezone.utc), zone)
    today = ref_now.date()

    # Project only needed columns so unrelated ORM fields (outline, description, etc.) are never materialized.
    projects = db.query(
        Project.id,
        Project.video_duration,
        Project.created_at,
        Project.completed_at,
        Project.processing_config,
    ).all()
    project_by_id = {p.id: p for p in projects}
    clips = (
        db.query(
            Clip.id,
            Clip.project_id,
            Clip.created_at,
            Clip.clip_metadata,
        )
        .filter(Clip.status == ClipStatus.COMPLETED)
        .all()
    )

    def _in_period(dt: datetime | None) -> bool:
        if norm_period == "all":
            return True
        if dt is None:
            return False
        if norm_period == "year":
            return dt.year == ref_now.year
        return dt.year == ref_now.year and dt.month == ref_now.month

    period_clips: list[tuple[Any, datetime | None]] = []
    for clip in clips:
        ts = _in_zone(clip.created_at, zone)
        if _in_period(ts):
            period_clips.append((clip, ts))

    project_ids_with_clips = {clip.project_id for clip, _ in period_clips if clip.project_id}
    period_projects: list[Any] = []
    seen_pids: set[str] = set()
    for p in projects:
        ts = _in_zone(p.completed_at or p.created_at, zone)
        if p.id in project_ids_with_clips or _in_period(ts):
            if p.id not in seen_pids:
                seen_pids.add(p.id)
                period_projects.append(p)

    total_clips = len(period_clips)
    source_projects = len(period_projects)
    total_source_sec = sum(max(0, int(p.video_duration or 0)) for p in period_projects)
    source_hours_processed = round(total_source_sec / 3600.0, 1)
    estimated_hours_saved = (
        round(source_hours_processed * 1.5 + total_clips * 0.35, 1)
        if (total_clips > 0 or source_hours_processed > 0)
        else 0.0
    )

    # Streak & peak hour across period clips
    period_days: set[int] = set()
    hour_counts: Counter[int] = Counter()
    style_counts: Counter[str] = Counter()
    for clip, ts in period_clips:
        if ts is not None:
            period_days.add(ts.date().toordinal())
            hour_counts[ts.hour] += 1
        slug = _extract_template_slug(clip, project_by_id.get(clip.project_id))
        if slug:
            style_counts[slug] += 1

    longest_streak_days = _longest_streak(period_days)
    peak_hour = hour_counts.most_common(1)[0][0] if hour_counts else 0

    # Rolling 90-day daily clip heatmap (oldest -> today)
    start_90d = today - timedelta(days=89)
    daily_map: Counter[int] = Counter()
    for clip in clips:
        ts = _in_zone(clip.created_at, zone)
        if ts is None:
            continue
        day_date = ts.date()
        if start_90d <= day_date <= today:
            offset = (day_date - start_90d).days
            daily_map[offset] += 1

    daily_counts_90d = [int(daily_map.get(i, 0)) for i in range(90)]
    active_days_90d = sum(1 for c in daily_counts_90d if c > 0)

    # Enrich top styles from template catalog (public names & poster URLs only)
    from backend.services.studio.templates import catalog

    catalog_data = catalog.list_template_items(include_remote=True)
    catalog_by_id = {
        item["id"]: item
        for item in catalog_data.get("templates", [])
        if isinstance(item, dict) and item.get("id")
    }
    remote_manifest, _ = catalog.read_cached_catalog()
    public_template_ids = {
        item_id
        for item_id, item in catalog_by_id.items()
        if item.get("source") in {"builtin", "remote"}
    } | {entry.id for entry in (remote_manifest.templates if remote_manifest else [])}

    top_styles: list[dict[str, Any]] = []
    for slug, count in style_counts.most_common(3):
        meta = catalog_by_id.get(slug)
        if meta:
            name_obj = meta.get("name") or {"zh": slug, "en": slug}
            name_zh = str(name_obj.get("zh") or slug)
            name_en = str(name_obj.get("en") or slug)
            poster_url = meta.get("poster_url")
        else:
            name_zh = slug
            name_en = slug
            poster_url = None
        top_styles.append({
            "id": slug,
            "count": int(count),
            "name": {"zh": name_zh, "en": name_en},
            "poster_url": poster_url,
        })

    milestone_code = milestone_for_clips(total_clips)
    # Never leak locally cloned/private template slugs into public share hash payloads.
    public_top_style_ids = [
        entry["id"] for entry in top_styles if entry["id"] in public_template_ids
    ]
    compact_payload = {
        "v": 1,
        "y": ref_now.year,
        "c": total_clips,
        "p": source_projects,
        "h": estimated_hours_saved,
        "s": longest_streak_days,
        "a": active_days_90d,
        "pk": peak_hour,
        "m": milestone_code,
        "t": public_top_style_ids,
        "d": daily_counts_90d,
        "n": "",
    }
    share_hash_payload = encode_wrapped_payload(compact_payload)
    share_fallback_url = f"https://autoclip.tv/wrapped/#{share_hash_payload}"

    return {
        "period": norm_period,
        "year": ref_now.year,
        "total_clips": total_clips,
        "source_projects": source_projects,
        "source_hours_processed": source_hours_processed,
        "estimated_hours_saved": estimated_hours_saved,
        "longest_streak_days": longest_streak_days,
        "active_days_90d": active_days_90d,
        "peak_hour": peak_hour,
        "milestone_code": milestone_code,
        "top_styles": top_styles,
        "daily_counts_90d": daily_counts_90d,
        "last_day_90d": today.isoformat(),
        "share_hash_payload": share_hash_payload,
        "share_fallback_url": share_fallback_url,
    }


def generate_template_qr_svg(template_id: str, ref: str = "clip_card") -> bytes:
    """Generate a pure-local monochromatic SVG QR code (#141413 on transparent bg)."""
    slug = (template_id or "").strip().lower()
    if slug != "classic" and not is_valid_template_slug(slug):
        raise ValueError(f"Invalid template_id: {template_id!r}")
    norm_ref = (ref or "clip_card").strip().lower()
    if not _REF_RE.match(norm_ref):
        raise ValueError(f"Invalid ref: {ref!r}")

    target_url = f"https://autoclip.tv/templates/{slug}/?ref={norm_ref}"
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=1,
    )
    qr.add_data(target_url)
    qr.make(fit=True)

    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg_text = buf.getvalue().decode("utf-8")
    # Enforce monochromatic #141413 modules with transparent background (no white fill rect)
    svg_text = svg_text.replace('fill="#000000"', 'fill="#141413"')
    svg_text = svg_text.replace("fill:#000000", "fill:#141413")
    return svg_text.encode("utf-8")
