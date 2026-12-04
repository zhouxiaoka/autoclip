from backend.services.platform_strategy import (
    legacy_export_presets,
    long_form_minimum,
    normalize_platform_ids,
    platform_strategy,
    strategy_for_legacy_preset,
)


def test_normalize_platform_ids_preserves_order_and_aliases():
    assert normalize_platform_ids(["tiktok", "instagram", "reels", "shorts", "youtube_shorts"]) == [
        "tiktok", "instagram_reels", "youtube_shorts",
    ]


def test_short_and_long_youtube_are_distinct_strategies():
    shorts = platform_strategy("youtube_shorts")
    long = platform_strategy("youtube_long")

    assert shorts.transport_platform == long.transport_platform == "youtube"
    assert shorts.aspect == "portrait" and shorts.max_duration_sec == 180  # Shorts hard cap since 2024-10
    assert long.aspect == "landscape" and long.min_recommended_duration_sec == 180
    assert long.max_duration_sec is None


def test_templates_follow_the_audience_of_each_platform():
    expected = {
        "douyin": ("interview_zh", "zh"), "xiaohongshu": ("interview_zh", "zh"),
        "tiktok": ("podcast_en", "en"), "instagram_reels": ("podcast_en", "en"), "youtube_shorts": ("podcast_en", "en"),
        "bilibili": ("landscape", "zh"), "youtube_long": ("landscape", "en"), "original": ("none", "zh"),
    }
    for strategy_id, (template, language) in expected.items():
        strategy = platform_strategy(strategy_id)
        assert (strategy.template, strategy.audience_language) == (template, language), strategy_id


def test_only_youtube_long_imposes_a_hard_minimum():
    assert long_form_minimum(["youtube_long", "douyin"]) == (180, "YouTube 横屏")
    assert long_form_minimum(["bilibili", "tiktok"]) == (None, "")
    assert long_form_minimum([]) == (None, "")


def test_only_youtube_shorts_has_a_hard_length_limit():
    # Douyin, TikTok, Reels and Xiaohongshu accept long uploads: their 90-180 s values are guidance only.
    for strategy_id in ("douyin", "tiktok", "instagram_reels", "xiaohongshu"):
        strategy = platform_strategy(strategy_id)
        assert strategy.max_duration_sec is None and strategy.recommended_max_duration_sec
    assert legacy_export_presets()["douyin"]["max_sec"] is None


def test_legacy_presets_keep_existing_keys_and_render_specs():
    presets = legacy_export_presets()

    assert set(presets) == {"douyin", "xiaohongshu", "shorts", "bilibili", "original"}
    assert presets["shorts"]["strategy_id"] == "youtube_shorts"
    assert presets["shorts"]["max_sec"] == 180
    assert presets["bilibili"]["w"] == 1920
    assert presets["bilibili"]["subtitle_style"] == "clean"
    assert strategy_for_legacy_preset("douyin").id == "douyin"


def test_platform_selection_rejects_empty_or_unknown_values():
    import pytest

    with pytest.raises(ValueError, match="至少要选择"):
        normalize_platform_ids([])
    with pytest.raises(ValueError, match="未知平台策略"):
        normalize_platform_ids(["not-a-platform"])


def test_registry_covers_all_13_platforms_and_single_source_consumers():
    import json
    from pathlib import Path
    from backend.services.platform_strategy import (
        ALL_STRATEGY_IDS,
        PLATFORM_STRATEGIES,
        PORTRAIT_SAFE_AREAS,
        SELECTABLE_STRATEGY_IDS,
        list_platform_strategies,
    )
    from backend.services import upload_post_publisher as up
    from backend.services.studio import cover_design, overlay_fill, post_copy, template_telemetry
    from backend.services.studio.qa import loudness
    from backend.services.studio.templates import spec

    expected_selectable = {
        "douyin", "xiaohongshu", "wechat_channels", "kuaishou", "bilibili",
        "tiktok", "instagram_reels", "youtube_shorts", "youtube_long",
        "x", "linkedin", "threads", "bluesky",
    }
    assert set(SELECTABLE_STRATEGY_IDS) == expected_selectable
    assert len(SELECTABLE_STRATEGY_IDS) == 13
    assert set(ALL_STRATEGY_IDS) == expected_selectable | {"original"}

    # New aliases normalize cleanly
    assert normalize_platform_ids(["wechat", "shipinhao", "ks", "xhs", "twitter", "bsky"]) == [
        "wechat_channels", "kuaishou", "xiaohongshu", "x", "bluesky",
    ]

    # All 4 new overseas platforms wire directly to Upload-Post
    for pid in ("x", "linkedin", "threads", "bluesky"):
        strat = platform_strategy(pid)
        assert strat.transport == "upload_post"
        assert strat.transport_platform in up.PLATFORMS
        assert strat.audience_language == "en"

    # All 4 domestic zero-risk launcher platforms expose HTTPS creator upload URLs
    summaries = {item["id"]: item for item in list_platform_strategies()}
    for pid in ("douyin", "xiaohongshu", "wechat_channels", "kuaishou"):
        strat = platform_strategy(pid)
        assert strat.transport == "download_only"
        assert strat.creator_upload_url and strat.creator_upload_url.startswith("https://")
        assert summaries[pid]["creator_upload_url"] == strat.creator_upload_url
        assert strat.audience_language == "zh"

    # Downstream modules derive from the single registry with zero drift
    assert overlay_fill.SAFE_AREAS == PORTRAIT_SAFE_AREAS
    assert spec.SAFE_AREAS == PORTRAIT_SAFE_AREAS
    for pid in ("wechat_channels", "kuaishou", "threads", "bluesky"):
        assert pid in PORTRAIT_SAFE_AREAS

    for pid in ALL_STRATEGY_IDS:
        assert pid in loudness.TARGETS
        assert pid in post_copy.RULES
        assert template_telemetry.render_event({"strategy_id": pid})["strategy_id"] == pid
        if pid != "original":
            assert pid in cover_design.SIZES

    # Both event_catalog.json copies match ALL_STRATEGY_IDS and include creator_launcher
    root = Path(__file__).resolve().parents[2]
    docs_cat = json.loads((root / "docs/analytics/event_catalog.json").read_text(encoding="utf-8"))
    pkg_cat = json.loads((root / "backend/core/event_catalog.json").read_text(encoding="utf-8"))
    assert docs_cat == pkg_cat
    assert docs_cat["enums"]["strategy_id"] == list(ALL_STRATEGY_IDS)
    assert "creator_launcher" in docs_cat["enums"]["share_target"]


def test_post_copy_fallback_handles_all_six_new_platforms():
    from backend.services.studio import post_copy

    for zh_pid in ("wechat_channels", "kuaishou"):
        res = post_copy.fallback("为什么很多团队效率低", zh_pid)
        assert res["title"] == "为什么很多团队效率低"
    for en_pid in ("x", "linkedin", "threads", "bluesky"):
        res_en = post_copy.fallback("Why teams ship slower than they think", en_pid)
        assert res_en["title"] == "Why teams ship slower than they think"
        # Chinese title never leaks onto an English platform
        assert post_copy.fallback("中文标题", en_pid)["title"] == ""
