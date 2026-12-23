"""Regression tests for Customer #0 Round 4 stress-test fixes:
- Case 16: Corner PiP webcam over screen/UI demo -> ShotFramingSolver routes to `demo_slide` (`fit`),
  while normal solo speakers (Dario/Boris/Karpathy/Cursor fullscreen) stay full-bleed `crop`.
- Case 17: Duration-scaled `packaging_html.budget_seconds(duration)` + multi-slice `ffv1_args()` +
  classic `burn_hook` face-band avoidance + `outputs[].render.warnings` sync.
- Case 18: Non-speech YouTube/ASR stage tags (`[music]`, `[laughter]`, `(applause)`, `♪`, `[音乐]`)
  stripped across `display_text`, `draft_lines`, `slice_srt`, and `overlay_fill`, preserving `[0]`/`[AI]`.
- P2: Chinese `editorial` clip starting at `0:00` shows clip duration (`原片 0:47`) instead of `原片 0:00`.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.services import publish_export, zero_key_pipeline
from backend.services.studio import caption_layout, overlay_fill, packaging, packaging_html, render as studio_render
from backend.services.studio.framing_parts.shot_solver import classify_shot_state, solve_scene_shots
from backend.services.studio.models import Draft, Scene


# ---------------------------------------------------------------------------
# Case 16: Corner PiP over screen/UI demo -> `demo_slide` (`fit`)
# ---------------------------------------------------------------------------

def test_case16_corner_pip_over_screen_demo_routes_to_fit():
    """Cursor screencast (small bottom-right circular webcam + IDE regions) must stay `fit`."""
    pip_samples = [
        {
            "t": float(i),
            "frontal": [{"x": 0.86, "w": 0.06, "top": 0.66, "bottom": 0.80, "motion": 0.45}],
            "turned": [],
            "wide": [],
            "regions": [[0.05, 0.08, 0.72, 0.22], [0.08, 0.28, 0.68, 0.60]],
        }
        for i in range(10)
    ]
    fullscreen_samples = [
        {
            "offset": 33.1 + float(i),
            "t": 33.1 + float(i),
            "frontal": [{"x": 0.50, "w": 0.16, "top": 0.20, "bottom": 0.54, "motion": 12.0}],
            "turned": [],
            "wide": [],
            "regions": [],
        }
        for i in range(8)
    ]

    pip_state = classify_shot_state(pip_samples, 0.0, 18.4, 9 / 16)
    assert pip_state.person_count == "solo"
    assert pip_state.narrative_role == "demo_slide"

    full_state = classify_shot_state(fullscreen_samples, 33.1, 50.0, 9 / 16)
    assert full_state.person_count == "solo"
    assert full_state.narrative_role == "speaking"

    points, states, has_demo = solve_scene_shots(
        [(0.0, 18.4, pip_samples), (33.1, 50.0, fullscreen_samples)],
        9 / 16,
        [],
    )
    assert has_demo is True
    assert points[0]["mode"] == "fit"
    # Second shot (fullscreen presenter at 33.1s+) stays full-bleed `crop`
    second_pts = [p for p in points if float(p["start"]) >= 33.0]
    assert second_pts and all(p.get("mode", "crop") == "crop" for p in second_pts)


def test_case16_normal_solo_interview_never_misclassified_as_pip():
    """Solo interview/keynote speaker (center or off-center upper-middle) must stay `crop`."""
    interview_samples = [
        {
            "t": float(i),
            "frontal": [{"x": 0.62, "w": 0.14, "top": 0.16, "bottom": 0.46, "motion": 12.0}],
            "turned": [],
            "wide": [],
            "regions": [[0.10, 0.80, 0.90, 0.90]],  # burned subtitle band
        }
        for i in range(8)
    ]
    state = classify_shot_state(interview_samples, 0.0, 8.0, 9 / 16)
    assert state.narrative_role == "speaking"


# ---------------------------------------------------------------------------
# Case 17: Duration-scaled budget, multi-slice ffv1, classic hook avoidance, render.warnings sync
# ---------------------------------------------------------------------------

def test_case17_budget_seconds_scales_for_long_clips_and_honors_env(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_TEMPLATE_BUDGET_SEC", raising=False)
    assert packaging_html.budget_seconds() == 90.0
    assert packaging_html.budget_seconds(20.0) == 90.0
    assert packaging_html.budget_seconds(52.0) == 250.0
    assert packaging_html.budget_seconds(200.0) == 300.0

    monkeypatch.setenv("AUTOCLIP_TEMPLATE_BUDGET_SEC", "45")
    assert packaging_html.budget_seconds(52.0) == 45.0

    args = packaging_html.ffv1_args()
    assert "-slices" in args


def test_case17_zero_key_syncs_downgrade_warning_into_render_warnings(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    pid = "proj-c17-warn"
    raw = tmp_path / "projects" / pid / "raw"
    raw.mkdir(parents=True)
    (raw / "input.mp4").write_bytes(b"fake-mp4")

    monkeypatch.setattr(studio_render, "_probe", lambda _p: {"duration": 60.0, "width": 1920, "height": 1080, "fps": 30.0})
    monkeypatch.setattr(studio_render, "_source_duration_for_render", lambda _p, _i: 60.0)
    monkeypatch.setattr(studio_render, "clamp_scenes_to_video_stream", lambda scenes, _i: scenes)
    monkeypatch.setattr(studio_render, "validate_scenes", lambda _s, _d: None)
    monkeypatch.setattr(zero_key_pipeline, "_render_local_cover", lambda *_a, **_kw: None)

    def fake_render(project_id, video_path, draft, job_id, _cb, **kwargs):
        out_dir = tmp_path / "projects" / project_id / "output" / "studio"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{job_id}.mp4").write_bytes(b"mp4")
        return {
            "ok": True,
            "template": "classic",
            "requested_template": "editorial",
            "template_render": {
                "template": "classic",
                "requested_template": "editorial",
                "downgraded": True,
                "downgrade_reason": "over_budget",
                "failure_reason": "none",
                "outcome": "downgraded",
            },
            "warnings": [],
        }

    monkeypatch.setattr(studio_render, "render_draft", fake_render)
    res = zero_key_pipeline.render_from_plan(
        pid,
        {
            "clips": [{"id": "c1", "title": "All-In", "start": 0.0, "end": 52.0}],
            "platforms": ["youtube_shorts"],
            "template": "editorial",
        },
        export_kits=False,
    )
    assert any("over_budget" in w for w in res["warnings"])
    assert any("over_budget" in w for w in res["outputs"][0]["warnings"])
    assert any("over_budget" in w for w in res["outputs"][0]["render"]["warnings"])


# ---------------------------------------------------------------------------
# Case 18: Non-speech auto-caption noise tags ([music], [laughter], ♪, [音乐])
# ---------------------------------------------------------------------------

def test_case18_non_speech_tags_stripped_without_harming_normal_brackets():
    assert caption_layout.display_text(">> [laughter]") == ""
    assert caption_layout.display_text("[music]") == ""
    assert caption_layout.display_text("[Upbeat Music]") == ""
    assert caption_layout.display_text("♪ music playing ♪") == ""
    assert caption_layout.display_text("[音乐]") == ""
    assert caption_layout.display_text("（掌声）") == ""
    assert caption_layout.display_text("And then [laughter] everybody agreed.") == "And then everybody agreed."
    assert caption_layout.display_text("Access array[0] and [AI] models (2026).") == "Access array[0] and [AI] models (2026)."

    entries = [
        {"start_time": "00:00:01,000", "end_time": "00:00:03,000", "text": ">> [laughter]"},
        {"start_time": "00:00:04,000", "end_time": "00:00:07,000", "text": "[music] Welcome back to the show!"},
        {"start_time": "00:00:08,000", "end_time": "00:00:10,000", "text": "We benchmarked [AI] index [0]."},
    ]
    rows = packaging.draft_lines(entries, [{"start": 0.0, "end": 12.0}])
    assert len(rows) == 2
    assert rows[0]["text"] == "Welcome back to the show!"
    assert rows[1]["text"] == "We benchmarked [AI] index [0]."

    srt = publish_export.slice_srt(entries, start=0.0, end=12.0)
    assert "[laughter]" not in srt
    assert "[music]" not in srt
    assert "Welcome back to the show!" in srt
    assert "[AI]" in srt and "[0]" in srt

    fill = overlay_fill.build_fill(
        {
            "template": "editorial",
            "audience_language": "en",
            "source_language": "en",
            "captions_enabled": True,
            "cues": [
                {"start": 1.0, "end": 3.0, "text": ">> [laughter]"},
                {"start": 4.0, "end": 7.0, "text": "[music] Welcome back to the show!"},
            ],
            "title_lines": ["All-In"],
        },
        duration=10.0,
        fps=30,
        template="editorial",
        scenes=[Scene(id="s1", label="s1", start=0.0, end=10.0)],
        subtitle_mode="single",
    )
    rendered = " ".join(
        seg.get("s", "") for m in (fill.get("moments") or []) for seg in (m.get("zh") or [])
    )
    assert "[laughter]" not in rendered and "[music]" not in rendered
    assert "Welcome back" in rendered


# ---------------------------------------------------------------------------
# P2: Chinese editorial 0:00 fallback to clip duration
# ---------------------------------------------------------------------------

def test_editorial_template_js_avoids_zero_duration_label():
    js = Path("backend/assets/templates/editorial/template.js").read_text(encoding="utf-8")
    assert "function formatTc(" in js
    assert 'tc === "0:00"' in js
