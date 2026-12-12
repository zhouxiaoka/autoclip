"""Unit & contract tests for AutoMotion v12 OFL 1.1 editorial fonts and 4 pure-editorial recipes."""
from __future__ import annotations

from backend.services.studio.automotion.v11.editorial_fonts import (
    REQUIRED_EDITORIAL_FAMILIES,
    build_editorial_font_face_css,
    editorial_fonts_dir,
    list_editorial_font_paths,
    load_editorial_licenses,
)
from backend.services.studio.automotion.v11.editorial_recipes import (
    RegionLuminance,
    evaluate_behind_head_gate,
    evaluate_negative_space_gate,
    render_back_masthead_html,
    resolve_contrast_mode,
)
from backend.services.studio.automotion.v11.engine import (
    AutoMotionV11Engine,
    plan_v12_editorial_beats,
)
from backend.services.studio.automotion.v11.html_overlay import (
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    render_overlay_html,
)
from backend.services.studio.automotion.v11.style_kits import GLOBAL_STYLE_KIT_REGISTRY


def test_step1_ofl11_editorial_fonts_paths_licenses_and_tabular_nums():
    paths = list_editorial_font_paths()
    for fam in REQUIRED_EDITORIAL_FAMILIES:
        assert fam in paths and len(paths[fam]) >= 1, f"Missing offline font files for {fam}"
        for p in paths[fam]:
            assert p.is_file(), f"Font file does not exist: {p}"

    licenses = load_editorial_licenses()
    assert len(licenses) == 5
    for entry in licenses:
        assert entry["spdx"] == "OFL-1.1"
        lic_file = editorial_fonts_dir() / entry["local_license"]
        assert lic_file.is_file(), f"Missing license text: {lic_file}"

    css = build_editorial_font_face_css()
    for fam in REQUIRED_EDITORIAL_FAMILIES:
        assert f"'{fam}'" in css, f"@font-face missing for {fam}"
    assert "font-variant-numeric: tabular-nums" in css
    assert "https://fonts.googleapis.com" not in css


def test_step2_silence_over_slop_gates_for_behind_head_and_negative_space():
    # behind_head_masthead must decline when matte unavailable or coverage out of range
    ok, reason = evaluate_behind_head_gate(matte_available=False, fg_coverage=0.35, top_luminance=0.25)
    assert not ok and reason == "matte_unavailable"
    ok, _ = evaluate_behind_head_gate(matte_available=True, fg_coverage=0.03, top_luminance=0.25)
    assert not ok
    ok, _ = evaluate_behind_head_gate(matte_available=True, fg_coverage=0.88, top_luminance=0.25)
    assert not ok
    ok, _ = evaluate_behind_head_gate(matte_available=True, fg_coverage=0.32, top_luminance=0.25)
    assert ok

    # negative_space_title must decline when speaker is centered (0.44..0.56) -> clean_breathe
    lum = RegionLuminance(top_band=0.25, left_zone=0.22, right_zone=0.24, bottom_band=0.20, overall=0.23, sampled=True)
    side, reason = evaluate_negative_space_gate(face_cx=0.50, luminance=lum)
    assert side is None and "clean_breathe" in reason
    side, _ = evaluate_negative_space_gate(face_cx=0.32, luminance=lum)
    assert side == "right"
    side, _ = evaluate_negative_space_gate(face_cx=0.68, luminance=lum)
    assert side == "left"

    # Dynamic contrast selection on bright vs dark zones
    assert resolve_contrast_mode(0.20) == "light_on_dark"
    assert resolve_contrast_mode(0.62) == "light_with_scrim"
    assert resolve_contrast_mode(0.84) == "dark_on_light"


def test_step2_four_editorial_recipes_render_zero_clipart_in_both_aspects():
    kit = GLOBAL_STYLE_KIT_REGISTRY.get("studio-dark-glass")
    beats = (
        OverlayBeat(
            beat_id="bh1",
            kind="behind_head_masthead",
            start=0.5,
            end=3.8,
            kicker="NO. 01 · FEATURE",
            title="影之刃零",
            payload={"masthead": "影之刃零", "issue": "NO. 01 · FEATURE", "contrast_mode": "light_on_dark"},
        ),
        OverlayBeat(
            beat_id="qa1",
            kind="borderless_editorial_qa",
            start=4.5,
            end=8.5,
            kicker="",
            title="为什么做不到自我接纳？",
            payload={"question": "为什么做不到自我接纳？", "sub": "真正的核心在于放下功利心", "contrast_mode": "light_with_scrim"},
        ),
        OverlayBeat(
            beat_id="st1",
            kind="hero_stat_tabular",
            start=9.2,
            end=13.5,
            kicker="",
            title="黄金单日波动",
            payload={"target_value": 2000, "suffix": "点", "label": "黄金单日跌幅", "note": "创14个月新高后回撤", "side": "right"},
        ),
        OverlayBeat(
            beat_id="ns1",
            kind="negative_space_title",
            start=14.2,
            end=18.0,
            kicker="EDITORIAL NOTE",
            title="胶片质感回归",
            payload={"headline": "胶片质感回归", "sub": "保留自然留白", "side": "left"},
        ),
        OverlayBeat(
            beat_id="lt1",
            kind="editorial_lower_third",
            start=1.2,
            end=4.4,
            kicker="心理师",
            title="王宇",
            payload={"name": "王宇", "role": "心理师"},
        ),
    )
    for aspect, (w, h) in (("16:9", (1280, 720)), ("9:16", (720, 1280))):
        scene = HtmlOverlayScene(
            chapter_label="",
            duration_sec=20.0,
            beats=beats,
            subtitles=(SubtitleCue(start=1.0, end=4.0, text="真正的核心在于放下功利心"),),
            aspect=aspect,
            width=w,
            height=h,
        )
        html_doc = render_overlay_html(scene, kit, gsap_src="file:///tmp/gsap.min.js")
        # Zero ClipArt SVG in pure-editorial recipes
        assert "<svg" not in html_doc
        # All 5 offline OFL 1.1 families + tabular-nums present
        assert "'Instrument Serif'" in html_doc
        assert "'JetBrains Mono'" in html_doc
        assert "tabular-nums" in html_doc
        # All 4 recipes rendered
        assert 'data-kind="behind_head_masthead"' in html_doc
        assert 'data-kind="borderless_editorial_qa"' in html_doc
        assert 'data-kind="hero_stat_tabular"' in html_doc
        assert 'data-kind="negative_space_title"' in html_doc
        assert 'data-kind="editorial_lower_third"' in html_doc

    back_html = render_back_masthead_html(
        beats,
        width=1280,
        height=720,
        gsap_src="file:///tmp/gsap.min.js",
        font_face_css=build_editorial_font_face_css(),
    )
    assert "ed-masthead-back" in back_html
    assert "影之刃零" in back_html


def test_step2_plan_v12_editorial_beats_never_emits_svg_bar_curve_or_ladder_steps():
    cues = [
        SubtitleCue(start=0.5, end=4.0, text="今天美国CPI数据创14个月新高，黄金狂跌近2000点"),
        SubtitleCue(start=5.0, end=9.5, text="真正的关键不是短期涨跌，而是看清3600美元的支撑"),
    ]
    beats = plan_v12_editorial_beats(
        cues,
        duration_sec=18.0,
        title="黄金行情分析",
        speaker_name="乔帮主",
        speaker_role="阿萨社区汇市",
        luminance=RegionLuminance(top_band=0.25, left_zone=0.25, right_zone=0.25, bottom_band=0.2, overall=0.24, sampled=True),
        median_face_cx=0.35,
        matte_available=False,
    )
    kinds = {b.kind for b in beats}
    assert "svg_bar_curve" not in kinds
    assert "ladder_steps" not in kinds
    assert "behind_head_masthead" not in kinds  # matte_available=False -> cleanly skipped
    assert "hero_stat_tabular" in kinds
    assert "editorial_lower_third" in kinds
    assert "negative_space_title" in kinds
    assert AutoMotionV11Engine is not None
