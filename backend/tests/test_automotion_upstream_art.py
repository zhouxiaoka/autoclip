"""Unit & integration tests for AutoMotion v8 Stages 0, 1, 2, and 3 (upstream-art)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.services.studio.automotion.contracts import (
    CaptionCue,
    CleanClipBundle,
    CognitiveCue,
    CognitivePlan,
    FaceTrackSample,
    FootageProfile,
    SpeakerTurn,
    StudioAutoMotionOptions,
    WordTimestamp,
)
from backend.services.studio.automotion.stage0_integrity import (
    _display_units,
    apply_authoritative_glossary,
    detect_cold_open,
    lock_cross_cue_entities,
    normalize_traditional_to_simplified_zh,
    resegment_atomic_short_captions,
    run_stage0_integrity,
    split_atomic_short_lines,
)
from backend.services.studio.automotion.stage1_profiler import (
    _sanitize_framing_crop_track,
    detect_native_burned_subtitles,
    detect_native_wide_graphic_zones,
    hex_to_oklch,
    oklch_to_hex,
    run_stage1_profiler,
    srgb_to_oklch,
)
from backend.services.studio.automotion.stage2_cognitive import (
    PIP_RECT_BOTTOM_LEFT,
    PIP_RECT_BOTTOM_RIGHT,
    assign_cinematic_stage_choreography,
    run_stage2_cognitive,
)
from backend.services.studio.automotion.stage3_art_director import (
    BANNED_EXACT_HEXES,
    is_banned_ai_slop_palette,
    run_stage3_art_director,
    wcag_contrast_ratio,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@pytest.fixture(autouse=True)
def _isolated_autoclip_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "autoclip_isolated_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOCLIP_VIDEO_ENCODER", "x264")
    return data_dir


def _synth_video_with_acoustic_valleys(out_mp4: Path) -> Path:
    """Build an 8.4s MP4 with:
    - 0.00..0.28s residual leading tail tone
    - 0.28..0.80s silence valley (520ms)
    - 0.80..7.05s main speaker audio
    - 7.05..7.50s silence valley (450ms)
    - 7.50..8.40s dangling trailing residual fragment
    """
    ff = get_ffmpeg_path()
    af_expr = (
        "aevalsrc='"
        "0.25*sin(2*PI*420*t)*(between(t,0.04,0.28)+between(t,0.80,7.05)+between(t,7.50,8.35))"
        "':s=16000:d=8.4"
    )
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=#4A3525:s=640x360:r=25:d=8.4",
        "-f",
        "lavfi",
        "-i",
        af_expr,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return out_mp4


def _synth_colored_clip(
    out_mp4: Path,
    *,
    bg_hex: str,
    width: int = 640,
    height: int = 360,
    duration: float = 2.4,
    spotlight_box: bool = False,
) -> Path:
    """Create a short synthetic clip with controlled lighting / aspect ratio."""
    ff = get_ffmpeg_path()
    vf_parts: list[str] = []
    if spotlight_box:
        # High-contrast bright arena spotlight on dark stage + skin-toned center face oval
        vf_parts.append(
            f"drawbox=x={width // 4}:y={height // 6}:w={width // 2}:h={height // 2}:color=#F6E7C8:t=fill"
        )
    else:
        # Subtle skin-tone head box in upper-center so skin fallback also locks cleanly
        vf_parts.append(
            f"drawbox=x={int(width * 0.40)}:y={int(height * 0.20)}:w={int(width * 0.20)}:h={int(height * 0.26)}:color=#D8A488:t=fill"
        )
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={bg_hex}:s={width}x{height}:r=15:d={duration}",
        "-vf",
        ",".join(vf_parts),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-an",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return out_mp4


# ==============================================================================
# Stage 0 Tests — Bidirectional Trim, Cold-Open, Glossary & Atomic Captions
# ==============================================================================
def test_stage0_bidirectional_acoustic_trim_cold_open_and_glossary(tmp_path: Path) -> None:
    raw_mp4 = _synth_video_with_acoustic_valleys(tmp_path / "raw_interview.mp4")
    raw_srt = tmp_path / "raw_interview.srt"
    raw_srt.write_text(
        "1\n00:00:00,040 --> 00:00:00,270\n对吧\n\n"
        "2\n00:00:00,820 --> 00:00:04,200\n所以他当时在北大文明湖研究 2KGI 拿到 83.5% 的最高成绩\n\n"
        "3\n00:00:04,250 --> 00:00:07,020\n后来去纽约哈尔逊河旁边访问 OpenAI 团队\n\n"
        "4\n00:00:07,520 --> 00:00:08,360\n但是因为\n",
        encoding="utf-8",
    )

    bundle = run_stage0_integrity(
        raw_mp4,
        raw_srt,
        tmp_path / "stage0_work",
        title="对话姚顺宇：ARC-AGI 抽象推理基准脉络",
        description="从北大未名湖到纽约哈德逊河的研究经历",
        glossary=["ARC-AGI", "未名湖", "哈德逊河", "OpenAI"],
    )

    assert Path(bundle.clean_video_path).is_file()
    # Both head residual tail and trailing dangling conjunction must be trimmed within [-1.8s, +1.8s]
    assert 0.25 <= bundle.head_trim_sec <= 1.8
    assert 0.45 <= bundle.tail_trim_sec <= 1.8
    assert bundle.duration_sec < 8.0

    # Residual head cue ("对吧") and dangling tail cue ("但是因为") are dropped
    full_clean_txt = " ".join(c.text for c in bundle.captions)
    assert "对吧" not in full_clean_txt
    assert "但是因为" not in full_clean_txt

    # Authoritative glossary overrides phonetic ASR typos
    assert "ARC-AGI" in full_clean_txt
    assert "2KGI" not in full_clean_txt
    assert "未名湖" in full_clean_txt
    assert "文明湖" not in full_clean_txt
    assert "哈德逊河" in full_clean_txt
    assert "哈尔逊河" not in full_clean_txt

    # Cold-open starting with "所以他..." triggers context strap <= 16 ZH chars
    assert bundle.requires_context_strap is True
    assert 1 <= len(bundle.context_strap_text) <= 16

    # Atomic short-caption rules: every ZH line <= 12.5 units for 68px bold Golden Band, and "83.5%" + "ARC-AGI" stay intact
    assert any("83.5%" in c.text for c in bundle.captions)
    assert any("ARC-AGI" in c.text for c in bundle.captions)
    for cue in bundle.captions:
        assert _display_units(cue.text) <= 12.5 + 1e-6
        assert 0.0 <= cue.start < cue.end <= bundle.duration_sec + 0.05
        assert len(cue.words) >= 1


def test_stage0_atomic_short_caption_splitting_zh_and_en() -> None:
    zh_lines = split_atomic_short_lines(
        "过去十年算力成本下降 1000× 而 OpenAI 在 ARC-AGI 达到 83.5% 的生产力天花板",
        language="zh",
        glossary=["ARC-AGI", "OpenAI"],
    )
    assert len(zh_lines) >= 3
    assert all(_display_units(line) <= 12.5 + 1e-6 for line in zh_lines)
    assert any("1000×" in line for line in zh_lines)
    assert any("83.5%" in line for line in zh_lines)
    assert any("ARC-AGI" in line for line in zh_lines)
    # 2-char compound "生产力" and "算力" stay intact
    assert any("生产力" in line for line in zh_lines)

    en_lines = split_atomic_short_lines(
        "A three-month buildout delay costs ten billion dollars in lost data center revenue",
        language="en",
    )
    assert len(en_lines) >= 3
    for line in en_lines:
        assert len(line.split()) <= 5
        assert len(line) <= 26

    fixed, applied = apply_authoritative_glossary(
        "从 AKGI 到 RKGI 再到芝加哥密西根湖",
        glossary=["ARC-AGI", "密歇根湖"],
    )
    assert "ARC-AGI" in fixed and "密歇根湖" in fixed
    assert "AKGI" in applied and "密西根湖" in applied

    # Self-contained opening does NOT request a cold-open strap
    clean_open_cues = [CaptionCue(index=1, start=0.2, end=2.8, text="今天我们系统拆解膝关节半月板受力机制")]
    req, strap = detect_cold_open(clean_open_cues, language="zh", title="运动医学科普")
    assert req is False and strap == ""

    # English cold-open starting with antecedent-free pronoun/conjunction synthesizes <= 8 EN words
    en_cold_cues = [CaptionCue(index=1, start=0.1, end=2.6, text="So they realized this buildout delay costs billions")]
    req_en, strap_en = detect_cold_open(
        en_cold_cues,
        language="en",
        title="AI Data Center Buildout Economics | Why Latency Matters",
    )
    assert req_en is True
    assert 1 <= len(strap_en.split()) <= 8


def test_stage2_heuristic_covers_mechanism_benchmark_scale_and_causal_flow() -> None:
    # 1. Mechanism + Benchmark two-beat clip
    mech_bench_cues = [
        CaptionCue(index=1, start=0.3, end=2.6, text="我们来看大模型推理评测的底层变化"),
        CaptionCue(index=2, start=2.8, end=7.4, text="以前 AIME 和 IMO 可以靠训练集套路，但 ARC-AGI 专考少样本抽象图形推理规则"),
        CaptionCue(index=3, start=7.8, end=12.0, text="此前最高只有 15%，Gemini 3 打到 32%，Claude 4.5 冲到 64%"),
        CaptionCue(index=4, start=12.2, end=16.8, text="最新 OpenAI 达到 83%，已经逼近 85% 的题目歧义上限"),
    ]
    mb_clip = CleanClipBundle(
        source_video_path="/tmp/mb.mp4",
        clean_video_path="/tmp/mb_clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=18.5,
        language="zh",
        srt_path="/tmp/mb.srt",
        captions=mech_bench_cues,
    )
    mb_plan = run_stage2_cognitive(mb_clip, _dummy_profile(18.5), enable_llm=False)
    archetypes = [c.archetype for c in mb_plan.cues]
    assert "mechanism_specimen" in archetypes
    assert "benchmark_contrast" in archetypes
    bench_cue = next(c for c in mb_plan.cues if c.archetype == "benchmark_contrast")
    assert bench_cue.structured_payload.get("ceiling_value") == 85.0

    # 2. Causal Loop (structural_flow)
    flow_cues = [
        CaptionCue(index=1, start=0.4, end=2.8, text="宏观债务危机是怎么一步步发酵的"),
        CaptionCue(index=2, start=3.1, end=6.2, text="央行激进加息导致国债收益率飙升"),
        CaptionCue(index=3, start=6.4, end=9.6, text="进而引发商业抵押贷款冻结"),
        CaptionCue(index=4, start=9.8, end=13.5, text="最终反噬财政赤字陷入恶性死循环"),
    ]
    flow_clip = CleanClipBundle(
        source_video_path="/tmp/flow.mp4",
        clean_video_path="/tmp/flow_clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=15.0,
        language="zh",
        srt_path="/tmp/flow.srt",
        captions=flow_cues,
    )
    flow_plan = run_stage2_cognitive(flow_clip, _dummy_profile(15.0), enable_llm=False)
    assert len(flow_plan.cues) == 1
    assert flow_plan.cues[0].archetype == "structural_flow"
    assert flow_plan.cues[0].structured_payload.get("is_loop") is True


# ==============================================================================
# Stage 1 Tests — OKLCH Math, Aspect, 0.2s Face Tracks & Speaker Turns
# ==============================================================================
def test_stage1_oklch_math_and_multidomain_footage_profiling(tmp_path: Path) -> None:
    # Exact OKLCH invariants: forbid pure #000000 and #FFFFFF
    assert oklch_to_hex(0.0, 0.0, 0.0, forbid_extremes=True) != "#000000"
    assert oklch_to_hex(1.0, 0.0, 0.0, forbid_extremes=True) != "#FFFFFF"

    l_warm, c_warm, h_warm = hex_to_oklch("#C87A3E")
    l_cool, c_cool, h_cool = hex_to_oklch("#2B6CB0")
    assert 0.50 < l_warm < 0.72 and c_warm > 0.08 and 40.0 <= h_warm <= 85.0
    assert 0.42 < l_cool < 0.65 and c_cool > 0.08 and 225.0 <= h_cool <= 275.0
    assert srgb_to_oklch(200, 122, 62) == pytest.approx((l_warm, c_warm, h_warm), rel=1e-3)

    warm_mp4 = _synth_colored_clip(tmp_path / "warm_16_9.mp4", bg_hex="#6E4B2E", width=640, height=360, duration=2.2)
    cool_mp4 = _synth_colored_clip(tmp_path / "cool_9_16.mp4", bg_hex="#CFE3F0", width=360, height=640, duration=2.2)
    stage_mp4 = _synth_colored_clip(
        tmp_path / "stage_1_1.mp4",
        bg_hex="#08080A",
        width=400,
        height=400,
        duration=2.2,
        spotlight_box=True,
    )

    cues = [
        CaptionCue(index=1, start=0.1, end=1.0, text=">> 主持人：你怎么看这次破纪录？"),
        CaptionCue(index=2, start=1.1, end=2.1, text="当时起跳节奏非常干脆"),
    ]
    p_warm = run_stage1_profiler(warm_mp4, captions=cues)
    p_cool = run_stage1_profiler(cool_mp4)
    p_stage = run_stage1_profiler(stage_mp4)

    assert p_warm.aspect_source == "wide_16_9"
    assert p_warm.color_temperature == "warm_tungsten"
    assert len(p_warm.face_tracks) >= 8  # 0.2s cadence over 2.2s
    assert all(0.0 <= ft.crown_y < ft.chin_y <= 1.0 and ft.area_ratio > 0.0 for ft in p_warm.face_tracks)
    assert [t.role for t in p_warm.speaker_turns] == ["interviewer_question", "main_speaker"]

    assert p_cool.aspect_source == "native_9_16"
    assert p_cool.color_temperature == "cool_daylight"

    assert p_stage.aspect_source == "square_1_1"
    assert p_stage.color_temperature == "high_contrast_stage"


# ==============================================================================
# Stage 2 Tests — ΔI == 0 Restraint, Timing Carving, >=18s Split & Language Lock
# ==============================================================================
def _dummy_profile(
    duration: float = 40.0,
    *,
    temp: str = "warm_tungsten",
    oklch: tuple[float, float, float] = (0.36, 0.045, 65.0),
    crown_y: float = 0.34,
    chin_y: float = 0.62,
    turns: list[SpeakerTurn] | None = None,
    no_overlay_zones: list[tuple[float, float]] | None = None,
    framing_crop_x: float | None = 0.5,
    framing_crop_track: list[dict] | None = None,
) -> FootageProfile:
    tracks = [
        FaceTrackSample(
            t=round(i * 0.2, 2),
            bbox=(0.36, crown_y, 0.28, round(chin_y - crown_y, 3)),
            crown_y=crown_y,
            chin_y=chin_y,
            area_ratio=round(0.28 * (chin_y - crown_y), 4),
        )
        for i in range(int(duration / 0.2))
    ]
    eff_crop_track = (
        [{"start": 0.0, "crop_x": 0.5, "mode": "crop", "ease": 0.0}]
        if framing_crop_track is None
        else framing_crop_track
    )
    return FootageProfile(
        width=1920,
        height=1080,
        duration_sec=duration,
        aspect_source="wide_16_9",
        dominant_oklch=oklch,
        color_temperature=temp,  # type: ignore[arg-type]
        noise_and_texture="clean_digital",
        face_tracks=tracks,
        speaker_turns=turns or [SpeakerTurn(start=0.0, end=duration, role="main_speaker")],
        no_overlay_zones=no_overlay_zones or [],
        framing_crop_x=framing_crop_x,
        framing_crop_track=eff_crop_track,
    )


def test_stage2_zero_card_restraint_on_pure_opinion_and_emotional_chat() -> None:
    chat_cues = [
        CaptionCue(index=1, start=0.2, end=4.0, text="我觉得人生其实最重要的就是松弛感"),
        CaptionCue(index=2, start=4.1, end=9.5, text="二十岁那年拍戏的时候在剧组遇到一两个朋友特别感动"),
        CaptionCue(index=3, start=9.6, end=15.0, text="说实话我百分之百同意活得开心比什么都强"),
    ]
    clip = CleanClipBundle(
        source_video_path="/tmp/chat.mp4",
        clean_video_path="/tmp/chat_clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=16.0,
        language="zh",
        srt_path="/tmp/chat.srt",
        captions=chat_cues,
    )
    plan = run_stage2_cognitive(clip, _dummy_profile(16.0), enable_llm=False)
    assert plan.cues == []
    assert plan.has_visual_cues is False


def test_stage2_cartography_completeness_non_overlap_and_18s_two_beat_split() -> None:
    geo_cues = [
        CaptionCue(index=1, start=0.3, end=4.0, text=">> 主持人：你求学这些城市是不是都很有规律？"),
        CaptionCue(index=2, start=4.3, end=9.0, text="对，我从小在深圳海边长大，后来去北大未名湖读书"),
        CaptionCue(index=3, start=9.2, end=15.5, text="接着去纽约哈德逊河，再到普林斯顿卡内基湖和波士顿 MIT 查尔斯河"),
        CaptionCue(index=4, start=15.7, end=21.5, text="唯一例外是洛杉矶 USC 在内陆离海很远"),
        CaptionCue(index=5, start=21.7, end=28.8, text="最后定居芝加哥密歇根湖旁边，全都临水而居"),
    ]
    clip = CleanClipBundle(
        source_video_path="/tmp/geo.mp4",
        clean_video_path="/tmp/geo_clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=34.0,
        language="zh",
        srt_path="/tmp/geo.srt",
        captions=geo_cues,
    )
    turns = [
        SpeakerTurn(start=0.0, end=4.1, role="interviewer_question"),
        SpeakerTurn(start=4.2, end=34.0, role="main_speaker"),
    ]
    profile = _dummy_profile(34.0, turns=turns, no_overlay_zones=[(27.5, 31.0)])
    plan = run_stage2_cognitive(clip, profile, enable_llm=False)

    # Span from 4.3s..27.5s (~23.2s >= 18s) splits cleanly into Beat 1 -> Beat 2
    assert len(plan.cues) == 2
    for cue in plan.cues:
        assert cue.archetype == "spatial_cartography"
        assert cue.start >= 4.1  # >= 2.5s AND strictly after interviewer_question (0..4.1s)
        assert cue.end <= 27.5  # strictly before no_overlay_zones (27.5..31.0s)
        assert cue.duration < 18.0
        assert cue.callout_dock == "top"  # crown_y=0.34 leaves ample top headroom

    final_payload = plan.cues[-1].structured_payload
    assert len(final_payload["points"]) == 7  # 6 waterfront stops + 1 inland exception (洛杉矶 · USC)
    assert final_payload.get("exception") is not None
    assert "洛杉矶" in final_payload["exception"]["label"]


def test_stage2_llm_spoken_language_lock_and_bottom_face_dock() -> None:
    cues = [
        CaptionCue(
            index=1,
            start=0.2,
            end=9.5,
            text="OpenAI 在 ARC-AGI 拿到 83% 接近题目歧义上限",
            words=[
                WordTimestamp(word="OpenAI", start=3.0, end=3.6),
                WordTimestamp(word="ARC-AGI", start=4.1, end=4.9),
                WordTimestamp(word="83%", start=6.2, end=6.8),
            ],
        )
    ]
    clip = CleanClipBundle(
        source_video_path="/tmp/bench.mp4",
        clean_video_path="/tmp/bench_clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=14.0,
        language="zh",
        srt_path="/tmp/bench.srt",
        captions=cues,
        glossary=["ARC-AGI", "OpenAI"],
    )
    # Speaker head sits near top of frame (crown_y=0.08, chin_y=0.38) -> callout MUST dock at bottom!
    high_face_profile = _dummy_profile(14.0, crown_y=0.08, chin_y=0.38)

    def _mock_llm(_sys: str, _usr: str) -> dict:
        return {
            "clip_summary": "ARC-AGI benchmark",
            "cues": [
                {
                    "cue_id": "c1",
                    "start": 0.6,  # Violates >= 2.5s; must be clamped to >= 2.5s!
                    "end": 9.8,
                    "archetype": "benchmark_contrast",
                    "stage_mode": "in_frame_callout",
                    "headline": "AI BENCHMARK PROGRESSION",  # English-only on ZH video; must lock to ZH!
                    "thesis_delta_i": "Shows 83% ceiling",
                    "structured_payload": {
                        "bars": [{"label": "Baseline", "value": 30}, {"label": "OpenAI", "value": 83}],
                        "ceiling": {"value": 83, "label": "Ambiguity Ceiling"},
                    },
                }
            ],
        }

    plan = run_stage2_cognitive(clip, high_face_profile, llm_call=_mock_llm)
    assert len(plan.cues) == 1
    c = plan.cues[0]
    assert c.start >= 2.5
    assert c.callout_dock == "bottom"
    # Headline & generic labels locked to Simplified Chinese
    assert any("\u4e00" <= ch <= "\u9fff" for ch in c.headline)
    assert c.structured_payload["bars"][0]["label"] == "此前基线"
    assert "歧义上限" in c.structured_payload["ceiling"]["label"]
    assert len(c.word_beats) >= 1


# ==============================================================================
# Stage 3 Tests — Per-Clip Dynamic OKLCH Design Synthesis Across 4 Profiles
# ==============================================================================
def _make_plan(archetype: str, stage_mode: str, headline: str, summary: str) -> CognitivePlan:
    return CognitivePlan(
        clip_summary=summary,
        language="zh",
        cues=[
            CognitiveCue(
                cue_id="c1",
                start=3.2,
                end=11.0,
                archetype=archetype,  # type: ignore[arg-type]
                stage_mode=stage_mode,  # type: ignore[arg-type]
                headline=headline,
                thesis_delta_i=summary,
            )
        ],
    )


def test_stage3_synthesizes_four_distinct_anti_slop_oklch_design_languages() -> None:
    # 0. ΔI == 0 returns None
    empty_plan = CognitivePlan(clip_summary="Pure chat", language="zh", cues=[])
    assert run_stage3_art_director(empty_plan, _dummy_profile(15.0)) is None

    # 1. Warm Humanities / Spatial Cartography
    art_hum = run_stage3_art_director(
        _make_plan("spatial_cartography", "split_stage", "跨洲求学与未名湖临水脉络", "人文数学家跨城地理迁徙"),
        _dummy_profile(42.0, temp="warm_tungsten", oklch=(0.44, 0.052, 72.0)),
    )
    # 2. Dark Studio Tech / Benchmark Data Journalism
    art_tech = run_stage3_art_director(
        _make_plan("benchmark_contrast", "split_stage", "ARC-AGI 大模型推理基准对比", "前沿 AI 推理基准上限拆解"),
        _dummy_profile(42.0, temp="warm_tungsten", oklch=(0.24, 0.038, 56.0)),
    )
    # 3. Cool Medical / Biomechanical Schematic
    art_med = run_stage3_art_director(
        _make_plan("mechanism_specimen", "split_stage", "膝关节半月板受力传导机制", "临床运动医学解剖矢量图谱"),
        _dummy_profile(36.0, temp="cool_daylight", oklch=(0.74, 0.032, 232.0)),
    )
    # 4. High-Contrast Sports / Scale Shift Poster
    art_sport = run_stage3_art_director(
        _make_plan("scale_shift", "in_frame_callout", "跳高比赛巅峰 2.38m 破纪录跨度", "奥运体育极限爆发力拆解"),
        _dummy_profile(28.0, temp="high_contrast_stage", oklch=(0.22, 0.048, 48.0)),
    )

    specs = [art_hum, art_tech, art_med, art_sport]
    assert all(s is not None for s in specs)
    assert art_hum and art_tech and art_med and art_sport

    # Polarity & grammar diversity across the 4 profiles
    assert art_hum.is_light_surface is True
    assert art_hum.layout_grammar == "archival_cartography"
    assert art_hum.texture_kind == "archival_cotton_paper"

    assert art_tech.is_light_surface is False
    assert art_tech.layout_grammar == "architectural_data_journalism"

    assert art_med.is_light_surface is True
    assert art_med.texture_kind == "technical_cross_tick"
    assert art_med.data_font_family == "ACMono"

    assert art_sport.is_light_surface is False
    assert art_sport.layout_grammar == "high_tension_poster_callout"
    assert art_sport.enter_ms <= 200 < art_tech.enter_ms < art_hum.enter_ms

    # All 4 synthesized surface backgrounds are mutually distinct!
    bg_set = {s.surface_bg_hex for s in specs if s is not None}
    assert len(bg_set) == 4

    # Constitutional anti-slop & WCAG contrast guarantees on every synthesized spec
    for s in specs:
        assert s is not None
        for hex_val in (
            s.surface_bg_hex,
            s.surface_secondary_hex,
            s.ink_primary_hex,
            s.ink_muted_hex,
            s.accent_hex,
            s.ocean_or_grid_hex,
        ):
            assert hex_val not in BANNED_EXACT_HEXES
        assert is_banned_ai_slop_palette(s.surface_bg_hex, s.accent_hex) is False
        assert wcag_contrast_ratio(s.ink_primary_hex, s.surface_bg_hex) >= 9.5
        assert wcag_contrast_ratio(s.ink_muted_hex, s.surface_bg_hex) >= 4.9
        assert wcag_contrast_ratio(s.accent_hex, s.surface_bg_hex) >= 4.55
        _, c_surf, _ = hex_to_oklch(s.surface_bg_hex)
        assert 0.012 <= c_surf <= 0.045  # Genuine OKLCH chroma tinting (never dead greyscale!)

    # Continuous OKLCH assimilation proof: two warm humanities clips with different footage lighting get distinct tints
    art_hum_shifted = run_stage3_art_director(
        _make_plan("spatial_cartography", "split_stage", "跨洲求学与未名湖临水脉络", "人文数学家跨城地理迁徙"),
        _dummy_profile(42.0, temp="warm_tungsten", oklch=(0.68, 0.075, 32.0)),
    )
    assert art_hum_shifted is not None
    assert art_hum_shifted.surface_bg_hex != art_hum.surface_bg_hex

    # Hostile AI-slop BrandKit (#38BDF8 neon cyan on dark) is explicitly rejected
    art_guarded = run_stage3_art_director(
        _make_plan("benchmark_contrast", "split_stage", "大模型推理基准对比", "AI 基准测试"),
        _dummy_profile(30.0, temp="cool_daylight", oklch=(0.18, 0.04, 250.0)),
        brand_kit={"primary_color": "#38BDF8"},
    )
    assert art_guarded is not None
    assert art_guarded.accent_hex != "#38BDF8"
    assert is_banned_ai_slop_palette(art_guarded.surface_bg_hex, art_guarded.accent_hex) is False


def test_showcase_audit_regressions_multiword_glossary_route_reanchor_and_spoken_metrics() -> None:
    # 1. Multi-word glossary NEVER duplicates trailing tokens or overwrites Claude 4.5 with Claude 4.6
    gl = ["ARC-AGI", "Gemini 3", "Claude 4.6", "Deep Think"]
    fixed_line, _ = apply_authoritative_glossary(
        "然后 Gemini 3 给变成 30多了，Claude 4.5 还是 4.6 变成 60多了，Gemini 3 Deep Think 打到 80多",
        glossary=gl,
    )
    assert "Gemini 3 3" not in fixed_line
    assert "Claude 4.6 4.5" not in fixed_line
    assert "Deep Think Think" not in fixed_line
    assert "Claude 4.5" in fixed_line and "Gemini 3 Deep Think" in fixed_line

    # Atomic "30多了" + zero 1-char particle orphans ("的", "吧")
    lines = split_atomic_short_lines(
        "那个有的题目都是不良好定义的，打完 IMO 打什么想不出来 ARC-AGI 这些反正吧，变成 30多了",
        language="zh",
        glossary=gl,
    )
    assert any("30多了" in ln for ln in lines)
    assert all(ln not in ("的", "吧") for ln in lines)
    assert all(_display_units(ln) <= 12.5 + 1e-6 for ln in lines)

    # 2. Cold-open strap preserves internal hyphen in ARC-AGI and strips dangling particle "与"
    req_s, strap_s = detect_cold_open(
        [CaptionCue(index=1, start=0.0, end=3.1, text="所以现在大家都打到 80多")],
        language="zh",
        title="ARC-AGI 小样本规则归纳与推理测试",
        glossary=gl,
    )
    assert req_s is True
    assert "ARC-AGI" in strap_s
    assert len(strap_s) <= 16
    assert not strap_s.endswith("与")

    # 3. Spatial cartography re-anchors early interviewer teaser ("芝加哥" at 3.8s -> 06 at 29.8s)
    route_cues = [
        CaptionCue(index=1, start=3.8, end=5.7, text="包括你在芝加哥住的也离水很近"),
        CaptionCue(index=2, start=7.7, end=10.5, text="就是从这个深圳然后北大未名湖"),
        CaptionCue(index=3, start=10.5, end=16.5, text="然后 MIT 学校旁边就有河，普林斯顿也有运河"),
        CaptionCue(index=4, start=16.5, end=21.1, text="然后到纽约也有哈德逊河"),
        CaptionCue(index=5, start=21.2, end=27.0, text="唯一的一个点就是我在 USC 那几年离海边走两小时"),
        CaptionCue(index=6, start=29.7, end=35.5, text="然后后来到芝加哥这边离密歇根湖非常近"),
    ]
    r_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/r.mp4",
            clean_video_path="/tmp/r.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=41.0,
            language="zh",
            srt_path="/tmp/r.srt",
            captions=route_cues,
        ),
        _dummy_profile(41.0),
        enable_llm=False,
    )
    assert len(r_plan.cues) == 2
    assert "起点与求学" in r_plan.cues[0].headline
    assert "全程与反例" in r_plan.cues[1].headline
    pts = r_plan.cues[-1].structured_payload["points"]
    assert pts[0]["name"] == "深圳" and pts[0]["order_label"] == "01"
    assert pts[-1]["name"] == "芝加哥" and pts[-1]["order_label"] == "06"
    assert all(any("\u4e00" <= ch <= "\u9fff" for ch in c.thesis_delta_i) for c in r_plan.cues)

    # 4. Spelled-out English billion/GW metrics + atomic "$50 billion" glue + cross-cue retraction (Jensen AI Factory)
    en_split = split_atomic_short_lines(
        "Each gigawatt data center is $50 billion",
        language="en",
        max_en_words=6,
        max_en_chars=32,
    )
    assert any("$50 billion" in seg for seg in en_split)
    assert all(seg.strip() != "billion" for seg in en_split)

    en_cues = [
        CaptionCue(index=1, start=0.1, end=5.4, text="Each gigawatt data center is"),
        CaptionCue(index=2, start=5.4, end=10.9, text="$50 billion."),
        CaptionCue(index=3, start=11.0, end=26.0, text="We said it is 40 billion dollars per year of revenue generation."),
        CaptionCue(index=4, start=27.3, end=31.0, text="If delayed by just three months"),
        CaptionCue(index=5, start=31.0, end=33.0, text="that's $5 billion,"),
        CaptionCue(index=6, start=33.1, end=39.1, text="excuse me, what is that? $10 billion worth of revenues."),
    ]
    en_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/j.mp4",
            clean_video_path="/tmp/j.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=43.0,
            language="en",
            srt_path="/tmp/j.srt",
            captions=en_cues,
        ),
        _dummy_profile(43.0),
        enable_llm=False,
    )
    assert len(en_plan.cues) >= 1
    assert all(len(c.headline) <= 32 for c in en_plan.cues)
    en_bars = en_plan.cues[-1].structured_payload["bars"]
    assert [(b["label"], b["display"]) for b in en_bars] == [
        ("1GW Capex", "$50B"),
        ("Annual Revenue", "$40B"),
        ("3-Mo Delay", "$10B"),
    ]

    # 5. Stopword pronoun casing safety ("you" never turns into "You" mid-sentence) & monotonic SRT clamp
    locked_en = lock_cross_cue_entities(
        ["You know Michelle Yeoh won the Oscar.", "What matters is how you apologize."],
        glossary=["Michelle Yeoh"],
    )
    assert "how you apologize" in locked_en[1]


def test_stage0_monotonic_srt_clamp_and_stage2_no_forward_entity_leak(tmp_path: Path) -> None:
    # Overlapping raw Whisper blocks + cross-block "$10" / "billion" split must clamp monotonically & stitch atomically
    overlap_srt = tmp_path / "overlap.srt"
    overlap_srt.write_text(
        "1\n00:00:01,000 --> 00:00:04,500\nEach gigawatt data center is $50 billion\n\n"
        "2\n00:00:04,100 --> 00:00:07,200\nand generates $40 billion per year\n\n"
        "3\n00:00:07,200 --> 00:00:10,000\nif delayed by three months what is that? $10\n\n"
        "4\n00:00:10,000 --> 00:00:13,000\nbillion dollars worth of revenues\n",
        encoding="utf-8",
    )
    out_srt = resegment_atomic_short_captions(overlap_srt, tmp_path / "clean_short.srt", language="en")
    from backend.services.studio.automotion._asr_helpers import _parse_srt_blocks, _ts_to_sec

    blocks = _parse_srt_blocks(out_srt.read_text(encoding="utf-8"))
    assert any("$10 billion" in b["text"] for b in blocks)
    assert all(not b["text"].strip().endswith("? $10") for b in blocks)
    spans = [[_ts_to_sec(x.strip()) for x in b["timestamp"].split("-->")] for b in blocks]
    for prev_sp, next_sp in zip(spans, spans[1:]):
        assert prev_sp[1] <= next_sp[0] + 1e-4

    # Resegmented short Chinese cues: "变成 60多了" before "然后 Gemini 3 Deep Think" must bind to Claude 4.6, NOT Deep Think
    short_yao_cues = [
        CaptionCue(index=1, start=11.6, end=16.9, text="以前 Reasoning 就是打完 AIME 打 IMO"),
        CaptionCue(index=2, start=17.0, end=21.8, text="打完 IMO 打什么想不出来 ARC-AGI 这些"),
        CaptionCue(index=3, start=22.0, end=25.6, text="然后 ARC-AGI Gemini 3 之前大家最高的"),
        CaptionCue(index=4, start=26.2, end=27.8, text="可能十几这样子吧"),
        CaptionCue(index=5, start=30.8, end=33.9, text="然后 Gemini 3 给变成 30多了"),
        CaptionCue(index=6, start=33.9, end=36.2, text="然后 Claude 4.5 还是 4.6"),
        CaptionCue(index=7, start=36.2, end=37.8, text="变成, 4.6 应该是,"),
        CaptionCue(index=8, start=37.8, end=39.0, text="变成 60多了"),
        CaptionCue(index=9, start=39.4, end=42.0, text="然后 Gemini 3 Deep Think"),
        CaptionCue(index=10, start=42.0, end=44.4, text="一下打到 80多"),
    ]
    yao_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/y.mp4",
            clean_video_path="/tmp/y.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=44.5,
            language="zh",
            srt_path="/tmp/y.srt",
            captions=short_yao_cues,
        ),
        _dummy_profile(44.5),
        title="ARC-AGI 抽象推理测试",
        enable_llm=False,
    )
    assert len(yao_plan.cues) == 2
    specs = yao_plan.cues[0].structured_payload["specimens"]
    assert [s["code"] for s in specs] == ["环节 01 · AIME", "环节 02 · IMO", "环节 03 · ARC-AGI"]
    bars = yao_plan.cues[1].structured_payload["bars"]
    assert [(b["label"], b["display"]) for b in bars] == [
        ("此前最高", "15+"),
        ("Gemini 3", "30+"),
        ("Claude 4.6", "60+"),
        ("Deep Think", "80+"),
    ]


# ==============================================================================
# Phase 2 Tests — 16:9 Wide Graphic Zones, Silent Outro Bumper Trim,
# Abstract Psychological Visual Journalism & Style Reroll / Brand-Shell Fusion
# ==============================================================================
def _synth_wide_banner_clip(
    out_mp4: Path,
    *,
    speech_end_sec: float,
    banner_start_sec: float = 3.95,
    duration_sec: float = 5.2,
) -> Path:
    """Synthesize a 16:9 (640x360) clip with speech up to ``speech_end_sec`` and a full-width lower-third banner."""
    ff = get_ffmpeg_path()
    vf = (
        "drawbox=x=256:y=72:w=128:h=96:color=#D8A488:t=fill,"
        f"drawbox=x=12:y=278:w=616:h=46:color=#F6E7C8:t=fill:enable='gte(t,{banner_start_sec})'"
    )
    af = f"aevalsrc='0.22*sin(2*PI*380*t)*between(t,0.20,{speech_end_sec})':s=16000:d={duration_sec}"
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=#2E241E:s=640x360:r=20:d={duration_sec}",
        "-f",
        "lavfi",
        "-i",
        af,
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return out_mp4


def test_phase2_stage1_wide_graphic_zones_and_stage0_silent_outro_bumper_trim(tmp_path: Path) -> None:
    # 1. Clean 16:9 clip without peripheral banners has empty wide_graphic_zones
    clean_wide = _synth_colored_clip(tmp_path / "clean_16_9.mp4", bg_hex="#3A2D24", width=640, height=360, duration=3.0)
    p_clean = run_stage1_profiler(clean_wide)
    assert p_clean.wide_graphic_zones == []

    # 2. Silent post-speech credit bumper (speech ends at 3.60s, banner runs 3.95..5.20s):
    # Stage 1 detects wide_graphic_zones & merges into no_overlay_zones; Stage 0 trims the silent bumper tail cleanly!
    silent_bumper_mp4 = _synth_wide_banner_clip(
        tmp_path / "silent_outro_bumper.mp4",
        speech_end_sec=3.60,
        banner_start_sec=3.95,
        duration_sec=5.2,
    )
    direct_zones = detect_native_wide_graphic_zones(silent_bumper_mp4)
    assert len(direct_zones) == 1
    assert direct_zones[0][0] <= 3.95 and direct_zones[0][1] >= 5.0

    p_bumper = run_stage1_profiler(silent_bumper_mp4)
    assert len(p_bumper.wide_graphic_zones) == 1
    assert any(z0 <= 3.95 and z1 >= 5.0 for z0, z1 in p_bumper.no_overlay_zones)

    silent_srt = tmp_path / "silent_outro_bumper.srt"
    silent_srt.write_text(
        "1\n00:00:00,250 --> 00:00:03,600\nTaking on the wings of death and living to tell the tale.\n",
        encoding="utf-8",
    )
    trimmed_bundle = run_stage0_integrity(
        silent_bumper_mp4,
        silent_srt,
        tmp_path / "s0_silent_bumper",
    )
    assert 0.85 <= trimmed_bundle.tail_trim_sec <= 1.8
    assert trimmed_bundle.duration_sec <= 4.35
    assert "living to tell the tale" in " ".join(c.text for c in trimmed_bundle.captions)

    # 3. Active speech overlapping wide lower-third (Michelle Yeoh pattern: speech continues to 5.05s):
    # Stage 0 MUST NOT chop active speech; Stage 1 preserves wide_graphic_zones for uncropped 16:9 Cinema safeguard
    spoken_banner_mp4 = _synth_wide_banner_clip(
        tmp_path / "spoken_lower_third.mp4",
        speech_end_sec=5.05,
        banner_start_sec=3.95,
        duration_sec=5.2,
    )
    spoken_srt = tmp_path / "spoken_lower_third.srt"
    spoken_srt.write_text(
        "1\n00:00:00,250 --> 00:00:05,050\nTaking on the wings of death and living to tell the tale.\n",
        encoding="utf-8",
    )
    intact_bundle = run_stage0_integrity(
        spoken_banner_mp4,
        spoken_srt,
        tmp_path / "s0_spoken_banner",
    )
    assert intact_bundle.tail_trim_sec == 0.0
    p_intact = run_stage1_profiler(intact_bundle)
    assert len(p_intact.wide_graphic_zones) == 1


def test_phase2_stage2_abstract_psychological_polarity_loop_and_life_stages() -> None:
    import re

    banned_ppt_re = re.compile(
        r"(?:0[1-9]|STAGE|STEP|KEY\s+FINDING|核心机制|深层机制|机制拆解|对照基准|传导节点|核心跃迁|认知转向|内在主体边界)",
        re.IGNORECASE,
    )

    # 1. Dialectical Metaphorical Polarity (zero digits: "不做猎物，做牧羊犬") -> Literary poetic_quote (in_frame_kinetic)
    polarity_cues = [
        CaptionCue(index=1, start=0.3, end=3.1, text="很多人一生都在害怕外界的评价和眼神"),
        CaptionCue(index=2, start=3.4, end=8.6, text="在亲密关系和社会规训里，不做猎物，做牧羊犬"),
        CaptionCue(index=3, start=8.9, end=14.2, text="真正的自我主体性是收回内在边界与主动守护的秩序"),
    ]
    pol_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/anpu.mp4",
            clean_video_path="/tmp/anpu.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=16.0,
            language="zh",
            srt_path="/tmp/anpu.srt",
            captions=polarity_cues,
        ),
        _dummy_profile(16.0),
        title="张伟对谈安溥：不做猎物，做牧羊犬。",
        enable_llm=False,
    )
    assert len(pol_plan.cues) == 1
    pol_cue = pol_plan.cues[0]
    assert pol_cue.archetype == "poetic_quote"
    assert pol_cue.stage_mode == "in_frame_kinetic"
    assert pol_cue.start >= 2.5
    assert 3.4 <= pol_cue.duration <= 4.5
    assert pol_cue.structured_payload.get("verbatim_lines") == ["不做猎物，做牧羊犬"]
    assert all(len(ln) <= 14 for ln in pol_cue.structured_payload["verbatim_lines"])
    assert not banned_ppt_re.search(pol_cue.headline)
    assert "bars" not in pol_cue.structured_payload and "nodes" not in pol_cue.structured_payload

    # 2. Recursive Inner Tension ("越...越..." grounded in psychological concepts) -> single verbatim poetic_quote (0 flow nodes!)
    loop_cues = [
        CaptionCue(index=1, start=0.4, end=3.0, text="为什么很多人在关系里总是感到疲惫"),
        CaptionCue(index=2, start=3.3, end=9.2, text="因为你越急着讨好外界证明自己，就越容易陷入精神内耗"),
        CaptionCue(index=3, start=9.5, end=14.5, text="只有觉察这种潜意识防御机制，才能重建自我边界"),
    ]
    loop_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/ploop.mp4",
            clean_video_path="/tmp/ploop.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=16.0,
            language="zh",
            srt_path="/tmp/ploop.srt",
            captions=loop_cues,
        ),
        _dummy_profile(16.0),
        enable_llm=False,
    )
    assert len(loop_plan.cues) == 1
    assert loop_plan.cues[0].archetype == "poetic_quote"
    assert loop_plan.cues[0].stage_mode == "in_frame_kinetic"
    assert 3.4 <= loop_plan.cues[0].duration <= 4.5
    assert all(len(ln) <= 14 for ln in loop_plan.cues[0].structured_payload["verbatim_lines"])
    assert not banned_ppt_re.search(loop_plan.cues[0].headline)
    assert "nodes" not in loop_plan.cues[0].structured_payload

    # 3. Three-Decade Life-Stage Reflection (20岁 -> 30岁 -> 40岁) -> single verbatim resolution poetic_quote (0 01/02/03!)
    decade_cues = [
        CaptionCue(index=1, start=0.3, end=2.8, text="回看成长里的自我认知变化"),
        CaptionCue(index=2, start=3.1, end=6.8, text="20岁的时候总在焦虑外界怎么定义自己"),
        CaptionCue(index=3, start=7.0, end=10.8, text="30岁开始直面孤独与亲密关系的边界"),
        CaptionCue(index=4, start=11.0, end=15.0, text="到了40岁终于接纳脆弱并建立内在主体性"),
    ]
    dec_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/dec.mp4",
            clean_video_path="/tmp/dec.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=16.5,
            language="zh",
            srt_path="/tmp/dec.srt",
            captions=decade_cues,
        ),
        _dummy_profile(16.5),
        enable_llm=False,
    )
    assert len(dec_plan.cues) == 1
    assert dec_plan.cues[0].archetype == "poetic_quote"
    assert dec_plan.cues[0].stage_mode == "in_frame_kinetic"
    assert 3.4 <= dec_plan.cues[0].duration <= 4.5
    assert all(len(ln) <= 14 for ln in dec_plan.cues[0].structured_payload["verbatim_lines"])
    assert not banned_ppt_re.search(dec_plan.cues[0].headline)

    # 4. Traditional Chinese Whisper ASR lines (real Q5qvNk4hPTQ style: split short captions, zero digits)
    trad_cues = [
        CaptionCue(index=1, start=0.2, end=3.0, text="我覺得人生其實他的底色"),
        CaptionCue(index=2, start=3.1, end=6.2, text="就有那麼一點點自我覺察的成分在"),
        CaptionCue(index=3, start=6.5, end=9.2, text="就從我哭我笑變成"),
        CaptionCue(index=4, start=9.3, end=13.5, text="我看著自己因為這件事而哭"),
    ]
    trad_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/q5_trad.mp4",
            clean_video_path="/tmp/q5_trad.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=16.0,
            language="zh",
            srt_path="/tmp/q5_trad.srt",
            captions=trad_cues,
        ),
        _dummy_profile(16.0),
        title="張偉對談安溥：不做獵物，做牧羊犬。",
        enable_llm=False,
    )
    assert len(trad_plan.cues) == 1
    assert trad_plan.cues[0].archetype == "poetic_quote"
    assert trad_plan.cues[0].stage_mode == "in_frame_kinetic"
    assert 3.4 <= trad_plan.cues[0].duration <= 4.5
    assert not banned_ppt_re.search(trad_plan.cues[0].headline)


def test_phase2_stage3_style_reroll_brand_shell_fusion_and_humanist_monograph() -> None:
    base_plan = _make_plan("benchmark_contrast", "split_stage", "ARC-AGI 大模型推理基准对比", "前沿 AI 推理基准拆解")
    prof_dark = _dummy_profile(32.0, temp="warm_tungsten", oklch=(0.24, 0.036, 58.0))

    # 1. 1-Click Style Reroll overrides
    reroll_specs = {
        fam: run_stage3_art_director(base_plan, prof_dark, style_family_override=fam)  # type: ignore[arg-type]
        for fam in ("archival_paper", "darkroom_journalism", "swiss_schematic", "poster_callout")
    }
    assert all(s is not None for s in reroll_specs.values())
    assert reroll_specs["archival_paper"].is_light_surface is True  # type: ignore[union-attr]
    assert reroll_specs["archival_paper"].texture_kind == "archival_cotton_paper"  # type: ignore[union-attr]
    assert reroll_specs["darkroom_journalism"].is_light_surface is False  # type: ignore[union-attr]
    assert reroll_specs["swiss_schematic"].is_light_surface is True  # type: ignore[union-attr]
    assert reroll_specs["swiss_schematic"].texture_kind == "technical_cross_tick"  # type: ignore[union-attr]
    assert reroll_specs["poster_callout"].layout_grammar == "high_tension_poster_callout"  # type: ignore[union-attr]
    assert len({s.surface_bg_hex for s in reroll_specs.values() if s is not None}) == 4

    # 2. Brand-Shell Template Fusion locks accent_hex to brand_kit["primary_color"] with WCAG >= 4.55:1
    fused_warm = run_stage3_art_director(
        base_plan,
        prof_dark,
        options=StudioAutoMotionOptions(
            mode="brand_shell_fusion",
            brand_kit={"primary_color": "#E05A3A"},
        ),
    )
    assert fused_warm is not None
    assert fused_warm.accent_hex == "#E05A3A"
    assert wcag_contrast_ratio(fused_warm.accent_hex, fused_warm.surface_bg_hex) >= 4.55

    fused_deep = run_stage3_art_director(
        base_plan,
        prof_dark,
        mode="brand_shell_fusion",
        brand_kit={"primary_color": "#0F766E"},
    )
    assert fused_deep is not None
    assert fused_deep.accent_hex == "#0F766E"
    assert fused_deep.is_light_surface is True
    assert wcag_contrast_ratio(fused_deep.accent_hex, fused_deep.surface_bg_hex) >= 4.55

    # Off mode returns None cleanly
    assert run_stage3_art_director(base_plan, prof_dark, mode="off") is None

    # 3. Humanist Monograph voice for psychological / philosophical essays (medium/bright warm linen vs dark charcoal)
    psych_plan = CognitivePlan(
        clip_summary="张伟对谈安溥：不做猎物，做牧羊犬",
        language="zh",
        cues=[
            CognitiveCue(
                cue_id="cue_psych_polarity_01",
                start=3.2,
                end=12.5,
                archetype="mechanism_specimen",
                stage_mode="split_stage",
                headline="从猎物到牧羊犬的认知转向",
                thesis_delta_i="对照「猎物」与「牧羊犬」两极处境，拆解内在主体性的建立机制。",
                structured_payload={"diagram_kind": "conceptual_polarity"},
            )
        ],
    )
    monograph_light = run_stage3_art_director(
        psych_plan,
        _dummy_profile(30.0, temp="warm_tungsten", oklch=(0.56, 0.038, 74.0)),
    )
    monograph_dark = run_stage3_art_director(
        psych_plan,
        _dummy_profile(30.0, temp="warm_tungsten", oklch=(0.24, 0.032, 56.0)),
    )
    assert monograph_light is not None and monograph_dark is not None
    assert monograph_light.is_light_surface is True
    assert "Warm Linen Monograph" in monograph_light.design_system_name
    assert monograph_light.primary_font_family == "ACEdSerif"
    assert monograph_light.data_font_family == "ACMono"
    assert monograph_light.serif_accent_family == "ACGeorgia"
    assert 290 <= monograph_light.enter_ms <= 325
    assert monograph_light.motion_easing == "cubic-bezier(0.22, 1, 0.36, 1)"
    assert wcag_contrast_ratio(monograph_light.accent_hex, monograph_light.surface_bg_hex) >= 4.55

    assert monograph_dark.is_light_surface is False
    assert "Cinema Charcoal Humanist Monograph" in monograph_dark.design_system_name
    assert monograph_dark.texture_kind == "35mm_film_grain"
    assert wcag_contrast_ratio(monograph_dark.accent_hex, monograph_dark.surface_bg_hex) >= 4.55


def test_phase2_real_footage_audit_regressions(tmp_path: Path) -> None:
    # 1. Stage 1 wide_graphic_zones rejects 1D vertical wall slats & static top-corner watermarks
    import numpy as np

    frames = np.full((12, 270, 480, 3), 48, dtype=np.uint8)
    # Static top-right watermark in top 8% (y < 22) + vertical wooden wall slats (||||||, 1D dx without dy)
    frames[:, 6:18, 410:468, :] = 240
    for col in range(18, 120, 8):
        frames[:, 30:250, col : col + 3, :] = 195
    assert detect_native_wide_graphic_zones(frames, width=1920, height=1080, cadence_sec=0.25) == []

    # 2. Stage 0 Traditional -> Simplified normalization & homophone cleanup ("什麼" -> "什么", "看手" -> "看守")
    norm_zh = normalize_traditional_to_simplified_zh("面對現在的革迷，不是在幫忙看手什麼，無常的很常性")
    assert "什麼" not in norm_zh and "什么" in norm_zh
    assert "歌迷" in norm_zh and "帮忙看守" in norm_zh and "无常的恒常性" in norm_zh

    # 3. Unpunctuated resegmented short lines ("把舞台的" + "边界" + "轻轻地给收起来") never truncate mid-NP or emit "的的"
    sheepdog_cues = [
        CaptionCue(index=1, start=8.2, end=14.9, text="我觉得保护有时候也是一种权力的展现"),
        CaptionCue(index=2, start=26.7, end=29.9, text="那我不是在帮忙看守什么"),
        CaptionCue(index=3, start=29.9, end=32.8, text="那我反而其实就是把舞台的"),
        CaptionCue(index=4, start=32.8, end=33.5, text="边界"),
        CaptionCue(index=5, start=33.5, end=35.1, text="轻轻地给收起来"),
    ]
    sd_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/sd.mp4",
            clean_video_path="/tmp/sd.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=43.8,
            language="zh",
            srt_path="/tmp/sd.srt",
            captions=sheepdog_cues,
        ),
        _dummy_profile(43.8),
        title="张伟对谈安溥：不做猎物，做牧羊犬。",
        enable_llm=False,
    )
    assert len(sd_plan.cues) == 1
    assert "的的" not in sd_plan.cues[0].headline
    assert sd_plan.cues[0].archetype == "poetic_quote"
    assert sd_plan.cues[0].stage_mode == "in_frame_kinetic"
    assert 3.4 <= sd_plan.cues[0].duration <= 4.5
    assert sd_plan.cues[0].structured_payload["verbatim_lines"] == [
        "不做猎物，做牧羊犬",
        "把舞台的边界轻轻收起来",
    ]

    # 4. Poetic Metaphor / Impermanence ("潮水...无常的恒常性...潮来潮往" -> poetic_metaphor, full_canvas_vo 3.6..4.5s)
    tide_cues = [
        CaptionCue(index=1, start=5.0, end=12.5, text="其实潮水会是你对人生不可控制性的表达吗"),
        CaptionCue(index=2, start=12.6, end=18.1, text="潮水对我来说比较像是提醒我无常的恒常性"),
        CaptionCue(index=3, start=18.1, end=27.6, text="就是潮来潮往，它的那个往复其实是恒常的"),
        CaptionCue(index=4, start=27.6, end=35.4, text="没有什么永远不变的，但也没有什么需要绝望，下一刻也要来了"),
    ]
    tide_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/tide.mp4",
            clean_video_path="/tmp/tide.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=38.2,
            language="zh",
            srt_path="/tmp/tide.srt",
            captions=tide_cues,
        ),
        _dummy_profile(38.2),
        enable_llm=False,
    )
    assert len(tide_plan.cues) == 1
    assert tide_plan.cues[0].archetype == "poetic_metaphor"
    assert tide_plan.cues[0].stage_mode == "full_canvas_vo"
    assert 3.6 <= tide_plan.cues[0].duration <= 4.5
    assert tide_plan.cues[0].structured_payload.get("metaphor_motif") == "tidal_waves"
    assert tide_plan.cues[0].structured_payload.get("verbatim_quote") == "潮来潮往，往复其实是恒常的"
    assert "nodes" not in tide_plan.cues[0].structured_payload
    tide_art = run_stage3_art_director(tide_plan, _dummy_profile(38.2, oklch=(0.21, 0.02, 44.0)))
    assert tide_art is not None and tide_art.is_light_surface is False and "Humanist Monograph" in tide_art.design_system_name

    # 5. Distinct subject labels ("Stripe" vs "Average Corp"), spoken multipliers ("1x" -> "3.5x"),
    # fractions ("a quarter of" + "140th" -> "25%" + "1/40th"), comma-thousands ("5,000 away ... 200,000 followers"),
    # and Traditional Chinese "1200億 / 1萬億美元" magnitude scaling
    altman1 = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/a1.mp4",
            clean_video_path="/tmp/a1.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=44.0,
            language="en",
            srt_path="/tmp/a1.srt",
            captions=[
                CaptionCue(index=1, start=17.5, end=23.1, text="It still isn't diffused. I think Stripe is spending like"),
                CaptionCue(index=2, start=23.1, end=28.8, text="1%, I think the average corporation is spending like 0.1%."),
            ],
        ),
        _dummy_profile(44.0),
        enable_llm=False,
    )
    assert [(b["label"], b["display"]) for b in altman1.cues[0].structured_payload["bars"]] == [
        ("Stripe", "1%"),
        ("Average Corp", "0.1%"),
    ]

    cembalest_lines = split_atomic_short_lines(
        "It now is three and a half times, from one times here, it's now three and a half times bigger",
        language="en",
    )
    assert any("three and a half times" in ln for ln in cembalest_lines)
    cemb_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/c2.mp4",
            clean_video_path="/tmp/c2.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=55.0,
            language="en",
            srt_path="/tmp/c2.srt",
            captions=[
                CaptionCue(
                    index=i + 1,
                    start=12.6 + i * 1.8,
                    end=14.3 + i * 1.8,
                    text=ln,
                )
                for i, ln in enumerate(cembalest_lines)
            ],
        ),
        _dummy_profile(55.0, no_overlay_zones=[(36.2, 54.3)]),
        enable_llm=False,
    )
    assert len(cemb_plan.cues) == 1
    assert cemb_plan.cues[0].archetype == "scale_shift"
    assert cemb_plan.cues[0].end <= 36.2
    assert cemb_plan.cues[0].structured_payload["before_value"] == "1x"
    assert cemb_plan.cues[0].structured_payload["after_value"] == "3.5x"

    zeng_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/zm.mp4",
            clean_video_path="/tmp/zm.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=50.0,
            language="zh",
            srt_path="/tmp/zm.srt",
            captions=[
                CaptionCue(index=1, start=3.6, end=6.7, text="雅戶2000年的時候達到了1200億美元市值"),
                CaptionCue(index=2, start=12.6, end=16.8, text="那時候的1000億美元相當於今天的1萬億美元"),
                CaptionCue(index=3, start=40.2, end=41.0, text="AOL"),
                CaptionCue(index=4, start=45.6, end=49.9, text="2000年高點的時候是2200億美元"),
            ],
        ),
        _dummy_profile(50.0),
        enable_llm=False,
    )
    assert len(zeng_plan.cues) >= 1
    zm_bars = zeng_plan.cues[-1].structured_payload["bars"]
    assert any(b["display"] == "1万亿美元" and b["highlight"] is True for b in zm_bars)
    assert any(b["label"] == "AOL" and b["display"] == "2200亿美元" for b in zm_bars)


# ==============================================================================
# Phase 3 Tests — 5-Mode Creator StageChoreographer & Anti-Monotony Montage Law
# ==============================================================================
def test_phase3_five_mode_stage_choreographer_and_anti_monotony_montage() -> None:
    # 1. Yu Deng 2-beat cartography: Beat 1 canvas_corner_pip (bottom_left) -> Beat 2 full_canvas_vo (3.2..7.5s)
    route_cues = [
        CaptionCue(index=1, start=3.8, end=5.7, text="包括你在芝加哥住的也离水很近"),
        CaptionCue(index=2, start=7.7, end=10.5, text="就是从这个深圳然后北大未名湖"),
        CaptionCue(index=3, start=10.5, end=16.5, text="然后 MIT 学校旁边就有河，普林斯顿也有运河"),
        CaptionCue(index=4, start=16.5, end=21.1, text="然后到纽约也有哈德逊河"),
        CaptionCue(index=5, start=21.2, end=27.0, text="唯一的一个点就是我在 USC 那几年离海边走两小时"),
        CaptionCue(index=6, start=29.7, end=35.5, text="然后后来到芝加哥这边离密歇根湖非常近"),
    ]
    yudeng_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/yd.mp4",
            clean_video_path="/tmp/yd.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=41.0,
            language="zh",
            srt_path="/tmp/yd.srt",
            captions=route_cues,
        ),
        _dummy_profile(41.0),
        enable_llm=False,
    )
    assert [c.stage_mode for c in yudeng_plan.cues] == ["canvas_corner_pip", "full_canvas_vo"]
    assert yudeng_plan.cues[0].pip_corner == "bottom_left"
    assert PIP_RECT_BOTTOM_LEFT == (56, 1036, 256, 312)
    assert yudeng_plan.cues[0].pip_reserved_rect_1080x1920 == PIP_RECT_BOTTOM_LEFT
    assert PIP_RECT_BOTTOM_LEFT[1] + PIP_RECT_BOTTOM_LEFT[3] == 1348 <= 1368
    assert yudeng_plan.cues[1].start >= 3.0
    assert 3.2 <= yudeng_plan.cues[1].duration <= 7.5
    assert yudeng_plan.cues[1].pip_corner == "none"
    assert yudeng_plan.cues[1].pip_reserved_rect_1080x1920 is None

    # 2. Yao Shunyu 2-beat AI mechanism + benchmark: Beat 1 canvas_corner_pip (bottom_right) -> Beat 2 full_canvas_vo
    yao_cues = [
        CaptionCue(index=1, start=11.6, end=16.9, text="以前 Reasoning 就是打完 AIME 打 IMO"),
        CaptionCue(index=2, start=17.0, end=21.8, text="打完 IMO 打什么想不出来 ARC-AGI 这些"),
        CaptionCue(index=3, start=22.0, end=25.6, text="然后 ARC-AGI Gemini 3 之前大家最高的"),
        CaptionCue(index=4, start=26.2, end=27.8, text="可能十几这样子吧"),
        CaptionCue(index=5, start=30.8, end=33.9, text="然后 Gemini 3 给变成 30多了"),
        CaptionCue(index=6, start=33.9, end=37.8, text="然后 Claude 4.6 变成 60多了"),
        CaptionCue(index=7, start=39.4, end=44.0, text="然后 Gemini 3 Deep Think 一下打到 80多"),
    ]
    yao_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/yao.mp4",
            clean_video_path="/tmp/yao.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=45.0,
            language="zh",
            srt_path="/tmp/yao.srt",
            captions=yao_cues,
        ),
        _dummy_profile(45.0),
        title="ARC-AGI 抽象推理测试",
        enable_llm=False,
    )
    assert [c.stage_mode for c in yao_plan.cues] == ["canvas_corner_pip", "full_canvas_vo"]
    assert yao_plan.cues[0].pip_corner == "bottom_right"
    assert PIP_RECT_BOTTOM_RIGHT == (768, 1036, 256, 312)
    assert yao_plan.cues[0].pip_reserved_rect_1080x1920 == PIP_RECT_BOTTOM_RIGHT
    assert PIP_RECT_BOTTOM_RIGHT[1] + PIP_RECT_BOTTOM_RIGHT[3] == 1348 <= 1368
    assert yao_plan.cues[1].start >= 3.0
    assert 3.2 <= yao_plan.cues[1].duration <= 7.5

    # 3. Anpu philosophical cycle -> full_canvas_vo (3.2s..7.5s, cuts back to speaker!)
    tide_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/anpu_tide.mp4",
            clean_video_path="/tmp/anpu_tide.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=38.2,
            language="zh",
            srt_path="/tmp/anpu_tide.srt",
            captions=[
                CaptionCue(index=1, start=12.6, end=18.1, text="潮水对我来说比较像是提醒我无常的恒常性"),
                CaptionCue(index=2, start=18.1, end=27.6, text="就是潮来潮往，它的那个往复其实是恒常的"),
                CaptionCue(index=3, start=27.6, end=35.4, text="没有什么永远不变的，但也没有什么需要绝望，下一刻也要来了"),
            ],
        ),
        _dummy_profile(38.2),
        enable_llm=False,
    )
    assert len(tide_plan.cues) == 1
    assert tide_plan.cues[0].archetype == "poetic_metaphor"
    assert tide_plan.cues[0].stage_mode == "full_canvas_vo"
    assert tide_plan.cues[0].start >= 3.0
    assert 3.6 <= tide_plan.cues[0].duration <= 4.5

    # 4. Cembalest 1x -> 3.5x scale_shift -> frameless in_frame_kinetic
    cemb_plan = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/cemb.mp4",
            clean_video_path="/tmp/cemb.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=55.0,
            language="en",
            srt_path="/tmp/cemb.srt",
            captions=[
                CaptionCue(
                    index=1,
                    start=12.6,
                    end=19.8,
                    text="It now is three and a half times, from one times here, it's now three and a half times bigger",
                ),
            ],
        ),
        _dummy_profile(55.0, no_overlay_zones=[(36.2, 54.3)]),
        enable_llm=False,
    )
    assert len(cemb_plan.cues) == 1
    assert cemb_plan.cues[0].stage_mode == "in_frame_kinetic"
    assert 2.5 <= cemb_plan.cues[0].duration <= 5.8

    # 5. Anti-Monotony Law & Specialist split_stage Demotion (<20% usage; consecutive duplicates forbidden)
    dup_input = [
        CognitiveCue(
            cue_id="d1",
            start=4.0,
            end=11.0,
            archetype="benchmark_contrast",
            stage_mode="canvas_corner_pip",
            headline="第一阶段基准",
            thesis_delta_i="第一阶段拆解",
            structured_payload={"bars": [{"label": "A", "value": 10}, {"label": "B", "value": 30}]},
        ),
        CognitiveCue(
            cue_id="d2",
            start=14.0,
            end=21.0,
            archetype="benchmark_contrast",
            stage_mode="canvas_corner_pip",
            headline="第二阶段终局",
            thesis_delta_i="第二阶段上限",
            structured_payload={"bars": [{"label": "A", "value": 10}, {"label": "C", "value": 85}]},
        ),
    ]
    dummy_bundle = CleanClipBundle(
        source_video_path="/tmp/d.mp4",
        clean_video_path="/tmp/d.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=28.0,
        language="zh",
        srt_path="/tmp/d.srt",
        captions=[CaptionCue(index=1, start=4.0, end=21.0, text="基准与终局对比")],
    )
    varied = assign_cinematic_stage_choreography(dup_input, clean_clip=dummy_bundle, profile=_dummy_profile(28.0))
    assert varied[0].stage_mode != varied[1].stage_mode

    # Multi-speaker wide 16:9 roundtable (>8.5s, alternating wide-stage speakers) IS permitted specialist split_stage
    rt_tracks = [
        FaceTrackSample(
            t=round(i * 0.2, 2),
            bbox=(0.18 if (i // 5) % 2 == 0 else 0.72, 0.36, 0.12, 0.22),
            crown_y=0.36,
            chin_y=0.58,
            area_ratio=0.026,
        )
        for i in range(int(26.0 / 0.2))
    ]
    rt_profile = _dummy_profile(26.0).model_copy(update={"face_tracks": rt_tracks})
    rt_bundle = dummy_bundle.model_copy(
        update={
            "duration_sec": 26.0,
            "captions": [
                CaptionCue(index=1, start=5.0, end=10.0, text=">> 嘉宾甲：这个产业结构已经变化"),
                CaptionCue(index=2, start=10.2, end=16.0, text=">> 嘉宾乙：但资本开支周期才刚开始"),
            ],
        }
    )
    rt_cue = [
        CognitiveCue(
            cue_id="rt1",
            start=5.0,
            end=16.0,
            archetype="mechanism_specimen",
            stage_mode="split_stage",
            headline="圆桌产业周期交锋",
            thesis_delta_i="保留双人同框圆桌肢体互动与上方机制图谱",
        )
    ]
    rt_out = assign_cinematic_stage_choreography(rt_cue, clean_clip=rt_bundle, profile=rt_profile)
    assert rt_out[0].stage_mode == "split_stage"


def test_p0_production_auto_frame_shot_tracks_and_fit_pip_promotion() -> None:
    from backend.services.studio.automotion.stage1_profiler import _interpolate_boxes_within_shots

    # 1. Hard shot cuts in framing_crop_track NEVER interpolate x linearly across the cut!
    times = [round(i * 0.5, 2) for i in range(10)]  # 0.0 .. 4.5s
    raw_boxes = [
        (0.10, 0.20, 0.20, 0.30) if i == 0 else ((0.72, 0.22, 0.20, 0.30) if i == 6 else None)
        for i in range(10)
    ]
    shot_track = [
        {"start": 0.0, "crop_x": 0.08, "mode": "crop", "ease": 0.0},
        {"start": 2.5, "crop_x": 0.90, "mode": "crop", "ease": 0.0},
    ]
    aligned = _interpolate_boxes_within_shots(
        raw_boxes,
        times=times,
        framing_crop_track=shot_track,
        src_w=1920,
        src_h=1080,
    )
    # Before cut (t=0.0..2.0, indices 0..4), x stays strictly on the left speaker (<0.20), zero mid-table drift!
    assert all(aligned[i][0] < 0.20 for i in range(5))
    # Immediately at cut (t=2.5, index 5), x jumps instantaneously to right speaker (>0.65)!
    assert all(aligned[i][0] > 0.65 for i in range(5, 10))

    # 2. canvas_corner_pip promotes automatically to full_canvas_vo when >=35% of window is mode=='fit' or track is empty
    pip_cand = [
        CognitiveCue(
            cue_id="p_fit",
            start=5.0,
            end=14.0,
            archetype="mechanism_specimen",
            stage_mode="canvas_corner_pip",
            headline="多阶段机制拆解",
            thesis_delta_i="拆解多阶段机制演进",
            structured_payload={"specimens": [{"index": "01", "title": "A"}, {"index": "02", "title": "B"}]},
        )
    ]
    bundle = CleanClipBundle(
        source_video_path="/tmp/f.mp4",
        clean_video_path="/tmp/f.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=24.0,
        language="zh",
        srt_path="/tmp/f.srt",
        captions=[CaptionCue(index=1, start=5.0, end=14.0, text="多阶段机制拆解")],
    )
    fit_heavy_prof = _dummy_profile(
        24.0,
        framing_crop_track=[
            {"start": 0.0, "crop_x": 0.45, "mode": "crop", "ease": 0.0},
            {"start": 6.0, "crop_x": 0.50, "mode": "fit", "ease": 0.0},
            {"start": 10.2, "crop_x": 0.55, "mode": "crop", "ease": 0.0},
        ],
    )
    promoted_fit = assign_cinematic_stage_choreography(pip_cand, clean_clip=bundle, profile=fit_heavy_prof)
    assert promoted_fit[0].stage_mode == "full_canvas_vo"
    assert promoted_fit[0].pip_corner == "none"
    assert promoted_fit[0].pip_reserved_rect_1080x1920 is None

    empty_track_prof = _dummy_profile(24.0, framing_crop_x=None, framing_crop_track=[])
    promoted_empty = assign_cinematic_stage_choreography(pip_cand, clean_clip=bundle, profile=empty_track_prof)
    assert promoted_empty[0].stage_mode == "full_canvas_vo"

    # 3. _sanitize_framing_crop_track absorbs 0.40s leading empty-table 'crop' stub into 'fit'
    # and clamps slightly edge-sliced solo 'crop' boxes to keep confident YuNet faces 100% intact
    import numpy as np
    from backend.services.studio.automotion.stage1_profiler import _sanitize_framing_crop_track

    stub_frames = np.full((15, 270, 480, 3), 64, dtype=np.uint8)
    stub_times = [round(i * 0.2, 2) for i in range(15)]  # 0.0 .. 2.8s
    # Two speakers at far left (0.12..0.22) and far right (0.78..0.88) during 0.0..1.4s, then solo speaker at 0.56..0.68
    conf_faces = [
        [(0.12, 0.22, 0.91), (0.78, 0.88, 0.89)] if t < 1.4 else [(0.56, 0.68, 0.92)]
        for t in stub_times
    ]
    raw_stub_track = [
        {"start": 0.0, "crop_x": 0.467, "mode": "crop"},  # 0.40s empty-table micro-stub
        {"start": 0.4, "crop_x": 0.500, "mode": "fit"},
        {"start": 1.4, "crop_x": 0.840, "mode": "crop"},  # left edge 0.574 slices face (0.56..0.68)!
    ]
    san_cx, san_track = _sanitize_framing_crop_track(
        0.467,
        raw_stub_track,
        frames_rgb=stub_frames,
        times=stub_times,
        confident_faces_per_frame=conf_faces,
        width=1920,
        height=1080,
        duration_sec=3.0,
    )
    assert san_cx == 0.5
    assert san_track[0]["start"] == 0.0 and san_track[0]["mode"] == "fit"
    # Second segment clamped slightly leftward so crop_left <= 0.56 - 0.008 (crop_x <= 0.807)
    assert san_track[1]["mode"] == "crop" and san_track[1]["crop_x"] <= 0.808


def test_phase4_native_burned_subtitle_detection_and_anti_ppt_literary_cinema(tmp_path: Path) -> None:
    import numpy as np

    # 1. Clean raw 16:9 frames (even with a bright white T-shirt block & static corner logo) -> (False, None)
    clean_frames = np.full((16, 270, 480, 3), 38, dtype=np.uint8)
    clean_frames[:, 150:268, 170:310, :] = 242  # Solid bright white T-shirt torso (no glyph stroke transitions)
    clean_frames[:, 12:24, 405:462, :] = 236  # Static top-right watermark
    has_sub_clean, band_clean = detect_native_burned_subtitles(None, frames_rgb=clean_frames, duration_sec=8.0)
    assert has_sub_clean is False
    assert band_clean is None

    clean_mp4 = _synth_colored_clip(tmp_path / "pure_raw_16_9.mp4", bg_hex="#2B231D", width=640, height=360, duration=2.4)
    p_pure = run_stage1_profiler(clean_mp4)
    assert p_pure.source_has_burned_subtitles is False
    assert p_pure.burned_subtitle_band is None

    # Static bottom banner/ticker (never changing across the clip) -> (False, None)
    static_banner_frames = np.full((16, 270, 480, 3), 34, dtype=np.uint8)
    for gx in range(130, 340, 8):
        static_banner_frames[:, 236:248, gx : gx + 3, :] = 244
    assert detect_native_burned_subtitles(None, frames_rgb=static_banner_frames, duration_sec=16.0) == (False, None)

    # 2. Dynamic bottom-22% outlined glyphs (with a 1-frame stray mid-frame intro graphic at y=0.67)
    # MUST return (True, (band_top, band_bottom)) localized strictly in [0.82, 0.98]
    hardsub_frames = np.full((16, 270, 480, 3), 34, dtype=np.uint8)
    hardsub_frames[0, 178:188, 140:340, :] = 240  # Stray 1-frame mid-frame element (~0.66)
    phrase_spans = [(115, 255, 9, 0), (165, 365, 11, 4), (130, 315, 13, 2), (185, 345, 10, 6)]
    for f_idx in range(16):
        # Dynamic changing 2D glyph strokes across rows 236..248 (0.874..0.919 of 270)
        x_start, x_end, pitch, phase = phrase_spans[(f_idx // 3) % len(phrase_spans)]
        for gx in range(x_start + phase, x_end, pitch):
            hardsub_frames[f_idx, 236:248, gx : gx + 2, :] = 244
            hardsub_frames[f_idx, 241:243, gx : min(x_end, gx + 4), :] = 244
        hardsub_frames[f_idx, 234:236, x_start:x_end, :] = 18
        hardsub_frames[f_idx, 248:250, x_start:x_end, :] = 18

    has_sub_hard, band_hard = detect_native_burned_subtitles(None, frames_rgb=hardsub_frames, duration_sec=16.0)
    assert has_sub_hard is True
    assert band_hard is not None
    assert 0.82 <= band_hard[0] <= 0.88
    assert 0.91 <= band_hard[1] <= 0.98

    # 3. Stage 2 + Stage 3 Literary Cinema guarantees: poetic_quote stays on face (in_frame_kinetic, 3.4..4.5s)
    # and Stage 3 locks intimate dark 35mm_film_grain Songti monograph even on brighter L_foot=0.45 clips
    anpu_01_cues = [
        CaptionCue(index=1, start=0.0, end=8.1, text="面对现在的歌迷，会有一种要保护他们的感觉吗"),
        CaptionCue(index=2, start=8.2, end=14.9, text="我觉得年轻人不需要保护，因为保护有时候也是一种权力的展现"),
        CaptionCue(index=3, start=22.6, end=26.7, text="我觉得我能做的事情比较像是牧羊犬"),
        CaptionCue(index=4, start=26.7, end=29.9, text="那我不是在帮忙看守什么"),
        CaptionCue(index=5, start=29.9, end=33.5, text="那我反而其实就是把舞台的边界"),
        CaptionCue(index=6, start=33.5, end=35.1, text="轻轻地给收起来"),
        CaptionCue(index=7, start=35.1, end=40.3, text="让大家觉得此刻我们同在一起没有什么不好"),
    ]
    prof_01 = _dummy_profile(
        43.8,
        crown_y=0.14,
        chin_y=0.55,
        oklch=(0.45, 0.036, 58.0),
        turns=[
            SpeakerTurn(start=0.0, end=8.1, role="interviewer_question"),
            SpeakerTurn(start=8.2, end=43.8, role="main_speaker"),
        ],
    ).model_copy(
        update={
            "source_has_burned_subtitles": True,
            "burned_subtitle_band": (0.8558, 0.9462),
        }
    )
    plan_01 = run_stage2_cognitive(
        CleanClipBundle(
            source_video_path="/tmp/anpu01.mp4",
            clean_video_path="/tmp/anpu01.mp4",
            head_trim_sec=0.0,
            tail_trim_sec=0.0,
            duration_sec=43.8,
            language="zh",
            srt_path="/tmp/anpu01.srt",
            captions=anpu_01_cues,
        ),
        prof_01,
        title="张伟对谈安溥：不做猎物，做牧羊犬",
        enable_llm=False,
    )
    assert len(plan_01.cues) == 1
    q_cue = plan_01.cues[0]
    assert q_cue.archetype == "poetic_quote"
    assert q_cue.stage_mode == "in_frame_kinetic"
    assert 3.4 <= q_cue.duration <= 4.5
    assert q_cue.callout_dock == "top"
    assert q_cue.structured_payload["verbatim_lines"] == ["不做猎物，做牧羊犬", "把舞台的边界轻轻收起来"]

    # 4. Pre-crop narrowed 9:16 window sanitizer: crop_x=0.5368 passes uncropped 1080p (0.3164)
    # for face (0.542..0.669) but slices under pre-cropped safe_h=904 (0.2648); sanitizer MUST re-center!
    precrop_faces = [[(0.542, 0.669, 0.93)] for _ in range(10)]
    precrop_times = [round(i * 0.2, 2) for i in range(10)]
    _, san_precrop_track = _sanitize_framing_crop_track(
        0.5368,
        [{"start": 0.0, "crop_x": 0.5368, "mode": "crop"}],
        frames_rgb=np.full((10, 270, 480, 3), 40, dtype=np.uint8),
        times=precrop_times,
        confident_faces_per_frame=precrop_faces,
        width=1920,
        height=1080,
        duration_sec=2.0,
        burned_subtitle_band=(0.8558, 0.9462),
    )
    assert san_precrop_track[0]["mode"] == "crop"
    assert san_precrop_track[0]["crop_x"] >= 0.615

    art_01 = run_stage3_art_director(plan_01, prof_01)
    assert art_01 is not None
    assert art_01.is_light_surface is False
    assert art_01.texture_kind == "35mm_film_grain"
    assert art_01.primary_font_family == "ACEdSerif"


def _synth_segmented_speech_clip(
    out_mp4: Path,
    *,
    duration_sec: float,
    speech_windows: list[tuple[float, float]],
    bgm_amp: float = 0.015,
) -> Path:
    """Synthesize a 640x360 clip with optional continuous low BGM + 420Hz voice-band speech bursts."""
    ff = get_ffmpeg_path()
    terms = [f"between(t,{s:.3f},{e:.3f})" for s, e in speech_windows]
    speech_gate = "+".join(terms) if terms else "0"
    af_expr = (
        f"aevalsrc='{bgm_amp:.4f}*sin(2*PI*165*t)"
        f"+0.24*sin(2*PI*420*t)*min(1,{speech_gate})':s=16000:d={duration_sec:.3f}"
    )
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=#2C231D:s=640x360:r=25:d={duration_sec:.3f}",
        "-f",
        "lavfi",
        "-i",
        af_expr,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return out_mp4


def test_phase5_narrative_and_prosodic_closure_engine(tmp_path: Path) -> None:
    import json
    import numpy as np

    from backend.pipeline import clip_finder, quality
    from backend.services.studio.automotion.stage0_integrity import _decode_voice_band_rms_25ms
    from backend.utils.ffmpeg_utils import get_ffprobe_path

    def _stream_durations(mp4_path: str | Path) -> dict[str, float]:
        raw = subprocess.check_output(
            [get_ffprobe_path(), "-v", "error", "-show_streams", "-of", "json", str(mp4_path)],
            text=True,
            timeout=20,
        )
        info = json.loads(raw)
        return {
            str(s.get("codec_type")): float(s.get("duration") or 0.0)
            for s in (info.get("streams") or [])
        }

    # 1. Upstream clip_finder.PROMPT & quality._trim_to_max contracts
    assert "结束时间取 end 下一行的开始时间" not in clip_finder.PROMPT
    assert "含 end 行" in clip_finder.PROMPT
    assert "Do you expect" in clip_finder.PROMPT
    assert "Another version of this" in clip_finder.PROMPT

    overlong_cues = [
        {"start_time": quality.to_srt_time(0.0), "end_time": quality.to_srt_time(60.0), "text": "Opening setup."},
        {"start_time": quality.to_srt_time(60.0), "end_time": quality.to_srt_time(132.0), "text": "This is the complete concluding thesis."},
        {"start_time": quality.to_srt_time(132.0), "end_time": quality.to_srt_time(148.0), "text": "And a country can't spend everything on"},
        {"start_time": quality.to_srt_time(148.0), "end_time": quality.to_srt_time(170.0), "text": "trailing overflow beyond max_clip_sec."},
    ]
    prof_short = quality.profile_for(240.0)  # short tier: max_clip_sec == 150s (0.80 * 150 = 120s)
    refined, _ = quality.refine_timeline(
        [{"outline": "closure", "start_time": "00:00:00,000", "end_time": "00:02:50,000"}],
        overlong_cues,
        prof_short,
    )
    assert len(refined) == 1
    # Must step back from dangling cue ending at 148s ("...everything on") to closed sentence at 132s!
    assert abs(refined[0]["duration_sec"] - 132.0) < 0.05

    # 2. Multi-cue unpunctuated host question rollback under continuous BGM (02_anpu_tide_vo pattern)
    q_mp4 = _synth_segmented_speech_clip(
        tmp_path / "anpu_q_leak.mp4",
        duration_sec=12.0,
        speech_windows=[(0.25, 4.80), (5.10, 8.75), (9.45, 11.85)],
        bgm_amp=0.028,
    )
    q_srt = tmp_path / "anpu_q_leak.srt"
    q_srt.write_text(
        "1\n00:00:00,250 --> 00:00:04,800\n潮水对我来说比较像是提醒我无常的恒常性\n\n"
        "2\n00:00:05,100 --> 00:00:08,800\n没有什么需要绝望，那下一刻也要来了\n\n"
        "3\n00:00:09,450 --> 00:00:10,600\n那个是哪一年\n\n"
        "4\n00:00:10,600 --> 00:00:11,850\n开始写这个剧\n",
        encoding="utf-8",
    )
    b_q = run_stage0_integrity(q_mp4, q_srt, tmp_path / "s0_q")
    assert b_q.closure_action == "rollback_question_stub"
    assert "那个是哪一年" in b_q.closure_dropped_text
    assert b_q.tail_trim_sec >= 2.4
    assert "下一刻也要来了" in b_q.captions[-1].text
    assert all("写这个剧" not in c.text and "哪一年" not in c.text for c in b_q.captions)
    durs_q = _stream_durations(b_q.clean_video_path)
    assert abs(durs_q["video"] - durs_q["audio"]) < 0.15

    # 3. Inner-cue sentence split for syntactically truncated EOF clause (08_cembalest pattern)
    d_mp4 = _synth_segmented_speech_clip(
        tmp_path / "cembalest_dangling.mp4",
        duration_sec=13.0,
        speech_windows=[(0.20, 5.20), (5.50, 9.15), (9.75, 12.85)],
    )
    d_srt = tmp_path / "cembalest_dangling.srt"
    d_srt.write_text(
        "1\n00:00:00,200 --> 00:00:05,200\nAll federal government revenue will be used to pay debt.\n\n"
        "2\n00:00:05,500 --> 00:00:12,100\n"
        "It pays interest on the debt and entitlements. A country can't just spend all of its money\n\n"
        "3\n00:00:12,100 --> 00:00:12,900\non entitlements and interest and it...\n",
        encoding="utf-8",
    )
    b_d = run_stage0_integrity(d_mp4, d_srt, tmp_path / "s0_dangling")
    assert b_d.closure_action == "rollback_dangling_clause"
    assert "A country can't just spend" in b_d.closure_dropped_text
    assert b_d.captions[-1].text.endswith("entitlements.")
    assert all("country" not in c.text.lower() for c in b_d.captions)

    # 4. Uncaptioned post-SRT speech leak trim (05_yudeng / 06_yaoshunyu pattern)
    leak_mp4 = _synth_segmented_speech_clip(
        tmp_path / "uncaptioned_leak.mp4",
        duration_sec=8.4,
        speech_windows=[(0.20, 5.65), (6.55, 8.20)],
    )
    leak_srt = tmp_path / "uncaptioned_leak.srt"
    leak_srt.write_text(
        "1\n00:00:00,200 --> 00:00:03,000\n后来到芝加哥这边离密歇根湖非常近。\n\n"
        "2\n00:00:03,100 --> 00:00:05,600\n我觉得对水有一种亲近感。\n",
        encoding="utf-8",
    )
    b_leak = run_stage0_integrity(leak_mp4, leak_srt, tmp_path / "s0_leak")
    assert b_leak.closure_action == "trim_uncaptioned_leak"
    assert b_leak.tail_trim_sec >= 1.7
    rms_leak = _decode_voice_band_rms_25ms(Path(b_leak.clean_video_path))
    assert float(np.mean(rms_leak[-3:])) < 0.012

    # 5. +0.38s Cinema Cadence Landing Pad with early ambient valley (regression guard for 2-input A/V sync!)
    tight_mp4 = _synth_segmented_speech_clip(
        tmp_path / "tight_eof.mp4",
        duration_sec=8.0,
        speech_windows=[(0.15, 2.10), (2.75, 7.96)],
        bgm_amp=0.020,
    )
    tight_srt = tmp_path / "tight_eof.srt"
    tight_srt.write_text(
        "1\n00:00:00,150 --> 00:00:02,100\n把舞台的边界轻轻收起来。\n\n"
        "2\n00:00:02,750 --> 00:00:07,980\n我觉得大概这就是我最大的任务跟功课。\n",
        encoding="utf-8",
    )
    b_pad = run_stage0_integrity(tight_mp4, tight_srt, tmp_path / "s0_pad")
    assert b_pad.closure_action == "cadence_tail_padded"
    assert b_pad.duration_sec >= 8.28
    assert b_pad.post_speech_settle_sec >= 0.38
    assert b_pad.captions[-1].end >= b_pad.duration_sec - 0.16
    durs_pad = _stream_durations(b_pad.clean_video_path)
    assert durs_pad["video"] >= 8.25 and durs_pad["audio"] >= 8.25
    assert abs(durs_pad["video"] - durs_pad["audio"]) < 0.15
    rms_pad = _decode_voice_band_rms_25ms(Path(b_pad.clean_video_path))
    assert float(np.mean(rms_pad[-3:])) < 0.012

    # 6. Forward extension from parent_video_path when sub-clip ends mid-sentence (extended_from_parent)
    parent_mp4 = _synth_segmented_speech_clip(
        tmp_path / "parent_full.mp4",
        duration_sec=11.0,
        speech_windows=[(1.15, 8.35), (9.40, 10.70)],
    )
    sub_mp4 = tmp_path / "sub_cut_mid.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            "1.000",
            "-t",
            "6.200",
            "-i",
            str(parent_mp4),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(sub_mp4),
        ],
        check=True,
        timeout=60,
    )
    sub_srt = tmp_path / "sub_cut_mid.srt"
    sub_srt.write_text(
        "1\n00:00:00,150 --> 00:00:06,180\nWe are investing heavily in infrastructure because\n",
        encoding="utf-8",
    )
    b_ext = run_stage0_integrity(
        sub_mp4,
        sub_srt,
        tmp_path / "s0_ext",
        parent_video_path=parent_mp4,
        clip_start_in_parent_sec=1.0,
    )
    assert b_ext.closure_action == "extended_from_parent"
    assert b_ext.duration_sec >= 7.2


def test_sanitize_framing_crop_track_absorbs_short_wall_pinned_crop_islands() -> None:
    import numpy as np

    frames = np.full((10, 270, 480, 3), 48, dtype=np.uint8)
    times = [round(i * 3.0, 2) for i in range(10)]
    empty_faces: list[list[tuple[float, float, float]]] = [[] for _ in times]

    # 1. Exact 04_speed_shanghai pattern (even with burned_subtitle_band shrinking eff_crop_w_frac to 0.2648):
    # 1.30s left-pinned crop (crop_x=0.153) between two 'fit' segments is absorbed into 'fit'
    speed_track = [
        {"start": 0.0, "crop_x": 0.5, "mode": "fit"},
        {"start": 9.62, "crop_x": 0.4847, "mode": "crop"},
        {"start": 18.55, "crop_x": 0.5, "mode": "fit"},
        {"start": 23.25, "crop_x": 0.153, "mode": "crop"},
        {"start": 24.55, "crop_x": 0.5, "mode": "fit"},
    ]
    _, san_speed = _sanitize_framing_crop_track(
        0.5,
        speed_track,
        frames_rgb=frames,
        times=times,
        confident_faces_per_frame=empty_faces,
        width=1920,
        height=1080,
        duration_sec=32.73,
        burned_subtitle_band=(0.8558, 0.9462),
    )
    assert [(pt["start"], pt["mode"]) for pt in san_speed] == [
        (0.0, "fit"),
        (9.62, "crop"),
        (18.55, "fit"),
    ]
    assert san_speed[1]["crop_x"] == 0.4847

    # 2. Right-pinned short (1.80s) island absorbed; centered short (1.30s) & long wall-pinned (3.0s) preserved
    mixed_track = [
        {"start": 0.0, "crop_x": 0.5, "mode": "fit"},
        {"start": 4.0, "crop_x": 0.86, "mode": "crop"},  # 1.8s right-pinned -> absorbed
        {"start": 5.8, "crop_x": 0.5, "mode": "fit"},
        {"start": 10.0, "crop_x": 0.50, "mode": "crop"},  # 1.3s centered -> preserved
        {"start": 11.3, "crop_x": 0.5, "mode": "fit"},
        {"start": 16.0, "crop_x": 0.12, "mode": "crop"},  # 3.0s > 2.2s -> preserved
        {"start": 19.0, "crop_x": 0.5, "mode": "fit"},
    ]
    _, san_mixed = _sanitize_framing_crop_track(
        0.5,
        mixed_track,
        frames_rgb=frames,
        times=times,
        confident_faces_per_frame=empty_faces,
        width=1920,
        height=1080,
        duration_sec=24.0,
    )
    assert [(pt["start"], pt["mode"]) for pt in san_mixed] == [
        (0.0, "fit"),
        (10.0, "crop"),
        (11.3, "fit"),
        (16.0, "crop"),
        (19.0, "fit"),
    ]




