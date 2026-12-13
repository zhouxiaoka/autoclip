"""Single-source-of-truth Platform Capability Contract for AutoClip Publish & Calendar.

All channel/platform constraints (privacy support, scheduling windows, aspect ratios,
consent requirements, title limits) live here and are served verbatim to the frontend
via `GET /api/v1/publish/connectors` under `capabilities`.

Privacy rule is strictly Fail-Closed: only platforms explicitly known to honor private
delivery (`youtube`, `tiktok`, `bilibili`) have `supports_private=True`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Sequence


@dataclass(frozen=True)
class PlatformCapability:
    platform: str
    channel: str
    supports_private: bool
    supports_schedule: bool
    min_schedule_lead_sec: int
    max_schedule_window_sec: int | None
    supported_aspects: tuple[str, ...]
    requires_consent: bool
    title_max_len: int

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["supported_aspects"] = list(self.supported_aspects)
        return data


class PublishValidationError(ValueError):
    """Structured preflight validation error raised before any export or outbound API call."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = dict(details or {})

    def to_detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.details}


_ALL_ASPECTS = ("16:9", "9:16", "1:1")
_VERTICAL_ASPECTS = ("9:16", "1:1")
_LANDSCAPE_ASPECTS = ("16:9",)

_ZERNIO_MAX_WINDOW = 7 * 24 * 3600  # 7 days
_DEFAULT_MIN_LEAD = 300             # 5 minutes
_BILIBILI_MIN_LEAD = 7200           # 2 hours


def _build_registry() -> dict[str, dict[str, PlatformCapability]]:
    registry: dict[str, dict[str, PlatformCapability]] = {
        "zernio": {},
        "upload_post": {},
        "bilibili": {},
        "bluesky": {},
        "local_launcher": {},
    }

    overseas_specs = [
        # (platform, supports_private, supported_aspects, title_max_len, zernio_consent)
        ("youtube", True, _ALL_ASPECTS, 100, False),
        ("tiktok", True, _VERTICAL_ASPECTS, 150, True),
        ("instagram", False, _VERTICAL_ASPECTS, 2200, False),
        ("x", False, _ALL_ASPECTS, 280, False),
        ("linkedin", False, _ALL_ASPECTS, 3000, False),
        ("threads", False, _VERTICAL_ASPECTS, 500, False),
        ("facebook", False, _ALL_ASPECTS, 2200, False),
        ("pinterest", False, _VERTICAL_ASPECTS, 100, False),
        ("bluesky", False, _ALL_ASPECTS, 300, False),
    ]
    for plat, priv, aspects, title_max, z_consent in overseas_specs:
        registry["zernio"][plat] = PlatformCapability(
            platform=plat,
            channel="zernio",
            supports_private=priv,
            supports_schedule=True,
            min_schedule_lead_sec=_DEFAULT_MIN_LEAD,
            max_schedule_window_sec=_ZERNIO_MAX_WINDOW,
            supported_aspects=aspects,
            requires_consent=z_consent,
            title_max_len=title_max,
        )
        registry["upload_post"][plat] = PlatformCapability(
            platform=plat,
            channel="upload_post",
            supports_private=priv,
            supports_schedule=True,
            min_schedule_lead_sec=_DEFAULT_MIN_LEAD,
            max_schedule_window_sec=None,
            supported_aspects=aspects,
            requires_consent=False,
            title_max_len=title_max,
        )

    registry["bilibili"]["bilibili"] = PlatformCapability(
        platform="bilibili",
        channel="bilibili",
        supports_private=True,
        supports_schedule=True,
        min_schedule_lead_sec=_BILIBILI_MIN_LEAD,
        max_schedule_window_sec=15 * 24 * 3600,
        supported_aspects=_LANDSCAPE_ASPECTS,
        requires_consent=False,
        title_max_len=80,
    )

    registry["bluesky"]["bluesky"] = PlatformCapability(
        platform="bluesky",
        channel="bluesky",
        supports_private=False,
        supports_schedule=False,
        min_schedule_lead_sec=0,
        max_schedule_window_sec=None,
        supported_aspects=_ALL_ASPECTS,
        requires_consent=False,
        title_max_len=300,
    )

    for plat, aspects, title_max in (
        ("douyin", _VERTICAL_ASPECTS, 55),
        ("xiaohongshu", _VERTICAL_ASPECTS, 20),
        ("wechat_channels", _VERTICAL_ASPECTS, 1000),
        ("kuaishou", _VERTICAL_ASPECTS, 500),
    ):
        registry["local_launcher"][plat] = PlatformCapability(
            platform=plat,
            channel="local_launcher",
            supports_private=False,
            supports_schedule=False,
            min_schedule_lead_sec=0,
            max_schedule_window_sec=None,
            supported_aspects=aspects,
            requires_consent=False,
            title_max_len=title_max,
        )

    return registry


CAPABILITY_REGISTRY: dict[str, dict[str, PlatformCapability]] = _build_registry()


def get_capability(channel: str, platform: str) -> PlatformCapability | None:
    norm_plat = "x" if platform.strip().lower() == "twitter" else platform.strip().lower()
    return CAPABILITY_REGISTRY.get(channel.strip().lower(), {}).get(norm_plat)


def capabilities_payload() -> dict[str, dict[str, dict[str, Any]]]:
    """Serializable nested mapping `channel -> platform -> capability dict` for frontend consumption."""
    return {
        channel: {plat: cap.to_dict() for plat, cap in plats.items()}
        for channel, plats in CAPABILITY_REGISTRY.items()
    }


def _parse_iso_dt(raw: str) -> datetime:
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo or timezone.utc)
    return dt


def validate_publish_request(
    channel: str,
    platforms: Sequence[str],
    *,
    visibility: str = "private",
    scheduled_date: str | None = None,
    aspect: str | None = None,
    title: str | None = None,
    tiktok_consent: bool = False,
    now: datetime | None = None,
) -> list[PlatformCapability]:
    """Unified preflight contract check for instant publish, scheduled publish, and batch-schedule.

    Raises `PublishValidationError` (HTTP 400) before any media export or outbound HTTP call.
    """
    chan = channel.strip().lower()
    if chan not in CAPABILITY_REGISTRY:
        raise PublishValidationError("unsupported_channel", f"不支持的发布通道: {channel}")
    norm_platforms = [
        ("x" if str(p).strip().lower() == "twitter" else str(p).strip().lower())
        for p in platforms
        if str(p).strip()
    ]
    if not norm_platforms:
        raise PublishValidationError("empty_platforms", "至少要选择一个目标平台")

    caps: list[PlatformCapability] = []
    for plat in norm_platforms:
        cap = get_capability(chan, plat)
        if cap is None:
            raise PublishValidationError(
                "unsupported_platform",
                f"通道 {channel} 不支持平台 {plat}",
                details={"channel": chan, "platform": plat},
            )
        caps.append(cap)

    vis = str(visibility or "private").strip().lower()
    if vis == "private":
        unsupported_priv = [c.platform for c in caps if not c.supports_private]
        if unsupported_priv:
            names = ", ".join(unsupported_priv)
            raise PublishValidationError(
                "private_publish_unsupported",
                f"{names} 不支持私密发布（仅自己可见）。请移除 {names}，或明确改选「公开」后再发布。",
                details={"unsupported_platforms": unsupported_priv},
            )

    if scheduled_date:
        no_sched = [c.platform for c in caps if not c.supports_schedule]
        if no_sched:
            names = ", ".join(no_sched)
            raise PublishValidationError(
                "schedule_unsupported",
                f"{names} 不支持定时排期发布，请改用立即发布或移除该平台。",
                details={"unsupported_platforms": no_sched},
            )
        try:
            when = _parse_iso_dt(scheduled_date)
        except ValueError as exc:
            raise PublishValidationError("invalid_schedule_time", "定时发布时间格式无效") from exc
        ref_now = now or datetime.now(timezone.utc)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=timezone.utc)
        lead_sec = (when.astimezone(timezone.utc) - ref_now.astimezone(timezone.utc)).total_seconds()
        min_lead = max(c.min_schedule_lead_sec for c in caps)
        if lead_sec < min_lead:
            raise PublishValidationError(
                "schedule_too_soon",
                f"定时时间需晚于当前至少 {max(1, min_lead // 60)} 分钟",
                details={"min_schedule_lead_sec": min_lead},
            )
        max_windows = [c.max_schedule_window_sec for c in caps if c.max_schedule_window_sec is not None]
        if max_windows and lead_sec > min(max_windows):
            days = max(1, min(max_windows) // 86400)
            raise PublishValidationError(
                "schedule_window_exceeded",
                f"定时时间不能超过 {days} 天",
                details={"max_schedule_window_sec": min(max_windows)},
            )

    if aspect:
        norm_aspect = aspect.strip()
        bad_aspect = [c.platform for c in caps if norm_aspect not in c.supported_aspects]
        if bad_aspect:
            names = ", ".join(bad_aspect)
            raise PublishValidationError(
                "incompatible_aspect",
                f"当前 {norm_aspect} 成片不适配 {names}",
                details={"aspect": norm_aspect, "incompatible_platforms": bad_aspect},
            )

    if any(c.requires_consent for c in caps) and not tiktok_consent:
        raise PublishValidationError(
            "consent_required",
            "发布到 TikTok 前需先勾选发布条款确认",
            details={"platforms": [c.platform for c in caps if c.requires_consent]},
        )

    return caps
