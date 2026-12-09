"""Unit tests for AutoMotion v8 Pydantic contracts and offline deterministic SDKs."""
from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CaptionCue,
    CleanClipBundle,
    CognitiveArchetype,
    CognitiveCue,
    CognitivePlan,
    DiagnosticPatchSpec,
    DirectorLiveStep,
    FaceTrackSample,
    FootageProfile,
    PipCorner,
    PipelineRunResult,
    RenderedCueArtifact,
    SpeakerTurn,
    StageMode,
    StudioAutoMotionOptions,
    ViolationItem,
    WordTimestamp,
)
from backend.services.studio.automotion.sdk import (
    AC_BEAT_JS_PATH,
    AC_CHART_JS_PATH,
    ALL_TEXTURE_KINDS,
    NE_50M_LAKES_GZ,
    NE_50M_LAND_GZ,
    TEXTURE_TILE_SIZE,
    allowed_font_directories,
    allowed_font_file_uris,
    build_diagonal_hatch_pattern_svg,
    build_font_face_css,
    build_texture_overlay_css,
    compute_axis_domain,
    compute_cartography_layout,
    generate_texture_data_uri,
    is_sandbox_uri_allowed,
    load_ac_beat_js,
    load_ac_chart_js,
    load_combined_sdk_js,
    load_lakes_geojson,
    load_land_geojson,
    project_cartography_svg,
)
from backend.services.studio.automotion.sdk.ac_geo import (
    _FALLBACK_LAKES_GEOJSON,
    _FALLBACK_LAND_GEOJSON,
    _boxes_intersection_area,
    _wcag_contrast,
)


def _sample_art_direction(*, is_light: bool = True) -> ArtDirectionSpec:
    if is_light:
        return ArtDirectionSpec(
            design_system_name="NYT Warm Archival Cartography",
            mood_rationale="Warm archival cotton paper tuned to tungsten study lighting.",
            surface_bg_hex="#f3efe6",
            surface_secondary_hex="#e8e2d5",
            ink_primary_hex="#1c252a",
            ink_muted_hex="#4a5a62",
            accent_hex="#c84b31",
            ocean_or_grid_hex="#dce7eb",
            is_light_surface=True,
            texture_kind="archival_cotton_paper",
            primary_font_family="ACEdSerif",
            data_font_family="ACDin",
            serif_accent_family="ACGeorgia",
            layout_grammar="archival_cartography",
            enter_ms=280,
        )
    return ArtDirectionSpec(
        design_system_name="Vox Warm Charcoal Data Journalism",
        mood_rationale="Tinted warm charcoal matching dark podcast studio shadows.",
        surface_bg_hex="#171513",
        surface_secondary_hex="#25221e",
        ink_primary_hex="#f2ece1",
        ink_muted_hex="#c2b8aa",
        accent_hex="#e05a3a",
        ocean_or_grid_hex="#141c22",
        is_light_surface=False,
        texture_kind="35mm_film_grain",
        primary_font_family="ACEdSerif",
        data_font_family="ACDin",
        serif_accent_family="ACGeorgia",
        layout_grammar="architectural_data_journalism",
    )


def test_pydantic_contracts_roundtrip_and_validation() -> None:
    wt = WordTimestamp(word="ARC-AGI", start=3.10, end=3.68)
    assert wt.duration == pytest.approx(0.58)

    with pytest.raises(ValidationError):
        WordTimestamp(word="bad", start=4.0, end=3.5)

    cap = CaptionCue(
        index=1,
        start=0.0,
        end=2.4,
        text="当大模型刷满 ARC-AGI 基准",
        words=[wt],
    )
    bundle = CleanClipBundle(
        source_video_path="/tmp/raw.mp4",
        clean_video_path="/tmp/clean.mp4",
        head_trim_sec=0.18,
        tail_trim_sec=0.22,
        duration_sec=41.24,
        language="zh",
        srt_path="/tmp/clean.srt",
        captions=[cap],
        requires_context_strap=True,
        context_strap_text="ARC-AGI · 防背题推理基准",
        glossary=["ARC-AGI", "Deep Think"],
    )
    profile = FootageProfile(
        width=1920,
        height=1080,
        duration_sec=41.24,
        aspect_source="wide_16_9",
        dominant_oklch=(0.34, 0.032, 68.5),
        color_temperature="warm_tungsten",
        noise_and_texture="film_soft",
        face_tracks=[
            FaceTrackSample(
                t=0.4,
                bbox=(0.32, 0.14, 0.64, 0.72),
                crown_y=0.12,
                chin_y=0.58,
                area_ratio=0.14,
            )
        ],
        speaker_turns=[SpeakerTurn(start=0.0, end=41.24, role="main_speaker")],
        no_overlay_zones=[(12.0, 14.0), (38.5, 40.0)],
        wide_graphic_zones=[(38.5, 40.0)],
        framing_crop_x=0.46,
        framing_crop_track=[
            {"start": 0.0, "crop_x": 0.50, "mode": "fit", "ease": False},
            {"start": 3.4, "crop_x": 0.46, "mode": "crop", "ease": False},
        ],
        source_has_burned_subtitles=True,
        burned_subtitle_band=(0.83, 0.97),
    )
    assert profile.wide_graphic_zones == [(38.5, 40.0)]
    assert profile.framing_crop_x == pytest.approx(0.46)
    assert len(profile.framing_crop_track) == 2
    assert profile.framing_crop_track[0]["mode"] == "fit"
    assert profile.source_has_burned_subtitles is True
    assert profile.burned_subtitle_band == (0.83, 0.97)
    cue = CognitiveCue(
        cue_id="cue-01",
        start=4.2,
        end=16.8,
        archetype="benchmark_contrast",
        stage_mode="split_stage",
        headline="直接顶穿人类物理上限",
        thesis_delta_i="展示 83% 争议天花板禁区带与半年四级跳跃迁对比",
        structured_payload={"bars": [12, 30, 60, 80], "ceiling": 83},
        word_beats=[wt],
    )
    plan = CognitivePlan(clip_summary="AI 推理基准演进", language="zh", cues=[cue])
    assert plan.has_visual_cues is True
    assert CognitivePlan(clip_summary="纯聊天观点", language="zh", cues=[]).has_visual_cues is False

    art = _sample_art_direction(is_light=True)
    assert art.surface_bg_hex == "#F3EFE6"

    with pytest.raises(ValidationError):
        ArtDirectionSpec(**{**art.model_dump(), "accent_hex": "not-a-color"})

    with pytest.raises(ValidationError):
        CognitiveCue(**{**cue.model_dump(), "archetype": "generic_bullet_card"})

    artifact = RenderedCueArtifact(
        cue_id="cue-01",
        stage_mode="split_stage",
        start=4.2,
        end=16.8,
        html_code="<html></html>",
        html_path="/tmp/cue-01.html",
        frames_dir_or_mov="/tmp/cue-01.mov",
        canvas_width=1008,
        canvas_height=970,
    )
    diag = DiagnosticPatchSpec(
        cue_id="cue-01",
        round_index=0,
        approved=True,
        total_score=9.3,
        dimension_scores={"delta_i_clarity": 9.5, "anti_slop_craft": 9.2},
        hard_violations=[
            ViolationItem(
                tier="tier2_dom",
                code="MINOR_INFO",
                selector="#title",
                metrics={"contrast": 11.4},
            )
        ],
    )
    result = PipelineRunResult(
        clean_clip=bundle,
        footage_profile=profile,
        cognitive_plan=plan,
        art_direction=art,
        approved_artifacts=[artifact],
        dropped_cue_ids=[],
        diagnostics=[diag],
        output_mp4_path="/tmp/final.mp4",
        timeline_sheet_path="/tmp/sheet.jpg",
        capability_tier="flagship",
        live_director_trace=[
            DirectorLiveStep(
                stage="stage1_profiler",
                headline="OKLCH warm tungsten & wide-graphic scan",
                detail="Detected 1 wide_graphic_zones interval [38.50s, 40.00s]",
            )
        ],
        transparent_track_paths=["/tmp/cue-01.mov"],
    )

    restored = PipelineRunResult.model_validate_json(result.model_dump_json())
    assert restored.clean_clip.glossary == ["ARC-AGI", "Deep Think"]
    assert restored.footage_profile.wide_graphic_zones == [(38.5, 40.0)]
    assert restored.approved_artifacts[0].duration == pytest.approx(12.6)
    assert restored.art_direction is not None
    assert restored.art_direction.layout_grammar == "archival_cartography"
    assert len(restored.live_director_trace) == 1
    assert restored.live_director_trace[0].stage == "stage1_profiler"
    assert restored.transparent_track_paths == ["/tmp/cue-01.mov"]


def test_phase2_studio_ux_and_template_fusion_contracts() -> None:
    default_opts = StudioAutoMotionOptions()
    assert default_opts.mode == "adaptive_director"
    assert default_opts.style_family_override == "auto"
    assert default_opts.brand_kit is None
    assert default_opts.disabled_cue_ids == []
    assert default_opts.cue_headline_overrides == {}
    assert default_opts.capability_tier == "balanced"

    fusion_opts = StudioAutoMotionOptions(
        mode="brand_shell_fusion",
        style_family_override="swiss_schematic",
        brand_kit={"primary_color": "#0F766E", "template_id": "editorial"},
        disabled_cue_ids=["cue-02"],
        cue_headline_overrides={"cue-01": "定制主标题"},
        capability_tier="flagship",
    )
    restored_opts = StudioAutoMotionOptions.model_validate_json(fusion_opts.model_dump_json())
    assert restored_opts.mode == "brand_shell_fusion"
    assert restored_opts.style_family_override == "swiss_schematic"
    assert restored_opts.brand_kit == {"primary_color": "#0F766E", "template_id": "editorial"}
    assert restored_opts.disabled_cue_ids == ["cue-02"]
    assert restored_opts.cue_headline_overrides == {"cue-01": "定制主标题"}
    assert restored_opts.capability_tier == "flagship"

    with pytest.raises(ValidationError):
        StudioAutoMotionOptions(mode="legacy_slot_template")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        StudioAutoMotionOptions(style_family_override="neon_cyberpunk")  # type: ignore[arg-type]


def test_phase3_five_mode_stage_choreography_and_pip_contracts() -> None:
    all_modes: tuple[StageMode, ...] = (
        "editorial_strap",
        "in_frame_callout",
        "in_frame_kinetic",
        "canvas_corner_pip",
        "full_canvas_vo",
        "split_stage",
    )
    all_corners: tuple[PipCorner, ...] = ("none", "bottom_right", "bottom_left")

    for idx, mode in enumerate(all_modes):
        corner: PipCorner = all_corners[idx % len(all_corners)]
        pip_rect = (764, 1304, 268, 324) if corner == "bottom_right" else (
            (48, 1304, 268, 324) if corner == "bottom_left" else None
        )
        cue = CognitiveCue(
            cue_id=f"cue-mode-{idx}",
            start=3.2,
            end=9.4,
            archetype="spatial_cartography",
            stage_mode=mode,
            headline="跨洲临水求学轨迹",
            thesis_delta_i="全画幅地图配合角落主讲人锚点",
            pip_corner=corner,
            pip_reserved_rect_1080x1920=pip_rect,
        )
        restored_cue = CognitiveCue.model_validate_json(cue.model_dump_json())
        assert restored_cue.stage_mode == mode
        assert restored_cue.pip_corner == corner
        assert restored_cue.pip_reserved_rect_1080x1920 == pip_rect

        art = RenderedCueArtifact(
            cue_id=cue.cue_id,
            stage_mode=mode,
            start=cue.start,
            end=cue.end,
            html_code="<html></html>",
            html_path=f"/tmp/{cue.cue_id}.html",
            frames_dir_or_mov=f"/tmp/{cue.cue_id}.mov",
            canvas_width=1080,
            canvas_height=1920,
            pip_corner=corner,
            pip_reserved_rect_1080x1920=pip_rect,
        )
        restored_art = RenderedCueArtifact.model_validate_json(art.model_dump_json())
        assert restored_art.stage_mode == mode
        assert restored_art.pip_corner == corner
        assert restored_art.pip_reserved_rect_1080x1920 == pip_rect

    default_cue = CognitiveCue(
        cue_id="cue-vo",
        start=4.0,
        end=8.5,
        archetype="structural_flow",
        stage_mode="full_canvas_vo",
        headline="潮水隐喻与无常循环",
        thesis_delta_i="全屏动画配旁白原声",
    )
    assert default_cue.pip_corner == "none"
    assert default_cue.pip_reserved_rect_1080x1920 is None

    with pytest.raises(ValidationError):
        CognitiveCue(
            cue_id="bad-stage",
            start=3.0,
            end=6.0,
            archetype="scale_shift",
            stage_mode="floating_circle_avatar",  # type: ignore[arg-type]
            headline="无效舞台",
            thesis_delta_i="测试拦截",
        )

    with pytest.raises(ValidationError):
        CognitiveCue(
            cue_id="bad-corner",
            start=3.0,
            end=6.0,
            archetype="scale_shift",
            stage_mode="canvas_corner_pip",
            headline="无效角落",
            thesis_delta_i="测试拦截",
            pip_corner="top_center",  # type: ignore[arg-type]
        )


def test_phase4_burned_subtitles_and_literary_poetic_archetypes() -> None:
    clean_profile = FootageProfile(
        width=1920,
        height=1080,
        duration_sec=32.0,
        aspect_source="wide_16_9",
        dominant_oklch=(0.30, 0.02, 65.0),
        color_temperature="warm_tungsten",
        noise_and_texture="clean_digital",
    )
    assert clean_profile.source_has_burned_subtitles is False
    assert clean_profile.burned_subtitle_band is None

    literary_archetypes: tuple[CognitiveArchetype, ...] = ("poetic_quote", "poetic_metaphor")
    for arch in literary_archetypes:
        cue = CognitiveCue(
            cue_id=f"cue-{arch}",
            start=16.0,
            end=20.0,
            archetype=arch,
            stage_mode="in_frame_kinetic" if arch == "poetic_quote" else "full_canvas_vo",
            headline="潮来潮往，往复其实是恒常的",
            thesis_delta_i="潮水视觉意象留白呈现原话",
            structured_payload={"verbatim_quote": "潮来潮往，往复其实是恒常的"},
        )
        restored = CognitiveCue.model_validate_json(cue.model_dump_json())
        assert restored.archetype == arch


def test_phase5_narrative_closure_clean_clip_bundle_fields() -> None:
    cap = CaptionCue(index=1, start=0.0, end=4.2, text="那下一刻也要来了")
    default_bundle = CleanClipBundle(
        source_video_path="/tmp/src.mp4",
        clean_video_path="/tmp/clean.mp4",
        head_trim_sec=0.0,
        tail_trim_sec=0.0,
        duration_sec=4.58,
        language="zh",
        srt_path="/tmp/clean.srt",
        captions=[cap],
    )
    assert default_bundle.closure_action == "intact"
    assert default_bundle.closure_dropped_text == ""
    assert default_bundle.closure_reason == ""
    assert default_bundle.post_speech_settle_sec == 0.0

    standard_actions = (
        "intact",
        "rollback_question_stub",
        "rollback_topic_pivot",
        "rollback_dangling_clause",
        "trim_uncaptioned_leak",
        "extended_from_parent",
        "cadence_tail_padded",
    )
    for action in standard_actions:
        repaired = CleanClipBundle(
            source_video_path="/tmp/src.mp4",
            clean_video_path="/tmp/clean.mp4",
            head_trim_sec=0.08,
            tail_trim_sec=2.56,
            duration_sec=35.82,
            language="zh",
            srt_path="/tmp/clean.srt",
            captions=[cap],
            closure_action=action,
            closure_dropped_text="那个是哪一年 开始写这个剧",
            closure_reason="Rolled back trailing unpunctuated host question stub",
            post_speech_settle_sec=0.38,
        )
        restored = CleanClipBundle.model_validate_json(repaired.model_dump_json())
        assert restored.closure_action == action
        assert restored.closure_dropped_text == "那个是哪一年 开始写这个剧"
        assert restored.closure_reason == "Rolled back trailing unpunctuated host question stub"
        assert restored.post_speech_settle_sec == pytest.approx(0.38)


def test_ac_geo_offline_assets_cover_viewbox_halos_and_collision_solver() -> None:
    assert NE_50M_LAND_GZ.is_file(), "Compressed Natural Earth land GeoJSON must exist in repo"
    assert NE_50M_LAKES_GZ.is_file(), "Compressed Natural Earth lakes GeoJSON must exist in repo"

    land = load_land_geojson()
    lakes = load_lakes_geojson()
    assert len(land.get("features") or []) >= 1000
    assert len(lakes.get("features") or []) >= 300

    # Dense Northeast US + Great Lakes cluster prone to label collisions without 4-quadrant solver.
    us_points = [
        {"id": "bos", "label": "01 波士顿 · MIT", "subtitle": "Charles River", "lon": -71.09, "lat": 42.36},
        {"id": "nyc", "label": "02 纽约 · NYU", "subtitle": "Hudson River", "lon": -74.00, "lat": 40.73},
        {"id": "pri", "label": "03 普林斯顿", "subtitle": "Carnegie Lake", "lon": -74.66, "lat": 40.35},
        {"id": "phi", "label": "04 费城", "subtitle": "Schuylkill River", "lon": -75.16, "lat": 39.95},
        {"id": "dc", "label": "05 华盛顿", "subtitle": "Potomac River", "lon": -77.04, "lat": 38.91},
        {"id": "chi", "label": "06 芝加哥", "subtitle": "Lake Michigan", "lon": -87.63, "lat": 41.88},
    ]

    width, height = 548, 670
    layout = compute_cartography_layout(us_points, width=width, height=height, padding_deg=18.0)
    assert layout.view_box == f"0 0 {width} {height}"
    assert len(layout.viewports) == 1
    vp = layout.viewports[0]
    # Exact cover projection: zero fake polar ocean bars and 18+ deg padding preserved.
    assert vp.lat_min >= -74.0 and vp.lat_max <= 78.0
    assert vp.lon_min <= -87.63 - 17.9
    assert vp.lon_max >= -71.09 + 17.9
    assert len(layout.land_paths_by_panel[0]) > 0
    assert len(layout.lake_paths_by_panel[0]) > 0

    # Zero canvas boundary clipping and zero pairwise label-to-label bounding-box overlap.
    assert len(layout.labels) == len(us_points)
    for i, lbl_a in enumerate(layout.labels):
        bx0, by0, bx1, by1 = lbl_a.bbox
        assert 0.0 <= bx0 < bx1 <= width
        assert 0.0 <= by0 < by1 <= height
        for j in range(i + 1, len(layout.labels)):
            lbl_b = layout.labels[j]
            assert _boxes_intersection_area(lbl_a.bbox, lbl_b.bbox, pad=0.0) == 0.0

    # Trans-Pacific migration route + SVG XML contract check (both light & dark ArtDirectionSpec).
    transpacific_points = [
        {"id": "sz", "label": "01 深圳", "subtitle": "Shenzhen Bay", "lon": 114.06, "lat": 22.54},
        {"id": "bj", "label": "02 北京 · 北大", "subtitle": "未名湖", "lon": 116.31, "lat": 39.99},
        *us_points[:4],
    ]
    for is_light in (True, False):
        art = _sample_art_direction(is_light=is_light)
        svg_str = project_cartography_svg(
            transpacific_points,
            width=928,
            height=620,
            art_direction=art,
        )
        root = ET.fromstring(svg_str)
        assert root.attrib["width"] == "928"
        assert root.attrib["height"] == "620"
        assert root.attrib["viewBox"] == "0 0 928 620"

        ns_strip = lambda tag: tag.split("}", 1)[-1]
        texts = [el for el in root.iter() if ns_strip(el.tag) == "text"]
        assert len(texts) >= len(transpacific_points)
        for t_el in texts:
            assert t_el.attrib.get("paint-order") == "stroke fill"
            assert float(t_el.attrib.get("stroke-width", "0")) >= 7.0
            assert float(t_el.attrib.get("font-size", "0")) >= 18.0
            fill_hex = t_el.attrib["fill"]
            halo_hex = t_el.attrib["stroke"]
            assert _wcag_contrast(fill_hex, halo_hex) >= 4.5

    # Embedded fallback coastlines also project cleanly if custom fallback dict is passed.
    fb_svg = project_cartography_svg(
        us_points[:2],
        width=480,
        height=360,
        land_geojson=_FALLBACK_LAND_GEOJSON,
        lakes_geojson=_FALLBACK_LAKES_GEOJSON,
    )
    fb_root = ET.fromstring(fb_svg)
    assert fb_root.attrib["viewBox"] == "0 0 480 360"


def test_ac_texture_deterministic_128x128_rgba_pngs_and_hatch_svg() -> None:
    seen_uris: set[str] = set()
    for kind in ALL_TEXTURE_KINDS:
        uri_a = generate_texture_data_uri(kind, is_light_surface=False, seed=42)
        uri_b = generate_texture_data_uri(kind, is_light_surface=False, seed=42)
        assert uri_a == uri_b
        assert uri_a.startswith("data:image/png;base64,")
        seen_uris.add(uri_a)

        raw_png = base64.b64decode(uri_a.split(",", 1)[1])
        img = Image.open(io.BytesIO(raw_png))
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (TEXTURE_TILE_SIZE, TEXTURE_TILE_SIZE)

        css = build_texture_overlay_css(kind, is_light_surface=True)
        assert "background-repeat: repeat;" in css
        assert "128px 128px" in css
        assert "feTurbulence" not in css

    assert len(seen_uris) == 4

    hatch = build_diagonal_hatch_pattern_svg("ceilingHatch", stroke_hex="#E05A3A", spacing=12)
    assert "feTurbulence" not in hatch
    hatch_el = ET.fromstring(hatch)
    assert hatch_el.tag == "pattern"
    assert hatch_el.attrib["id"] == "ceilingHatch"


def test_ac_type_offline_font_face_css_and_sandbox_allowlist() -> None:
    css = build_font_face_css(_sample_art_direction(is_light=False))
    assert "@font-face" in css
    assert "font-family: 'ACNoto'" in css
    assert "font-family: 'ACDin'" in css
    assert "--ac-font-primary:" in css
    assert "--ac-font-data:" in css
    assert "tabular-nums" in css
    assert "http://" not in css and "https://" not in css

    uris = re.findall(r"url\('(file://[^']+)'\)", css)
    assert len(uris) >= 2
    allow_uris = allowed_font_file_uris()
    allow_dirs = allowed_font_directories()
    assert len(allow_dirs) >= 1

    for u in uris:
        parsed = urllib.parse.urlsplit(u)
        local_path = Path(urllib.parse.unquote(parsed.path))
        assert local_path.is_file(), f"Font file missing on disk: {local_path}"
        assert u in allow_uris
        assert is_sandbox_uri_allowed(u, allowed_uris=allow_uris, allowed_dirs=allow_dirs)

    assert is_sandbox_uri_allowed("about:blank")
    assert is_sandbox_uri_allowed("data:image/png;base64,iVBORw0KGgo=")
    assert not is_sandbox_uri_allowed("https://fonts.googleapis.com/css2?family=Inter")
    assert not is_sandbox_uri_allowed("http://example.com/font.woff2")
    assert not is_sandbox_uri_allowed("file:///etc/passwd", allowed_uris=allow_uris, allowed_dirs=allow_dirs)


def test_ac_beat_and_ac_chart_js_bundle_determinism_and_baseline_break() -> None:
    assert AC_BEAT_JS_PATH.is_file()
    assert AC_CHART_JS_PATH.is_file()
    combined = load_combined_sdk_js()
    assert load_ac_beat_js() in combined
    assert load_ac_chart_js() in combined

    # Static purity check against all Tier-1 constitutional disallow patterns.
    for forbidden in (
        "Math.random",
        "Date.now",
        "performance.now",
        "requestAnimationFrame",
        "setTimeout",
        "setInterval",
        "http://",
        "https://",
        "//",
        "@import",
        "feTurbulence",
    ):
        assert forbidden not in combined, f"Forbidden token {forbidden!r} found in JS SDK"

    # Python axis domain check: narrow spread (< 1.18) vs wide spread (>= 1.18).
    py_narrow = compute_axis_domain([81, 83, 85], unit="%")
    assert py_narrow["brokenBaseline"] is True
    assert 0 < py_narrow["min"] < 81
    assert py_narrow["max"] >= 85
    assert py_narrow["baselineLabel"] != "0%"
    assert py_narrow["baselineLabel"].endswith("%")

    py_wide = compute_axis_domain([12, 30, 60, 80], unit="%")
    assert py_wide["brokenBaseline"] is False
    assert py_wide["min"] == 0.0
    assert py_wide["baselineLabel"] == "0%"

    node_bin = shutil.which("node")
    assert node_bin is not None, "Node runtime is required to verify JS SDK execution"

    harness = (
        "globalThis.window = globalThis;\n"
        + combined
        + """
const trace = [];
ACBeat.setDuration(10.0);
ACBeat.setWordBeats([
  { word: 'Gemini', start: 1.40, end: 1.85 },
  { word: 'DeepThink', start: 4.20, end: 4.75 }
]);
ACBeat.registerSeek(function (t, dur) {
  trace.push({
    t: t,
    dur: dur,
    rev: Number(ACBeat.revealAt(t, 1.4, 0.4).toFixed(4)),
    prog: Number(ACBeat.progressBetween(t, 1.0, 3.0, 'cubic').toFixed(4)),
    spr: Number(ACBeat.spring(ACBeat.progressBetween(t, 0.0, 2.0)).toFixed(4)),
    cnt: ACBeat.countUp(t, { from: 0, to: 83.5, start: 0.5, end: 2.5, decimals: 1, suffix: '%' }),
    grp: ACBeat.countUp(t, 0, 12500, 0.0, 2.0, { grouping: true, prefix: '$' })
  });
});
window.__AC_SEEK__(1.6);
window.__AC_SEEK__(2.8);
window.__AC_SEEK__(1.6);
const narrow = ACChart.computeAxisDomain([81, 83, 85], { unit: '%' });
const wide = ACChart.computeAxisDomain([12, 30, 60, 80], { unit: '%' });
const bar81 = ACChart.barRect(81, narrow, 40, 100, 500, 100, 1.0);
const bar85 = ACChart.barRect(85, narrow, 180, 100, 500, 100, 1.0);
process.stdout.write(JSON.stringify({
  wordGemini: ACBeat.wordStart('gemini', 0),
  trace: trace,
  narrow: narrow,
  wide: wide,
  bar81: bar81,
  bar85: bar85,
  breakPath: ACChart.baselineBreakGlyphPath(20, 490, 7)
}));
"""
    )
    out = subprocess.check_output([node_bin, "-e", harness], text=True)
    payload = json.loads(out)

    assert payload["wordGemini"] == pytest.approx(1.40)
    # Pure time function determinism: seeking 1.6 -> 2.8 -> 1.6 produces identical state at t=1.6!
    assert payload["trace"][0] == payload["trace"][2]
    assert payload["trace"][1]["cnt"] == "83.5%"
    assert payload["trace"][1]["grp"] == "$12,500"

    assert payload["narrow"]["brokenBaseline"] is True
    assert payload["narrow"]["min"] == pytest.approx(py_narrow["min"])
    assert payload["narrow"]["max"] == pytest.approx(py_narrow["max"])
    assert payload["narrow"]["baselineLabel"] == py_narrow["baselineLabel"]
    # Zoomed baseline makes 85 vs 81 visibly distinct (> 2x height ratio instead of 1.05x).
    assert payload["bar85"]["height"] / max(1.0, payload["bar81"]["height"]) > 1.5

    assert payload["wide"]["brokenBaseline"] is False
    assert payload["wide"]["min"] == 0
    assert payload["wide"]["baselineLabel"] == "0%"
    assert payload["breakPath"].startswith("M ")
