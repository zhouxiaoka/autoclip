"""One source of truth for platform-oriented video output defaults.

Content discovery decides which moments deserve an output. This module only
describes how an already-selected moment should be packaged for a destination.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Literal

DurationPolicy = Literal["short", "long", "adaptive"]


@dataclass(frozen=True)
class PlatformStrategy:
    id: str
    label: str
    transport: Literal["download_only", "upload_post", "bilibili_direct"]
    transport_platform: str | None
    width: int | None
    height: int | None
    layout: Literal["blur", "crop", "fit", "none"]
    duration_policy: DurationPolicy
    min_recommended_duration_sec: int | None
    # Hard platform limit only (e.g. YouTube Shorts 180 s). Longer outputs are trimmed at a
    # sentence boundary. Platforms that accept long uploads leave this None so content stays whole.
    max_duration_sec: int | None
    subtitle_style: Literal["clean", "bold", "box", "accent"]
    title_style: str
    title_motion: bool
    cover_aspect: Literal["portrait", "landscape", "original"]
    aliases: tuple[str, ...] = ()
    # Typical length that performs well; guidance only, never enforced by trimming.
    recommended_max_duration_sec: int | None = None
    # Automatic packaging: which template wraps the clip, and the language its audience reads.
    template: Literal["interview_zh", "podcast_en", "landscape", "none"] = "none"
    audience_language: Literal["zh", "en"] = "zh"
    # Unified registry metadata consumed by cover design, loudness QA, and domestic zero-risk launcher.
    cover_size: tuple[int, int] | None = None
    loudness_target: tuple[float, float, float] = (-14.0, 1.0, -1.0)
    creator_upload_url: str | None = None

    @property
    def aspect(self) -> Literal["portrait", "landscape", "original"]:
        if self.width and self.height:
            return "portrait" if self.height > self.width else "landscape"
        return "original"

    def export_spec(self) -> dict[str, object]:
        return {
            "label": self.label,
            "w": self.width,
            "h": self.height,
            "layout": self.layout,
            "max_sec": self.max_duration_sec,
            "strategy_id": self.id,
            "duration_policy": self.duration_policy,
            "min_recommended_duration_sec": self.min_recommended_duration_sec,
            "recommended_max_duration_sec": self.recommended_max_duration_sec,
            "template": self.template,
            "audience_language": self.audience_language,
            "subtitle_style": self.subtitle_style,
            "title_style": self.title_style,
            "title_motion": self.title_motion,
            "cover_aspect": self.cover_aspect,
        }

    def public_summary(self) -> dict[str, object]:
        data = asdict(self)
        data["aliases"] = list(self.aliases)
        data["aspect"] = self.aspect
        data["cover_size"] = list(self.cover_size) if self.cover_size else None
        data["loudness_target"] = list(self.loudness_target)
        return data


_STRATEGIES = (
    # Hard limits checked 2026-12: Douyin uploads up to ~15 min, WeChat Channels up to 1h, Kuaishou up to 57 min,
    # TikTok up to 60 min, Reels up to 20 min (<=3 min recommended), YouTube Shorts 3 min (180s),
    # X free tier 140s, Threads 5 min (300s), Bluesky 3 min (180s), LinkedIn up to 15 min.
    PlatformStrategy(
        "douyin", "抖音 9:16", "download_only", None, 1080, 1920, "crop", "short", 15, None,
        "bold", "editorial", True, "portrait", ("douyin",), 90, "interview_zh", "zh",
        cover_size=(1080, 1920), creator_upload_url="https://creator.douyin.com/creator-micro/content/upload",
    ),
    PlatformStrategy(
        "xiaohongshu", "小红书 9:16", "download_only", None, 1080, 1920, "crop", "short", 20, None,
        "bold", "card", True, "portrait", ("xiaohongshu", "xhs"), 90, "interview_zh", "zh",
        cover_size=(1080, 1440), creator_upload_url="https://creator.xiaohongshu.com/publish/publish",
    ),
    PlatformStrategy(
        "wechat_channels", "微信视频号 9:16", "download_only", None, 1080, 1920, "crop", "short", 15, None,
        "bold", "card", True, "portrait", ("wechat_channels", "wechat", "shipinhao", "channels"), 90, "interview_zh", "zh",
        cover_size=(1080, 1920), creator_upload_url="https://channels.weixin.qq.com/platform/post/create",
    ),
    PlatformStrategy(
        "kuaishou", "快手 9:16", "download_only", None, 1080, 1920, "crop", "short", 15, None,
        "bold", "editorial", True, "portrait", ("kuaishou", "ks"), 90, "interview_zh", "zh",
        cover_size=(1080, 1920), creator_upload_url="https://cp.kuaishou.com/article/publish/video",
    ),
    PlatformStrategy(
        "bilibili", "B站横屏", "bilibili_direct", "bilibili", 1920, 1080, "fit", "adaptive", 180, None,
        "clean", "editorial", False, "landscape", ("bilibili",), None, "landscape", "zh",
        cover_size=(1146, 717),
    ),
    PlatformStrategy(
        "tiktok", "TikTok 9:16", "upload_post", "tiktok", 1080, 1920, "crop", "short", 15, None,
        "bold", "comic", True, "portrait", ("tiktok",), 90, "podcast_en", "en",
        cover_size=(1080, 1920),
    ),
    PlatformStrategy(
        "instagram_reels", "Instagram Reels 9:16", "upload_post", "instagram", 1080, 1920, "crop", "short", 15, None,
        "bold", "card", True, "portrait", ("instagram", "reels"), 180, "podcast_en", "en",
        cover_size=(1080, 1920),
    ),
    PlatformStrategy(
        "youtube_shorts", "YouTube Shorts 9:16", "upload_post", "youtube", 1080, 1920, "crop", "short", 15, 180,
        "bold", "card", True, "portrait", ("shorts", "youtube_shorts"), 60, "podcast_en", "en",
        cover_size=(1080, 1920),
    ),
    PlatformStrategy(
        "youtube_long", "YouTube 横屏", "upload_post", "youtube", 1920, 1080, "fit", "long", 180, None,
        "clean", "editorial", False, "landscape", ("youtube_long",), None, "landscape", "en",
        cover_size=(1280, 720),
    ),
    PlatformStrategy(
        "x", "X 16:9", "upload_post", "x", 1920, 1080, "fit", "short", 15, 140,
        "bold", "editorial", False, "landscape", ("x", "twitter"), 90, "landscape", "en",
        cover_size=(1280, 720),
    ),
    PlatformStrategy(
        "linkedin", "LinkedIn 16:9", "upload_post", "linkedin", 1920, 1080, "fit", "adaptive", 30, None,
        "clean", "editorial", False, "landscape", ("linkedin",), 180, "landscape", "en",
        cover_size=(1280, 720),
    ),
    PlatformStrategy(
        "threads", "Threads 9:16", "upload_post", "threads", 1080, 1920, "crop", "short", 15, 300,
        "bold", "card", True, "portrait", ("threads",), 90, "podcast_en", "en",
        cover_size=(1080, 1920),
    ),
    PlatformStrategy(
        "bluesky", "Bluesky 9:16", "upload_post", "bluesky", 1080, 1920, "crop", "short", 15, 180,
        "bold", "card", True, "portrait", ("bluesky", "bsky"), 90, "podcast_en", "en",
        cover_size=(1080, 1920),
    ),
    PlatformStrategy(
        "original", "原画重编码", "download_only", None, None, None, "none", "adaptive", None, None,
        "clean", "plain", False, "original", ("original",),
    ),
)

PLATFORM_STRATEGIES = {strategy.id: strategy for strategy in _STRATEGIES}
ALL_STRATEGY_IDS: tuple[str, ...] = tuple(strategy.id for strategy in _STRATEGIES)
SELECTABLE_STRATEGY_IDS: tuple[str, ...] = tuple(strategy.id for strategy in _STRATEGIES if strategy.id != "original")
PORTRAIT_SAFE_AREAS: tuple[str, ...] = tuple(strategy.id for strategy in _STRATEGIES if strategy.aspect == "portrait")
_ALIASES = {alias: strategy.id for strategy in _STRATEGIES for alias in strategy.aliases}


def cover_sizes() -> dict[str, tuple[int, int]]:
    return {s.id: s.cover_size for s in _STRATEGIES if s.cover_size is not None}


def loudness_targets() -> dict[str, tuple[float, float, float]]:
    return {s.id: s.loudness_target for s in _STRATEGIES}


def platform_aliases() -> dict[str, str]:
    return {alias: target for alias, target in _ALIASES.items() if alias != target}
LEGACY_PRESET_STRATEGIES = {
    "douyin": "douyin", "xiaohongshu": "xiaohongshu", "shorts": "youtube_shorts",
    "bilibili": "bilibili", "original": "original",
}


def platform_strategy(strategy_id: str) -> PlatformStrategy:
    key = _ALIASES.get(strategy_id.strip().lower(), strategy_id.strip().lower())
    try:
        return PLATFORM_STRATEGIES[key]
    except KeyError as error:
        raise ValueError(f"未知平台策略: {strategy_id}") from error


def normalize_platform_ids(strategy_ids: Iterable[str]) -> list[str]:
    normalized: list[str] = []
    for raw in strategy_ids:
        strategy_id = platform_strategy(str(raw)).id
        if strategy_id not in normalized:
            normalized.append(strategy_id)
    if not normalized:
        raise ValueError("至少要选择一个发布平台")
    return normalized


def strategy_for_legacy_preset(preset: str) -> PlatformStrategy:
    try:
        return platform_strategy(LEGACY_PRESET_STRATEGIES[preset])
    except KeyError as error:
        raise ValueError(f"未知预设: {preset}（可选 {', '.join(LEGACY_PRESET_STRATEGIES)}）") from error


def legacy_export_presets() -> dict[str, dict[str, object]]:
    """Legacy export presets keep full-frame `blur` on Chinese vertical presets where
    burned-subtitle detection is not run, avoiding accidental caption/frame cropping."""
    presets: dict[str, dict[str, object]] = {}
    for key in LEGACY_PRESET_STRATEGIES:
        spec = strategy_for_legacy_preset(key).export_spec()
        if key in ("douyin", "xiaohongshu"):
            spec["layout"] = "blur"
        presets[key] = spec
    return presets


def default_strategy_for_transport(platforms: Iterable[str]) -> PlatformStrategy:
    """Compatibility default for old upload requests without strategy intent."""
    names = {str(platform).strip().lower() for platform in platforms}
    if names & {"tiktok", "instagram", "youtube", "facebook", "threads", "pinterest"}:
        return platform_strategy("youtube_shorts")
    if "bilibili" in names:
        return platform_strategy("bilibili")
    return platform_strategy("original")


def list_platform_strategies() -> list[dict[str, object]]:
    return [strategy.public_summary() for strategy in _STRATEGIES]


VERTICAL_ONLY_TRANSPORTS = frozenset({"tiktok", "instagram"})


def long_form_minimum(strategy_ids: Iterable[str]) -> tuple[int | None, str]:
    """Strictest hard minimum among selected long-form platforms, plus their labels.

    Adaptive guidance (Bilibili's 180s) is not a minimum the selector must hit.
    """
    seen: set[str] = set()
    labels: list[str] = []
    seconds: list[int] = []
    for raw in strategy_ids or ():
        try:
            strategy = platform_strategy(str(raw))
        except ValueError:
            continue
        if strategy.id in seen or strategy.duration_policy != "long" or not strategy.min_recommended_duration_sec:
            continue
        seen.add(strategy.id)
        labels.append(strategy.label)
        seconds.append(int(strategy.min_recommended_duration_sec))
    if not seconds:
        return None, ""
    return max(seconds), "、".join(labels)


def incompatible_transport_platforms(strategy_id: str, platforms: Iterable[str]) -> list[str]:
    """Return upload targets that cannot receive a completed variant of this strategy."""
    if platform_strategy(strategy_id).aspect == "portrait":
        return []
    return [str(p) for p in platforms if str(p).strip().lower() in VERTICAL_ONLY_TRANSPORTS]
