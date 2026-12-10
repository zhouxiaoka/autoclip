"""Unit tests for AutoMotion v11.1 Style Kit Engine, Per-Shot Face Auto-Flip & HTML/GSAP renderer."""
from __future__ import annotations

import ast
from pathlib import Path
import sys
from unittest import mock

import pytest

from backend.services.studio.automotion.v11 import (
    GLOBAL_STYLE_KIT_REGISTRY,
    HtmlOverlayScene,
    OverlayBeat,
    ShotFaceZone,
    SubtitleCue,
    build_placement_timeline,
    compute_min_dwell_sec,
    enforce_beat_dwell_guardrails,
    render_html_to_alpha_mov,
    render_overlay_html,
    render_taste_canvas_html,
    resolve_overlay_placement,
)


def test_three_distinct_style_kits_and_genre_routing() -> None:
    ids = GLOBAL_STYLE_KIT_REGISTRY.list_ids()
    assert ids == ["cinema-minimal-serif", "editorial-vox-light", "studio-dark-glass"]

    dark = GLOBAL_STYLE_KIT_REGISTRY.get("studio-dark-glass")
    vox = GLOBAL_STYLE_KIT_REGISTRY.get("editorial-vox-light")
    cinema = GLOBAL_STYLE_KIT_REGISTRY.get("cinema-minimal-serif")

    assert len({dark.theme_polarity, vox.theme_polarity, cinema.theme_polarity}) == 3
    for kit in (dark, vox, cinema):
        css = kit.to_css_root_block()
        assert ":root {" in css
        assert "--ac-ink-primary:" in css
        assert len(kit.rules) >= 4
        assert len(kit.avoid) >= 3

    assert GLOBAL_STYLE_KIT_REGISTRY.resolve_for_genre("explainer").kit_id == "editorial-vox-light"
    assert GLOBAL_STYLE_KIT_REGISTRY.resolve_for_genre("tech").kit_id == "studio-dark-glass"
    assert GLOBAL_STYLE_KIT_REGISTRY.resolve_for_genre("interview").kit_id == "cinema-minimal-serif"
    assert GLOBAL_STYLE_KIT_REGISTRY.resolve_for_genre("unknown_genre").kit_id == "studio-dark-glass"

    with pytest.raises(KeyError):
        GLOBAL_STYLE_KIT_REGISTRY.get("nonexistent-kit")


def test_per_shot_face_side_auto_flip_and_centered_host_degradation() -> None:
    # Speaker on left -> overlay right; speaker on right -> overlay left; centered host -> corner_micro
    assert resolve_overlay_placement(0.28) == "right"
    assert resolve_overlay_placement(0.72) == "left"
    assert resolve_overlay_placement(0.50) == "corner_micro"
    assert resolve_overlay_placement(None, default_side="left") == "left"

    zones = [
        ShotFaceZone(start=0.0, end=2.0, face_cx=0.51),   # centered host -> corner_micro
        ShotFaceZone(start=2.0, end=2.2, face_cx=0.25),   # 0.2s flicker -> smoothed away
        ShotFaceZone(start=2.2, end=3.0, face_cx=0.50),   # still centered host
        ShotFaceZone(start=3.0, end=10.0, face_cx=0.71),  # guest on right -> left
        ShotFaceZone(start=10.0, end=15.0, face_cx=0.30), # guest on left -> right
    ]
    windows = build_placement_timeline(zones, default_side="left", min_window_sec=0.4)
    assert windows == [
        {"start": 0.0, "end": 3.0, "placement": "corner_micro"},
        {"start": 3.0, "end": 10.0, "placement": "left"},
        {"start": 10.0, "end": 15.0, "placement": "right"},
    ]


def test_render_overlay_html_and_taste_canvas_across_all_kits() -> None:
    scene = HtmlOverlayScene(
        chapter_label="ARC-AGI · Benchmark Escalation",
        duration_sec=20.0,
        default_side="left",
        placement_windows=(
            {"start": 0.0, "end": 3.0, "placement": "corner_micro"},
            {"start": 3.0, "end": 20.0, "placement": "left"},
        ),
        broll_windows=((10.0, 14.0),),
        beats=(
            OverlayBeat(
                beat_id="kpi",
                kind="kpi_counter",
                start=0.5,
                end=6.0,
                kicker="CEILING",
                title="83% Benchmark Limit",
                payload={"target_value": 83, "suffix": "%", "note": "Real spoken threshold"},
            ),
            OverlayBeat(
                beat_id="chart",
                kind="svg_bar_curve",
                start=14.5,
                end=19.8,
                kicker="LIVE DATA",
                title="Score Progression",
                payload={
                    "ceiling_label": "83% Limit",
                    "bars": [
                        {"label": "Early", "value": 15, "display": "15%", "reveal_at": 15.0},
                        {"label": "Gemini 3", "value": 80, "display": "80+", "highlight": True, "reveal_at": 17.0},
                    ],
                },
            ),
        ),
        subtitles=(
            SubtitleCue(start=0.2, end=4.0, text="Nobody passed 83% yet.", highlights=("83%",)),
        ),
    )

    for kit in GLOBAL_STYLE_KIT_REGISTRY.all_kits():
        html_str = render_overlay_html(scene, kit, gsap_src="./gsap.min.js")
        assert "window.seekTo" in html_str
        assert "corner_micro" in html_str
        assert 'class=\\"hl\\">83%</span>' in html_str
        assert kit.css_tokens["ac-ink-primary"] in html_str

        canvas_html = render_taste_canvas_html(kit)
        assert kit.display_name in canvas_html
        assert "EXTRACT-TASTE CANVAS" in canvas_html


def test_portable_python_zero_top_level_native_deps_and_graceful_playwright_fallback(tmp_path: Path) -> None:
    v11_dir = Path(__file__).resolve().parents[1] / "services/studio/automotion/v11"
    banned = {"numpy", "PIL", "cv2", "playwright"}
    for py_file in sorted(v11_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in banned, f"Top-level {alias.name} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned, f"Top-level {node.module} in {py_file.name}"

    # Simulate missing playwright -> graceful None return without raising
    fake_html = tmp_path / "overlay.html"
    fake_html.write_text("<html></html>", encoding="utf-8")
    with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
        result = render_html_to_alpha_mov(fake_html, tmp_path / "out.mov", duration_sec=2.0)
        assert result is None


def test_min_readable_dwell_time_and_camera_cut_hysteresis_prevent_flash_cards() -> None:
    # 1. Camera-cut hysteresis absorbs brief <1.5s reaction cut flickers
    zones = [
        ShotFaceZone(start=0.0, end=5.0, face_cx=0.72),   # right speaker -> left
        ShotFaceZone(start=5.0, end=6.0, face_cx=0.50),   # 1.0s brief cut (< 1.5s) -> absorbed!
        ShotFaceZone(start=6.0, end=12.0, face_cx=0.71),  # back to right speaker
    ]
    windows = build_placement_timeline(zones, default_side="left")
    assert windows == [{"start": 0.0, "end": 12.0, "placement": "left"}]

    # 2. Minimum readable dwell gate drops flashing <min_dwell cards
    flash_ladder = OverlayBeat(
        beat_id="flash_aime",
        kind="ladder_steps",
        start=10.8,
        end=12.2,  # only 1.4s -> way below 4.5s min dwell!
        kicker="REASONING",
        title="AIME -> IMO -> ARC-AGI",
        payload={"rows": [{"name": "AIME"}, {"name": "IMO"}, {"name": "ARC-AGI"}]},
    )
    readable_ladder = OverlayBeat(
        beat_id="good_aime",
        kind="ladder_steps",
        start=10.8,
        end=16.0,  # 5.2s >= 4.5s -> kept!
        kicker="REASONING",
        title="AIME -> IMO -> ARC-AGI",
        payload={"rows": [{"name": "AIME"}, {"name": "IMO"}, {"name": "ARC-AGI"}]},
    )
    short_kpi = OverlayBeat(
        beat_id="short_kpi",
        kind="kpi_counter",
        start=0.5,
        end=2.5,  # 2.0s < 3.0s -> dropped!
        kicker="KPI",
        title="83%",
        payload={"target_value": 83, "suffix": "%"},
    )
    assert compute_min_dwell_sec(flash_ladder) >= 4.5
    assert compute_min_dwell_sec(short_kpi) >= 3.0

    kept = enforce_beat_dwell_guardrails(
        (flash_ladder, readable_ladder, short_kpi),
        placement_windows=tuple(windows),
    )
    assert [b.beat_id for b in kept] == ["good_aime"]

    # 3. Also drop beats shattered into <1.8s visible fragments by centered micro-cuts
    shattered = OverlayBeat(
        beat_id="shattered_kpi",
        kind="kpi_counter",
        start=0.0,
        end=4.0,
        kicker="KPI",
        title="83%",
        payload={"target_value": 83, "suffix": "%"},
    )
    kept2 = enforce_beat_dwell_guardrails(
        (shattered,),
        placement_windows=(
            {"start": 0.0, "end": 1.0, "placement": "left"},
            {"start": 1.0, "end": 3.0, "placement": "corner_micro"},
            {"start": 3.0, "end": 4.0, "placement": "left"},
        ),
    )
    assert kept2 == ()
