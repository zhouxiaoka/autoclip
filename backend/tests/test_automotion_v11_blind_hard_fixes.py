"""Sprint 1 AutoMotion v11 blind-test hard fixes:
1. PiP / screencast 9:16 vertical split framing (02_x_poteto)
2. Burned hard-subtitle collision guard: elevate or frosted cover (04_bili)
3. Pure-story Silence > Slop restraint + strict dwell >= 2.2s floor
"""
from __future__ import annotations

from backend.services.studio.automotion.v11 import (
    GLOBAL_STYLE_KIT_REGISTRY,
    MIN_DWELL_FLOOR_SEC,
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    build_pip_split_filter_complex,
    classify_pip_screencast_samples,
    compute_min_dwell_sec,
    enforce_beat_dwell_guardrails,
    plan_v11_beats_from_cues,
    render_overlay_html,
    resolve_burned_caption_guard,
)


def test_sprint1_fix1_pip_screencast_detection_and_9_16_split_filter() -> None:
    # Corner talking-head PiP in bottom-right (e.g. 02_x_poteto coding/demo screencast)
    samples = [
        (0.81, 0.74, 0.11, 0.18),
        (0.80, 0.73, 0.12, 0.19),
        (0.82, 0.75, 0.11, 0.18),
        None,
        (0.81, 0.74, 0.11, 0.19),
    ]
    prof = classify_pip_screencast_samples(samples)
    assert prof is not None
    assert prof.corner == "bottom_right"
    px, py, pw, ph = prof.pip_crop_norm
    fx, fy, fw, fh = prof.face_box_norm
    # Padded head-and-shoulders crop fully encloses the face (never slices half-face)
    assert px <= fx and (px + pw) >= (fx + fw)
    assert py <= fy and (py + ph) >= (fy + fh)

    fc = build_pip_split_filter_complex(1920, 1080, 1080, 1920, prof)
    assert "split=2[src_screen][src_pip]" in fc
    assert "force_original_aspect_ratio=decrease" in fc
    assert "vstack=inputs=2[base_split]" in fc

    # Normal studio headshot (large centered face) must NOT be misclassified as PiP screencast
    studio_samples = [
        (0.32, 0.18, 0.34, 0.42),
        (0.33, 0.19, 0.34, 0.41),
        (0.32, 0.18, 0.35, 0.42),
    ]
    assert classify_pip_screencast_samples(studio_samples) is None


def test_sprint1_fix2_burned_caption_collision_guard_elevate_and_frosted_cover() -> None:
    # Case A: Standard bottom hard-sub strip (y0=0.84..0.95) -> elevate above burned band
    guard_elevate = resolve_burned_caption_guard((0.84, 0.95), 1280, aspect="9:16")
    assert guard_elevate["mode"] == "elevate"
    assert guard_elevate["bottom_px"] > 200

    # Case B: Higher/taller hard-sub band (y0=0.72..0.88) -> frosted_cover
    guard_frosted = resolve_burned_caption_guard((0.72, 0.88), 1280, aspect="9:16")
    assert guard_frosted["mode"] == "frosted_cover"
    assert guard_frosted["frosted_band"] == (0.72, 0.88)

    # Case C: No burned subtitle -> none
    guard_none = resolve_burned_caption_guard(None, 1280, aspect="9:16")
    assert guard_none["mode"] == "none"
    assert guard_none["bottom_px"] == 30

    kit = GLOBAL_STYLE_KIT_REGISTRY.get("studio-dark-glass")
    scene_elevated = HtmlOverlayScene(
        chapter_label="",
        duration_sec=20.0,
        beats=(),
        subtitles=(SubtitleCue(0.5, 4.0, "双语测试字幕", secondary_text="Bilingual test caption"),),
        burned_subtitle_band=(0.84, 0.95),
        aspect="9:16",
        width=720,
        height=1280,
    )
    html_elev = render_overlay_html(scene_elevated, kit, gsap_src="./gsap.min.js")
    assert 'data-collision-mode="elevate"' in html_elev
    assert "subtitle-wrap--elevated" in html_elev
    assert f"bottom: {guard_elevate['bottom_px']}px;" in html_elev

    scene_frosted = HtmlOverlayScene(
        chapter_label="",
        duration_sec=20.0,
        beats=(),
        subtitles=(SubtitleCue(0.5, 4.0, "双语测试字幕", secondary_text="Bilingual test caption"),),
        burned_subtitle_band=(0.72, 0.88),
        aspect="9:16",
        width=720,
        height=1280,
    )
    html_frost = render_overlay_html(scene_frosted, kit, gsap_src="./gsap.min.js")
    assert 'data-collision-mode="frosted_cover"' in html_frost
    assert "subtitle-wrap--frosted-cover" in html_frost


def test_sprint1_fix3_silence_over_slop_and_strict_dwell_floor() -> None:
    # Pure conversational filler / story without metrics or punchline -> ZERO slop cards!
    filler_cues = [
        SubtitleCue(0.5, 4.0, "嗯，那天我们聊了很久"),
        SubtitleCue(4.5, 9.0, "然后大家一起去吃了晚饭"),
        SubtitleCue(9.5, 14.0, "后来各自回家了"),
    ]
    beats_silent = plan_v11_beats_from_cues(filler_cues, duration_sec=20.0, title="日常聊天")
    assert beats_silent == ()

    # Pure story WITH a strong standalone insight quote -> at most 1 frameless kinetic_quote, NEVER ladder_steps!
    story_cues = [
        SubtitleCue(0.5, 4.0, "大家总觉得努力就能赢"),
        SubtitleCue(5.0, 9.5, "但真正决定上限的，从来不是你跑得多快，而是方向！"),
        SubtitleCue(10.0, 15.0, "方向错了，越努力反而离目标越远。"),
    ]
    beats_quote = plan_v11_beats_from_cues(story_cues, duration_sec=22.0, title="深度访谈")
    assert len(beats_quote) == 1
    assert beats_quote[0].kind == "kinetic_quote"
    assert (beats_quote[0].end - beats_quote[0].start) >= MIN_DWELL_FLOOR_SEC
    assert all(b.kind != "ladder_steps" for b in beats_quote)

    kit = GLOBAL_STYLE_KIT_REGISTRY.get("cinema-minimal-serif")
    html_quote = render_overlay_html(
        HtmlOverlayScene(
            chapter_label="",
            duration_sec=22.0,
            beats=beats_quote,
            subtitles=tuple(story_cues),
            aspect="16:9",
            width=1280,
            height=720,
        ),
        kit,
        gsap_src="./gsap.min.js",
    )
    assert 'data-kind="kinetic_quote"' in html_quote
    assert "核心观点拆解" not in html_quote

    # Strict dwell >= 2.2s floor across ALL beat kinds (including broll_badge & kinetic_quote)
    assert MIN_DWELL_FLOOR_SEC == 2.2
    short_badge = OverlayBeat("b1", "broll_badge", 1.0, 3.0, "BROLL", "Clip")  # 2.0s < 2.2s
    short_quote = OverlayBeat("q1", "kinetic_quote", 1.0, 3.1, "", "短金句", {"quote": "短金句"})  # 2.1s < 2.2s
    valid_badge = OverlayBeat("b2", "broll_badge", 1.0, 3.3, "BROLL", "Clip")  # 2.3s >= 2.2s
    assert compute_min_dwell_sec(short_badge) >= 2.2
    assert compute_min_dwell_sec(short_quote) >= 2.2
    kept = enforce_beat_dwell_guardrails((short_badge, short_quote, valid_badge))
    assert [b.beat_id for b in kept] == ["b2"]

    # Security regression (CWE-79): inline BEATS/CUES JSON must escape `<` so </script> cannot break out
    xss_beat = OverlayBeat("xss", "kinetic_quote", 1.0, 5.0, "", "</script><svg onload=alert(1)>", {"quote": "</script><svg>"})
    xss_html = render_overlay_html(
        HtmlOverlayScene(
            chapter_label="",
            duration_sec=10.0,
            beats=(xss_beat,),
            subtitles=(SubtitleCue(0.5, 4.0, "</script><img src=x onerror=alert(1)>"),),
            aspect="16:9",
            width=1280,
            height=720,
        ),
        kit,
        gsap_src="./gsap.min.js",
    )
    assert "</script><svg" not in xss_html
    assert "\\u003c/script>" in xss_html
