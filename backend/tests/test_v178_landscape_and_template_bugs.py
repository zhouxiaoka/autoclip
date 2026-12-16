"""Regression tests for v1.7.8 high-signal user bugs (#1005, #1103, #1155, #1158)."""
from __future__ import annotations

from pathlib import Path

from backend.services.studio import creator_pack, packaging_render
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy
from backend.services.studio.models import Packaging, Scene


def _parse_ass_ts(raw: str) -> float:
    h, m, s = raw.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def test_gh1005_landscape_override_clears_portrait_defaults_and_frontend_gates_template():
    """#1005: explicit landscape aspect must override portrait platform defaults end-to-end."""
    base = {
        "id": "d1",
        "title": "Landscape Talk",
        "scenes": [{"id": "s1", "label": "S1", "start": 0.0, "end": 20.0}],
        "aspect": "portrait",
        "layout": "crop",
        "html_template": None,
    }
    draft = _apply_strategy(base, "douyin", aspect_override="landscape")
    assert draft.aspect == "landscape"
    assert draft.layout == "fit"

    # Frontend CreativeImport & BatchVideoImport must not attach portrait html_template when landscape/original is chosen
    repo_root = Path(__file__).resolve().parents[2]
    creative_src = (repo_root / "frontend/src/features/studio/CreativeImport.tsx").read_text(encoding="utf-8")
    batch_src = (repo_root / "frontend/src/features/studio/BatchVideoImport.tsx").read_text(encoding="utf-8")
    assert "options.aspect === 'landscape' || options.aspect === 'original'" in creative_src
    assert "portraitChosen ? templateImportFields(" in creative_src
    assert "snapshot.options.aspect === 'landscape' || snapshot.options.aspect === 'original'" in batch_src


def test_gh1103_podcast_en_pop_chunks_and_same_start_cues_never_overlap():
    """#1103: podcast_en default 'pop' style must clamp +0.05s tail and identical-start cues so captions never overlap."""
    cues = [
        {"start": 0.5, "end": 3.5, "text": "One two three four five six seven eight"},
        {"start": 3.5, "end": 6.0, "text": "Next cue starts right at three point five"},
        {"start": 3.5, "end": 6.5, "text": "Duplicate start timestamp cue"},
    ]
    pkg = Packaging(
        template="podcast_en",
        audience_language="en",
        source_language="en",
        style="pop",
        cues=cues,
    )
    ass = packaging_render.scene_ass(pkg, [Scene(id="s1", start=0.0, end=8.0)], 0)
    layer2 = [line for line in ass.splitlines() if line.startswith("Dialogue: 2,")]
    assert len(layer2) >= 4

    spans = []
    for line in layer2:
        parts = line.split(",", 9)
        spans.append((_parse_ass_ts(parts[1]), _parse_ass_ts(parts[2])))
    spans.sort()
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert e1 <= s2 + 0.015, f"Overlapping podcast_en pop Dialogue lines: ({s1}, {e1}) vs ({s2}, {e2})"


def test_gh1155_streamer_pip_facecam_roi_preserves_headroom_and_face_centering():
    """#1155: _cluster_corner_faces must keep face centered horizontally (no edge-snap slicing) and leave headroom."""
    # Stationary webcam face near left edge (cx=0.16, cy=0.78, w=0.06, h=0.10)
    samples = [[(0.13, 0.73, 0.06, 0.10)] for _ in range(8)]
    roi = creator_pack._cluster_corner_faces(samples, total_frames=8)
    assert roi is not None
    cam_x, cam_y, cam_w, cam_h = roi
    med_cx, med_cy = 0.16, 0.78
    # Face center must sit comfortably inside [28%, 72%] of the PiP box width (not sliced off at right edge)
    rel_x = (med_cx - cam_x) / cam_w
    assert 0.28 <= rel_x <= 0.72, f"Face center off-center in PiP ROI: rel_x={rel_x:.3f}, roi={roi}"
    # Vertical framing should give headroom (face center <= 50% from top unless clamped at bottom edge)
    rel_y = (med_cy - cam_y) / cam_h
    assert rel_y <= 0.65, f"Face pushed too low in PiP ROI: rel_y={rel_y:.3f}, roi={roi}"


def test_gh1158_creator_pack_respects_manual_crop_x_for_gta_wasted_and_streamer_pip():
    """#1158: Creator Pack base video graph must honor user crop_x so shot repositioning works in gta_wasted/streamer_pip."""
    plan = creator_pack.resolve_render_plan(
        theme_id="wasted",
        layout_id="viral_split",
        duration_frames=300,
        camera_mode="none",
    )
    graph_left, label = creator_pack.build_base_video_graph(
        plan, 1920, 1080, scene_start=0.0, scene_end=10.0, crop_x=0.2,
    )
    graph_right, _ = creator_pack.build_base_video_graph(
        plan, 1920, 1080, scene_start=0.0, scene_end=10.0, crop_x=0.8,
    )
    assert label == "base"
    assert "(iw-ow)*0.2000" in graph_left
    assert "(iw-ow)*0.8000" in graph_right
    assert graph_left != graph_right
