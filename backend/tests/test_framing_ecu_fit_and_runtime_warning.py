"""TDD regression tests for Case 07 (ECU fit guard), Case 06/09 (framing_runtime_missing warning), and Case 08 (street EN paging)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from backend.services import zero_key_pipeline
from backend.services.studio.framing_parts.geometry import window_fraction
from backend.services.studio.framing_parts.speaker_tracking import frame_observed
from backend.services.studio.models import Draft, Packaging, Scene
from backend.services.studio.overlay_fill import build_fill


# ---------------------------------------------------------------------------
# Case 07: Extreme Close-Up (ECU) single-face auto-fit guard
# ---------------------------------------------------------------------------

def test_extreme_closeup_wide_face_switches_to_fit_instead_of_chopping_head():
    """16:9 -> 9:16 crop window is 31.6% wide; a 26% wide ECU face (>72% of window) must vote fit."""
    frac = window_fraction(1920, 1080, 1080, 1920)  # ~0.3164
    samples = [
        {
            "offset": float(i) * 0.5,
            "t": float(i) * 0.5,
            "frontal": [{"x": 0.5, "w": 0.26, "top": 0.08, "bottom": 0.62, "motion": 6.0, "area": 1000.0, "score": 0.95}],
            "turned": [],
            "wide": [],
        }
        for i in range(6)
    ]
    points = frame_observed(samples, shot_start=0.0, shot_length=3.0, fraction=frac, cues=[], binding={})
    assert points and all(p["mode"] == "fit" for p in points)


def test_extreme_closeup_top_edge_tall_face_switches_to_fit():
    """A tall face touching the very top edge (top < 0.03, height >= 0.45) must vote fit."""
    frac = window_fraction(1920, 1080, 1080, 1920)
    samples = [
        {
            "offset": float(i) * 0.5,
            "t": float(i) * 0.5,
            "frontal": [{"x": 0.5, "w": 0.20, "top": 0.01, "bottom": 0.50, "motion": 5.0, "area": 900.0, "score": 0.95}],
            "turned": [],
            "wide": [],
        }
        for i in range(6)
    ]
    points = frame_observed(samples, shot_start=0.0, shot_length=3.0, fraction=frac, cues=[], binding={})
    assert points and all(p["mode"] == "fit" for p in points)


def test_normal_medium_closeup_still_crops_normally():
    """Normal medium close-up (w=0.14 < 0.316*0.72, top=0.18) must keep crop mode."""
    frac = window_fraction(1920, 1080, 1080, 1920)
    samples = [
        {
            "offset": float(i) * 0.5,
            "t": float(i) * 0.5,
            "frontal": [{"x": 0.35, "w": 0.14, "top": 0.18, "bottom": 0.42, "motion": 6.0, "area": 400.0, "score": 0.95}],
            "turned": [],
            "wide": [],
        }
        for i in range(6)
    ]
    points = frame_observed(samples, shot_start=0.0, shot_length=3.0, fraction=frac, cues=[], binding={})
    assert points and any(p["mode"] == "crop" for p in points)


# ---------------------------------------------------------------------------
# Case 06/09: Explicit framing_runtime_missing warning in zero_key_pipeline
# ---------------------------------------------------------------------------

def test_zero_key_portrait_framing_emits_explicit_warning_when_runtime_missing(monkeypatch):
    from backend.services.studio import framing

    monkeypatch.setattr(framing, "is_installed", lambda: False)
    draft = Draft(
        id="d1",
        title="Test",
        scenes=[Scene(id="s1", start=0.0, end=5.0)],
        aspect="portrait",
        layout="crop",
    )
    warnings: list[str] = []
    out = zero_key_pipeline._apply_zero_key_portrait_framing(
        Path("/tmp/fake.mp4"),
        draft,
        {"width": 1920, "height": 1080},
        None,
        warnings_out=warnings,
    )
    assert out is draft
    assert any("framing_runtime_missing" in w for w in warnings)


# ---------------------------------------------------------------------------
# Case 08: street English caption paging keeps natural multi-word phrases
# ---------------------------------------------------------------------------

def test_street_english_caption_paging_not_fragmented():
    pkg = Packaging(
        version=2,
        template="street",
        audience_language="en",
        title_lines=["Test"],
        cues=[{
            "start": 0.0,
            "end": 8.0,
            "text": (
                "For me, I would say that I have always had the view that if you try to give a balanced view, "
                "you put all the cards there, those cards speak for themselves."
            ),
        }],
    )
    fill = build_fill(pkg, 8.0, template="street", scenes=[Scene(id="a", start=0.0, end=8.0)])
    screens = [z["s"] for m in fill["moments"] for z in m["zh"]]
    assert screens
    assert "For me" not in screens
    assert "say that I" not in screens
    assert all(len(s.split()) >= 4 for s in screens)
