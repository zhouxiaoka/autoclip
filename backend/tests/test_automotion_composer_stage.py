"""Unit & headless integration tests for AutoMotion v8 Stage 4 Composer & Stage Compositor."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CaptionCue,
    CleanClipBundle,
    CognitiveCue,
    DiagnosticPatchSpec,
    FaceTrackSample,
    FootageProfile,
    RenderedCueArtifact,
    StudioAutoMotionOptions,
    ViolationItem,
    WordTimestamp,
)
from backend.services.studio.automotion.stage4_composer import (
    DEFAULT_PIP_BOTTOM_LEFT_RECT,
    DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    apply_diagnostic_patch,
    compose_cue_html,
    persist_transparent_cue_tracks,
    render_cue_artifact,
    render_html_frames_to_mov,
    resolve_callout_rect_1080x1920,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.automotion.stage4_compositor import (
    SPLIT_SPEAKER_H,
    SPLIT_SPEAKER_X,
    SPLIT_SPEAKER_Y,
    SPLIT_TOP_H,
    SPLIT_TOP_W,
    SPLIT_TOP_X,
    SPLIT_TOP_Y,
    WIDE_CINEMA_H,
    WIDE_CINEMA_W,
    WIDE_CINEMA_X,
    WIDE_CINEMA_Y,
    composite_viewer_first_film,
    probe_video_stream,
)
from backend.services.studio.automotion.stage5_gate import evaluate_cue_gate
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path


@pytest.fixture(autouse=True)
def _isolated_autoclip_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "autoclip_isolated_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    return data_dir


def _warm_archival_art() -> ArtDirectionSpec:
    return ArtDirectionSpec(
        design_system_name="NYT Warm Archival Atlas",
        mood_rationale="Warm archival cotton paper tuned to humanities interview lighting",
        surface_bg_hex="#F3EFE6",
        surface_secondary_hex="#E8E2D5",
        ink_primary_hex="#1C252A",
        ink_muted_hex="#4A5A62",
        accent_hex="#C84B31",
        ocean_or_grid_hex="#DCE7EB",
        is_light_surface=True,
        texture_kind="archival_cotton_paper",
        primary_font_family="ACEdSerif",
        data_font_family="ACDin",
        serif_accent_family="ACGeorgia",
        layout_grammar="archival_cartography",
    )


def _dark_tech_art() -> ArtDirectionSpec:
    return ArtDirectionSpec(
        design_system_name="Bloomberg Dark Data Press",
        mood_rationale="Warm tungsten charcoal with terracotta architectural ceiling band",
        surface_bg_hex="#171513",
        surface_secondary_hex="#25211D",
        ink_primary_hex="#F2ECE1",
        ink_muted_hex="#B5ABA0",
        accent_hex="#E05A3A",
        ocean_or_grid_hex="#2A2420",
        is_light_surface=False,
        texture_kind="35mm_film_grain",
        primary_font_family="ACEdSerif",
        data_font_family="ACDin",
        serif_accent_family="ACGeorgia",
        layout_grammar="architectural_data_journalism",
    )


def _cool_swiss_art() -> ArtDirectionSpec:
    return ArtDirectionSpec(
        design_system_name="Swiss Alabaster Schematic",
        mood_rationale="Cool daylight alabaster surface with cobalt vector precision",
        surface_bg_hex="#F5F7F8",
        surface_secondary_hex="#E6ECF0",
        ink_primary_hex="#162028",
        ink_muted_hex="#4B5B68",
        accent_hex="#1D4ED8",
        ocean_or_grid_hex="#D8E3EC",
        is_light_surface=True,
        texture_kind="technical_cross_tick",
        primary_font_family="ACNoto",
        data_font_family="ACDin",
        serif_accent_family="ACGeorgia",
        layout_grammar="unboxed_editorial_grid",
    )


def _sample_footage_profile(temp: str = "warm_tungsten") -> FootageProfile:
    return FootageProfile(
        width=1280,
        height=720,
        duration_sec=6.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.34, 0.03, 58.0),
        color_temperature=temp,  # type: ignore[arg-type]
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(i * 0.4, 2), bbox=(0.38, 0.16, 0.24, 0.34), crown_y=0.14, chin_y=0.50, area_ratio=0.0816)
            for i in range(15)
        ],
    )


def _extract_exact_frame_rgb(mp4_path: Path, frame_idx: int) -> np.ndarray:
    raw = subprocess.check_output(
        [
            get_ffmpeg_path(),
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            f"select='eq(n\\,{frame_idx})'",
            "-vsync",
            "0",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ]
    )
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    return np.asarray(img, dtype=np.uint8)


def test_dynamic_art_direction_tokens_across_all_archetypes_and_tiers() -> None:
    cues_and_arts = [
        (
            CognitiveCue(
                cue_id="geo1",
                start=3.0,
                end=9.0,
                archetype="spatial_cartography",
                stage_mode="split_stage",
                headline="跨越太平洋的临水求学路线",
                thesis_delta_i="六座水畔城市与唯一内陆反例",
                structured_payload={
                    "points": [
                        {"name": "深圳", "lon": 114.06, "lat": 22.54, "note": "南海湾畔"},
                        {"name": "北京", "lon": 116.31, "lat": 39.99, "note": "未名湖"},
                        {"name": "波士顿", "lon": -71.09, "lat": 42.36, "note": "查尔斯河"},
                        {"name": "芝加哥", "lon": -87.63, "lat": 41.88, "note": "密歇根湖"},
                    ],
                    "exception_note": "洛杉矶 USC · 距海岸二十公里",
                },
            ),
            _warm_archival_art(),
        ),
        (
            CognitiveCue(
                cue_id="bench1",
                start=4.0,
                end=11.0,
                archetype="benchmark_contrast",
                stage_mode="split_stage",
                headline="推理基准逼近人类物理上限",
                thesis_delta_i="窄差值破零放大与争议天花板禁区",
                structured_payload={
                    "unit": "%",
                    "ceiling_value": 85,
                    "ceiling_label": "物理上限带",
                    "bars": [
                        {"label": "模型甲", "value": 81, "display": "81%"},
                        {"label": "模型乙", "value": 83, "display": "83%"},
                        {"label": "前沿突破", "value": 84.5, "display": "84.5%", "highlight": True},
                    ],
                },
                word_beats=[
                    WordTimestamp(word="81%", start=4.5, end=4.9),
                    WordTimestamp(word="83%", start=6.0, end=6.4),
                    WordTimestamp(word="84.5%", start=7.6, end=8.1),
                ],
            ),
            _dark_tech_art(),
        ),
        (
            CognitiveCue(
                cue_id="mech1",
                start=3.2,
                end=9.2,
                archetype="mechanism_specimen",
                stage_mode="split_stage",
                headline="少样本抽象图形规则实时归纳",
                thesis_delta_i="不靠题库背诵，现场完成旋转镜像推导",
                structured_payload={
                    "stages": [
                        {"code": "01 · 题库记忆", "title": "高中竞赛套路", "desc": "固定题型分布内检索", "status": "已刷满"},
                        {"code": "02 · 现场推导", "title": "抽象规则合成", "desc": "三乘三矩阵动态变换", "status": "新前沿"},
                    ]
                },
            ),
            _dark_tech_art(),
        ),
        (
            CognitiveCue(
                cue_id="flow1",
                start=3.5,
                end=10.5,
                archetype="structural_flow",
                stage_mode="split_stage",
                headline="关节冲击力三步传导闭环",
                thesis_delta_i="着地角度偏移引发韧带剪切力放大",
                structured_payload={
                    "is_loop": True,
                    "nodes": [
                        {"title": "足跟外翻着地", "detail": "地面反作用力偏离轴线", "metric": "+18%"},
                        {"title": "胫骨内旋扭矩", "detail": "半月板局部压强集中", "metric": "2.4x"},
                        {"title": "前交叉韧带代偿", "detail": "关节稳定性持续下降", "metric": "高风险"},
                    ],
                },
            ),
            _cool_swiss_art(),
        ),
        (
            CognitiveCue(
                cue_id="scale1",
                start=3.0,
                end=8.5,
                archetype="scale_shift",
                stage_mode="split_stage",
                headline="十年推理算力成本悬崖式下降",
                thesis_delta_i="单位百万词元推理单价下降一百倍",
                structured_payload={
                    "before": {"label": "早期基线", "numeric": 100.0, "display": "$100"},
                    "after": {"label": "当前架构", "numeric": 1.0, "display": "$1"},
                    "factor": "100×",
                },
            ),
            _warm_archival_art(),
        ),
    ]

    rendered_palettes: set[str] = set()
    for cue, art in cues_and_arts:
        html_doc = compose_cue_html(cue, art, capability_tier="balanced", language="zh")
        assert art.surface_bg_hex.upper() in html_doc.upper()
        assert art.accent_hex.upper() in html_doc.upper()
        assert "#11161f" not in html_doc.lower()
        assert "#38bdf8" not in html_doc.lower()
        assert "<feturbulence" not in html_doc.lower()
        assert "FIG. 01" not in html_doc
        assert "CLIPPING" not in html_doc
        assert "__AC_SEEK__" in html_doc
        assert "data:image/png;base64," in html_doc
        rendered_palettes.add((art.surface_bg_hex.upper(), art.accent_hex.upper()))

    assert len(rendered_palettes) == 3

    # Verify mechanism_specimen right-hand output 3x3 grid uses x_offset=152 (x >= 160),
    # deduplicates code == title, and blocks English thesis_delta_i leaks on Chinese cues
    mech_en_leak_cue = CognitiveCue(
        cue_id="mech_reg",
        start=3.0,
        end=8.0,
        archetype="mechanism_specimen",
        stage_mode="split_stage",
        headline="少样本图形规则推理机制",
        thesis_delta_i="Visualizes abstract mechanism stages for unseen tasks",
        structured_payload={
            "stages": [
                {"code": "国际数学奥林匹克", "title": "国际数学奥林匹克", "desc": "符号证明推理", "status": "金牌线"},
                {"code": "抽象图形推理", "title": "抽象图形推理", "desc": "现场找规律", "status": "前沿"},
            ]
        },
    )
    mech_html = compose_cue_html(mech_en_leak_cue, _dark_tech_art(), capability_tier="balanced", language="zh")
    assert 'id="ac-cell-1" data-anim="1" x="212"' in mech_html or 'id="ac-cell-1" data-anim="1" x="186"' in mech_html or 'id="ac-cell-1" data-anim="1" x="160"' in mech_html
    assert 'id="ac-cell-1" data-anim="1" x="8"' not in mech_html
    assert "环节 01" in mech_html
    assert "Visualizes abstract mechanism stages" not in mech_html
    assert "NotoSansSC" in mech_html

    # Verify bilingual proper-noun editorial_strap (>=55% CJK) stays intact without archetype suffix
    strap_bilingual_cue = CognitiveCue(
        cue_id="strap_bi",
        start=0.0,
        end=3.0,
        archetype="mechanism_specimen",
        stage_mode="editorial_strap",
        headline="ARC-AGI 少样本规则归纳测试",
        thesis_delta_i="",
    )
    strap_html = compose_cue_html(strap_bilingual_cue, _dark_tech_art(), capability_tier="balanced", language="zh")
    assert "ARC-AGI 少样本规则归纳测试" in strap_html
    assert "核心机制动态推演图鉴" not in strap_html

    # Verify descending English benchmark_contrast picks true max bar ($50B) for PEAK stat and keeps 40+ char EN headline intact
    en_bench_cue = CognitiveCue(
        cue_id="jensen_bench",
        start=4.0,
        end=11.0,
        archetype="benchmark_contrast",
        stage_mode="split_stage",
        headline="Benchmark & Scale Contrast — Cloud Capex",
        thesis_delta_i="1GW data center capex vs annual revenue and 3-month delay cost",
        structured_payload={
            "bars": [
                {"label": "1GW Capex", "value": 50.0, "display": "$50B", "highlight": True},
                {"label": "Annual Revenue", "value": 40.0, "display": "$40B"},
                {"label": "3-Mo Delay", "value": 10.0, "display": "$10B"},
            ]
        },
    )
    en_bench_html = compose_cue_html(en_bench_cue, _dark_tech_art(), capability_tier="balanced", language="en")
    assert '<div class="ac-mast-num">$50B</div>' in en_bench_html
    assert "Benchmark &amp; Scale Contrast — Cloud Capex" in en_bench_html
    assert ">Annual Revenue</text>" in en_bench_html

    # Verify non-numeric abstract / psychological concept cues use editorial tension diagram (zero fake numbers, zero 3x3 ARC grid)
    psych_cue = CognitiveCue(
        cue_id="psych_paradox",
        start=4.0,
        end=11.0,
        archetype="mechanism_specimen",
        stage_mode="split_stage",
        headline="The Paradox of Emotional Avoidance",
        thesis_delta_i="Short-term relief quietly reinforces long-term internal friction",
        structured_payload={
            "left_pole": "Short-Term Comfort & Avoidance",
            "right_pole": "Conscious Acceptance & Agency",
        },
    )
    psych_html = compose_cue_html(psych_cue, _warm_archival_art(), capability_tier="balanced", language="en")
    assert 'id="ac-pole-focus"' in psych_html
    assert 'id="ac-cell-1"' not in psych_html
    assert "CONCEPTUAL MECHANISM" in psych_html

    # Verify local_safe downgrades split_stage to minimal unboxed in_frame_callout
    safe_html = compose_cue_html(cues_and_arts[1][0], _dark_tech_art(), capability_tier="local_safe")
    assert 'id="ac-placard"' in safe_html
    assert 'id="ac-canvas"' not in safe_html

    # Verify surgical patch repairer cleans anti-slop defects deterministically
    dirty_html = safe_html.replace(_dark_tech_art().surface_bg_hex, "#11161F").replace(
        _dark_tech_art().accent_hex, "#38BDF8"
    ) + "<!-- FIG. 01 --><svg><feTurbulence/></svg>🔥"
    patch = DiagnosticPatchSpec(
        cue_id="bench1",
        round_index=1,
        approved=False,
        total_score=5.2,
        hard_violations=[
            ViolationItem(tier="tier1_ast", code="TIER1_BANNED_SAAS_PALETTE", selector=":root"),
            ViolationItem(tier="tier1_ast", code="TIER1_FETURBULENCE", selector="svg"),
            ViolationItem(tier="tier1_ast", code="TIER1_UNICODE_EMOJI", selector="body"),
        ],
        surgical_directive="Warm color temperature harmony required",
    )
    healed = apply_diagnostic_patch(dirty_html, patch, cue=cues_and_arts[1][0], art_direction=_dark_tech_art())
    assert "#11161f" not in healed.lower()
    assert "#38bdf8" not in healed.lower()
    assert "feturbulence" not in healed.lower()
    assert "🔥" not in healed
    assert _dark_tech_art().surface_bg_hex.upper() in healed.upper()


def test_offline_chromium_blocks_external_network_and_deduplicates_static_holds(tmp_path: Path) -> None:
    malicious_and_static_html = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
* { box-sizing: border-box; }
html, body { margin: 0; width: 1080px; height: 1920px; background: transparent; }
#ac-placard { position: fixed; left: 60px; top: 96px; width: 620px; height: 180px; background: #181513; color: #F2ECE1; padding: 24px; font-size: 40px; }
</style></head>
<body>
  <div id="ac-root">
    <img src="https://example.com/blocked_probe.png" width="10" height="10" alt=""/>
    <div id="ac-placard" data-anim="1">离线渲染确定性校验</div>
  </div>
<script>
window.__AC_SEEK__ = function(t) {
  var el = document.getElementById('ac-placard');
  /* Animates only during 0..0.20s, then holds completely static from 0.20s..1.20s */
  var p = Math.min(1.0, Math.max(0.0, t / 0.20));
  el.style.transform = 'translateY(' + ((1.0 - p) * -12.0).toFixed(1) + 'px)';
};
window.__AC_STATE_KEY__ = function() {
  var el = document.getElementById('ac-placard');
  return el.getAttribute('style') || '';
};
</script></body></html>"""

    blocked: list[str] = []
    stats: dict[str, int | float] = {}
    out_mov = tmp_path / "dedup_test.mov"
    mov_path, rect = render_html_frames_to_mov(
        malicious_and_static_html,
        1.2,
        out_mov,
        fps=30,
        blocked_requests_out=blocked,
        render_stats_out=stats,
    )
    assert mov_path.is_file()
    assert any("https://example.com/blocked_probe.png" in u for u in blocked)
    assert int(stats["total_frames"]) == 36
    assert int(stats["dedup_reused_frames"]) >= 24
    assert int(stats["unique_rendered_frames"]) <= 12
    assert rect == (60, 96, 620, 180)
    mw, mh, mdur = probe_video_stream(mov_path)
    assert (mw, mh) == (1080, 1920)
    assert abs(mdur - 1.2) < 0.15


def test_rendered_artifacts_pass_stage5_three_tier_gate(tmp_path: Path) -> None:
    profile = _sample_footage_profile("warm_tungsten")

    # 1. Real Natural Earth spatial_cartography split_stage
    geo_cue = CognitiveCue(
        cue_id="geo_gate",
        start=3.0,
        end=5.0,
        archetype="spatial_cartography",
        stage_mode="split_stage",
        headline="跨越太平洋的临水学术迁徙",
        thesis_delta_i="真实海岸线与五大湖水系分布",
        structured_payload={
            "points": [
                {"name": "深圳", "lon": 114.06, "lat": 22.54, "note": "南海湾"},
                {"name": "北京", "lon": 116.31, "lat": 39.99, "note": "未名湖"},
                {"name": "波士顿", "lon": -71.09, "lat": 42.36, "note": "查尔斯河"},
                {"name": "芝加哥", "lon": -87.63, "lat": 41.88, "note": "密歇根湖"},
            ]
        },
    )
    geo_art = render_cue_artifact(
        geo_cue,
        _warm_archival_art(),
        tmp_path / "geo_cue",
        capability_tier="balanced",
        footage_profile=profile,
        fps=15,
    )
    geo_res = evaluate_cue_gate(
        geo_art,
        cue=geo_cue,
        footage_profile=profile,
        art_direction=_warm_archival_art(),
        language="zh",
    )
    assert geo_res.hard_violations == [], f"Unexpected violations: {geo_res.hard_violations}"
    assert geo_res.approved is True
    assert geo_res.total_score >= 8.8

    # 2. Face-aware in_frame_callout avoiding high speaker face box (crown_y=0.06..chin_y=0.46 -> docks bottom chest <= 1540px!)
    high_face_profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=6.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.30, 0.03, 55.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=1.0, bbox=(0.36, 0.06, 0.28, 0.40), crown_y=0.05, chin_y=0.46, area_ratio=0.112),
            FaceTrackSample(t=2.5, bbox=(0.36, 0.06, 0.28, 0.40), crown_y=0.05, chin_y=0.46, area_ratio=0.112),
        ],
    )
    callout_cue = CognitiveCue(
        cue_id="callout_gate",
        start=1.0,
        end=2.4,
        archetype="benchmark_contrast",
        stage_mode="in_frame_callout",
        headline="单月推理吞吐量翻升八倍",
        thesis_delta_i="保持人物全屏出镜且零遮挡人脸",
        structured_payload={"hero_value": "8×"},
        callout_dock="auto",
    )
    callout_art = render_cue_artifact(
        callout_cue,
        _dark_tech_art(),
        tmp_path / "callout_cue",
        capability_tier="flagship",
        footage_profile=high_face_profile,
        fps=15,
    )
    assert callout_art.callout_rect_1080x1920 is not None
    cx, cy, cw, ch = callout_art.callout_rect_1080x1920
    assert cy >= int(0.46 * 1920), f"Expected chest dock below chin, got y={cy}"
    assert cy + ch <= 1355, f"Callout bottom {cy + ch} exceeded 1355px Golden-Band caption safety ceiling"

    callout_res = evaluate_cue_gate(
        callout_art,
        cue=callout_cue,
        footage_profile=high_face_profile,
        art_direction=_dark_tech_art(),
        language="zh",
    )
    assert callout_res.hard_violations == [], f"Unexpected callout violations: {callout_res.hard_violations}"
    assert callout_res.approved is True

    # 3. 40-char English benchmark_contrast split_stage passes Tier 1-3 gate without clipping or font-floor violation
    en_cue = CognitiveCue(
        cue_id="en_bench_gate",
        start=4.0,
        end=6.0,
        archetype="benchmark_contrast",
        stage_mode="split_stage",
        headline="Benchmark & Scale Contrast — Cloud Capex",
        thesis_delta_i="1GW data center economics vs 3-month delay penalty",
        structured_payload={
            "bars": [
                {"label": "1GW Capex", "value": 50.0, "display": "$50B", "highlight": True},
                {"label": "Annual Revenue", "value": 40.0, "display": "$40B"},
                {"label": "3-Mo Delay", "value": 10.0, "display": "$10B"},
            ]
        },
    )
    en_art = render_cue_artifact(
        en_cue,
        _dark_tech_art(),
        tmp_path / "en_bench_cue",
        capability_tier="balanced",
        footage_profile=profile,
        language="en",
        fps=12,
    )
    en_res = evaluate_cue_gate(
        en_art,
        cue=en_cue,
        footage_profile=profile,
        art_direction=_dark_tech_art(),
        language="en",
    )
    assert en_res.hard_violations == [], f"Unexpected EN benchmark violations: {en_res.hard_violations}"
    assert en_res.approved is True


def test_atomic_viewer_first_ffmpeg_compositor_zero_letterbox_zero_double_head(tmp_path: Path) -> None:
    # Synthesize a 3.6s 16:9 (1280x720) studio video with warm background (#2E251F)
    # and a distinct bright golden "head" marker at center-top (x=540..740, y=110..310 in 1280x720)
    raw_169 = tmp_path / "studio_raw_16x9.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=0x2E251F:s=1280x720:r=30:d=3.6,"
                "drawbox=x=460:y=320:w=360:h=400:color=0x4A3D33:t=fill,"
                "drawbox=x=550:y=110:w=180:h=200:color=0xF2C17E:t=fill"
            ),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=3.6,volume=0.25",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(raw_169),
        ],
        check=True,
    )

    srt_path = tmp_path / "short_captions.srt"
    srt_path.write_text(
        "1\n00:00:00,000 --> 00:00:01,800\n第一句连续短字幕不断档\n\n"
        "2\n00:00:01,800 --> 00:00:03,600\n分屏期间底部字幕持续显示\n",
        encoding="utf-8",
    )
    clean_clip = CleanClipBundle(
        source_video_path=str(raw_169),
        clean_video_path=str(raw_169),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=3.6,
        language="zh",
        srt_path=str(srt_path),
        captions=[
            CaptionCue(index=1, start=0.0, end=1.8, text="第一句连续短字幕不断档"),
            CaptionCue(index=2, start=1.8, end=3.6, text="分屏期间底部字幕持续显示"),
        ],
        requires_context_strap=True,
        context_strap_text="前沿基准 · 核心背景导语",
    )
    profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=3.6,
        aspect_source="wide_16_9",
        dominant_oklch=(0.30, 0.03, 56.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(i * 0.3, 2), bbox=(0.43, 0.15, 0.14, 0.28), crown_y=0.15, chin_y=0.43, area_ratio=0.0392)
            for i in range(12)
        ],
    )

    callout_cue = CognitiveCue(
        cue_id="c_callout",
        start=0.9,
        end=1.6,
        archetype="scale_shift",
        stage_mode="in_frame_callout",
        headline="单步吞吐提升八倍",
        thesis_delta_i="保持主讲人全屏画面",
        structured_payload={"hero_value": "8×"},
        callout_dock="bottom",
    )
    split_cue = CognitiveCue(
        cue_id="c_split",
        start=1.8,
        end=3.0,
        archetype="benchmark_contrast",
        stage_mode="split_stage",
        headline="三代模型基准跃迁对比",
        thesis_delta_i="下半屏保留完整原生横屏人物视窗",
        structured_payload={
            "unit": "%",
            "ceiling_value": 83,
            "ceiling_label": "争议物理上限",
            "bars": [
                {"label": "前代", "value": 30, "display": "30%"},
                {"label": "中代", "value": 60, "display": "60%"},
                {"label": "最新", "value": 82, "display": "82%", "highlight": True},
            ],
        },
    )

    dark_art = _dark_tech_art()
    art_callout = render_cue_artifact(
        callout_cue,
        dark_art,
        tmp_path / "work_callout",
        capability_tier="balanced",
        footage_profile=profile,
        clean_clip=clean_clip,
        fps=30,
    )
    art_split = render_cue_artifact(
        split_cue,
        dark_art,
        tmp_path / "work_split",
        capability_tier="balanced",
        footage_profile=profile,
        clean_clip=clean_clip,
        fps=30,
    )

    final_mp4 = tmp_path / "final_v8_viewer_first.mp4"
    out_str = composite_viewer_first_film(
        clean_clip,
        profile,
        [art_callout, art_split],
        final_mp4,
        art_direction=dark_art,
        work_dir=tmp_path / "stage_work",
        auto_materialize_strap=True,
        fps=30,
    )
    assert Path(out_str).is_file()
    out_w, out_h, out_dur = probe_video_stream(final_mp4)
    assert (out_w, out_h) == (1080, 1920)
    assert abs(out_dur - 3.6) < 0.15

    # Inspect key frames:
    # - Frame 36 (1.20s): full-screen portrait + bottom chest in_frame_callout
    # - Frame 53 (1.767s): 1 frame BEFORE split_stage entry (1.80s = frame 54)
    # - Frame 54 (1.800s): EXACT split_stage entry frame!
    # - Frame 90 (3.000s): EXACT split_stage exit frame back to full-screen portrait!
    f_callout = _extract_exact_frame_rgb(final_mp4, 36)
    f_pre_split = _extract_exact_frame_rgb(final_mp4, 53)
    f_on_split = _extract_exact_frame_rgb(final_mp4, 54)
    f_post_split = _extract_exact_frame_rgb(final_mp4, 90)

    # 1. Zero pure #000000 letterbox bars at top (y=0..32) and bottom (y=1888..1920) across all frames
    for label, frm in (
        ("callout", f_callout),
        ("pre_split", f_pre_split),
        ("on_split", f_on_split),
        ("post_split", f_post_split),
    ):
        assert float(frm[:32, :, :].mean()) > 4.0, f"Pure black top bar detected on {label}"
        assert float(frm[1888:, :, :].mean()) > 4.0, f"Pure black bottom bar detected on {label}"

    # 2. Verify atomic frame-accurate split_stage switch at frame 53 -> frame 54 -> frame 90 (0 double-head glitch!)
    # In full-screen portrait (frame 53 & frame 90), bright golden head sits in upper portrait zone y=330..580, x=380..700.
    upper_head_pre = float(f_pre_split[340:560, 420:660, 0].mean())
    upper_head_on_split = float(f_on_split[340:560, 420:660, 0].mean())
    upper_head_post = float(f_post_split[340:560, 420:660, 0].mean())
    assert upper_head_pre > 170.0, "Expected bright speaker head in upper portrait frame before split_stage"
    # On exact entry frame 54, top board (#171513 dark charcoal) atomically covers (36, 84, 1008, 970)
    top_board_patch = f_on_split[SPLIT_TOP_Y + 20 : SPLIT_TOP_Y + SPLIT_TOP_H - 20, SPLIT_TOP_X + 20 : SPLIT_TOP_X + SPLIT_TOP_W - 20]
    assert top_board_patch.shape[:2] == (SPLIT_TOP_H - 40, SPLIT_TOP_W - 40)
    assert upper_head_on_split < 95.0, "Upper portrait head bled into first frame of split_stage (double-head glitch)!"

    # Simultaneously on exact entry frame 54, native 16:9 speaker window at (36, 1084, 1008, 568) shows full uncropped head!
    # In 1280x720 scaled to 1008x568, the golden head (x=550..730, y=110..310) maps to rel_x=433..575, rel_y=87..244
    sp_head_y0 = SPLIT_SPEAKER_Y + 95
    sp_head_y1 = SPLIT_SPEAKER_Y + 235
    sp_head_x0 = SPLIT_SPEAKER_X + 445
    sp_head_x1 = SPLIT_SPEAKER_X + 565
    lower_sp_head_pre = float(f_pre_split[sp_head_y0:sp_head_y1, sp_head_x0:sp_head_x1, 0].mean())
    lower_sp_head_on = float(f_on_split[sp_head_y0:sp_head_y1, sp_head_x0:sp_head_x1, 0].mean())
    lower_sp_head_post = float(f_post_split[sp_head_y0:sp_head_y1, sp_head_x0:sp_head_x1, 0].mean())
    assert lower_sp_head_pre < 105.0
    assert lower_sp_head_on > 175.0, "Lower 16:9 speaker window missing on exact split_stage entry frame!"
    assert lower_sp_head_post < 105.0, "Lower 16:9 speaker window lingered past exact split_stage exit frame!"
    assert upper_head_post > 170.0, "Full-screen portrait head did not return cleanly on exact split_stage exit frame!"

    # 3. Verify unbroken 68px bold burned short captions appear in Golden Mobile Reading Zone (y ~ 1395..1515, MarginV=420)
    assert SPLIT_SPEAKER_Y + SPLIT_SPEAKER_H <= 1652
    cap_band_split = f_on_split[1390:1525, 140:940, :]
    assert float(cap_band_split.max()) > 220.0, "Expected crisp bright 68px burned short caption in Golden Band (y=1390..1525)"


def test_wide_graphic_zones_editorial_cinema_16x9_safeguard_preserves_5_to_95_percent_banner(tmp_path: Path) -> None:
    """Verify native 16:9 banners spanning x=5%..95% (e.g. PRODUCER ... HOST SEAN EVANS) stay 100% unclipped."""
    raw_169 = tmp_path / "hot_ones_wide_banner_16x9.mp4"
    # 1280x720 wide clip:
    # - Far-left PRODUCER marker at x=64..154 (5%..12%), y=560..640 (bright crimson-gold R>220, B<60)
    # - Far-right SEAN EVANS marker at x=1126..1216 (88%..95%), y=560..640 (bright emerald-cyan G>210, R<60)
    # Note: A 9:16 center crop of 1280x720 only keeps x=437..842 (34%..66%), which would slice off BOTH markers 100%!
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=0x261E18:s=1280x720:r=30:d=2.6,"
                "drawbox=x=540:y=160:w=200:h=260:color=0xD8A878:t=fill,"
                "drawbox=x=64:y=560:w=1152:h=80:color=0x161412:t=fill:enable='between(t,1.0,2.2)',"
                "drawbox=x=64:y=564:w=96:h=72:color=0xF59E0B:t=fill:enable='between(t,1.0,2.2)',"
                "drawbox=x=1120:y=564:w=96:h=72:color=0x10B981:t=fill:enable='between(t,1.0,2.2)'"
            ),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=196:sample_rate=48000:duration=2.6,volume=0.2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(raw_169),
        ],
        check=True,
    )

    srt_path = tmp_path / "wide_banner.srt"
    srt_path.write_text(
        "1\n00:00:00,000 --> 00:00:02,600\nWhen you apologize sincerely\n",
        encoding="utf-8",
    )
    clean_clip = CleanClipBundle(
        source_video_path=str(raw_169),
        clean_video_path=str(raw_169),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=2.6,
        language="en",
        srt_path=str(srt_path),
        captions=[CaptionCue(index=1, start=0.0, end=2.6, text="When you apologize sincerely")],
    )
    profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=2.6,
        aspect_source="wide_16_9",
        dominant_oklch=(0.28, 0.032, 54.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(i * 0.25, 2), bbox=(0.42, 0.22, 0.16, 0.36), crown_y=0.22, chin_y=0.58, area_ratio=0.0576)
            for i in range(11)
        ],
        wide_graphic_zones=[(1.0, 2.2)],
        no_overlay_zones=[(1.0, 2.2)],
    )

    out_mp4 = tmp_path / "michelle_wide_safeguard.mp4"
    composite_viewer_first_film(
        clean_clip,
        profile,
        [],
        out_mp4,
        art_direction=None,
        work_dir=tmp_path / "wg_work",
        enable_sfx=False,
        burn_captions=True,
        fps=30,
    )
    assert out_mp4.is_file()

    # Frame 15 (0.50s): normal full-bleed 9:16 portrait stretch
    # Frame 29 (0.967s): 1 frame BEFORE wide_graphic_zones entry
    # Frame 30 (1.000s): EXACT wide_graphic_zones entry frame (1008x567 at (36, 640))
    # Frame 45 (1.500s): mid wide_graphic_zones
    f_port = _extract_exact_frame_rgb(out_mp4, 15)
    f_pre_wg = _extract_exact_frame_rgb(out_mp4, 29)
    f_on_wg = _extract_exact_frame_rgb(out_mp4, 30)
    f_mid_wg = _extract_exact_frame_rgb(out_mp4, 45)

    # Zero pure #000000 black bars on both portrait and OKLCH ambient wide-cinema frames
    for lbl, frm in (("portrait", f_port), ("pre_wg", f_pre_wg), ("on_wg", f_on_wg), ("mid_wg", f_mid_wg)):
        assert float(frm[:40, :, :].mean()) > 10.0, f"Pure black top bar on {lbl}"
        assert float(frm[1880:, :, :].mean()) > 10.0, f"Pure black bottom bar on {lbl}"

    # Verify both x=5%..12% (left amber marker) AND x=88%..95% (right emerald marker) inside (36, 640, 1008, 567)!
    # Scale factor 1280x720 -> 1008x567 is 0.7875:
    # Left amber marker: rel_x = 50..126 -> screen x = 86..162, rel_y = 444..500 -> screen y = 1084..1140
    # Right emerald marker: rel_x = 882..957 -> screen x = 918..993, screen y = 1084..1140
    assert (WIDE_CINEMA_X, WIDE_CINEMA_Y, WIDE_CINEMA_W, WIDE_CINEMA_H) == (36, 640, 1008, 567)
    left_banner_patch = f_mid_wg[WIDE_CINEMA_Y + 452 : WIDE_CINEMA_Y + 492, WIDE_CINEMA_X + 60 : WIDE_CINEMA_X + 115]
    right_banner_patch = f_mid_wg[WIDE_CINEMA_Y + 452 : WIDE_CINEMA_Y + 492, WIDE_CINEMA_X + 890 : WIDE_CINEMA_X + 948]
    assert float(left_banner_patch[..., 0].mean()) > 180.0 and float(left_banner_patch[..., 2].mean()) < 70.0, (
        "Left edge (x=5%..12%) of 16:9 banner was clipped!"
    )
    assert float(right_banner_patch[..., 1].mean()) > 145.0 and float(right_banner_patch[..., 0].mean()) < 75.0, (
        "Right edge (x=88%..95%) of 16:9 banner was clipped!"
    )
    # Also verify exact entry frame 30 already displays the uncropped 16:9 banner atomically
    left_entry_patch = f_on_wg[WIDE_CINEMA_Y + 452 : WIDE_CINEMA_Y + 492, WIDE_CINEMA_X + 60 : WIDE_CINEMA_X + 115]
    assert float(left_entry_patch[..., 0].mean()) > 180.0

    # Verify burned 62px EN short captions render crisply in Golden Mobile Reading Zone (y ~ 1395..1515), clear below WIDE_CINEMA bottom (1207)
    assert WIDE_CINEMA_Y + WIDE_CINEMA_H <= 1210
    assert float(f_mid_wg[1390:1525, 140:940, :].max()) > 220.0


def test_cue_headline_overrides_and_transparent_nle_rgba_track_persistence(tmp_path: Path) -> None:
    cue = CognitiveCue(
        cue_id="cue_nle_01",
        start=3.5,
        end=4.5,
        archetype="scale_shift",
        stage_mode="split_stage",
        headline="原始自动生成标题",
        thesis_delta_i="推理成本跨越两个数量级下降",
        structured_payload={
            "before": {"label": "旧架构", "numeric": 100.0, "display": "$100"},
            "after": {"label": "新架构", "numeric": 1.0, "display": "$1"},
            "factor": "100×",
        },
    )
    opts = StudioAutoMotionOptions(
        mode="adaptive_director",
        cue_headline_overrides={"cue_nle_01": "用户精修标题 · 算力百倍坍塌"},
        capability_tier="balanced",
    )

    ephemeral_work = tmp_path / "ephemeral_work"
    art = render_cue_artifact(
        cue,
        _warm_archival_art(),
        ephemeral_work,
        capability_tier="balanced",
        options=opts,
        fps=12,
    )
    assert "用户精修标题 · 算力百倍坍塌" in art.html_code
    assert "原始自动生成标题" not in art.html_code

    nle_dir = tmp_path / "persisted_nle_tracks"
    track_paths = persist_transparent_cue_tracks([art], nle_dir)
    # Simulate temporary pipeline work_dir cleanup
    shutil.rmtree(ephemeral_work)

    assert len(track_paths) == 1
    persisted_mov = Path(track_paths[0])
    assert persisted_mov.is_file()
    assert art.frames_dir_or_mov == str(persisted_mov)

    # Confirm 32-bit RGBA alpha pixel format for Jianying / CapCut / Premiere transparent track import
    probe_raw = subprocess.check_output(
        [
            get_ffprobe_path(),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,width,height",
            "-of",
            "json",
            str(persisted_mov),
        ],
        text=True,
    )
    st = json.loads(probe_raw)["streams"][0]
    assert st["codec_name"] == "png"
    assert st["pix_fmt"] == "rgba"
    assert (int(st["width"]), int(st["height"])) == (1080, 1920)


def test_phase3_full_canvas_vo_corner_pip_and_in_frame_kinetic_composer_and_gate(tmp_path: Path) -> None:
    """Verify full_canvas_vo (all 5 archetypes), L-shaped canvas_corner_pip (0px PiP overlap), and frameless in_frame_kinetic."""
    high_face_profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=12.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.30, 0.03, 55.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(i * 0.5, 2), bbox=(0.36, 0.07, 0.28, 0.39), crown_y=0.06, chin_y=0.46, area_ratio=0.109)
            for i in range(24)
        ],
    )

    # 1. All 5 archetypes compile spacious 1080x1920 full_canvas_vo HTML with >=48px headlines, hero numerals & camera drift
    vo_archetypes = [
        (
            "spatial_cartography",
            {"points": [{"name": "深圳", "lon": 114.06, "lat": 22.54}, {"name": "波士顿", "lon": -71.09, "lat": 42.36}]},
        ),
        (
            "mechanism_specimen",
            {"left_pole": "帮忙看守舞台", "right_pole": "收回内在主体边界"},
        ),
        (
            "benchmark_contrast",
            {"unit": "%", "ceiling_value": 83, "bars": [{"label": "前代", "value": 32, "display": "32%"}, {"label": "前沿", "value": 81, "display": "81%", "highlight": True}]},
        ),
        (
            "structural_flow",
            {"is_cycle": True, "nodes": ["潮起建立表象", "潮落消解执念", "往复照见恒常", "下一刻重新出发"]},
        ),
        (
            "scale_shift",
            {"before": {"label": "早期", "numeric": 100.0, "display": "$100"}, "after": {"label": "当前", "numeric": 1.0, "display": "$1"}, "factor": "100×"},
        ),
    ]
    for arch, payload in vo_archetypes:
        vo_cue = CognitiveCue(
            cue_id=f"vo_{arch}",
            start=4.0,
            end=8.5,
            archetype=arch,  # type: ignore[arg-type]
            stage_mode="full_canvas_vo",
            headline="全幅画布纯旁白高潮叙事",
            thesis_delta_i="底部留出干净旁白字幕区且画面拥有微距推镜呼吸感",
            structured_payload=payload,
        )
        vo_html = compose_cue_html(vo_cue, _warm_archival_art(), capability_tier="balanced", language="zh")
        assert "ac-full-vo-sheet" in vo_html
        assert "ac-vo-hero-num" in vo_html
        assert "scale(" in vo_html
        assert ".pip-zone" not in vo_html

    # Render full_canvas_vo cycle monograph and run Stage 5 3-tier gate
    vo_cycle_cue = CognitiveCue(
        cue_id="vo_tide_cycle",
        start=4.0,
        end=6.0,
        archetype="structural_flow",
        stage_mode="full_canvas_vo",
        headline="潮水隐喻与无常的恒常循环",
        thesis_delta_i="潮来潮往的往复本身即是恒常",
        structured_payload={
            "is_cycle": True,
            "nodes": [
                {"title": "潮起 · 秩序浮现", "detail": "日常确定性建立短暂预期"},
                {"title": "潮落 · 边界消融", "detail": "无常起伏打破静态控制感"},
                {"title": "往复 · 恒常节律", "detail": "变化本身构成生命深层秩序"},
                {"title": "新潮 · 下一刻到来", "detail": "无需绝望亦无需固守旧岸"},
            ],
        },
    )
    vo_art = render_cue_artifact(
        vo_cycle_cue,
        _dark_tech_art(),
        tmp_path / "vo_cycle_work",
        capability_tier="balanced",
        footage_profile=high_face_profile,
        fps=12,
    )
    assert vo_art.stage_mode == "full_canvas_vo"
    assert vo_art.callout_rect_1080x1920 == (0, 0, 1080, 1920)
    vo_gate = evaluate_cue_gate(
        vo_art,
        cue=vo_cycle_cue,
        footage_profile=high_face_profile,
        art_direction=_dark_tech_art(),
        language="zh",
    )
    assert vo_gate.hard_violations == [], f"Unexpected VO gate violations: {vo_gate.hard_violations}"
    assert vo_gate.approved is True

    # 2. L-shaped canvas_corner_pip (both bottom_left and bottom_right) keeps pip_reserved_rect 100% collision-free
    for corner, expected_rect in (
        ("bottom_left", DEFAULT_PIP_BOTTOM_LEFT_RECT),
        ("bottom_right", DEFAULT_PIP_BOTTOM_RIGHT_RECT),
    ):
        r_corner, r_rect = resolve_pip_reserved_rect_1080x1920("canvas_corner_pip", corner)  # type: ignore[arg-type]
        assert r_corner == corner
        assert r_rect == expected_rect

        pip_cue = CognitiveCue(
            cue_id=f"pip_{corner}",
            start=3.2,
            end=5.0,
            archetype="spatial_cartography" if corner == "bottom_left" else "mechanism_specimen",
            stage_mode="canvas_corner_pip",
            headline="跨洋水系图谱与角落主讲人锚点",
            thesis_delta_i="主图铺满全幅画布，角落人物框零文字碰撞",
            structured_payload={
                "points": [
                    {"name": "深圳", "lon": 114.06, "lat": 22.54},
                    {"name": "北京", "lon": 116.31, "lat": 39.99},
                    {"name": "波士顿", "lon": -71.09, "lat": 42.36},
                    {"name": "芝加哥", "lon": -87.63, "lat": 41.88},
                ]
            },
            pip_corner=corner,  # type: ignore[arg-type]
            pip_reserved_rect_1080x1920=expected_rect,
        )
        pip_art = render_cue_artifact(
            pip_cue,
            _warm_archival_art(),
            tmp_path / f"work_{corner}",
            capability_tier="balanced",
            footage_profile=high_face_profile,
            fps=10,
        )
        assert pip_art.pip_corner == corner
        assert pip_art.pip_reserved_rect_1080x1920 == expected_rect
        pip_gate = evaluate_cue_gate(
            pip_art,
            cue=pip_cue,
            footage_profile=high_face_profile,
            art_direction=_warm_archival_art(),
            language="zh",
        )
        assert pip_gate.hard_violations == [], f"Unexpected PiP gate violations ({corner}): {pip_gate.hard_violations}"
        assert pip_gate.approved is True

        # Explicitly verify via Tier-2 telemetry that 0 text bboxes intersect expected_rect AND all text bottom <= 1648
        from backend.services.studio.automotion.stage5_gate import rect_iou, run_tier2_dom_geometry_gate

        _, t2_meta = run_tier2_dom_geometry_gate(
            pip_art,
            cue=pip_cue,
            footage_profile=high_face_profile,
            art_direction=_warm_archival_art(),
            capture_phase_screenshots=False,
        )
        px, py, pw, ph = [float(v) for v in expected_rect]
        for rep in t2_meta["phase_reports"]:
            for t_it in rep["textItems"]:
                t_rect = (float(t_it["x"]), float(t_it["y"]), float(t_it["w"]), float(t_it["h"]))
                iou_v, inter_a = rect_iou(t_rect, (px, py, pw, ph))
                assert inter_a == 0.0 and iou_v == 0.0, f"Text {t_it['text']!r} collided with PiP rect {expected_rect}: {t_rect}"
                assert float(t_it["y1"]) <= 1372.0, f"Text {t_it['text']!r} intruded below 1372px Golden-Band VO caption ceiling"

    # 3. Frameless in_frame_kinetic avoids face box (IoU == 0), has zero opaque card box, and stays <= 1355px above Golden Subtitle Band
    kinetic_cue = CognitiveCue(
        cue_id="kin_scale",
        start=2.0,
        end=3.6,
        archetype="scale_shift",
        stage_mode="in_frame_kinetic",
        headline="1x vs 3.5x Fiscal Crossover Shift",
        thesis_delta_i="Frameless kinetic numerals anchored in chest negative space",
        structured_payload={
            "before": {"label": "Prior Baseline", "numeric": 1.0, "display": "1x"},
            "after": {"label": "Current Ratio", "numeric": 3.5, "display": "3.5x"},
            "factor": "3.5×",
        },
        callout_dock="auto",
    )
    kin_art = render_cue_artifact(
        kinetic_cue,
        _dark_tech_art(),
        tmp_path / "work_kinetic",
        capability_tier="balanced",
        footage_profile=high_face_profile,
        language="en",
        fps=12,
    )
    assert "ac-kinetic-lockup" in kin_art.html_code
    assert "ac-placard" not in kin_art.html_code
    assert kin_art.callout_rect_1080x1920 is not None
    kx, ky, kw, kh = kin_art.callout_rect_1080x1920
    assert ky >= int(0.46 * 1920), f"Expected frameless kinetic lockup below chin, got y={ky}"
    assert ky + kh <= 1355
    kin_gate = evaluate_cue_gate(
        kin_art,
        cue=kinetic_cue,
        footage_profile=high_face_profile,
        art_direction=_dark_tech_art(),
        language="en",
    )
    assert kin_gate.hard_violations == [], f"Unexpected kinetic violations: {kin_gate.hard_violations}"
    assert kin_gate.approved is True


def test_phase3_atomic_ffmpeg_compositor_corner_pip_full_vo_kinetic_and_light_paper_captions(tmp_path: Path) -> None:
    """Verify atomic corner PiP live speaker, 0 double-head transition, 100% VO takeover, and dark-ink captions on light paper."""
    raw_169 = tmp_path / "phase3_studio_16x9.mp4"
    # 1280x720 warm dark studio (#2A211B) with distinct bright golden-crimson head marker (R~245, G~185, B~70) at center-top
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=0x2A211B:s=1280x720:r=30:d=4.2,"
                "drawbox=x=470:y=320:w=340:h=400:color=0x46382E:t=fill:enable='lt(t,3.7)',"
                "drawbox=x=450:y=340:w=380:h=380:color=0xF6F6F6:t=fill:enable='gte(t,3.7)',"
                "drawbox=x=550:y=110:w=180:h=200:color=0xF5B946:t=fill"
            ),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=4.2,volume=0.22",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(raw_169),
        ],
        check=True,
    )

    srt_path = tmp_path / "phase3_captions.srt"
    srt_path.write_text(
        "1\n00:00:00,000 --> 00:00:01,200\n开场人物全屏动态大字叠印\n\n"
        "2\n00:00:01,200 --> 00:00:02,600\n浅色纸张画布深色墨水字幕清晰\n\n"
        "3\n00:00:02,600 --> 00:00:04,200\n全画幅纯旁白高潮后切回主讲人\n",
        encoding="utf-8",
    )
    clean_clip = CleanClipBundle(
        source_video_path=str(raw_169),
        clean_video_path=str(raw_169),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=4.2,
        language="zh",
        srt_path=str(srt_path),
        captions=[
            CaptionCue(index=1, start=0.0, end=1.2, text="开场人物全屏动态大字叠印"),
            CaptionCue(index=2, start=1.2, end=2.6, text="浅色纸张画布深色墨水字幕清晰"),
            CaptionCue(index=3, start=2.6, end=4.2, text="全画幅纯旁白高潮后切回主讲人"),
        ],
    )
    profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=4.2,
        aspect_source="wide_16_9",
        dominant_oklch=(0.29, 0.03, 56.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(i * 0.3, 2), bbox=(0.43, 0.15, 0.14, 0.28), crown_y=0.15, chin_y=0.43, area_ratio=0.0392)
            for i in range(15)
        ],
    )

    warm_paper_art = _warm_archival_art()  # Light archival paper (#F3EFE6, is_light_surface=True)

    # Beat 0 (0.30s..1.00s): in_frame_kinetic over full-bleed speaker
    cue_kinetic = CognitiveCue(
        cue_id="p3_kinetic",
        start=0.30,
        end=1.00,
        archetype="scale_shift",
        stage_mode="in_frame_kinetic",
        headline="三点五倍跨洋学术密度跃迁",
        thesis_delta_i="无框动态大字悬浮于人物负空间",
        structured_payload={
            "before": {"label": "起点", "numeric": 1.0, "display": "1x"},
            "after": {"label": "跃迁", "numeric": 3.5, "display": "3.5x"},
            "factor": "3.5×",
        },
        callout_dock="bottom",
    )
    # Beat 1 (1.20s..2.40s = frames 36..72): canvas_corner_pip (bottom_right: (764, 1304, 268, 324)) on light archival paper
    cue_pip = CognitiveCue(
        cue_id="p3_corner_pip",
        start=1.20,
        end=2.40,
        archetype="spatial_cartography",
        stage_mode="canvas_corner_pip",
        headline="太平洋两岸水系求学坐标全景",
        thesis_delta_i="右下角保留实时主讲人圆角视窗伴随讲解",
        structured_payload={
            "points": [
                {"name": "深圳", "lon": 114.06, "lat": 22.54},
                {"name": "波士顿", "lon": -71.09, "lat": 42.36},
            ]
        },
        pip_corner="bottom_right",
        pip_reserved_rect_1080x1920=DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    )
    # Beat 2 (2.60s..3.70s = frames 78..111): full_canvas_vo (100% full-screen animation takeover, 0% speaker camera)
    cue_vo = CognitiveCue(
        cue_id="p3_full_vo",
        start=2.60,
        end=3.70,
        archetype="benchmark_contrast",
        stage_mode="full_canvas_vo",
        headline="六城临水指数与内陆对照峰值",
        thesis_delta_i="纯旁白全屏高潮叙事后切回主讲人画面",
        structured_payload={
            "unit": "%",
            "bars": [
                {"label": "内陆均值", "value": 18, "display": "18%"},
                {"label": "临水样本", "value": 86, "display": "86%", "highlight": True},
            ],
        },
    )

    art_kin = render_cue_artifact(
        cue_kinetic, _dark_tech_art(), tmp_path / "p3_w_kin", capability_tier="balanced", footage_profile=profile, fps=30
    )
    art_pip = render_cue_artifact(
        cue_pip, warm_paper_art, tmp_path / "p3_w_pip", capability_tier="balanced", footage_profile=profile, fps=30
    )
    art_vo = render_cue_artifact(
        cue_vo, warm_paper_art, tmp_path / "p3_w_vo", capability_tier="balanced", footage_profile=profile, fps=30
    )

    out_mp4 = tmp_path / "phase3_montage_out.mp4"
    composite_viewer_first_film(
        clean_clip,
        profile,
        [art_kin, art_pip, art_vo],
        out_mp4,
        art_direction=warm_paper_art,
        work_dir=tmp_path / "p3_stage_work",
        fps=30,
    )
    assert out_mp4.is_file()

    # Inspect exact boundary & peak frames:
    # - Frame 18 (0.60s): in_frame_kinetic active over full-screen speaker (upper golden head visible!)
    # - Frame 35 (1.167s): 1 frame BEFORE canvas_corner_pip entry
    # - Frame 36 (1.200s): EXACT canvas_corner_pip entry frame!
    # - Frame 54 (1.800s): mid canvas_corner_pip on warm archival paper (#F3EFE6)
    # - Frame 72 (2.400s): EXACT canvas_corner_pip exit frame back to full-screen speaker!
    # - Frame 94 (3.133s): mid full_canvas_vo (100% animation takeover, 0% speaker anywhere on screen!)
    # - Frame 118 (3.933s): post-VO cut back to full-screen speaker!
    f_kinetic = _extract_exact_frame_rgb(out_mp4, 18)
    f_pre_pip = _extract_exact_frame_rgb(out_mp4, 35)
    f_on_pip = _extract_exact_frame_rgb(out_mp4, 36)
    f_mid_pip = _extract_exact_frame_rgb(out_mp4, 54)
    f_exit_pip = _extract_exact_frame_rgb(out_mp4, 72)
    f_mid_vo = _extract_exact_frame_rgb(out_mp4, 94)
    f_post_vo = _extract_exact_frame_rgb(out_mp4, 118)

    # 1. During in_frame_kinetic (frame 18), live full-screen speaker head remains visible at upper center (x=420..660, y=360..540)
    assert float(f_kinetic[360:540, 420:660, 0].mean()) > 170.0
    # And frameless kinetic typography renders in chest negative space (y=1100..1355) strictly above Golden Subtitle Band!
    assert float(f_kinetic[1100:1355, 80:900, :].max()) > 180.0

    # 2. Atomic canvas_corner_pip transition at frame 35 -> frame 36 -> frame 72 (0 double-head transition frames!)
    assert float(f_pre_pip[40:70, 80:320, 2].mean()) < 70.0, "Expected dark studio top margin before canvas_corner_pip"
    assert float(f_on_pip[40:70, 80:320, 2].mean()) > 190.0, "Full-canvas warm paper did not cover frame atomically on entry frame 36!"

    # Check live golden speaker head inside bottom_right PiP (768, 1036, 256, 312)
    px, py, pw, ph = DEFAULT_PIP_BOTTOM_RIGHT_RECT
    assert (px, py, pw, ph) == (768, 1036, 256, 312)
    assert py + ph <= 1348
    pip_head_patch_pre = f_pre_pip[py + 60 : py + 175, px + 76 : px + 180]
    pip_head_patch_on = f_on_pip[py + 60 : py + 175, px + 76 : px + 180]
    pip_head_patch_exit = f_exit_pip[py + 60 : py + 175, px + 76 : px + 180]
    assert float(pip_head_patch_pre[..., 0].mean()) < 100.0
    assert float(pip_head_patch_on[..., 0].mean()) > 185.0 and float(pip_head_patch_on[..., 2].mean()) < 120.0, (
        "Live speaker head missing inside corner PiP on exact entry frame 36!"
    )
    assert float(pip_head_patch_exit[..., 0].mean()) < 100.0, "Corner PiP lingered past exact exit frame 72!"
    assert float(f_exit_pip[360:540, 420:660, 0].mean()) > 175.0, "Full-screen speaker did not return atomically on exit frame 72!"

    # 3. During full_canvas_vo peak (frame 94), 100% of canvas is warm paper animation (0% live speaker in corner PiP or upper portrait)
    vo_corner_patch = f_mid_vo[py + 60 : py + 175, px + 76 : px + 180]
    assert float(vo_corner_patch[..., 2].mean()) > 185.0, "Expected pure warm paper (no corner speaker PiP) during full_canvas_vo!"
    # Post-VO (frame 118) cuts crisply back to full-screen live speaker (wearing bright white 0xF6F6F6 T-shirt!)
    assert float(f_post_vo[360:540, 420:660, 0].mean()) > 175.0

    # 4. Verify 68px bold Golden-Band (y ~ 1390..1515, MarginV=420) subtitle legibility on BOTH light paper AND bright white T-shirt!
    for lbl, frm in (("corner_pip_light_paper", f_mid_pip), ("full_vo_light_paper", f_mid_vo)):
        cap_zone = frm[1390:1525, 120:960, :].astype(np.float32)
        luma = 0.299 * cap_zone[..., 0] + 0.587 * cap_zone[..., 1] + 0.114 * cap_zone[..., 2]
        assert float(np.percentile(luma, 85)) > 210.0, f"Expected warm archival paper in Golden Subtitle Band on {lbl}"
        assert float(luma.min()) < 45.0, f"Expected 68px bold dark-ink subtitle in Golden Band ({lbl}), got min luma {luma.min():.1f}"
        # Old bottom bezel zone (y=1730..1860) is now completely clean open margin (no low-hanging tiny subtitles!)
        old_bezel_luma = 0.299 * frm[1740:1860, 200:880, 0] + 0.587 * frm[1740:1860, 200:880, 1] + 0.114 * frm[1740:1860, 200:880, 2]
        assert float(old_bezel_luma.min()) > 170.0, "Subtitle should no longer sit down in the old y>1740 bottom bezel!"

    # Over bright white T-shirt (frame 118), tight 4.2px #111315 outline keeps letters razor-sharp while surrounding white T-shirt stays 100% pristine white (0 dark scrim smudge!)
    white_shirt_cap = f_post_vo[1390:1525, 140:940, :].astype(np.float32)
    ws_luma = 0.299 * white_shirt_cap[..., 0] + 0.587 * white_shirt_cap[..., 1] + 0.114 * white_shirt_cap[..., 2]
    assert float(ws_luma.max()) > 235.0, "Expected pure crisp #FFFFFF 68px glyph fill over white T-shirt"
    assert float(ws_luma.min()) < 36.0, f"Expected crisp 4.2px #111315 glyph stroke over white T-shirt, got min luma {ws_luma.min():.1f}"
    shirt_above_sub = f_post_vo[1352:1382, 240:840, :].astype(np.float32)
    shirt_above_luma = 0.299 * shirt_above_sub[..., 0] + 0.587 * shirt_above_sub[..., 1] + 0.114 * shirt_above_sub[..., 2]
    assert float(shirt_above_luma.mean()) > 234.0, (
        f"White T-shirt surrounding subtitle must remain pristine un-darkened white (0 black scrim cloud), got mean luma {shirt_above_luma.mean():.1f}"
    )


def test_p0_shot_aware_framing_layout_filter_instant_cut_jump_and_zero_face_fit(tmp_path: Path) -> None:
    """Verify framing.layout_filter fit->crop instant cut jumps (portrait + corner PiP) and 0-face wide fit fallback."""
    from backend.services.studio import framing

    raw_3shot = tmp_path / "three_shot_interview_16x9.mp4"
    # 1280x720, 30fps, 3.0s:
    # - Shot 1 (0.0..1.0s, frames 0..29): 2-person wide table: far-left amber face (x=72..192) + far-right emerald face (x=1088..1208)
    # - Shot 2 (1.0..2.0s, frames 30..59): Hard cut to left speaker close-up (x=180..340, center_x=0.203) -> bright gold (R=245,G=190,B=50)
    # - Shot 3 (2.0..3.0s, frames 60..89): Hard cut to right speaker close-up (x=940..1100, center_x=0.797) -> bright coral-magenta (R=235,G=55,B=140)
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=0x261F1A:s=1280x720:r=30:d=3.0,"
                "drawbox=x=72:y=150:w=120:h=180:color=0xF59E0B:t=fill:enable='lt(t,1.0)',"
                "drawbox=x=1088:y=150:w=120:h=180:color=0x10B981:t=fill:enable='lt(t,1.0)',"
                "drawbox=x=180:y=120:w=160:h=210:color=0xF5BE32:t=fill:enable='between(t,1.0,1.999)',"
                "drawbox=x=940:y=120:w=160:h=210:color=0xEB378C:t=fill:enable='gte(t,2.0)'"
            ),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(raw_3shot),
        ],
        check=True,
    )

    port_frac = framing.window_fraction(1280, 720, 1080, 1920)
    cx_left = round(framing.crop_x_for_center(260.0 / 1280.0, port_frac), 3)
    cx_right = round(framing.crop_x_for_center(1020.0 / 1280.0, port_frac), 3)

    srt_path = tmp_path / "shot_cuts.srt"
    srt_path.write_text("1\n00:00:00,000 --> 00:00:03,000\n机位硬切零延迟对齐主讲人\n", encoding="utf-8")
    clean_clip = CleanClipBundle(
        source_video_path=str(raw_3shot),
        clean_video_path=str(raw_3shot),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=3.0,
        language="zh",
        srt_path=str(srt_path),
        captions=[CaptionCue(index=1, start=0.0, end=3.0, text="机位硬切零延迟对齐主讲人")],
    )
    shot_profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=3.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.28, 0.03, 55.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        framing_crop_x=0.5,
        framing_crop_track=[
            {"start": 0.0, "crop_x": 0.5, "mode": "fit", "ease": 0.0},
            {"start": 1.0, "crop_x": cx_left, "mode": "crop", "ease": 0.0},
            {"start": 2.0, "crop_x": cx_right, "mode": "crop", "ease": 0.0},
        ],
    )

    # Corner PiP cue straddles the hard camera cut at t=2.00s (1.60s..2.60s = frames 48..78)
    pip_cue = CognitiveCue(
        cue_id="cut_pip",
        start=1.60,
        end=2.60,
        archetype="benchmark_contrast",
        stage_mode="canvas_corner_pip",
        headline="硬切镜头角落主讲人瞬时跟随",
        thesis_delta_i="杜绝跨镜头平滑漂移导致的空桌面与切脸",
        structured_payload={"bars": [{"label": "对照", "value": 20, "display": "20%"}, {"label": "主项", "value": 80, "display": "80%", "highlight": True}]},
        pip_corner="bottom_right",
        pip_reserved_rect_1080x1920=DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    )
    art_pip = render_cue_artifact(
        pip_cue, _dark_tech_art(), tmp_path / "cut_pip_w", capability_tier="balanced", footage_profile=shot_profile, fps=30
    )

    out_shot_mp4 = tmp_path / "shot_aware_out.mp4"
    composite_viewer_first_film(
        clean_clip,
        shot_profile,
        [art_pip],
        out_shot_mp4,
        art_direction=_dark_tech_art(),
        work_dir=tmp_path / "shot_stage_w",
        enable_sfx=False,
        fps=30,
    )

    # A. Frame 15 (0.50s, Shot 1 `mode="fit"`): Full 16:9 scaled to 1080x608 centered at y=656..1264 over tinted blurred backdrop!
    # Far-left amber speaker (x=72..192 -> 61..162, y=150..330 -> 656+126..656+278 = 782..934) AND far-right emerald speaker (x=918..1019) BOTH intact!
    f_fit = _extract_exact_frame_rgb(out_shot_mp4, 15)
    assert float(f_fit[:40, :, :].mean()) > 10.0 and float(f_fit[1880:, :, :].mean()) > 10.0, "Zero pure black letterbox bars in fit mode"
    fit_left_sp = f_fit[800:910, 75:150]
    fit_right_sp = f_fit[800:910, 930:1005]
    assert float(fit_left_sp[..., 0].mean()) > 180.0 and float(fit_left_sp[..., 2].mean()) < 75.0, "Left speaker missing in 2-person fit shot!"
    assert float(fit_right_sp[..., 1].mean()) > 145.0 and float(fit_right_sp[..., 0].mean()) < 75.0, "Right speaker missing in 2-person fit shot!"

    # B. Exact hard cut at Frame 30 (1.000s, Shot 2 `mode="crop"`, `crop_x=cx_left`):
    # Instantaneously centers full-screen 9:16 portrait on left golden speaker (center x=540, y=340..840) — 0ms mid-table lag!
    f_cut_left = _extract_exact_frame_rgb(out_shot_mp4, 30)
    center_face_30 = f_cut_left[380:760, 400:680]
    assert float(center_face_30[..., 0].mean()) > 195.0 and float(center_face_30[..., 1].mean()) > 140.0, (
        "Portrait crop did not snap instantaneously to left speaker on exact cut frame 30!"
    )

    # C. Corner PiP across hard cut at t=2.00s: Frame 59 (1.967s, left gold speaker) -> Frame 60 (2.000s, right coral-magenta speaker)!
    f_pip_59 = _extract_exact_frame_rgb(out_shot_mp4, 59)
    f_pip_60 = _extract_exact_frame_rgb(out_shot_mp4, 60)
    px, py, _, _ = DEFAULT_PIP_BOTTOM_RIGHT_RECT
    pip_patch_59 = f_pip_59[py + 55 : py + 175, px + 76 : px + 180]
    pip_patch_60 = f_pip_60[py + 55 : py + 175, px + 76 : px + 180]
    # Frame 59 PiP shows gold speaker (G > 145, B < 90); Frame 60 PiP instantaneously jumps to coral-magenta speaker (R > 185, B > 105, G < 95)!
    assert float(pip_patch_59[..., 0].mean()) > 185.0 and float(pip_patch_59[..., 1].mean()) > 140.0
    assert float(pip_patch_60[..., 0].mean()) > 180.0 and float(pip_patch_60[..., 2].mean()) > 100.0 and float(pip_patch_60[..., 1].mean()) < 105.0, (
        "Corner PiP did not jump instantaneously to right speaker on exact cut frame 60!"
    )

    # D. Empty framing_crop_track on 0-face wide 16:9 clip defaults to `fit` over blurred backdrop (never blind center-crop!)
    zero_face_profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=3.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.28, 0.03, 55.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[],
        framing_crop_x=None,
        framing_crop_track=[],
    )
    out_zero_face = tmp_path / "zero_face_fit.mp4"
    composite_viewer_first_film(
        clean_clip,
        zero_face_profile,
        [],
        out_zero_face,
        work_dir=tmp_path / "zero_face_w",
        enable_sfx=False,
        burn_captions=False,
        fps=30,
    )
    f_zf = _extract_exact_frame_rgb(out_zero_face, 10)
    assert float(f_zf[800:910, 75:150, 0].mean()) > 180.0, "0-face wide clip blind-cropped left edge instead of defaulting to fit!"
    assert float(f_zf[800:910, 930:1005, 1].mean()) > 145.0, "0-face wide clip blind-cropped right edge instead of defaulting to fit!"


def test_callout_top_dock_flip_under_lifted_golden_band_ceiling(tmp_path: Path) -> None:
    """Verify automatic bottom->top dock flip on fit/lower face bands under lifted CAPTION_SAFE_CEILING_Y = 1352."""
    # 1. Pure fit-band face track (crown_y=0.34 -> 653px, chin_y=0.65 -> 1248px) with dock_pref="bottom":
    # bottom dock (y=1104..1352) overlaps y<=1248, while top dock (y=84..332) has zero face intersection -> flips to top!
    fit_band_profile = FootageProfile(
        width=1920,
        height=1080,
        duration_sec=30.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.35, 0.08, 30.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(t=round(22.4 + i * 0.2, 2), bbox=(0.36, 0.34, 0.28, 0.31), crown_y=0.34, chin_y=0.65, area_ratio=0.0868)
            for i in range(28)
        ],
    )
    flipped_rect = resolve_callout_rect_1080x1920(
        stage_mode="in_frame_kinetic",
        dock_pref="bottom",
        card_height=248,
        footage_profile=fit_band_profile,
        start=22.36,
        end=27.76,
    )
    assert flipped_rect == (60, 84, 960, 248), f"Expected top-dock flip (60, 84, 960, 248), got {flipped_rect}"

    kin_cue = CognitiveCue(
        cue_id="speed_scale_kinetic",
        start=22.36,
        end=27.76,
        archetype="scale_shift",
        stage_mode="in_frame_kinetic",
        headline="13 Countries Across Asia Tour",
        thesis_delta_i="Frameless kinetic milestone floats cleanly above fit-band frame",
        structured_payload={
            "before": {"label": "Start", "numeric": 1, "display": "1"},
            "after": {"label": "Tour", "numeric": 13, "display": "13"},
            "factor": "13×",
        },
        callout_dock="bottom",
    )
    kin_html = compose_cue_html(
        kin_cue,
        _dark_tech_art(),
        capability_tier="flagship",
        footage_profile=fit_band_profile,
        language="en",
    )
    html_file = tmp_path / "speed_scale_kinetic.html"
    html_file.write_text(kin_html, encoding="utf-8")
    kin_art = RenderedCueArtifact(
        cue_id=kin_cue.cue_id,
        stage_mode="in_frame_kinetic",
        start=kin_cue.start,
        end=kin_cue.end,
        html_code=kin_html,
        html_path=str(html_file),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
        callout_rect_1080x1920=None,
    )
    gate_diag = evaluate_cue_gate(
        kin_art,
        cue=kin_cue,
        footage_profile=fit_band_profile,
        art_direction=_dark_tech_art(),
        language="en",
    )
    assert gate_diag.hard_violations == [], f"Expected 0 violations after top-dock flip, got {gate_diag.hard_violations}"
    assert gate_diag.approved is True

    # 2. Mixed fit-dominant window (22 fit samples y=653..1248 + 6 transient crop samples y=0..775):
    # top dock still has strictly smaller face intersection across [start, end] than bottom dock -> flips to top!
    mixed_tracks = [
        FaceTrackSample(t=round(22.4 + i * 0.2, 2), bbox=(0.36, 0.34, 0.28, 0.31), crown_y=0.34, chin_y=0.65, area_ratio=0.0868)
        if not (5 <= i <= 10)
        else FaceTrackSample(t=round(22.4 + i * 0.2, 2), bbox=(0.15, 0.0, 0.22, 0.38), crown_y=0.0, chin_y=0.38, area_ratio=0.0836)
        for i in range(28)
    ]
    mixed_profile = fit_band_profile.model_copy(update={"face_tracks": mixed_tracks})
    mixed_rect = resolve_callout_rect_1080x1920(
        stage_mode="in_frame_kinetic",
        dock_pref="bottom",
        card_height=248,
        footage_profile=mixed_profile,
        start=22.36,
        end=27.76,
    )
    assert mixed_rect == (60, 84, 960, 248), f"Expected top-dock flip on fit-dominant mixed window, got {mixed_rect}"


def test_phase4_burned_subtitle_precrop_and_poetic_cinema_archetypes(tmp_path: Path) -> None:
    """Verify 16:9 native burned-sub clean pre-crop (0 chopped bottom glyphs, 0px face drift) and A24 poetic_quote / poetic_metaphor."""
    from backend.services.studio import framing

    # 1. Synthesize 1280x720 16:9 video with off-center speaker (x=240..400, center_x=0.25) AND bright white/black-outlined bottom burned subtitle bar (y=632..688 -> 0.878..0.956)
    hardsub_mp4 = tmp_path / "hardsub_16x9.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=0x1E1B18:s=1280x720:r=30:d=2.4,"
                "drawbox=x=240:y=130:w=160:h=230:color=0xF5BE32:t=fill,"
                "drawbox=x=220:y=630:w=840:h=62:color=0x050505:t=fill,"
                "drawbox=x=236:y=640:w=808:h=42:color=0xFFFFFF:t=fill"
            ),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(hardsub_mp4),
        ],
        check=True,
    )

    port_frac = framing.window_fraction(1280, 720, 1080, 1920)
    cx_speaker = round(framing.crop_x_for_center(320.0 / 1280.0, port_frac), 4)

    srt_p = tmp_path / "anpu_poetic.srt"
    srt_p.write_text("1\n00:00:00,000 --> 00:00:02,400\n把舞台的边界轻轻收起来\n", encoding="utf-8")
    clean_clip = CleanClipBundle(
        source_video_path=str(hardsub_mp4),
        clean_video_path=str(hardsub_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=2.4,
        language="zh",
        srt_path=str(srt_p),
        captions=[CaptionCue(index=1, start=0.0, end=2.4, text="把舞台的边界轻轻收起来")],
    )
    burned_profile = FootageProfile(
        width=1280,
        height=720,
        duration_sec=2.4,
        aspect_source="wide_16_9",
        dominant_oklch=(0.24, 0.02, 50.0),
        color_temperature="warm_tungsten",
        noise_and_texture="film_soft",
        source_has_burned_subtitles=True,
        burned_subtitle_band=(0.855, 0.965),
        face_tracks=[
            FaceTrackSample(t=round(i * 0.2, 2), bbox=(0.1875, 0.18, 0.125, 0.32), crown_y=0.18, chin_y=0.50, area_ratio=0.04)
            for i in range(12)
        ],
        framing_crop_x=cx_speaker,
        framing_crop_track=[
            {"start": 0.0, "crop_x": cx_speaker, "mode": "crop", "ease": 0.0},
            {"start": 1.2, "crop_x": 0.5, "mode": "fit", "ease": 0.0},
        ],
    )

    # 2. Verify poetic_quote (in_frame_kinetic) & poetic_metaphor (full_canvas_vo) pass Tier-1/Tier-2 Gate with 0 PPT clutter!
    poetic_art = _dark_tech_art().model_copy(
        update={
            "surface_bg_hex": "#151311",
            "ink_primary_hex": "#F5EFE6",
            "accent_hex": "#E06D50",
            "layout_grammar": "unboxed_editorial_grid",
        }
    )
    quote_cue = CognitiveCue(
        cue_id="anpu_epigraph",
        start=0.20,
        end=1.10,
        archetype="poetic_quote",
        stage_mode="in_frame_kinetic",
        headline="不做猎物，做牧羊犬",
        thesis_delta_i="把舞台的边界轻轻收起来",
        structured_payload={"verbatim_lines": ["不做猎物，做牧羊犬", "把舞台的边界轻轻收起来"]},
        callout_dock="top",
    )
    import re

    quote_html = compose_cue_html(
        quote_cue, poetic_art, footage_profile=burned_profile, clean_clip=clean_clip, language="zh"
    )
    quote_visible_txt = re.sub(
        r"<[^>]+>",
        " ",
        re.sub(r"<script[\s\S]*?</script>", "", quote_html.split("<body>")[-1], flags=re.IGNORECASE),
    )
    for banned_ppt in ("01", "02", "STAGE", "KEY FINDING", "核心机制", "对照基准", "传导节点"):
        assert banned_ppt not in quote_visible_txt, f"Unexpected PPT token {banned_ppt!r} in poetic_quote visible text!"
    q_hp = tmp_path / "poetic_quote.html"
    q_hp.write_text(quote_html, encoding="utf-8")
    q_gate = evaluate_cue_gate(
        RenderedCueArtifact(
            cue_id=quote_cue.cue_id,
            stage_mode="in_frame_kinetic",
            start=quote_cue.start,
            end=quote_cue.end,
            html_code=quote_html,
            html_path=str(q_hp),
            frames_dir_or_mov="",
            canvas_width=1080,
            canvas_height=1920,
        ),
        cue=quote_cue,
        clean_clip=clean_clip,
        footage_profile=burned_profile,
        art_direction=poetic_art,
        language="zh",
    )
    assert q_gate.hard_violations == [], f"poetic_quote gate violations: {q_gate.hard_violations}"
    assert q_gate.approved is True

    # 2b. Pre-crop vertical y-scaling regression (`safe_top_frac = 0.8378`):
    # When unscaled chin_y=0.563 (1081px) scales to 0.563 / 0.8378 * 1920 = 1290px under burned-sub pre-crop,
    # bottom dock would land right on the speaker's mouth/chin; poetic_quote (even with callout_dock="auto" or "bottom")
    # must dock cleanly in upper negative space (top <= 84, bottom <= 236 < crown 240px) preserving both verbatim lines!
    anpu_precrop_profile = burned_profile.model_copy(
        update={
            "burned_subtitle_band": (0.8558, 0.9462),
            "face_tracks": [
                FaceTrackSample(t=round(26.6 + i * 0.2, 2), bbox=(0.36, 0.16, 0.26, 0.40), crown_y=0.125 if i == 3 else 0.165, chin_y=0.563, area_ratio=0.104)
                for i in range(21)
            ],
        }
    )
    for dock_in in ("auto", "bottom"):
        anpu_q_cue = quote_cue.model_copy(update={"start": 26.67, "end": 30.62, "callout_dock": dock_in})
        anpu_q_html = compose_cue_html(anpu_q_cue, poetic_art, footage_profile=anpu_precrop_profile, language="zh")
        assert "不做猎物，做牧羊犬" in anpu_q_html and "把舞台的边界轻轻收起来" in anpu_q_html
        m_top = re.search(r"\.ac-kinetic-lockup\s*\{[^}]*top:\s*(\d+)px;\s*width:\s*\d+px;\s*height:\s*(\d+)px;", anpu_q_html)
        assert m_top is not None
        q_top_px, q_h_px = int(m_top.group(1)), int(m_top.group(2))
        assert q_top_px <= 96 and (q_top_px + q_h_px) <= 238, (
            f"Expected upper negative-space dock (bottom <= 238px above crown 240px) for dock={dock_in!r}, got top={q_top_px}, h={q_h_px}"
        )

    tide_cue = CognitiveCue(
        cue_id="anpu_tide_vo",
        start=0.0,
        end=3.8,
        archetype="poetic_metaphor",
        stage_mode="full_canvas_vo",
        headline="潮来潮往，往复其实是恒常的",
        thesis_delta_i="潮水往复中的恒常性",
        structured_payload={"metaphor_motif": "tidal_waves", "verbatim_quote": "潮来潮往，往复其实是恒常的"},
    )
    tide_html = compose_cue_html(tide_cue, poetic_art, language="zh")
    assert len(re.findall(r'id="ac-wave-\d+"', tide_html)) == 9, "Expected 9 layered copperplate harmonic horizon wave curves"
    assert "「潮来潮往，往复其实是恒常的」" in tide_html
    tide_visible_txt = re.sub(
        r"<[^>]+>",
        " ",
        re.sub(r"<script[\s\S]*?</script>", "", tide_html.split("<body>")[-1], flags=re.IGNORECASE),
    )
    for banned_ppt in ("01", "02", "STAGE", "KEY FINDING", "核心机制", "对照基准", "传导节点", "核心结论"):
        assert banned_ppt not in tide_visible_txt, f"Unexpected PPT token {banned_ppt!r} in poetic_metaphor visible text!"
    t_hp = tmp_path / "poetic_metaphor.html"
    t_hp.write_text(tide_html, encoding="utf-8")
    t_gate = evaluate_cue_gate(
        RenderedCueArtifact(
            cue_id=tide_cue.cue_id,
            stage_mode="full_canvas_vo",
            start=tide_cue.start,
            end=tide_cue.end,
            html_code=tide_html,
            html_path=str(t_hp),
            frames_dir_or_mov="",
            canvas_width=1080,
            canvas_height=1920,
        ),
        cue=tide_cue,
        art_direction=poetic_art,
        language="zh",
    )
    assert t_gate.hard_violations == [], f"poetic_metaphor gate violations: {t_gate.hard_violations}"
    assert t_gate.approved is True

    # 3. Render composite film with burned_profile and verify 0 chopped native bottom subtitle glyphs on BOTH crop & fit shots!
    q_rendered = render_cue_artifact(
        quote_cue, poetic_art, tmp_path / "rq", html_code=quote_html, footage_profile=burned_profile, clean_clip=clean_clip, fps=30
    )
    out_clean_mp4 = tmp_path / "hardsub_cleaned_out.mp4"
    composite_viewer_first_film(
        clean_clip,
        burned_profile,
        [q_rendered],
        out_clean_mp4,
        art_direction=poetic_art,
        work_dir=tmp_path / "comp_w",
        enable_sfx=False,
        burn_captions=True,
        fps=30,
    )
    f_crop = _extract_exact_frame_rgb(out_clean_mp4, 15)  # t=0.50s (crop shot)
    f_fit_shot = _extract_exact_frame_rgb(out_clean_mp4, 48)  # t=1.60s (fit shot)

    # Bottom zone y=1620..1910 on crop shot AND fit window bottom on fit shot have 0 residual #FFFFFF burned bar!
    assert float(f_crop[1620:1910, :, :].max()) < 130.0, "Residual chopped 16:9 burned subtitle leaked into crop bottom zone!"
    assert float(f_fit_shot[1120:1360, 150:930, :].max()) < 130.0, "Residual 16:9 burned subtitle leaked into fit wide shot!"
    # Off-center golden speaker (center_x=0.25) remains centered at portrait x=540 (0.0px horizontal shift after height pre-crop!)
    center_face = f_crop[420:760, 420:660]
    assert float(center_face[..., 0].mean()) > 190.0 and float(center_face[..., 1].mean()) > 140.0, (
        "Speaker face shifted horizontally after burned-subtitle height pre-crop!"
    )
