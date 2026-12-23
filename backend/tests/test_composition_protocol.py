"""Unit tests for v1.8.2 Phase 2A Frame Composition Protocol."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services.studio.composition_protocol import (
    OccupiedRectsReport,
    ProtectedRegion,
    normalize_occupied_rects,
    project_source_region_to_canvas,
)
from backend.services.studio.framing_parts.evidence import classify_protected_regions


REPO_ROOT = Path(__file__).resolve().parents[2]
LAYER_RENDERER_JS = (
    REPO_ROOT
    / "backend"
    / "services"
    / "studio"
    / "templates"
    / "cloner_parts"
    / "assets"
    / "layer_renderer.js"
)
SYNTHESIS_PY = (
    REPO_ROOT
    / "backend"
    / "services"
    / "studio"
    / "templates"
    / "cloner_parts"
    / "synthesis_and_preview.py"
)


class TestNormalizeOccupiedRects:
    def test_sdk_xywh_pixels_normalized(self):
        raw = [
            {"slot": "caption", "x": 108, "y": 1440, "w": 864, "h": 192},
            {"slot": "hook_title", "x": 54, "y": 192, "w": 972, "h": 192},
        ]
        report = normalize_occupied_rects(raw, canvas_w=1080, canvas_h=1920, has_rendered_layers=True)
        assert isinstance(report, OccupiedRectsReport)
        assert report.status == "reported"
        assert report.is_verified_clear() is True
        assert len(report.rects) == 2

        cap, title = report.rects
        assert cap.kind == "caption"
        assert cap.slot == "caption"
        assert cap.x == pytest.approx(0.1, abs=1e-4)
        assert cap.y == pytest.approx(0.75, abs=1e-4)
        assert cap.w == pytest.approx(0.8, abs=1e-4)
        assert cap.h == pytest.approx(0.1, abs=1e-4)

        assert title.kind == "title"
        assert title.slot == "hook_title"

    def test_motion_kit_width_height_pixels_normalized(self):
        raw = [
            {"id": "speaker_badge", "x": 192, "y": 108, "width": 384, "height": 108},
            {"id": "progress_bar", "x": 0, "y": 1026, "width": 1920, "height": 54},
        ]
        report = normalize_occupied_rects(raw, canvas_w=1920, canvas_h=1080, has_rendered_layers=True)
        assert report.status == "reported"
        assert report.is_verified_clear() is True
        assert len(report.rects) == 2
        assert report.rects[0].kind == "badge"
        assert report.rects[0].x == pytest.approx(0.1, abs=1e-4)
        assert report.rects[0].w == pytest.approx(0.2, abs=1e-4)
        assert report.rects[1].kind == "decoration"
        assert report.rects[1].h == pytest.approx(0.05, abs=1e-4)

    def test_already_normalized_coords_preserved(self):
        raw = [{"slot": "caption_zh", "kind": "caption", "x": 0.1, "y": 0.8, "w": 0.8, "h": 0.1}]
        report = normalize_occupied_rects(raw, canvas_w=1080, canvas_h=1920)
        assert report.status == "reported"
        assert len(report.rects) == 1
        assert report.rects[0].x == pytest.approx(0.1, abs=1e-4)
        assert report.rects[0].y == pytest.approx(0.8, abs=1e-4)

    def test_empty_with_rendered_layers_is_empty_unverified(self):
        """Anti-spoofing: empty [] when layers rendered must NOT pass as verified clear."""
        report = normalize_occupied_rects([], canvas_w=1080, canvas_h=1920, has_rendered_layers=True)
        assert report.status == "empty_unverified"
        assert report.is_verified_clear() is False
        assert report.rects == ()

    def test_empty_without_rendered_layers_is_reported(self):
        report = normalize_occupied_rects([], canvas_w=1080, canvas_h=1920, has_rendered_layers=False)
        assert report.status == "reported"
        assert report.is_verified_clear() is True
        assert report.rects == ()

    def test_missing_hook_or_none_is_unsupported(self):
        r1 = normalize_occupied_rects(None, canvas_w=1080, canvas_h=1920)
        r2 = normalize_occupied_rects([], canvas_w=1080, canvas_h=1920, hook_present=False)
        assert r1.status == "unsupported"
        assert r1.is_verified_clear() is False
        assert r2.status == "unsupported"
        assert r2.is_verified_clear() is False


class TestProjectSourceRegionToCanvas:
    def test_crop_mode_center_region_projects_cleanly(self):
        # 16:9 (1920x1080) -> 9:16 (1080x1920) center crop:
        # scale = 1920 / 1080 = 16/9; sw = 3413.33, ox = (3413.33 - 1080) * 0.5 = 1166.67
        # center x=0.5 in source maps to x=0.5 in canvas
        region = ProtectedRegion(x=0.45, y=0.20, w=0.10, h=0.20, kind="face", source="framing_face")
        projected = project_source_region_to_canvas(
            region,
            crop_x=0.5,
            fraction=0.3164,
            mode="crop",
            source_w=1920,
            source_h=1080,
            canvas_w=1080,
            canvas_h=1920,
        )
        assert projected is not None
        assert projected.kind == "face"
        assert projected.x + projected.w * 0.5 == pytest.approx(0.5, abs=1e-3)
        assert projected.y == pytest.approx(0.20, abs=1e-3)
        assert projected.h == pytest.approx(0.20, abs=1e-3)
        # width expands by ~ (3413.33 / 1080) = 3.1605x
        assert projected.w == pytest.approx(0.316, abs=5e-3)

    def test_crop_mode_offscreen_region_returns_none(self):
        region = ProtectedRegion(x=0.02, y=0.75, w=0.10, h=0.10, kind="nameplate_lower_third")
        projected = project_source_region_to_canvas(
            region,
            crop_x=0.5,
            fraction=0.3164,
            mode="crop",
            source_w=1920,
            source_h=1080,
            canvas_w=1080,
            canvas_h=1920,
        )
        assert projected is None

    def test_fit_mode_letterbox_projection(self):
        # 16:9 (1920x1080) fitted inside 9:16 (1080x1920):
        # scale = 1080 / 1920 = 0.5625; fw = 1080, fh = 607.5; oy = (1920 - 607.5)/2 = 656.25
        # y=0..1 in source maps to [656.25/1920, 1263.75/1920] = [0.3418, 0.6582]
        region = ProtectedRegion(x=0.10, y=0.80, w=0.80, h=0.15, kind="burned_caption")
        projected = project_source_region_to_canvas(
            region,
            crop_x=0.5,
            fraction=1.0,
            mode="fit",
            source_w=1920,
            source_h=1080,
            canvas_w=1080,
            canvas_h=1920,
        )
        assert projected is not None
        assert projected.x == pytest.approx(0.10, abs=1e-3)
        assert projected.w == pytest.approx(0.80, abs=1e-3)
        expected_y = (656.25 + 0.80 * 607.5) / 1920.0
        expected_h = (0.15 * 607.5) / 1920.0
        assert projected.y == pytest.approx(expected_y, abs=1e-3)
        assert projected.h == pytest.approx(expected_h, abs=1e-3)


class TestClassifyProtectedRegions:
    def test_distinguishes_four_region_kinds(self):
        raw_boxes = [
            [0.20, 0.82, 0.80, 0.90],  # centered wide lower band -> burned_caption
            [0.04, 0.72, 0.28, 0.82],  # left corner lower-third -> nameplate_lower_third
            [0.10, 0.20, 0.75, 0.55],  # large content block -> slide_or_demo
            [0.35, 0.50, 0.55, 0.65],  # compact mid-frame prop -> subject
        ]
        classified = classify_protected_regions(raw_boxes)
        assert [r.kind for r in classified] == [
            "burned_caption",
            "nameplate_lower_third",
            "slide_or_demo",
            "subject",
        ]
        assert all(0.0 < r.confidence <= 1.0 for r in classified)


class TestStyleCloneOccupiedRects:
    def test_synthesis_does_not_hardcode_empty_occupied_rects(self):
        src = SYNTHESIS_PY.read_text(encoding="utf-8")
        assert "window.occupiedRects = function () {{ return []; }};" not in src
        assert "lastRects" in src
        assert "lastBackRects" in src

    @pytest.mark.skipif(shutil.which("node") is None, reason="node binary not available")
    def test_layer_renderer_emits_non_empty_layer_rects(self):
        layer_js = LAYER_RENDERER_JS.read_text(encoding="utf-8")
        harness = f"""
{layer_js}
const mctx = {{ font: '', measureText: (s) => ({{ width: String(s || '').length * 24 }}) }};
const res = renderStyleLayers({{
  CFG: {{
    captionY: 0.78,
    captionPx: 68,
    captionRows: 2,
    headerStyle: 'pill_hook',
    fontFamily: 'sans-serif',
    textColor: '#FFFFFF',
    accentColor: '#FFD400',
    spec: {{
      motion: {{ heading_ms: null, kicker_ms: null }},
      geometry: {{ align: 'center', anchor_y: 0.78, max_rows: 2, line_height: 1.25 }},
      font: {{ italic: false, weight: 800, family: 'sans-serif', size_px: 68 }},
    }},
    layers: [
      {{ role: 'kicker', y: 0.14, x: 0.5, width: 0.8, size: 36, weight: 700, align: 'center', color: '#FFD400', width_scale: 1, track_em: 0, stroke_px: 0, line_height: 1.2 }},
      {{ role: 'title', y: 0.22, x: 0.5, width: 0.85, size: 64, weight: 900, align: 'center', color: '#FFFFFF', width_scale: 1, track_em: 0, stroke_px: 0, line_height: 1.15 }},
    ],
  }},
  state: {{ title_lines: ['Hook Title'], kicker: 'KICKER' }},
  t: 1.0,
  W: 1080,
  H: 1920,
  isLandscape: false,
  fScale: 1.0,
  lines: ['Hook Title'],
  topText: 'Hook Title',
  parts: [],
  mctx,
  esc: (s) => String(s || ''),
}});
console.log(JSON.stringify(res.layerRects));
"""
        proc = subprocess.run(
            ["node", "-e", harness],
            check=True,
            capture_output=True,
            text=True,
        )
        rects = json.loads(proc.stdout.strip())
        assert isinstance(rects, list)
        assert len(rects) >= 2
        report = normalize_occupied_rects(rects, canvas_w=1080, canvas_h=1920, has_rendered_layers=True)
        assert report.status == "reported"
        assert report.is_verified_clear() is True
        assert any(r.kind == "caption" for r in report.rects)
        assert any(r.kind == "title" for r in report.rects)


class TestTemplateProtocolCensus:
    def test_builtin_and_style_clone_have_no_spoof_empty(self):
        import importlib.util
        import sys

        census_path = REPO_ROOT / "scripts" / "audit_template_protocol_census.py"
        spec = importlib.util.spec_from_file_location("audit_template_protocol_census", census_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)

        rows = mod.scan_builtin_templates() + mod.scan_shared_runtimes() + mod.scan_style_clone()
        spoofed = [r.template_id for r in rows if r.status == "spoof_empty"]
        assert spoofed == []
        style_clone_rows = [r for r in rows if r.source == "style_clone"]
        assert len(style_clone_rows) == 1
        assert style_clone_rows[0].status == "protocol_ready"
