"""Comprehensive unit & integration tests for AutoMotion v8 Stage 5 Gate, Evolution Loops, and Pipeline."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CaptionCue,
    CleanClipBundle,
    CognitiveCue,
    CognitivePlan,
    FaceTrackSample,
    FootageProfile,
    RenderedCueArtifact,
)
from backend.services.studio.automotion.evolution import (
    ExemplarBank,
    RuleImmunizer,
    apply_deterministic_html_patch,
    audit_timeline_bundle,
)
from backend.services.studio.automotion.pipeline import AutoMotionV8Engine
from backend.services.studio.automotion.stage5_gate import (
    evaluate_cue_gate,
    run_tier1_constitutional_gate,
    run_tier2_dom_geometry_gate,
    run_tier3_viewer_vlm_critic,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@pytest.fixture(autouse=True)
def _isolated_autoclip_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "isolated_autoclip_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(data_dir))
    return data_dir


def _sample_art_spec(*, light: bool = False) -> ArtDirectionSpec:
    if light:
        return ArtDirectionSpec(
            design_system_name="NYT Warm Archival Sheet",
            mood_rationale="Warm archival cotton paper tuned to tungsten interview lighting.",
            surface_bg_hex="#F3EFE6",
            surface_secondary_hex="#E8E2D5",
            ink_primary_hex="#1C1917",
            ink_muted_hex="#6B635B",
            accent_hex="#C84B31",
            ocean_or_grid_hex="#DCE7EB",
            is_light_surface=True,
            texture_kind="archival_cotton_paper",
            primary_font_family="'ACEdSerif', 'Songti SC', serif",
            data_font_family="'ACDin', 'SF Mono', monospace",
            serif_accent_family="'ACGeorgia', 'Georgia', serif",
            layout_grammar="archival_cartography",
            enter_ms=280,
        )
    return ArtDirectionSpec(
        design_system_name="Vox Warm Obsidian Specimen",
        mood_rationale="Warm obsidian darkroom surface harmonized with tungsten studio key light.",
        surface_bg_hex="#171513",
        surface_secondary_hex="#231F1C",
        ink_primary_hex="#F4EFE6",
        ink_muted_hex="#A69D90",
        accent_hex="#E05A3A",
        ocean_or_grid_hex="#2D2824",
        is_light_surface=False,
        texture_kind="35mm_film_grain",
        primary_font_family="'ACEdSerif', 'Songti SC', serif",
        data_font_family="'ACDin', 'SF Mono', monospace",
        serif_accent_family="'ACGeorgia', 'Georgia', serif",
        layout_grammar="architectural_data_journalism",
        enter_ms=240,
    )


def _sample_footage_profile(*, temp: str = "warm_tungsten") -> FootageProfile:
    return FootageProfile(
        width=1920,
        height=1080,
        duration_sec=12.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.46, 0.045, 62.0),
        color_temperature=temp,  # type: ignore[arg-type]
        noise_and_texture="clean_digital",
        face_tracks=[
            FaceTrackSample(
                t=round(i * 0.5, 2),
                bbox=(0.38, 0.22, 0.24, 0.30),
                crown_y=0.22,
                chin_y=0.52,
                area_ratio=0.072,
            )
            for i in range(25)
        ],
    )


def _valid_editorial_html(
    *,
    headline: str = "直接顶穿人类物理基准上限",
    bg_hex: str = "#171513",
    ink_hex: str = "#F4EFE6",
    accent_hex: str = "#E05A3A",
    headline_px: int = 48,
    body_px: int = 22,
    extra_head: str = "",
    extra_body: str = "",
    extra_js: str = "",
) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
{extra_head}
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: transparent; }}
  .sheet {{
    position: fixed; left: 36px; top: 84px; width: 1008px; height: 970px;
    padding: 36px 40px; background-color: {bg_hex}; color: {ink_hex};
    border-top: 2px solid {accent_hex}; border-bottom: 1px solid rgba(244,239,230,0.22);
    display: flex; flex-direction: column; justify-content: space-between;
  }}
  h1.headline {{ font-family: 'ACEdSerif', 'Songti SC', serif; font-size: {headline_px}px; font-weight: 900; color: {ink_hex}; }}
  .stat {{ font-family: 'ACDin', 'SF Mono', monospace; font-size: 64px; font-variant-numeric: tabular-nums; color: {accent_hex}; }}
  .note {{ font-family: 'ACNoto', sans-serif; font-size: {body_px}px; color: {ink_hex}; }}
</style></head>
<body>
  <div class="sheet" id="sheet">
    <div>
      <h1 class="headline">{headline}</h1>
      <div class="stat">83.5%</div>
    </div>
    <svg width="920" height="420" viewBox="0 0 920 420">
      <line x1="20" y1="360" x2="900" y2="360" stroke="{ink_hex}" stroke-opacity="0.35" stroke-width="1.5"/>
      <rect x="80" y="140" width="160" height="220" fill="{accent_hex}"/>
      <text x="160" y="118" text-anchor="middle" fill="{ink_hex}" style="font-family:'ACDin',monospace;font-size:26px;">83.5%</text>
    </svg>
    <div class="note">数据来源：抽象推理上限对比标本</div>
    {extra_body}
  </div>
  <script>
    window.__AC_SEEK__ = function(t) {{
      var el = document.getElementById('sheet');
      if (el) {{ el.style.opacity = '1'; }}
      {extra_js}
    }};
  </script>
</body></html>"""


def _make_synthetic_video(path: Path, *, duration_sec: float = 8.0, width: int = 1280, height: int = 720) -> Path:
    """Create a deterministic warm-toned synthetic 16:9 clip with clean sine speech envelope."""
    fade_out_st = max(0.2, duration_sec - 0.16)
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=#3B2D23:s={width}x{height}:r=30:d={duration_sec:.2f}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=240:sample_rate=16000:duration={duration_sec:.2f}",
            "-af",
            f"volume=0.08,afade=t=in:st=0:d=0.04,afade=t=out:st={fade_out_st:.2f}:d=0.14",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    return path


# ==============================================================================
# 1. Tier-1 Static Constitutional Gate (<50ms)
# ==============================================================================
def test_tier1_rejects_all_anti_slop_and_security_violations() -> None:
    clean_html = _valid_editorial_html()
    t0 = time.perf_counter()
    clean_res = run_tier1_constitutional_gate(clean_html, language="zh")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert clean_res == []
    assert elapsed_ms < 50.0

    # External URL + @import
    v_ext = run_tier1_constitutional_gate(
        _valid_editorial_html(extra_head='<style>@import "https://evil.example/a.css";</style>'),
        language="zh",
    )
    assert any(v.code == "TIER1_EXTERNAL_URL" for v in v_ext)

    # Non-deterministic JS
    v_js = run_tier1_constitutional_gate(
        _valid_editorial_html(extra_js="var x = Math.random() + Date.now() + performance.now();"),
        language="zh",
    )
    assert any(v.code == "TIER1_NONDETERMINISTIC_JS" for v in v_js)

    # <feTurbulence>
    v_turb = run_tier1_constitutional_gate(
        _valid_editorial_html(extra_body='<svg><filter id="f"><feTurbulence baseFrequency="0.8"/></filter></svg>'),
        language="zh",
    )
    assert any(v.code == "TIER1_FETURBULENCE" for v in v_turb)

    # Unicode Emoji
    v_emoji = run_tier1_constitutional_gate(
        _valid_editorial_html(headline="核心推理算力突破 🔥💡"),
        language="zh",
    )
    assert any(v.code == "TIER1_UNICODE_EMOJI" for v in v_emoji)

    # Banned AI SaaS palette (#11161f + #38bdf8)
    v_saas = run_tier1_constitutional_gate(
        _valid_editorial_html(bg_hex="#11161f", accent_hex="#38bdf8"),
        language="zh",
    )
    assert any(v.code == "TIER1_BANNED_SAAS_PALETTE" for v in v_saas)

    # Fake decorative labels (FIG. 01, CLIPPING, SEQ., QUOTE) & .pip-zone
    v_fake = run_tier1_constitutional_gate(
        _valid_editorial_html(extra_body='<div class="meta">FIG. 01</div><div class="pip-zone"></div>'),
        language="zh",
    )
    codes = {v.code for v in v_fake}
    assert "TIER1_FAKE_DECORATIVE_LABEL" in codes
    assert "TIER1_PIP_PLACEHOLDER" in codes

    # Spoken-language mismatch (<55% CJK in primary heading on ZH clip)
    v_lang = run_tier1_constitutional_gate(
        _valid_editorial_html(headline="AI Reasoning Benchmark Frontier Analysis"),
        language="zh",
    )
    assert any(v.code == "TIER1_LANGUAGE_MISMATCH" for v in v_lang)


# ==============================================================================
# 2. Tier-2 4-Phase Real Chromium DOM/SVG & Pixel Geometry Gate
# ==============================================================================
def test_tier2_detects_clipping_viewbox_overlap_halo_font_contrast_and_face_iou() -> None:
    profile = _sample_footage_profile()
    art_spec = _sample_art_spec()

    # A. SVG viewBox aspect mismatch + right-edge text clipping + unhaloed path crossing + tiny font + low contrast
    defective_svg = """
    <svg id="bad-map" width="600" height="300" viewBox="0 0 300 300">
      <path d="M 10 150 L 590 150" stroke="#E05A3A" stroke-width="3" fill="none"/>
      <text id="unhaloed-lbl" x="240" y="156" fill="#F4EFE6" style="font-size:24px;">跨线无字晕标签</text>
      <text id="clipped-lbl" x="560" y="90" fill="#F4EFE6" style="font-size:26px;">右侧越界长城市标签芝加哥</text>
      <text id="ov-a" x="60" y="70" fill="#F4EFE6" style="font-size:26px;">重叠文字甲</text>
      <text id="ov-b" x="72" y="72" fill="#F4EFE6" style="font-size:26px;">重叠文字乙</text>
    </svg>
    <div id="tiny-tick" style="font-size:12px;color:#F4EFE6;">微型违规字号</div>
    <div id="low-contrast-note" style="font-size:22px;color:#26221E;">低对比度暗字</div>
    """
    bad_art = RenderedCueArtifact(
        cue_id="cue_bad_geo",
        stage_mode="split_stage",
        start=4.0,
        end=10.0,
        html_code=_valid_editorial_html(headline="测试几何门禁全面拦截", headline_px=32, extra_body=defective_svg),
        html_path="/tmp/bad_geo.html",
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    violations, _ = run_tier2_dom_geometry_gate(
        bad_art,
        footage_profile=profile,
        art_direction=art_spec,
    )
    v_codes = {v.code for v in violations}
    assert "TIER2_SVG_VIEWBOX_MISMATCH" in v_codes
    assert "TIER2_CANVAS_CLIPPING" in v_codes
    assert "TIER2_TEXT_OVERLAP" in v_codes
    assert "TIER2_UNHALOED_LINE_CROSSING" in v_codes
    assert "TIER2_FONT_SIZE_FLOOR" in v_codes
    assert "TIER2_PIXEL_CONTRAST_LOW" in v_codes

    # Verify proper >=5px paint-order: stroke fill halo clears line-crossing check
    halo_svg = """
    <svg id="good-map" width="600" height="300" viewBox="0 0 600 300">
      <path d="M 10 150 L 590 150" stroke="#E05A3A" stroke-width="3" fill="none"/>
      <text id="haloed-lbl" x="240" y="156" fill="#F4EFE6"
            style="font-size:24px; paint-order: stroke fill; stroke: #171513; stroke-width: 7px;">带保护字晕标签</text>
    </svg>
    """
    good_art = RenderedCueArtifact(
        cue_id="cue_good_halo",
        stage_mode="split_stage",
        start=4.0,
        end=10.0,
        html_code=_valid_editorial_html(extra_body=halo_svg),
        html_path="/tmp/good_halo.html",
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    good_violations, _ = run_tier2_dom_geometry_gate(
        good_art,
        footage_profile=profile,
        art_direction=art_spec,
    )
    assert good_violations == []

    # B. Face IoU collision & Subtitle safety zone collision on in_frame_callout
    # Speaker face in 1080x1920 spans crown_y=0.22*1920=422px to chin_y=0.52*1920=998px.
    callout_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      html, body { margin:0; width:1080px; height:1920px; background:transparent; }
      #callout { position:fixed; left:120px; top:520px; width:840px; height:1090px; background:#171513; padding:28px; }
      h1.headline { font-size:38px; color:#F4EFE6; font-family:'ACEdSerif',serif; }
    </style></head><body>
      <div id="callout"><h1 class="headline">遮挡人脸并压过字幕安全线</h1></div>
      <script>window.__AC_SEEK__ = function(t) {};</script>
    </body></html>"""
    colliding_callout = RenderedCueArtifact(
        cue_id="cue_face_sub_collide",
        stage_mode="in_frame_callout",
        start=3.0,
        end=7.0,
        html_code=callout_html,
        html_path="/tmp/collide.html",
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
        callout_rect_1080x1920=(120, 520, 840, 1090),
    )
    c_violations, _ = run_tier2_dom_geometry_gate(
        colliding_callout,
        footage_profile=profile,
        art_direction=art_spec,
    )
    c_codes = {v.code for v in c_violations}
    assert "TIER2_FACE_COLLISION" in c_codes
    assert "TIER2_SUBTITLE_COLLISION" in c_codes


# ==============================================================================
# 3. Tier-3 Viewer Composite Critic & Inner-Loop 2-Round Repair -> Clean Drop
# ==============================================================================
def test_tier3_critic_and_inner_loop_surgical_repair_and_clean_drop(tmp_path: Path) -> None:
    profile = _sample_footage_profile(temp="warm_tungsten")
    art_spec = _sample_art_spec()

    # Cold blue navy background clashes with warm_tungsten footage in Tier-3 aesthetic critic
    clashing_art = RenderedCueArtifact(
        cue_id="cue_cold_clash",
        stage_mode="split_stage",
        start=3.0,
        end=8.0,
        html_code=_valid_editorial_html(bg_hex="#0B1938"),
        html_path=str(tmp_path / "clash.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    strip_file = tmp_path / "viewer_4frame_strip.png"
    scores, total, out_strip = run_tier3_viewer_vlm_critic(
        clashing_art,
        footage_profile=profile,
        art_direction=art_spec,
        strip_output_path=strip_file,
    )
    assert out_strip.is_file()
    assert scores["footage_art_harmony"] < 7.5

    diag_clash = evaluate_cue_gate(
        clashing_art,
        footage_profile=profile,
        art_direction=art_spec,
        round_index=0,
    )
    assert not diag_clash.approved
    assert any("FOOTAGE_ART_HARMONY" in v.code for v in diag_clash.hard_violations)

    # Surgical repair of multi-defect HTML (SaaS cyan/dark + fake FIG. 01 + emoji) within 1 patch round
    slop_html = _valid_editorial_html(
        headline="推理基准对比 🔥",
        bg_hex="#11161f",
        accent_hex="#38bdf8",
        extra_body='<div class="note">FIG. 01</div>',
    )
    slop_art = RenderedCueArtifact(
        cue_id="cue_slop_repair",
        stage_mode="split_stage",
        start=3.0,
        end=8.0,
        html_code=slop_html,
        html_path=str(tmp_path / "slop.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    patch0 = evaluate_cue_gate(slop_art, footage_profile=profile, art_direction=art_spec, round_index=0)
    assert not patch0.approved
    assert "SURGICAL_PATCH" in patch0.surgical_directive

    repaired_html = apply_deterministic_html_patch(
        slop_html,
        patch0,
        art_direction=art_spec,
        stage_mode="split_stage",
    )
    repaired_art = slop_art.model_copy(update={"html_code": repaired_html})
    patch1 = evaluate_cue_gate(repaired_art, footage_profile=profile, art_direction=art_spec, round_index=1)
    assert patch1.approved
    assert patch1.total_score >= 8.5

    # Round 2 failure triggers Clean Drop Policy (approved=False, CLEAN_DROP directive)
    unfixable_patch = evaluate_cue_gate(slop_art, footage_profile=profile, art_direction=art_spec, round_index=2)
    assert not unfixable_patch.approved
    assert unfixable_patch.surgical_directive.startswith("CLEAN_DROP:")


# ==============================================================================
# 4. Middle-Loop 3-Strikes Auto-Immunization, ExemplarBank & Outer-Loop Signals
# ==============================================================================
def test_middle_loop_three_strikes_immunization_and_exemplar_bank(tmp_path: Path) -> None:
    db_file = tmp_path / "memory" / "automotion_memory.sqlite"
    bank = ExemplarBank(db_path=db_file)
    immunizer = RuleImmunizer(db_path=db_file)

    # Bootstrap seeds all 5 distinct editorial recipes
    assert bank.count() >= 5
    warm_geo = bank.retrieve_inspirations(
        domain="humanities",
        archetype="spatial_cartography",
        color_temperature="warm_tungsten",
        stage_mode="split_stage",
        top_k=2,
    )
    assert warm_geo[0]["recipe_name"] == "NYT Warm Archival Cartography"

    cool_med = bank.retrieve_inspirations(
        domain="medical_engineering",
        archetype="structural_flow",
        color_temperature="cool_daylight",
        stage_mode="split_stage",
        top_k=2,
    )
    assert cool_med[0]["recipe_name"] == "Swiss Alabaster Medical/Engineering Schematic"

    # ExemplarBank rejects <9.2 or repaired cues, accepts >=9.2 0-repair cues & anonymizes rationale
    art = _sample_art_spec(light=True).model_copy(
        update={"mood_rationale": 'Tailored for "张教授" 83.5% quote at /Users/private/clip.mp4'}
    )
    assert bank.ingest(art_direction=art, total_score=8.9, repair_rounds=0, domain="humanities") is None
    assert bank.ingest(art_direction=art, total_score=9.5, repair_rounds=1, domain="humanities") is None

    ex_id = bank.ingest(
        art_direction=art,
        total_score=9.45,
        repair_rounds=0,
        domain="humanities",
        archetype="spatial_cartography",
        color_temperature="warm_tungsten",
        stage_mode="split_stage",
        zero_touch_export=True,
    )
    assert ex_id is not None
    stored = next(item for item in bank.list_exemplars() if item["exemplar_id"] == ex_id)
    assert "张教授" not in stored["art_direction"]["mood_rationale"]
    assert "/Users/private" not in stored["art_direction"]["mood_rationale"]

    # 3-Strikes Auto-Immunization: 2 strikes -> not promoted; 3rd strike -> active Tier-1 rule!
    sig = "CUSTOM_SLOP_BADGE::TOKEN::data-ai-slop-pill"
    html_with_recurring_bug = _valid_editorial_html(
        extra_body='<div data-ai-slop-pill="true" class="note">重复踩坑组件</div>'
    )
    assert run_tier1_constitutional_gate(html_with_recurring_bug, language="zh", rule_immunizer=immunizer) == []

    s1 = immunizer.record(violation_code="SLOP_PILL_ATTR", pattern_signature=sig, cue_id="c1")
    s2 = immunizer.record(violation_code="SLOP_PILL_ATTR", pattern_signature=sig, cue_id="c2")
    assert not s1["promoted"] and s1["hit_count"] == 1
    assert not s2["promoted"] and s2["hit_count"] == 2
    assert immunizer.get_active_rules(tier="tier1_ast") == []

    s3 = immunizer.record(violation_code="SLOP_PILL_ATTR", pattern_signature=sig, cue_id="c3")
    assert s3["promoted"] and s3["hit_count"] == 3
    assert len(immunizer.get_active_rules(tier="tier1_ast")) == 1

    # 4th clip is immediately blocked in Tier-1 (<50ms) by the auto-promoted rule!
    v_imm = run_tier1_constitutional_gate(
        html_with_recurring_bug,
        language="zh",
        rule_immunizer=immunizer,
    )
    assert any(v.code == "IMMUNIZED_SLOP_PILL_ATTR" for v in v_imm)

    # Outer-loop product signals update cognitive thresholds & exemplar weights
    th_before = immunizer.get_adaptive_thresholds(domain="ai_tech", archetype="benchmark_contrast")
    immunizer.record_product_signal(
        "card_toggle_off",
        exemplar_id="seed_vox_bloomberg_dark_live_specimen",
        domain="ai_tech",
        archetype="benchmark_contrast",
    )
    th_after = immunizer.get_adaptive_thresholds(domain="ai_tech", archetype="benchmark_contrast")
    assert th_after["delta_i_min_confidence"] > th_before["delta_i_min_confidence"]

    immunizer.record_product_signal(
        "style_reroll",
        rejected_exemplar_id="seed_vox_bloomberg_dark_live_specimen",
        kept_exemplar_id=ex_id,
        domain="humanities",
        color_temperature="warm_tungsten",
    )
    immunizer.record_product_signal(
        "inline_text_edit",
        domain="ai_tech",
        archetype="benchmark_contrast",
        edited_before="这是一个非常冗长的原始主标题需要精简",
        edited_after="精简主标题",
    )
    th_edit = immunizer.get_adaptive_thresholds(domain="ai_tech", archetype="benchmark_contrast")
    assert th_edit["headline_char_budget_delta"] < 0


# ==============================================================================
# 5. Full AutoMotionV8Engine Orchestration (Zero-Card Fast Path & Repair/Drop)
# ==============================================================================
def test_automotion_v8_engine_zero_card_and_repair_clean_drop_e2e(tmp_path: Path) -> None:
    raw_mp4 = _make_synthetic_video(tmp_path / "raw_16_9.mp4", duration_sec=8.0)

    # Case A: Delta-I == 0 pure opinion chat -> fast clean portrait output (0 cards, art_direction=None)
    chat_srt = tmp_path / "chat.srt"
    chat_srt.write_text(
        "1\n00:00:00,300 --> 00:00:03,600\n我觉得人生最重要的就是保持耐心与热爱\n\n"
        "2\n00:00:03,700 --> 00:00:07,500\n每天开心一点比什么都强\n",
        encoding="utf-8",
    )
    engine_zero = AutoMotionV8Engine(
        db_path=tmp_path / "mem_zero.sqlite",
        capability_tier="balanced",
        fps=15,
        stage2_fn=lambda clip, prof, **_kw: CognitivePlan(
            clip_summary="Pure conversational opinion",
            language=clip.language,
            cues=[],
        ),
    )
    res_zero = engine_zero.run(
        video_path=raw_mp4,
        srt_path=chat_srt,
        output_mp4_path=tmp_path / "out_zero_card.mp4",
        work_dir=tmp_path / "work_zero",
    )
    assert res_zero.art_direction is None
    assert res_zero.approved_artifacts == []
    assert res_zero.dropped_cue_ids == []
    assert Path(res_zero.output_mp4_path).is_file()
    assert Path(res_zero.timeline_sheet_path).is_file()

    # Case B: 2 cues — cue_healable fails Round 0 with AI SaaS #38bdf8 & heals on Round 1;
    # cue_unfixable always emits English heading on ZH clip across all rounds -> Clean Dropped!
    bench_clip = CleanClipBundle(
        source_video_path=str(raw_mp4),
        clean_video_path=str(raw_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=8.0,
        language="zh",
        srt_path=str(chat_srt),
        captions=[
            CaptionCue(index=1, start=0.2, end=3.8, text="三个大模型都卡在 83.5% 的天花板"),
            CaptionCue(index=2, start=3.9, end=7.7, text="剩下 16.5% 题目本身存在语义歧义"),
        ],
    )

    def _controlled_composer(cue: CognitiveCue, art_direction: ArtDirectionSpec | None, **kw: object) -> str:
        patch = kw.get("diagnostic_patch")
        if cue.cue_id == "cue_unfixable":
            return _valid_editorial_html(headline="Pure English Unfixable Headline Forever")
        if cue.cue_id == "cue_healable" and patch is None:
            # Round 0 defect: banned cyan accent #38bdf8 + fake label FIG. 01
            return _valid_editorial_html(
                headline="直接顶穿基准上限",
                accent_hex="#38bdf8",
                extra_body='<div class="note">FIG. 01</div>',
            )
        # Round 1 surgical repair or clean first-try cue
        return _valid_editorial_html(
            headline=cue.headline,
            bg_hex=art_direction.surface_bg_hex if art_direction else "#171513",
            ink_hex=art_direction.ink_primary_hex if art_direction else "#F4EFE6",
            accent_hex=art_direction.accent_hex if art_direction else "#E05A3A",
        )

    mem_db = tmp_path / "mem_e2e.sqlite"
    engine_full = AutoMotionV8Engine(
        db_path=mem_db,
        capability_tier="flagship",
        fps=15,
        stage2_fn=lambda clip, prof, **_kw: CognitivePlan(
            clip_summary="大模型推理基准测试对比",
            language="zh",
            cues=[
                CognitiveCue(
                    cue_id="cue_zero_repair_gem",
                    start=2.5,
                    end=4.2,
                    archetype="benchmark_contrast",
                    stage_mode="split_stage",
                    headline="直接顶穿人类物理上限",
                    thesis_delta_i="83.5% 歧义红线对比",
                    structured_payload={"ceiling": 83.5},
                ),
                CognitiveCue(
                    cue_id="cue_healable",
                    start=4.4,
                    end=6.0,
                    archetype="mechanism_specimen",
                    stage_mode="split_stage",
                    headline="少样本规则现场推演",
                    thesis_delta_i="排除题库死记硬背",
                    structured_payload={"grid": "3x3"},
                ),
                CognitiveCue(
                    cue_id="cue_unfixable",
                    start=6.2,
                    end=7.6,
                    archetype="scale_shift",
                    stage_mode="in_frame_callout",
                    headline="算力成本坍塌",
                    thesis_delta_i="千倍降幅",
                ),
            ],
        ),
        compose_html_fn=_controlled_composer,
    )

    out_mp4 = tmp_path / "out_full_v8.mp4"
    res_full = engine_full.run(
        clean_clip=bench_clip,
        output_mp4_path=out_mp4,
        work_dir=tmp_path / "work_full",
        title="ARC-AGI 基准拆解",
        zero_touch_export=True,
    )

    assert res_full.art_direction is not None
    approved_ids = [a.cue_id for a in res_full.approved_artifacts]
    assert approved_ids == ["cue_zero_repair_gem", "cue_healable"]
    assert res_full.dropped_cue_ids == ["cue_unfixable"]
    assert Path(res_full.output_mp4_path).is_file()
    assert Path(res_full.timeline_sheet_path).is_file()

    # Verify outer-loop 12-frame audit confirms 1080x1920, 0 split numbers, and 0 pure black letterbox bars
    audit = audit_timeline_bundle(
        res_full.output_mp4_path,
        clean_clip=res_full.clean_clip,
        approved_artifacts=res_full.approved_artifacts,
        art_direction=res_full.art_direction,
    )
    assert audit["probe"]["width"] == 1080
    assert audit["probe"]["height"] == 1920
    assert audit["srt_audit"]["split_number_breaks"] == 0
    assert audit["pure_black_letterbox_frames"] == 0

    # Verify EvolutionDaemon distilled the >=9.2 zero-repair exemplar into SQLite memory
    assert engine_full.exemplar_bank.count() >= 6


# ==============================================================================
# 6. Tier-2 Dynamic Rule Promotion & Raw Benchmark SRT/Waveform Audit
# ==============================================================================
def test_tier2_dynamic_immunized_rule_and_raw_benchmark_audits(tmp_path: Path) -> None:
    from backend.services.studio.automotion.evolution import (
        audit_srt_captions,
        check_head_tail_waveform,
        render_12frame_timeline_sheet,
    )

    db_file = tmp_path / "tier2_imm.sqlite"
    immunizer = RuleImmunizer(db_path=db_file)

    # Promote a Tier-2 minimum font size rule via 3 strikes
    for idx in range(3):
        res = immunizer.record(
            violation_code="TIGHT_TICK_FONT",
            pattern_signature="TIGHT_TICK_FONT::MIN_24PX",
            cue_id=f"c_{idx}",
            target_tier="tier2_dom",
            selector=".note",
            check_payload={"min_font_px": 24.0},
        )
    assert res["promoted"] is True

    art_22px = RenderedCueArtifact(
        cue_id="cue_22px",
        stage_mode="split_stage",
        start=2.5,
        end=6.5,
        html_code=_valid_editorial_html(body_px=22),
        html_path=str(tmp_path / "c22.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    t2_v, _ = run_tier2_dom_geometry_gate(art_22px, rule_immunizer=immunizer)
    assert any(v.code == "IMMUNIZED_TIGHT_TICK_FONT" for v in t2_v)

    # SRT atomic number split detector
    broken_caps = [
        CaptionCue(index=1, start=0.0, end=2.0, text="准确率卡在 8"),
        CaptionCue(index=2, start=2.0, end=4.0, text="3.5% 的上限"),
    ]
    srt_bad = audit_srt_captions(broken_caps, duration_sec=4.0)
    assert srt_bad["split_number_breaks"] == 1

    clean_caps = [
        CaptionCue(index=1, start=0.0, end=2.0, text="准确率卡在 83.5%"),
        CaptionCue(index=2, start=2.0, end=4.0, text="这正是语义歧义上限"),
    ]
    srt_ok = audit_srt_captions(clean_caps, duration_sec=4.0)
    assert srt_ok["split_number_breaks"] == 0

    # Waveform & 12-frame viewer contact-sheet audit on a synthetic portrait MP4
    portrait_mp4 = _make_synthetic_video(tmp_path / "portrait_9_16.mp4", duration_sec=5.0, width=1080, height=1920)
    wf = check_head_tail_waveform(portrait_mp4)
    assert wf["has_audio"] is True
    assert wf["head_clean"] is True
    assert wf["tail_clean"] is True

    sheet_jpg = render_12frame_timeline_sheet(
        portrait_mp4,
        tmp_path / "sheet_12f.jpg",
        art_direction=_sample_art_spec(),
        clip_label="中文标题零豆腐块渲染核验",
    )
    assert Path(sheet_jpg).is_file()

    # Regression guard: bundled NotoSansSC TrueType font resolves cleanly (no default bitmap tofu fallback)
    from PIL import ImageFont

    from backend.services.studio.automotion.evolution.raw_benchmark import _load_font
    from backend.services.studio.automotion.stage5_gate import _load_critic_font

    assert isinstance(_load_font(16), ImageFont.FreeTypeFont)
    assert isinstance(_load_critic_font(14), ImageFont.FreeTypeFont)


# ==============================================================================
# 7. Phase 2: Studio UX Options, 1-Click Style Reroll, Live Trace & NLE Bridge
# ==============================================================================
def test_phase2_studio_ux_options_reroll_live_trace_and_nle_bridge(tmp_path: Path) -> None:
    import json
    import sqlite3

    from backend.services.studio import nle_export
    from backend.services.studio.automotion.contracts import StudioAutoMotionOptions
    from backend.services.studio.automotion.studio_bridge import (
        build_nle_transparent_overlay_descriptor,
        inject_automotion_overlays_into_jianying_draft,
        options_from_studio_render_request,
        serialize_live_director_strip,
    )

    raw_mp4 = _make_synthetic_video(tmp_path / "ux_raw.mp4", duration_sec=6.0)
    srt_file = tmp_path / "ux.srt"
    srt_file.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\n算力推理成本在十年间下降了一千倍\n\n"
        "2\n00:00:02,900 --> 00:00:05,700\n彻底改变了基础模型的应用边界\n",
        encoding="utf-8",
    )

    # Verify Studio render_draft request option mapping (standalone vs brand_shell_fusion)
    fused_opts = options_from_studio_render_request(
        requested_template="street",
        brand_kit={"primary_color": "#C84B31"},
        safe_area="douyin",
    )
    assert fused_opts.mode == "brand_shell_fusion"
    assert fused_opts.brand_kit is not None
    assert fused_opts.brand_kit["safe_bottom_px"] == 1270
    assert fused_opts.brand_kit["primary_color"] == "#C84B31"

    stage_calls = {"s0": 0, "s1": 0, "s2": 0}

    def _counting_s0(**kw: object) -> CleanClipBundle:
        stage_calls["s0"] += 1
        return CleanClipBundle(
            source_video_path=str(raw_mp4),
            clean_video_path=str(raw_mp4),
            head_trim_sec=0.12,
            tail_trim_sec=0.08,
            duration_sec=6.0,
            language="zh",
            srt_path=str(srt_file),
            captions=[
                CaptionCue(index=1, start=0.2, end=2.8, text="算力推理成本在十年间下降了一千倍"),
                CaptionCue(index=2, start=2.9, end=5.7, text="彻底改变了基础模型的应用边界"),
            ],
        )

    def _counting_s1(clip: CleanClipBundle, **_kw: object) -> FootageProfile:
        stage_calls["s1"] += 1
        prof = _sample_footage_profile()
        return prof.model_copy(
            update={
                "width": 1280,
                "height": 720,
                "duration_sec": clip.duration_sec,
                "wide_graphic_zones": [(0.4, 1.4)],
            }
        )

    def _counting_s2(clip: CleanClipBundle, _prof: FootageProfile, **_kw: object) -> CognitivePlan:
        stage_calls["s2"] += 1
        return CognitivePlan(
            clip_summary="推理算力成本千倍坍塌对比",
            language=clip.language,
            cues=[
                CognitiveCue(
                    cue_id="cue_keep",
                    start=2.5,
                    end=4.2,
                    archetype="benchmark_contrast",
                    stage_mode="split_stage",
                    headline="原始主标题待用户精修",
                    thesis_delta_i="千倍成本坍塌对比",
                    structured_payload={"bars": [{"label": "2016", "value": 100}, {"label": "2026", "value": 12}]},
                ),
                CognitiveCue(
                    cue_id="cue_skip",
                    start=4.4,
                    end=5.6,
                    archetype="scale_shift",
                    stage_mode="in_frame_callout",
                    headline="用户主动关闭的第二张卡",
                    thesis_delta_i="次要补充",
                ),
            ],
        )

    mem_db = tmp_path / "phase2_mem.sqlite"
    engine = AutoMotionV8Engine(
        db_path=mem_db,
        fps=12,
        stage0_fn=_counting_s0,
        stage1_fn=_counting_s1,
        stage2_fn=_counting_s2,
    )

    opts = StudioAutoMotionOptions(
        mode="brand_shell_fusion",
        style_family_override="darkroom_journalism",
        brand_kit={"primary_color": "#C84B31", "safe_bottom_px": 1460},
        disabled_cue_ids=["cue_skip"],
        cue_headline_overrides={"cue_keep": "十年推理成本坍塌千倍"},
        capability_tier="balanced",
    )
    # Pass work_dir=None specifically to verify transparent_track_paths persist outside ephemeral temp dirs
    res1 = engine.run_clip(
        video_path=raw_mp4,
        options=opts,
        output_mp4_path=tmp_path / "phase2_initial.mp4",
        render_timeline_sheet=False,
    )
    assert stage_calls == {"s0": 1, "s1": 1, "s2": 1}
    assert [a.cue_id for a in res1.approved_artifacts] == ["cue_keep"]
    assert "十年推理成本坍塌千倍" in res1.approved_artifacts[0].html_code
    assert len(res1.transparent_track_paths) == 1
    assert Path(res1.transparent_track_paths[0]).is_file()

    trace_stages = [step.stage for step in res1.live_director_trace]
    assert "stage0_integrity" in trace_stages
    assert "stage1_profiler" in trace_stages
    assert "stage2_cognitive" in trace_stages
    assert "stage3_art_director" in trace_stages
    assert "stage5_gate" in trace_stages

    # 1-Click Style Reroll MUST skip Stage 0, Stage 1, and Stage 2 completely!
    res_reroll = engine.reroll_art_style(
        res1,
        "archival_paper",
        output_mp4_path=tmp_path / "phase2_rerolled.mp4",
        render_timeline_sheet=False,
    )
    assert stage_calls == {"s0": 1, "s1": 1, "s2": 1}
    assert res_reroll.art_direction is not None
    assert res1.art_direction is not None
    assert res_reroll.art_direction.surface_bg_hex != res1.art_direction.surface_bg_hex
    assert any(step.stage == "style_reroll" for step in res_reroll.live_director_trace)

    # Verify all 3 outer-loop UX signals (card_toggle_off, inline_text_edit, style_reroll) landed in SQLite
    with sqlite3.connect(str(mem_db)) as conn:
        logged_kinds = {
            row[0] for row in conn.execute("SELECT signal_kind FROM product_signals;").fetchall()
        }
    assert {"card_toggle_off", "inline_text_edit", "style_reroll"}.issubset(logged_kinds)

    # Verify Live Director Strip serializer & Jianying/CapCut NLE transparent alpha track injection
    strip_ui = serialize_live_director_strip(res_reroll)
    assert len(strip_ui["cards"]) == 1
    assert strip_ui["cards"][0]["headline"] == "十年推理成本坍塌千倍"

    desc = build_nle_transparent_overlay_descriptor(res_reroll, target_app="jianying")
    assert desc["overlay_count"] == 1
    assert desc["jianying_materials_videos"][0]["has_alpha"] is True

    ir = nle_export.NleTimelineIR(
        project_id="proj_v8",
        draft_id="draft_v8",
        revision=1,
        title="AutoMotion v8 NLE Alpha Test",
        source_path=raw_mp4,
        source_width=1280,
        source_height=720,
        source_duration=6.0,
        canvas_width=1080,
        canvas_height=1920,
        aspect="portrait",
        layout="fill",
        fps_spec=nle_export.resolve_frame_rate(30.0),
        original_audio=True,
        subtitles_enabled=True,
        scenes=(
            nle_export.NleSceneItem(
                index=0,
                scene_id="s1",
                label="main",
                source_start=0.0,
                source_end=6.0,
                clip_start=0.0,
                clip_end=6.0,
                crop_x=0.5,
                frame_mode="crop",
            ),
        ),
        cues=(nle_export.NleCueItem(index=1, clip_start=0.2, clip_end=2.8, text="算力推理成本下降千倍"),),
    )
    base_jy = nle_export.render_jianying_draft(ir, target_app="jianying")
    fused_jy = inject_automotion_overlays_into_jianying_draft(base_jy, res_reroll, target_app="jianying")
    parsed_draft = json.loads(fused_jy["draft_content.json"])
    assert len(parsed_draft["materials"]["videos"]) == 2
    assert any(t.get("name") == "AutoMotion v8 Editorial Alpha" for t in parsed_draft["tracks"])


# ==============================================================================
# 8. Phase 2: Wide-Graphic 16:9 Edge-Clip Audit (Sliced 9:16 vs Uncropped 16:9)
# ==============================================================================
def test_phase2_wide_graphic_edge_clip_audit_detects_sliced_vs_uncropped_16_9(tmp_path: Path) -> None:
    from backend.services.studio.automotion.evolution import audit_wide_graphic_zones

    # Synthesize a 16:9 source video with bright peripheral left & right banner blocks (x=30..230 & x=1050..1250)
    wide_src = tmp_path / "wide_banner_16_9.mp4"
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
                "color=c=#2A211B:s=1280x720:r=24:d=2.0,"
                "drawbox=x=30:y=520:w=210:h=110:color=#E05A3A@1.0:t=fill,"
                "drawbox=x=1040:y=520:w=210:h=110:color=#D99B43@1.0:t=fill"
            ),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(wide_src),
        ],
        check=True,
    )
    clip = CleanClipBundle(
        source_video_path=str(wide_src),
        clean_video_path=str(wide_src),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=2.0,
        language="en",
        srt_path="",
        captions=[],
    )
    prof = _sample_footage_profile().model_copy(
        update={"duration_sec": 2.0, "wide_graphic_zones": [(0.2, 1.8)]}
    )

    # Output A (Buggy): center 9:16 portrait crop slices off both left & right banner wings!
    sliced_mp4 = tmp_path / "sliced_9_16.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(wide_src),
            "-vf",
            "scale=-2:1920,crop=1080:1920:(iw-1080)/2:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(sliced_mp4),
        ],
        check=True,
    )
    bad_audit = audit_wide_graphic_zones(sliced_mp4, footage_profile=prof, clean_clip=clip)
    assert bad_audit["all_uncropped"] is False
    assert bad_audit["edge_clipped_zones"] == 1

    # Output B (Fixed): uncropped 1008x567 16:9 cinema window at (36, 640) over blurred ambient backdrop!
    safe_mp4 = tmp_path / "uncropped_cinema_9_16.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(wide_src),
            "-filter_complex",
            (
                "[0:v]split=2[bgsrc][fgsrc];"
                "[bgsrc]scale=-2:1920,crop=1080:1920:(iw-1080)/2:0,gblur=sigma=24,eq=brightness=-0.03[bg];"
                "[fgsrc]scale=1008:567[fg];"
                "[bg][fg]overlay=36:640[vout]"
            ),
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(safe_mp4),
        ],
        check=True,
    )
    good_audit = audit_wide_graphic_zones(safe_mp4, footage_profile=prof, clean_clip=clip)
    assert good_audit["all_uncropped"] is True
    assert good_audit["edge_clipped_zones"] == 0


# ==============================================================================
# 9. Phase 3: 5-Mode Stage Gates (canvas_corner_pip, full_canvas_vo, kinetic)
# ==============================================================================
def test_phase3_five_mode_stage_gates_pip_collision_vo_utilization_kinetic_and_badges(tmp_path: Path) -> None:
    from backend.services.studio.automotion.evolution.raw_benchmark import (
        summarize_stage_mode_distribution,
    )

    profile = _sample_footage_profile()
    art_spec = _sample_art_spec()

    def _full_poster_html(
        *,
        headline_px: int = 52,
        takeaway_left: int = 56,
        takeaway_top: int = 1236,
        takeaway_width: int = 640,
        chart_height: int = 720,
        include_baseline_rule_1372: bool = False,
    ) -> str:
        baseline_svg = (
            '<svg width="952" height="4" viewBox="0 0 952 4" style="position:fixed;left:64px;top:1370px;">'
            '<line x1="0" y1="2" x2="952" y2="2" stroke="#F4EFE6" stroke-opacity="0.32" stroke-width="1.5"/>'
            "</svg>"
            if include_baseline_rule_1372
            else ""
        )
        return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #171513; color: #F4EFE6; }}
  .poster {{ position: relative; width: 1080px; height: 1920px; padding: 80px 64px 560px 64px; }}
  h1.headline {{ font-family: 'ACEdSerif', 'Songti SC', serif; font-size: {headline_px}px; font-weight: 900; color: #F4EFE6; }}
  .stat {{ font-family: 'ACDin', monospace; font-size: 92px; color: #E05A3A; margin-top: 10px; }}
  .takeaway {{
    position: absolute; left: {takeaway_left}px; top: {takeaway_top}px; width: {takeaway_width}px;
    border-top: 1px solid rgba(244,239,230,0.28); padding-top: 14px;
    font-family: 'ACNoto', sans-serif; font-size: 26px; color: #F4EFE6;
  }}
</style></head><body>
  <div class="poster">
    <h1 class="headline">跨洲六城临水学府与唯一内陆反例</h1>
    <div class="stat">83.5%</div>
    <svg width="952" height="{chart_height}" viewBox="0 0 952 {chart_height}" style="margin-top:20px;">
      <line x1="20" y1="{chart_height - 40}" x2="930" y2="{chart_height - 40}" stroke="#F4EFE6" stroke-opacity="0.3" stroke-width="1.5"/>
      <rect x="90" y="100" width="180" height="{max(40, chart_height - 140)}" fill="#E05A3A"/>
      <text x="180" y="80" text-anchor="middle" fill="#F4EFE6" style="font-family:'ACDin',monospace;font-size:28px;">83.5%</text>
    </svg>
    <div class="takeaway" id="lower-takeaway">核心结论：全部顶级模型均卡在语义歧义天花板红线</div>
    {baseline_svg}
  </div>
  <script>window.__AC_SEEK__ = function(t) {{}};</script>
</body></html>"""

    preview_clip = CleanClipBundle(
        source_video_path="",
        clean_video_path="",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=20.0,
        language="zh",
        srt_path="",
        captions=[
            CaptionCue(index=1, start=3.5, end=11.5, text="全部顶级模型都卡在八十三分"),
            CaptionCue(index=2, start=11.8, end=18.0, text="剩下十六分属于语义歧义边界"),
        ],
    )

    # 1A. Clean `canvas_corner_pip` (L-shaped takeaway x=56..696 clears bottom_right PiP (768, 1036, 256, 312) & bottom <= 1372px)
    pip_ok_art = RenderedCueArtifact(
        cue_id="cue_pip_ok",
        stage_mode="canvas_corner_pip",
        start=4.0,
        end=11.0,
        html_code=_full_poster_html(headline_px=46, takeaway_left=56, takeaway_top=1180, takeaway_width=640),
        html_path=str(tmp_path / "pip_ok.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
        pip_corner="bottom_right",
        pip_reserved_rect_1080x1920=(768, 1036, 256, 312),
    )
    diag_pip_ok = evaluate_cue_gate(
        pip_ok_art,
        clean_clip=preview_clip,
        footage_profile=profile,
        art_direction=art_spec,
        strip_output_path=tmp_path / "pip_strip.png",
    )
    assert diag_pip_ok.approved is True
    assert (tmp_path / "pip_strip.png").is_file()

    # 1B. Colliding `canvas_corner_pip` (takeaway intrudes into x=768..1024, y=1036..1348 -> PIP_ZONE_OVERLAP)
    pip_bad_art = pip_ok_art.model_copy(
        update={
            "cue_id": "cue_pip_collide",
            "html_code": _full_poster_html(takeaway_left=480, takeaway_top=1180, takeaway_width=520),
        }
    )
    pip_bad_v, _ = run_tier2_dom_geometry_gate(
        pip_bad_art,
        footage_profile=profile,
        art_direction=art_spec,
    )
    assert any(v.code == "PIP_ZONE_OVERLAP" for v in pip_bad_v)

    # 1C. `canvas_corner_pip` exceeding lifted 1372px Golden-Band subtitle ceiling (e.g. top=1360 -> bottom>1372)
    pip_sub_art = pip_ok_art.model_copy(
        update={
            "cue_id": "cue_pip_sub_collide",
            "html_code": _full_poster_html(takeaway_left=56, takeaway_top=1360, takeaway_width=640),
        }
    )
    pip_sub_v, _ = run_tier2_dom_geometry_gate(pip_sub_art, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_SUBTITLE_COLLISION" for v in pip_sub_v)

    # 2A. Clean `full_canvas_vo` (1080x1920, >=46px headline, vertical span >=480px, bottom <=1372px + y=1372 baseline rule)
    vo_ok_art = RenderedCueArtifact(
        cue_id="cue_vo_ok",
        stage_mode="full_canvas_vo",
        start=12.0,
        end=17.5,
        html_code=_full_poster_html(
            headline_px=54,
            takeaway_left=64,
            takeaway_top=1248,
            takeaway_width=920,
            include_baseline_rule_1372=True,
        ),
        html_path=str(tmp_path / "vo_ok.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    diag_vo_ok = evaluate_cue_gate(
        vo_ok_art,
        clean_clip=preview_clip,
        footage_profile=profile,
        art_direction=_sample_art_spec(light=True),
        strip_output_path=tmp_path / "vo_strip.png",
    )
    assert diag_vo_ok.approved is True
    assert (tmp_path / "vo_strip.png").is_file()

    # 2B. Cramped/overflowing `full_canvas_vo` (<46px headline + low vertical span + >1372px Golden-Band subtitle collision)
    cramped_vo_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      html, body { margin:0; width:1080px; height:1920px; background:#171513; }
      h1.headline { position:fixed; left:64px; top:120px; font-size:38px; color:#F4EFE6; font-family:'ACEdSerif',serif; }
      .sub { position:fixed; left:64px; top:220px; font-size:22px; color:#F4EFE6; }
    </style></head><body>
      <h1 class="headline">字号不足且纵向留空过大的全屏画布</h1>
      <div class="sub">仅占顶部两百像素</div>
      <script>window.__AC_SEEK__ = function(t) {};</script>
    </body></html>"""
    vo_cramped_art = RenderedCueArtifact(
        cue_id="cue_vo_cramped",
        stage_mode="full_canvas_vo",
        start=12.0,
        end=16.0,
        html_code=cramped_vo_html,
        html_path=str(tmp_path / "vo_cramped.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    vo_cramped_v, _ = run_tier2_dom_geometry_gate(vo_cramped_art, footage_profile=profile, art_direction=art_spec)
    vo_codes = {v.code for v in vo_cramped_v}
    assert "TIER2_FONT_SIZE_FLOOR" in vo_codes
    assert "TIER2_LOW_VERTICAL_UTILIZATION" in vo_codes

    # Footer at top=1380 (bottom ~1465px, previously allowed under 1648px) MUST now fail <= 1372px Golden-Band gate!
    vo_low_footer = vo_ok_art.model_copy(
        update={
            "cue_id": "cue_vo_low_footer",
            "html_code": _full_poster_html(headline_px=50, takeaway_top=1380),
        }
    )
    vo_footer_v, _ = run_tier2_dom_geometry_gate(vo_low_footer, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_SUBTITLE_COLLISION" for v in vo_footer_v)

    # 3. `in_frame_kinetic` frameless negative-space face-IoU & <= 1372px Golden-Band subtitle clearance gate
    kinetic_safe_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      html, body { margin:0; width:1080px; height:1920px; background:transparent; }
      .scrim { position:fixed; inset:0; background:linear-gradient(180deg, rgba(23,21,19,0.72) 0%, transparent 32%); }
      #kinetic { position:fixed; left:64px; top:92px; width:920px; }
      h1.headline { font-size:40px; color:#F4EFE6; font-family:'ACEdSerif',serif; text-shadow:0 4px 18px rgba(15,13,12,0.85); }
      .k-num { font-size:74px; color:#E05A3A; font-family:'ACDin',monospace; line-height:1.0; }
    </style></head><body>
      <div class="scrim"></div>
      <div id="kinetic"><div class="k-num">3.5x</div><h1 class="headline">算力密度跨量级跃迁</h1></div>
      <script>window.__AC_SEEK__ = function(t) {};</script>
    </body></html>"""
    kin_ok_art = RenderedCueArtifact(
        cue_id="cue_kin_ok",
        stage_mode="in_frame_kinetic",
        start=3.0,
        end=6.5,
        html_code=kinetic_safe_html,
        html_path=str(tmp_path / "kin_ok.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    kin_ok_v, _ = run_tier2_dom_geometry_gate(kin_ok_art, footage_profile=profile, art_direction=art_spec)
    assert kin_ok_v == []

    # Move `#kinetic` onto speaker face (y=422..998px) -> TIER2_FACE_COLLISION
    kin_face_art = kin_ok_art.model_copy(
        update={
            "cue_id": "cue_kin_face",
            "html_code": kinetic_safe_html.replace("top:92px;", "top:520px;"),
        }
    )
    kin_face_v, _ = run_tier2_dom_geometry_gate(kin_face_art, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_FACE_COLLISION" for v in kin_face_v)

    # Move `#kinetic` into y=1310..1440 (clears face chin=998px, exceeds 1372px Golden-Band ceiling) -> TIER2_SUBTITLE_COLLISION
    kin_sub_art = kin_ok_art.model_copy(
        update={
            "cue_id": "cue_kin_sub",
            "html_code": kinetic_safe_html.replace("top:92px;", "top:1310px;"),
        }
    )
    kin_sub_v, _ = run_tier2_dom_geometry_gate(kin_sub_art, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_SUBTITLE_COLLISION" for v in kin_sub_v)

    # 4. Stage-mode badge distribution summary (`CORNER_PIP`, `FULL_VO`, `KINETIC`)
    dist = summarize_stage_mode_distribution([pip_ok_art, vo_ok_art, kin_ok_art])
    assert dist == {"CORNER_PIP": 1, "FULL_VO": 1, "KINETIC": 1}


# ==============================================================================
# 10. P0 Hard Face-Framing Integrity Gate (Real YuNet: Sliced, Lost, Fit & PiP)
# ==============================================================================
def test_p0_face_framing_integrity_gate_real_yunet_sliced_empty_fit_and_pip(tmp_path: Path) -> None:
    from backend.services.studio import framing
    from backend.services.studio.automotion.evolution import (
        audit_face_framing_integrity,
        audit_timeline_bundle,
    )

    cover_jpg = framing.MODEL.parents[1] / "example" / "cover.jpg"
    assert cover_jpg.is_file()

    # Build a 2.0s 16:9 (640x360) 2-speaker podcast clip from bundled cover.jpg (speakers at x~118..162 & x~478..519)
    src_mp4 = tmp_path / "two_speaker_src.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(cover_jpg),
            "-t",
            "2.0",
            "-r",
            "15",
            "-vf",
            "scale=640:360,setsar=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(src_mp4),
        ],
        check=True,
    )
    clip = CleanClipBundle(
        source_video_path=str(src_mp4),
        clean_video_path=str(src_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=2.0,
        language="en",
        srt_path="",
        captions=[],
    )

    # 1. Buggy Empty-Table Center Crop (x=219..421 sits right between the two speakers -> 0 faces -> FAIL lost>0)
    empty_table_mp4 = tmp_path / "buggy_empty_table.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_mp4),
            "-vf",
            "crop=202:360:219:0,scale=1080:1920,setsar=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(empty_table_mp4),
        ],
        check=True,
    )
    rep_lost = audit_face_framing_integrity(
        empty_table_mp4,
        clean_clip=clip,
        timestamps=[0.5, 1.2],
    )
    assert rep_lost["passed"] is False
    assert rep_lost["lost_speaker_frames"] >= 1
    assert rep_lost["summary"].startswith("FAIL")

    # 2. Buggy Edge-Sliced Face Crop (x=134..336 slices left speaker's face across x=0 border -> FAIL sliced>0)
    sliced_face_mp4 = tmp_path / "buggy_sliced_face.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_mp4),
            "-vf",
            "crop=202:360:134:0,scale=1080:1920,setsar=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(sliced_face_mp4),
        ],
        check=True,
    )
    rep_sliced = audit_face_framing_integrity(
        sliced_face_mp4,
        clean_clip=clip,
        timestamps=[0.5, 1.2],
    )
    assert rep_sliced["passed"] is False
    assert (rep_sliced["sliced_faces"] >= 1) or (rep_sliced["lost_speaker_frames"] >= 1)

    # 3. Fixed `mode="fit"` 2-Speaker Wide Shot (1080x608 centered over blurred backdrop -> PASS sliced=0, lost=0)
    fit_mp4 = tmp_path / "clean_fit_2speaker.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_mp4),
            "-filter_complex",
            (
                "[0:v]split=2[bg][fg];"
                "[bg]scale=-2:1920,crop=1080:1920:(iw-1080)/2:0,gblur=sigma=32[bgb];"
                "[fg]scale=1080:608[fgs];"
                "[bgb][fgs]overlay=0:656[vout]"
            ),
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(fit_mp4),
        ],
        check=True,
    )
    prof_fit = _sample_footage_profile().model_copy(
        update={
            "width": 640,
            "height": 360,
            "duration_sec": 2.0,
            "framing_crop_track": [{"start": 0.0, "crop_x": 0.5, "mode": "fit"}],
        }
    )
    rep_fit = audit_face_framing_integrity(
        fit_mp4,
        clean_clip=clip,
        footage_profile=prof_fit,
        timestamps=[0.5, 1.2],
    )
    assert rep_fit["passed"] is True
    assert rep_fit["summary"] == "PASS (sliced=0, lost=0)"

    # 4. Clean `canvas_corner_pip` [0.0..1.1s] (intact left speaker inside (768,1036,256,312)) + `full_canvas_vo` [1.2..2.0s]
    pip_vo_mp4 = tmp_path / "clean_pip_and_vo.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=#171513:s=1080x1920:r=15:d=2.0",
            "-i",
            str(src_mp4),
            "-filter_complex",
            "[1:v]crop=202:246:38:20,scale=256:312[pip];[0:v][pip]overlay=768:1036:enable='lte(t,1.15)'[vout]",
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(pip_vo_mp4),
        ],
        check=True,
    )
    pip_vo_arts = [
        RenderedCueArtifact(
            cue_id="c_pip",
            stage_mode="canvas_corner_pip",
            start=0.0,
            end=1.1,
            html_code="<html></html>",
            html_path="",
            frames_dir_or_mov="",
            canvas_width=1080,
            canvas_height=1920,
            pip_corner="bottom_right",
            pip_reserved_rect_1080x1920=(768, 1036, 256, 312),
        ),
        RenderedCueArtifact(
            cue_id="c_vo",
            stage_mode="full_canvas_vo",
            start=1.2,
            end=2.0,
            html_code="<html></html>",
            html_path="",
            frames_dir_or_mov="",
            canvas_width=1080,
            canvas_height=1920,
        ),
    ]
    bundle = audit_timeline_bundle(
        pip_vo_mp4,
        clean_clip=clip,
        approved_artifacts=pip_vo_arts,
        output_sheet_path=tmp_path / "pip_vo_face_guard_sheet.jpg",
    )
    assert bundle["face_framing_audit"]["passed"] is True
    assert bundle["face_framing_audit"]["summary"] == "PASS (sliced=0, lost=0)"
    assert Path(bundle["timeline_sheet_path"]).is_file()


# ==============================================================================
# 11. Phase 4: Literary Cinema Anti-PPT Gates & Chopped Native Hard-Sub Audit
# ==============================================================================
def test_phase4_literary_poetic_cinema_gates_and_chopped_native_hardsub_audit(tmp_path: Path) -> None:
    from PIL import Image, ImageDraw

    from backend.services.studio.automotion.evolution import (
        audit_chopped_native_subtitles,
        audit_timeline_bundle,
    )
    from backend.services.studio.automotion.evolution.raw_benchmark import _load_font

    profile = _sample_footage_profile().model_copy(
        update={
            "source_has_burned_subtitles": True,
            "burned_subtitle_band": (0.83, 0.97),
        }
    )
    art_spec = _sample_art_spec()

    poetic_vo_cue = CognitiveCue(
        cue_id="cue_tide_poem",
        start=16.0,
        end=20.0,
        archetype="poetic_metaphor",
        stage_mode="full_canvas_vo",
        headline="潮来潮往，往复其实是恒常的",
        thesis_delta_i="潮来潮往，往复其实是恒常的",
        structured_payload={"metaphor_motif": "tidal_waves", "verbatim_quote": "潮来潮往，往复其实是恒常的"},
    )
    poetic_quote_cue = CognitiveCue(
        cue_id="cue_sheepdog_epigraph",
        start=28.0,
        end=31.8,
        archetype="poetic_quote",
        stage_mode="in_frame_kinetic",
        headline="不做猎物，做牧羊犬",
        thesis_delta_i="把舞台的边界轻轻收起来",
        structured_payload={"verbatim_lines": ["不做猎物，做牧羊犬", "把舞台的边界轻轻收起来"]},
    )

    # 1. Anti-PPT clutter ban on poetic archetypes (`01/02/03`, `STAGE`, `KEY FINDING`, `核心机制`, `对照基准`, `传导节点`)
    for bad_marker in ("01 潮来潮往", "STAGE · 潮来潮往", "KEY FINDING 往复恒常", "核心机制：潮来潮往", "对照基准与传导节点"):
        ppt_html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
          html, body {{ margin:0; width:1080px; height:1920px; background:#151311; }}
          h1.headline {{ position:fixed; left:96px; top:880px; font-size:46px; color:#F5EFE6; font-family:'ACEdSerif',serif; }}
        </style></head><body>
          <h1 class="headline">{bad_marker}</h1>
          <script>window.__AC_SEEK__ = function(t) {{}};</script>
        </body></html>"""
        t1_v = run_tier1_constitutional_gate(ppt_html, language="zh", cue=poetic_vo_cue)
        assert any(v.code == "TIER1_POETIC_PPT_CLUTTER" for v in t1_v), f"Did not block {bad_marker!r}"

    # 2. Clean `poetic_metaphor` (`full_canvas_vo`) with >=70% intentional negative space (span ~360px < 480px)
    clean_metaphor_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      html, body { margin:0; width:1080px; height:1920px; background:#151311; overflow:hidden; }
      svg#waves { position:fixed; left:90px; top:520px; width:900px; height:240px; }
      h1.headline {
        position:fixed; left:90px; top:840px; width:900px; text-align:center;
        font-family:'ACEdSerif','Songti SC',serif; font-size:46px; letter-spacing:0.08em; color:#F5EFE6;
      }
    </style></head><body>
      <svg id="waves" width="900" height="240" viewBox="0 0 900 240">
        <path d="M 0 120 Q 225 78 450 120 T 900 120" fill="none" stroke="#E06D50" stroke-width="1.8" stroke-opacity="0.72"/>
        <path d="M 0 156 Q 225 196 450 156 T 900 156" fill="none" stroke="#F5EFE6" stroke-width="1.3" stroke-opacity="0.45"/>
      </svg>
      <h1 class="headline">「潮来潮往，往复其实是恒常的」</h1>
      <script>window.__AC_SEEK__ = function(t) {};</script>
    </body></html>"""
    metaphor_art = RenderedCueArtifact(
        cue_id=poetic_vo_cue.cue_id,
        stage_mode="full_canvas_vo",
        start=16.0,
        end=20.0,
        html_code=clean_metaphor_html,
        html_path=str(tmp_path / "poetic_vo.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    diag_poem = evaluate_cue_gate(
        metaphor_art,
        cue=poetic_vo_cue,
        footage_profile=profile,
        art_direction=art_spec,
        strip_output_path=tmp_path / "poetic_vo_strip.png",
    )
    assert diag_poem.approved is True
    assert diag_poem.total_score >= 9.2

    # Still enforces fontSize >= 42px and bottom <= 1372px on `poetic_metaphor`
    tiny_poem_art = metaphor_art.model_copy(
        update={"html_code": clean_metaphor_html.replace("font-size:46px;", "font-size:36px;")}
    )
    tiny_v, _ = run_tier2_dom_geometry_gate(tiny_poem_art, cue=poetic_vo_cue, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_FONT_SIZE_FLOOR" for v in tiny_v)

    low_poem_art = metaphor_art.model_copy(
        update={"html_code": clean_metaphor_html.replace("top:840px;", "top:1360px;")}
    )
    low_v, _ = run_tier2_dom_geometry_gate(low_poem_art, cue=poetic_vo_cue, footage_profile=profile, art_direction=art_spec)
    assert any(v.code == "TIER2_SUBTITLE_COLLISION" for v in low_v)

    # 3. Clean `poetic_quote` (`in_frame_kinetic`, live speaker stays on screen, IoU == 0, >= 42px Songti)
    clean_quote_html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      html, body { margin:0; width:1080px; height:1920px; background:transparent; }
      .scrim { position:fixed; inset:0; background:radial-gradient(circle at 50% 14%, rgba(18,16,14,0.72), transparent 46%); }
      #kinetic { position:fixed; left:72px; top:96px; width:880px; }
      .rule { width:32px; height:1.5px; background:#E06D50; margin-bottom:16px; }
      h1.headline {
        font-family:'ACEdSerif','Songti SC',serif; font-size:48px; line-height:1.38;
        letter-spacing:0.08em; color:#F5EFE6; text-shadow:0 4px 18px rgba(10,10,10,0.85);
      }
    </style></head><body>
      <div class="scrim"></div>
      <div id="kinetic"><div class="rule"></div><h1 class="headline">不做猎物，做牧羊犬</h1></div>
      <script>window.__AC_SEEK__ = function(t) {};</script>
    </body></html>"""
    quote_art = RenderedCueArtifact(
        cue_id=poetic_quote_cue.cue_id,
        stage_mode="in_frame_kinetic",
        start=28.0,
        end=31.8,
        html_code=clean_quote_html,
        html_path=str(tmp_path / "poetic_quote.html"),
        frames_dir_or_mov="",
        canvas_width=1080,
        canvas_height=1920,
    )
    diag_quote = evaluate_cue_gate(
        quote_art,
        cue=poetic_quote_cue,
        footage_profile=profile,
        art_direction=art_spec,
    )
    assert diag_quote.approved is True

    # 4. `audit_chopped_native_subtitles` detects residual chopped 16:9 hard-subs in y=1620..1910 vs clean pre-crop
    src_frame_png = tmp_path / "hardsub_16_9.png"
    im16 = Image.new("RGB", (1280, 720), (44, 38, 34))
    d16 = ImageDraw.Draw(im16)
    font_hs = _load_font(44)
    # Draw bright white black-outlined native hard-sub at bottom y=628..685 (0.87..0.95 of 720p)
    hs_txt = "让大家觉得此刻我们同在舞台中央"
    d16.text((310, 628), hs_txt, fill=(10, 10, 10), font=font_hs, stroke_width=5, stroke_fill=(10, 10, 10))
    d16.text((310, 628), hs_txt, fill=(250, 250, 250), font=font_hs)
    im16.save(src_frame_png)

    src_hardsub_mp4 = tmp_path / "src_hardsub_16_9.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(src_frame_png),
            "-t",
            "2.0",
            "-r",
            "15",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(src_hardsub_mp4),
        ],
        check=True,
    )

    # Buggy 9:16 crop without pre-cropping bottom hard-sub band -> chopped white glyphs inside y=1620..1910!
    chopped_mp4 = tmp_path / "buggy_chopped_hardsub_9_16.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_hardsub_mp4),
            "-vf",
            "scale=-2:1920,crop=1080:1920:(iw-1080)/2:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(chopped_mp4),
        ],
        check=True,
    )
    bad_hs = audit_chopped_native_subtitles(chopped_mp4, footage_profile=profile, timestamps=[0.5, 1.2])
    assert bad_hs["enabled"] is True
    assert bad_hs["passed"] is False
    assert bad_hs["contaminated_frames"] >= 1
    assert bad_hs["summary"].startswith("FAIL")

    # Clean upper-frame pre-cropped (`crop=iw:590:0:0`) 9:16 output -> 0 chopped glyphs in y=1620..1910 -> PASS!
    clean_precrop_mp4 = tmp_path / "clean_precropped_9_16.mp4"
    subprocess.run(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_hardsub_mp4),
            "-vf",
            "crop=1280:590:0:0,scale=-2:1920,crop=1080:1920:(iw-1080)/2:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            str(clean_precrop_mp4),
        ],
        check=True,
    )
    good_hs = audit_chopped_native_subtitles(clean_precrop_mp4, footage_profile=profile, timestamps=[0.5, 1.2])
    assert good_hs["enabled"] is True
    assert good_hs["passed"] is True
    assert good_hs["summary"] == "PASS"

    clean_bundle = audit_timeline_bundle(
        clean_precrop_mp4,
        footage_profile=profile,
        output_sheet_path=tmp_path / "phase4_hardsub_clean_sheet.jpg",
    )
    assert clean_bundle["native_hardsub_audit"]["passed"] is True
    assert clean_bundle["native_hardsub_audit"]["summary"] == "PASS"
    assert Path(clean_bundle["timeline_sheet_path"]).is_file()

    # 5. Zero dark scrim/pill smudge over bright white background in 4-frame composite strip (#98)
    import numpy as np

    from backend.services.studio.automotion.stage5_gate import build_4frame_viewer_composite_strip

    white_tee_spec = art_spec.model_copy(update={"surface_bg_hex": "#F8F8F8", "is_light_surface": False})
    white_clip = CleanClipBundle(
        source_video_path="",
        clean_video_path="",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=10.0,
        language="zh",
        srt_path="",
        captions=[CaptionCue(index=1, start=0.0, end=10.0, text="纯白衬衫零黑云底衬核验")],
    )
    strip_white = build_4frame_viewer_composite_strip(
        quote_art,
        clean_clip=white_clip,
        art_direction=white_tee_spec,
        output_strip_path=tmp_path / "white_tee_zero_scrim_strip.png",
    )
    strip_arr = np.asarray(Image.open(strip_white).convert("RGB"), dtype=np.float32)
    # Panel 1 sits at x=10..280, y=34..514; subtitle band sits near y=34+350..34+380.
    # Left/right shirt pixels beside the centered caption (x=14..26, y=392..406) MUST stay pristine white (>=245)!
    shirt_wing_luma = float(strip_arr[392:406, 14:26, :].mean())
    assert shirt_wing_luma >= 245.0, f"Unexpected dark scrim darkening on white shirt wing: luma={shirt_wing_luma}"


# ==============================================================================
# 12. Phase 5: Narrative & Prosodic Closure Audit + Parent Media Threading
# ==============================================================================
def test_phase5_narrative_closure_audit_and_pipeline_parent_media_threading(tmp_path: Path) -> None:
    from backend.services.studio.automotion.evolution import (
        audit_narrative_closure,
        audit_timeline_bundle,
    )

    def _make_voice_mp4(path: Path, *, audio_expr: str, dur: float = 3.2) -> Path:
        subprocess.run(
            [
                get_ffmpeg_path(),
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c=#201C19:s=360x640:r=15:d={dur}",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc='{audio_expr}':s=16000:d={dur}",
                "-shortest",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "ultrafast",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(path),
            ],
            check=True,
        )
        return path

    # Clean settled audio: 850Hz voice tone [0.1..2.65s], smooth decay + quiet room tone [2.65..3.2s]
    settled_mp4 = _make_voice_mp4(
        tmp_path / "settled_clean.mp4",
        audio_expr="0.22*sin(2*PI*850*t)*lt(t,2.65)+0.002*sin(2*PI*420*t)",
        dur=3.2,
    )

    # 1. `dangling_syntax`: EN prepositions/articles/conjunctions/ellipses & broken ZH fragments
    for bad_caps in (
        [CaptionCue(index=1, start=0.2, end=2.6, text="yeah, like the great to the")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="entitlements and interest and it...")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="in exchange for your")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="开始写这个剧")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="最终成为一个")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="这就是因为")],
    ):
        rep_d = audit_narrative_closure(settled_mp4, captions=bad_caps)
        assert rep_d["passed"] is False, f"Expected dangling_syntax on {bad_caps[-1].text!r}"
        assert "dangling_syntax" in rep_d["defects"]

    # 2. `unanswered_question`: punctuated, unpunctuated ZH 2-cue, and compound EN host questions
    for q_caps in (
        [
            CaptionCue(index=1, start=0.2, end=1.4, text="那个是哪一年"),
            CaptionCue(index=2, start=1.5, end=2.6, text="开始写这个剧"),
        ],
        [
            CaptionCue(index=1, start=0.2, end=1.5, text="Do you expect the power law to remain"),
            CaptionCue(index=2, start=1.55, end=2.6, text="concentrated among builders."),
        ],
        [CaptionCue(index=1, start=0.2, end=2.6, text="How do you get that name")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="Why China?")],
        [CaptionCue(index=1, start=0.2, end=2.6, text="那你后来怎么看这件事")],
    ):
        rep_q = audit_narrative_closure(settled_mp4, captions=q_caps)
        assert rep_q["passed"] is False, f"Expected unanswered_question on {[c.text for c in q_caps]!r}"
        assert "unanswered_question" in rep_q["defects"]

    # Positive controls (must all PASS with 0 defects)
    for ok_caps in (
        [
            CaptionCue(index=1, start=0.2, end=1.5, text="death and living to tell"),
            CaptionCue(index=2, start=1.55, end=3.0, text="the tale."),
        ],
        [
            CaptionCue(index=1, start=0.2, end=1.5, text="我觉得大概这就是我"),
            CaptionCue(index=2, start=1.55, end=3.0, text="最大的任务跟功课"),
        ],
        [CaptionCue(index=1, start=0.2, end=3.0, text="那下一刻也要来了")],
        [CaptionCue(index=1, start=0.2, end=3.0, text="潮来潮往，往复其实是恒常的")],
        [CaptionCue(index=1, start=0.2, end=3.0, text="这就是为什么我们要坚持到底")],
        [CaptionCue(index=1, start=0.2, end=3.0, text="come on top, let's get it, ma'am.")],
    ):
        rep_ok = audit_narrative_closure(settled_mp4, captions=ok_caps)
        assert rep_ok["passed"] is True, f"Unexpected failure on {[c.text for c in ok_caps]!r}: {rep_ok}"

    # 3. `uncaptioned_tail_leak`: voice-band onset at [2.55..3.05s] after silence valley [1.95..2.50s]
    leak_mp4 = _make_voice_mp4(
        tmp_path / "tail_leak.mp4",
        audio_expr="0.22*sin(2*PI*850*t)*(lt(t,1.90)+between(t,2.55,3.05))+0.002*sin(2*PI*420*t)",
        dur=3.2,
    )
    leak_clip = CleanClipBundle(
        source_video_path=str(leak_mp4),
        clean_video_path=str(leak_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=3.2,
        language="zh",
        srt_path="",
        captions=[CaptionCue(index=1, start=0.2, end=1.90, text="我觉得对水有一种亲近感")],
    )
    rep_leak = audit_narrative_closure(leak_mp4, leak_clip)
    assert rep_leak["passed"] is False
    assert "uncaptioned_tail_leak" in rep_leak["defects"]

    # 4. `abrupt_eof_cutoff`: active voice energy right through the final 70ms without cadence decay
    abrupt_mp4 = _make_voice_mp4(
        tmp_path / "abrupt_eof.mp4",
        audio_expr="0.24*sin(2*PI*850*t)",
        dur=2.4,
    )
    abrupt_clip = CleanClipBundle(
        source_video_path=str(abrupt_mp4),
        clean_video_path=str(abrupt_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=2.4,
        language="zh",
        srt_path="",
        captions=[CaptionCue(index=1, start=0.1, end=2.4, text="最大的任务跟功课")],
    )
    rep_abrupt = audit_narrative_closure(abrupt_mp4, abrupt_clip)
    assert rep_abrupt["passed"] is False
    assert "abrupt_eof_cutoff" in rep_abrupt["defects"]

    # Clean settled clip with `closure_action="cadence_tail_padded"` + 12-frame contact-sheet header badge
    clean_padded_clip = CleanClipBundle(
        source_video_path=str(settled_mp4),
        clean_video_path=str(settled_mp4),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=3.2,
        language="zh",
        srt_path="",
        captions=[CaptionCue(index=1, start=0.2, end=3.05, text="最大的任务跟功课")],
        closure_action="cadence_tail_padded",
        post_speech_settle_sec=0.38,
    )
    bundle_p5 = audit_timeline_bundle(
        settled_mp4,
        clean_clip=clean_padded_clip,
        art_direction=_sample_art_spec(),
        output_sheet_path=tmp_path / "phase5_closure_badge_sheet.jpg",
    )
    assert bundle_p5["narrative_closure_audit"]["passed"] is True
    assert bundle_p5["narrative_closure_audit"]["summary"] == "PASS (cadence_tail_padded)"
    assert Path(bundle_p5["timeline_sheet_path"]).is_file()

    # 5. `AutoMotionV8Engine.run_clip` threads `parent_video_path` & `clip_start_in_parent_sec` into Stage 0
    captured_s0_kwargs: dict[str, object] = {}

    def _mock_s0(**kw: object) -> CleanClipBundle:
        captured_s0_kwargs.update(kw)
        return clean_padded_clip

    eng = AutoMotionV8Engine(
        db_path=tmp_path / "p5_mem.sqlite",
        fps=12,
        stage0_fn=_mock_s0,
        stage1_fn=lambda clip, **_kw: _sample_footage_profile().model_copy(
            update={"width": 360, "height": 640, "aspect_source": "portrait_9_16", "duration_sec": clip.duration_sec}
        ),
        stage2_fn=lambda clip, _prof, **_kw: CognitivePlan(clip_summary="Pure portrait closure", language="zh", cues=[]),
    )
    parent_file = tmp_path / "parent_full_interview.mp4"
    parent_file.write_bytes(b"stub")
    res_p5 = eng.run_clip(
        video_path=settled_mp4,
        parent_video_path=parent_file,
        clip_start_in_parent_sec=128.4,
        output_mp4_path=tmp_path / "p5_out.mp4",
        render_timeline_sheet=False,
    )
    assert captured_s0_kwargs["parent_video_path"] == parent_file
    assert captured_s0_kwargs["clip_start_in_parent_sec"] == 128.4
    assert "closure=cadence_tail_padded (+0.38s settle)" in res_p5.live_director_trace[0].detail


def test_audit_face_framing_integrity_ignores_low_score_edge_false_positives(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PIL import Image

    from backend.services.studio.automotion.evolution import raw_benchmark

    dummy_mp4 = tmp_path / "out.mp4"
    dummy_mp4.write_bytes(b"stub")
    dummy_src = tmp_path / "src.mp4"
    dummy_src.write_bytes(b"stub")
    clip = CleanClipBundle(
        source_video_path=str(dummy_src),
        clean_video_path=str(dummy_src),
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=12.0,
        language="en",
        srt_path="",
        captions=[],
    )
    out_img = Image.new("RGB", (1080, 1920), (36, 36, 36))
    src_img = Image.new("RGB", (1920, 1080), (36, 36, 36))
    monkeypatch.setattr(
        raw_benchmark,
        "probe_video_stream",
        lambda *_a, **_kw: {"duration_sec": 12.0, "width": 1080, "height": 1920},
    )
    monkeypatch.setattr(raw_benchmark, "_extract_single_rgb_frame", lambda *_a, **_kw: src_img)

    src_speaker = {
        "x": 760.0,
        "y": 180.0,
        "w": 360.0,
        "h": 480.0,
        "score": 0.947,
        "right_eye_x": 860.0,
        "left_eye_x": 1000.0,
        "nose_x": 930.0,
    }
    intact_out_speaker = {
        "x": 361.8,
        "y": 431.1,
        "w": 440.6,
        "h": 621.5,
        "score": 0.949,
        "right_eye_x": 490.0,
        "left_eye_x": 650.0,
        "nose_x": 570.0,
    }

    def _edge_box(score: float) -> dict[str, float]:
        return {
            "x": 4.996,
            "y": 1094.2,
            "w": 492.1,
            "h": 627.2,
            "score": score,
            "right_eye_x": 80.0,
            "left_eye_x": 260.0,
            "nose_x": 170.0,
        }

    # 1. 07_altman_enterprise #04 pattern: intact speaker (0.949) + phantom gesturing-hand edge box (0.566) -> PASS
    def _mock_phantom_hand(_cv2: object, bgr: object, _cache: object, **_kw: object) -> list[dict[str, float]]:
        h, w = bgr.shape[:2]  # type: ignore[attr-defined]
        return [src_speaker] if w > h else [intact_out_speaker, _edge_box(0.566)]

    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", _mock_phantom_hand)
    rep_hand = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        clean_clip=clip,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_hand["passed"] is True
    assert rep_hand["summary"] == "PASS (sliced=0, lost=0)"

    # 2. Secondary edge box below 0.72 (0.70) ignored when all confident src faces are already intact (>=0.75)
    def _mock_secondary_edge(_cv2: object, bgr: object, _cache: object, **_kw: object) -> list[dict[str, float]]:
        h, w = bgr.shape[:2]  # type: ignore[attr-defined]
        return [src_speaker] if w > h else [_edge_box(0.70), intact_out_speaker]

    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", _mock_secondary_edge)
    rep_sec = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        clean_clip=clip,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_sec["passed"] is True
    assert rep_sec["sliced_faces"] == 0

    # 3. Genuine sliced face (>=0.68 without intact speaker, or >=0.72 even alongside intact speaker) still FAILs
    def _mock_real_slice(_cv2: object, bgr: object, _cache: object, **_kw: object) -> list[dict[str, float]]:
        h, w = bgr.shape[:2]  # type: ignore[attr-defined]
        return [src_speaker] if w > h else [intact_out_speaker, _edge_box(0.78)]

    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", _mock_real_slice)
    rep_real = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        clean_clip=clip,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_real["passed"] is False
    assert rep_real["sliced_faces"] == 1

    # 4. Low-confidence edge box (<0.68) with no src_video is ignored, while >=0.68 is caught
    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", lambda *_a, **_kw: [_edge_box(0.60)])
    rep_low = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_low["passed"] is True
    assert rep_low["sliced_faces"] == 0

    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", lambda *_a, **_kw: [_edge_box(0.70)])
    rep_med = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_med["passed"] is False
    assert rep_med["sliced_faces"] == 1

    # 5. Uncropped fit_16_9 view cannot lose a speaker via horizontal crop even if downscaled YuNet drops a blurry face
    prof_fit = _sample_footage_profile().model_copy(
        update={
            "width": 1920,
            "height": 1080,
            "duration_sec": 12.0,
            "framing_crop_track": [{"start": 0.0, "crop_x": 0.5, "mode": "fit"}],
        }
    )

    def _mock_fit_downscale_drop(_cv2: object, bgr: object, _cache: object, **_kw: object) -> list[dict[str, float]]:
        _h, w = bgr.shape[:2]  # type: ignore[attr-defined]
        return [src_speaker] if w == 1920 else []

    monkeypatch.setattr(raw_benchmark, "_detect_yunet_faces_in_roi", _mock_fit_downscale_drop)
    rep_fit_drop = raw_benchmark.audit_face_framing_integrity(
        dummy_mp4,
        clean_clip=clip,
        footage_profile=prof_fit,
        timestamps=[8.79],
        pre_extracted_frames=[(8.79, out_img)],
    )
    assert rep_fit_drop["passed"] is True
    assert rep_fit_drop["summary"] == "PASS (sliced=0, lost=0)"








