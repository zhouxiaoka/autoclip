"""Unit tests for AutoMotion v12 Restrained Cinema A-Roll & Zero-Template Bespoke Code2Motion B-Roll."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from backend.services.studio.automotion.v11.bespoke_broll import (
    BespokeMoment,
    FrameSanityReport,
    build_bespoke_scene_prompt,
    compute_moment_cache_key,
    extract_html_document,
    generate_bespoke_scene_html,
    plan_bespoke_story_moments,
    render_and_critique_bespoke_broll,
    resolve_bespoke_backend,
    validate_scene_html_contract,
)
from backend.services.studio.automotion.v11.editorial_sfx import plan_sfx_events
from backend.services.studio.automotion.v11.editorial_styles import resolve_editorial_master_style
from backend.services.studio.automotion.v11.engine import (
    AutoMotionV11Engine,
    _restrained_zoom_anchors,
    _splice_cutaways,
    select_style_kit,
)
from backend.services.studio.automotion.v11.html_overlay import (
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    WordTiming,
    render_overlay_html,
)

VALID_OFFLINE_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><style>body{margin:0;background:#0b0d12}</style></head>
<body>
<canvas id="c" width="1920" height="1080"></canvas>
<script>
window.__setTime = function(t) {
  const ctx = document.getElementById('c').getContext('2d');
  ctx.fillStyle = '#0b0d12';
  ctx.fillRect(0, 0, 1920, 1080);
  ctx.fillStyle = '#f0b866';
  ctx.fillRect(100 + t * 50, 200, 300, 300);
};
</script>
</body>
</html>"""


def test_validate_scene_html_contract_accepts_clean_offline_scene():
    res = validate_scene_html_contract(VALID_OFFLINE_HTML)
    assert res.ok is True
    assert res.errors == ()


def test_validate_scene_html_contract_rejects_cdn_missing_clock_and_fetch():
    bad_cdn = VALID_OFFLINE_HTML.replace(
        "<meta charset=\"utf-8\">",
        '<script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script>',
    )
    res_cdn = validate_scene_html_contract(bad_cdn)
    assert res_cdn.ok is False
    assert any("external_network_url_forbidden" in e for e in res_cdn.errors)

    no_clock = "<!doctype html><html><body><canvas></canvas></body></html>"
    res_clock = validate_scene_html_contract(no_clock)
    assert res_clock.ok is False
    assert "missing_set_time_clock" in res_clock.errors

    with_fetch = VALID_OFFLINE_HTML.replace("ctx.fillRect", "fetch('/x'); ctx.fillRect")
    res_fetch = validate_scene_html_contract(with_fetch)
    assert res_fetch.ok is False
    assert "network_api_forbidden" in res_fetch.errors


def test_extract_html_document_unwraps_markdown_fence():
    raw = f"Here is your scene:\n```html\n{VALID_OFFLINE_HTML}\n```\nDone."
    extracted = extract_html_document(raw)
    assert extracted.startswith("<!doctype html>")
    assert validate_scene_html_contract(extracted).ok is True


def test_resolve_bespoke_backend_routing_and_safe_none():
    assert resolve_bespoke_backend("auto", codex_bin="/usr/local/bin/codex", openai_key="sk-1") == "codex_cli"
    assert resolve_bespoke_backend("auto", codex_bin="", openai_key="sk-1", gemini_key="g-1") == "openai"
    assert resolve_bespoke_backend("auto", codex_bin="", gemini_key="g-1", anthropic_key="a-1") == "gemini"
    assert resolve_bespoke_backend("auto", codex_bin="", anthropic_key="a-1") == "anthropic"
    assert resolve_bespoke_backend("auto", codex_bin="") is None
    assert resolve_bespoke_backend("anthropic", codex_bin="/usr/local/bin/codex", anthropic_key="a-1") == "anthropic"
    assert resolve_bespoke_backend("gemini", codex_bin="/usr/local/bin/codex", gemini_key="") is None


def test_plan_bespoke_story_moments_is_selective_and_word_snapped():
    # Too short -> 0 moments
    short_cues = [SubtitleCue(1.0, 4.0, "He left millions of dollars behind.")]
    assert plan_bespoke_story_moments(short_cues, duration_sec=9.0) == ()

    # Cluttered source -> 0 moments
    rich_cues = [
        SubtitleCue(0.5, 3.0, "Welcome everyone to the show."),
        SubtitleCue(
            8.0,
            12.0,
            "Actually he ended up leaving 8 million dollars through compounding.",
            words=(
                WordTiming("Actually", 8.0, 8.4),
                WordTiming("8", 9.1, 9.3),
                WordTiming("million", 9.3, 9.8),
            ),
        ),
        SubtitleCue(24.0, 28.0, "The secret mechanism is a 10x shift in focus over 20 years."),
    ]
    assert plan_bespoke_story_moments(rich_cues, duration_sec=36.0, cluttered=True) == ()

    # Mundane cues without turning-point / data signal -> 0 moments ("宁缺毋滥")
    bland_cues = [
        SubtitleCue(3.0, 7.0, "Hello and welcome back to our casual afternoon chat."),
        SubtitleCue(12.0, 16.0, "We are talking about everyday walking around the park."),
    ]
    assert plan_bespoke_story_moments(bland_cues, duration_sec=36.0) == ()

    # Strong story cues -> 2 spaced 3.5-4.5s moments with word-level trigger snapping
    moments = plan_bespoke_story_moments(rich_cues, duration_sec=36.0, title="Quiet Compounding", aspect="16:9")
    assert 1 <= len(moments) <= 2
    for m in moments:
        assert 3.5 <= m.duration <= 4.5
        assert m.cache_key
    # First moment snapped near trigger word "8" (9.1s - 0.08s = 9.02s)
    assert abs(moments[0].start - 9.02) < 0.15


def test_build_bespoke_scene_prompt_enforces_anti_template_and_offline_rules():
    moment = BespokeMoment(
        beat_id="bespoke_0",
        start=9.0,
        end=13.0,
        spoken_text="He quietly compounded millions over decades.",
        visual_concept="Tactile brass key and ledger expanding into a vaulted cathedral of light columns",
        tone="dark",
    )
    prompt = build_bespoke_scene_prompt(moment, aspect="16:9", font_css_href="file:///tmp/fonts.css")
    assert "FORBIDDEN" in prompt
    assert "orange spheres" in prompt
    assert "window.__setTime" in prompt
    assert "1920x1080" in prompt
    assert "file:///tmp/fonts.css" in prompt


def test_generate_bespoke_scene_html_degrades_safely_when_no_backend(tmp_path):
    moment = BespokeMoment("b0", 5.0, 9.0, "Spoken beat", "Concept")
    with patch("backend.services.studio.automotion.v11.bespoke_broll.shutil.which", return_value=None):
        html, backend, err = generate_bespoke_scene_html(moment, aspect="16:9", work_dir=tmp_path)
    assert html is None
    assert backend == ""
    assert err == "no_bespoke_backend_available"


def test_render_and_critique_loop_polishes_caches_and_degrades_safely(tmp_path):
    moment = BespokeMoment(
        beat_id="b0",
        start=6.0,
        end=10.0,
        spoken_text="Compounding 10x over 20 years.",
        visual_concept="Brass key and ascending vault",
        tone="dark",
        cache_key=compute_moment_cache_key(
            spoken_text="Compounding 10x over 20 years.",
            visual_concept="Brass key and ascending vault",
            aspect="16:9",
            duration=4.0,
            tone="dark",
        ),
    )
    cache_dir = tmp_path / "cache"
    preview_calls = []

    def fake_preview(scene_html_path: Path, *, width: int, height: int, timestamps, out_dir: Path):
        preview_calls.append(timestamps)
        paths = []
        reports = []
        for idx, t in enumerate(timestamps):
            p = out_dir / f"p{idx}.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            paths.append(p)
            reports.append(FrameSanityReport(t_sec=t, ok=True, mean_luma=42.0, std_luma=28.0))
        return tuple(paths), tuple(reports), []

    def fake_video(scene_html_path: Path, output_mp4: Path, **kwargs) -> Path:
        output_mp4.write_bytes(b"fake_mp4_bytes")
        return output_mp4

    # 1st run: generates -> 3 previews -> 1 polish round -> re-preview -> renders MP4 -> stores in cache
    res1 = render_and_critique_bespoke_broll(
        moment,
        aspect="16:9",
        work_dir=tmp_path / "run1",
        cache_dir=cache_dir,
        custom_generator=lambda prompt, backend: VALID_OFFLINE_HTML,
        custom_critic=lambda prompt, previews, backend: VALID_OFFLINE_HTML.replace("#f0b866", "#ffd27d"),
        preview_renderer=fake_preview,
        video_renderer=fake_video,
    )
    assert res1.mp4_path is not None and res1.mp4_path.is_file()
    assert res1.critique_rounds == 1
    assert res1.from_cache is False
    assert len(preview_calls) == 2
    assert preview_calls[0] == (0.8, 2.0, 3.4)

    # 2nd run: immediate semantic cache hit
    res2 = render_and_critique_bespoke_broll(
        moment,
        aspect="16:9",
        work_dir=tmp_path / "run2",
        cache_dir=cache_dir,
    )
    assert res2.from_cache is True
    assert res2.mp4_path == res1.mp4_path

    # Black frame -> safe degradation (no crash, mp4_path=None)
    moment_black = BespokeMoment("b1", 12.0, 16.0, "Another beat", "Dark concept", cache_key="blackframe0001")

    def black_preview(scene_html_path: Path, *, width: int, height: int, timestamps, out_dir: Path):
        p = out_dir / "black.png"
        p.write_bytes(b"x")
        return (p,), (FrameSanityReport(t_sec=0.8, ok=False, mean_luma=0.2, std_luma=0.1, reason="black_frame"),), []

    res_black = render_and_critique_bespoke_broll(
        moment_black,
        aspect="16:9",
        work_dir=tmp_path / "run3",
        cache_dir=cache_dir,
        enable_visual_critique=False,
        custom_generator=lambda prompt, backend: VALID_OFFLINE_HTML,
        preview_renderer=black_preview,
        video_renderer=fake_video,
    )
    assert res_black.mp4_path is None
    assert res_black.error is not None and "black_frame" in res_black.error


def test_restrained_cinema_default_has_zero_decorative_overlays_and_028s_splice(tmp_path):
    # 1. Default signature of AutoMotionV11Engine.run_clip uses editorial_mode="restrained_cinema"
    import inspect

    sig = inspect.signature(AutoMotionV11Engine.run_clip)
    assert sig.parameters["editorial_mode"].default == "restrained_cinema"

    # 2. Restrained A-Roll with 0 beats still synthesizes subtle eye-line zoom anchors
    anchors = _restrained_zoom_anchors(30.0, ())
    assert 1 <= len(anchors) <= 3

    # 3. 0.28s cross-dissolve splice graph preserves source PTS clock
    plate_mp4 = tmp_path / "bespoke.mp4"
    plate_mp4.write_bytes(b"mp4")
    beat = OverlayBeat(
        beat_id="bespoke_0",
        kind="bespoke_broll",
        start=10.0,
        end=14.0,
        kicker="STORY",
        title="Quiet Compounding",
        payload={"tone": "light", "backend": "codex_cli"},
    )
    inputs = ["-i", "src.mp4", "-i", "ov.mov"]
    graph, out_label = _splice_cutaways(inputs, "vbase", [(beat, plate_mp4)], 1920, 1080)
    assert "fade=t=in:st=0:d=0.28:alpha=1" in graph
    assert "fade=t=out:st=3.720:d=0.28:alpha=1" in graph
    assert "setpts=PTS-STARTPTS+10.000/TB" in graph
    assert out_label == "cut0"

    # 4. Micro-SFX schedules cut-in whoosh + sub_drop + cut-out whoosh at restrained dB
    sfx_events = plan_sfx_events((beat,))
    assert len(sfx_events) >= 2
    assert all(-26.0 <= ev.gain_db <= -16.0 for ev in sfx_events)
    assert any(ev.wav_path.name == "whoosh_soft.wav" for ev in sfx_events)
    assert any(ev.wav_path.name == "sub_drop_clean.wav" for ev in sfx_events)

    # 5. Frameless subtitle overlay HTML flips ink automatically for light bespoke B-Roll
    scene = HtmlOverlayScene(
        chapter_label="",
        duration_sec=20.0,
        beats=(beat,),
        subtitles=(SubtitleCue(10.2, 13.5, "Millions left behind."),),
        aspect="16:9",
        width=1280,
        height=720,
    )
    html = render_overlay_html(
        scene,
        select_style_kit(kit_id="clean_newsroom"),
        gsap_src="file:///tmp/gsap.min.js",
        master_style=resolve_editorial_master_style(style_id="editorial-magazine"),
    )
    assert '"light": true' in html
    # Zero decorative overlay beat DOM nodes rendered for bespoke_broll
    assert 'id="beat_bespoke_0"' not in html
