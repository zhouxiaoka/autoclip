"""Comprehensive tests for AutoMotion AI Dynamic Diagram (Beta) backend wiring."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.event_catalog import validate_event
from backend.services.studio import jobs, packaging_html, store
from backend.services.studio.automotion import ink_render
from backend.services.studio.automotion.studio_bridge import CutawayInterval, LayeredCutawayResult
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.models import Draft, Scene


def _safe_shot_state(start: float = 0.0, end: float = 12.0, **overrides):
    row = {
        "shot_start": start,
        "shot_end": end,
        "person_count": "solo",
        "shot_scale": "medium",
        "narrative_role": "speaking",
        "primary_subject": "face",
        "speaker_confidence": "high",
        "active_speaker": "Host",
        "protection_known": True,
        "protected_regions": [],
    }
    row.update(overrides)
    return row


def _setup_studio_project(
    tmp_path: Path,
    monkeypatch,
    *,
    project_id: str = "proj-am-beta",
    variant_id: str = "var-1",
    aspect: str = "portrait",
    template_id: str = "editorial",
    shot_states: list[dict] | None = None,
    cues: list[dict] | None = None,
):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)
    proj_dir = store.directory(project_id)
    (proj_dir / "raw").mkdir(parents=True, exist_ok=True)
    (proj_dir / "metadata").mkdir(parents=True, exist_ok=True)
    (proj_dir / "output" / "studio").mkdir(parents=True, exist_ok=True)

    video = proj_dir / "raw" / "input.mp4"
    video.write_bytes(b"fake-source-video")
    orig_job_id = "orig-job-1"
    orig_mp4 = proj_dir / "output" / "studio" / f"{orig_job_id}.mp4"
    orig_mp4.write_bytes(b"original-final-mp4-bytes")

    width, height = (1920, 1080) if aspect == "landscape" else (1080, 1920)
    scene = Scene(
        id="s1",
        start=0.0,
        end=12.0,
        shot_states=shot_states if shot_states is not None else [_safe_shot_state(0.0, 12.0)],
    )
    draft = Draft(
        id="draft-1",
        title="增长三步法",
        hook="核心增长指标对比",
        aspect=aspect,
        language="zh",
        subtitles=True,
        scenes=[scene],
    )
    srt_cues = cues or [
        {"start": 0.5, "end": 3.0, "text": "先看第一个核心指标增长了百分之四十"},
        {"start": 3.0, "end": 7.5, "text": "营收从十万涨到一百万，翻了十倍"},
        {"start": 7.5, "end": 11.0, "text": "这就是结构化复利的威力"},
    ]
    srt_lines = []
    for idx, cue in enumerate(srt_cues, start=1):
        def _tc(sec: float) -> str:
            ms = int(round(sec * 1000))
            s, ms = divmod(ms, 1000)
            m, s = divmod(s, 60)
            h, m = divmod(m, 60)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        srt_lines.append(f"{idx}\n{_tc(cue['start'])} --> {_tc(cue['end'])}\n{cue['text']}\n")
    (proj_dir / "raw" / "input.srt").write_text("\n".join(srt_lines), encoding="utf-8")

    store.write(
        project_id,
        {
            "drafts": [draft.model_dump()],
            "events": [],
            "jobs": [
                {
                    "job_id": orig_job_id,
                    "draft_id": draft.id,
                    "status": "completed",
                    "snapshot": draft.model_dump(),
                    "result": {
                        "title": draft.title,
                        "duration": 12.0,
                        "width": width,
                        "height": height,
                        "template_render": {"template": template_id, "outcome": "completed"},
                    },
                }
            ],
            "output_variants": [
                {
                    "id": variant_id,
                    "draft_id": draft.id,
                    "strategy_id": "xiaohongshu" if aspect == "portrait" else "youtube",
                    "aspect": aspect,
                    "status": "completed",
                    "render_job_id": orig_job_id,
                    "html_template": template_id,
                }
            ],
            "analysis": {"status": "completed"},
            "generation": {"status": "completed", "features": {"pkg_templates_v1": True}},
        },
    )
    return project_id, variant_id, orig_job_id, orig_mp4, video


def _valid_mock_director_response(prompt: str, data: dict, *, timeout_s: float = 25.0):
    windows = data.get("windows") or {}
    assert windows, f"expected eligible windows in director payload, got {data}"
    win_id = next(iter(windows))
    win = windows[win_id]
    cue_id = win["cues"][0]
    transcript = data.get("transcript") or {}
    cue_text = str((transcript.get(cue_id) or [0, "核心指标"])[1])
    # Pick a short literal substring from the spoken cue to satisfy literal grounding.
    label = cue_text[:8].strip() or "核心指标"
    return {
        "scenes": [
            {
                "window": win_id,
                "kind": "metric",
                "relation": "focus",
                "beats": [
                    {"cue": cue_id, "label": label, "detail": ""},
                ],
                "axis": "horizontal",
                "emphasis": 0,
                "sweep": "inward",
                "curvature": 0.2,
                "reason": "Highlight the key spoken metric.",
            }
        ]
    }


def test_full_prepare_render_layered_hook_produces_new_enhanced_job_preserving_original(tmp_path, monkeypatch):
    """End-to-end worker flow: prepare -> render -> layered hook -> new enhanced_job_id without touching original."""
    pid, vid, orig_job_id, orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)

    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: _valid_mock_director_response)
    monkeypatch.setattr(
        packaging_html,
        "measure_template_occupancy",
        lambda _tpl, _fill, windows, **_kw: [
            {
                "start": a,
                "end": b,
                "occupied": {
                    "status": "reported",
                    "has_rendered_layers": True,
                    "rects": [{"kind": "caption", "slot": "subtitle", "x": 0.05, "y": 0.81, "w": 0.90, "h": 0.06}],
                },
            }
            for a, b in windows
        ],
    )

    def fake_ink_render(cut, direction, target: Path, theme: dict):
        target.write_bytes(b"fake-ink-cutaway-mp4")

    monkeypatch.setattr(ink_render, "render", fake_ink_render)
    monkeypatch.setattr(
        ab,
        "_render_clean_layered_plate",
        lambda _pid, _vid, _draft, dest, **_kw: (dest.write_bytes(b"clean-live-plate"), dest)[1],
    )

    fake_overlay = tmp_path / "overlay.mkv"
    fake_overlay.write_bytes(b"fake-ffv1-overlay")
    seen_overlay_intervals = []

    def fake_prepare_overlay(*args, **kwargs):
        seen_overlay_intervals.append(kwargs.get("automotion_intervals"))
        return packaging_html.OverlayJob(
            fake_overlay, "editorial", False, "none", "none", "completed", requested_template="editorial"
        )

    monkeypatch.setattr(packaging_html, "prepare_overlay", fake_prepare_overlay)
    monkeypatch.setattr(
        ab,
        "_composite_single_caption_pass",
        lambda plate_in, out_mp4, **_kw: (
            out_mp4.write_bytes(b"enhanced-final-mp4-bytes"),
            {"status": "enhanced", "width": 1080, "height": 1920, "duration": 12.0, "audio": True},
        )[1],
    )
    monkeypatch.setattr(
        "backend.services.studio.audio.has_audio",
        lambda _v: True,
    )

    hook_calls = []

    def fake_hook(**kwargs):
        hook_calls.append(kwargs)
        out_plate = Path(kwargs["output_path"])
        out_plate.write_bytes(b"substituted-plate")
        kwargs["caption_pass_fn"](out_plate, Path(kwargs["final_output_path"]))
        return LayeredCutawayResult(
            outcome="applied",
            stage="layered",
            caption_owner="html_template",
            output_path=out_plate,
            original_plate_path=Path(kwargs["live_plate_path"]),
            applied_intervals=tuple(kwargs["intervals"]),
            clock=kwargs["clock"],
            reason="ok",
        )

    monkeypatch.setattr(jobs, "apply_layered_cutaway_hook", fake_hook)

    # Set initial running state as request_automotion_beta would
    run_token = "run-e2e-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )

    ab._run_automotion_beta_job(pid, vid, run_token)

    saved = store.read(pid)
    variant = saved["output_variants"][0]
    # 1. Original render_job_id and MP4 are 100% untouched
    assert variant["render_job_id"] == orig_job_id
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"
    # 2. automotion_beta settled to enhanced with a brand-new enhanced_job_id
    am = variant["automotion_beta"]
    assert am["status"] == "enhanced"
    assert am["active_version"] == "enhanced"
    assert am["enhanced_job_id"] and am["enhanced_job_id"] != orig_job_id
    assert am["cutaway_count"] == 1
    assert am["template_id"] == "editorial"
    assert am["prepare_receipt"]["status"] == "enhanced"
    assert am["export_receipt"]["applied"] is True
    assert (store.directory(pid) / "output" / "studio" / f"{am['enhanced_job_id']}.mp4").is_file()
    # 3. Overlay received half-open caption_only intervals
    assert seen_overlay_intervals and len(seen_overlay_intervals[0]) == 1
    # 4. Hook received stage="layered" and enabled=True
    assert len(hook_calls) == 1
    assert hook_calls[0]["stage"] == "layered"
    assert hook_calls[0]["enabled"] is True


def test_protected_demo_shot_keeps_live_with_zero_llm_calls(tmp_path, monkeypatch):
    """Protected / demo_slide shots must settle to kept_live with zero LLM invocations."""
    pid, vid, orig_job_id, orig_mp4, _video = _setup_studio_project(
        tmp_path,
        monkeypatch,
        shot_states=[
            _safe_shot_state(
                0.0,
                12.0,
                narrative_role="demo_slide",
                protected_regions=[{"kind": "slide_or_demo", "x": 0.1, "y": 0.1, "w": 0.8, "h": 0.6}],
            )
        ],
    )
    llm_calls = []

    def fail_if_called(prompt, data, *, timeout_s=25.0):
        llm_calls.append(prompt)
        raise AssertionError("LLM must not be called when all shots are protected")

    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: fail_if_called)

    run_token = "run-protected-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert llm_calls == []
    assert am["status"] == "kept_live"
    assert am["active_version"] == "original"
    assert am["reason"] == "demo_preserved"
    assert am["enhanced_job_id"] is None
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_llm_timeout_keeps_live_and_preserves_original(tmp_path, monkeypatch):
    """A provider exceeding the 25s budget must settle cleanly to kept_live (llm_timeout)."""
    pid, vid, _orig_job_id, orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "AUTOMOTION_BETA_BUDGET_SEC", 0.25)

    def slow_llm(prompt, data, *, timeout_s=25.0):
        time.sleep(0.8)
        return _valid_mock_director_response(prompt, data, timeout_s=timeout_s)

    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: slow_llm)
    run_token = "run-timeout-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert am["status"] == "kept_live"
    assert am["reason"] == "llm_timeout"
    assert am["active_version"] == "original"
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_occupied_rect_collision_rejects_cutaway_and_preserves_original(tmp_path, monkeypatch):
    """If an older template ignores caption_only and reports a colliding top hook, preserve original."""
    pid, vid, _orig_job_id, orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: _valid_mock_director_response)
    # Simulate an uncooperative template reporting a top hook colliding with y=[0, 0.74]
    monkeypatch.setattr(
        packaging_html,
        "measure_template_occupancy",
        lambda _tpl, _fill, windows, **_kw: [
            {
                "start": a,
                "end": b,
                "occupied": {
                    "status": "reported",
                    "has_rendered_layers": True,
                    "rects": [{"kind": "title", "slot": "hook", "x": 0.05, "y": 0.08, "w": 0.90, "h": 0.18}],
                },
            }
            for a, b in windows
        ],
    )
    run_token = "run-collision-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert am["status"] == "kept_live"
    assert am["reason"] == "unsafe_composition"
    assert am["active_version"] == "original"
    assert am["enhanced_job_id"] is None
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_unsupported_template_keeps_live_without_llm(tmp_path, monkeypatch):
    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(
        tmp_path, monkeypatch, template_id="unknown_custom_tpl"
    )
    # Bypass host fallback to verify ink_bridge itself still rejects unknown templates without calling LLM
    monkeypatch.setattr(ab, "_resolve_variant_template_id", lambda *_a, **_k: "unknown_custom_tpl")
    called = []
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: lambda *a, **k: called.append(1))
    run_token = "run-unsupported-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert called == []
    assert am["status"] == "kept_live"
    assert am["reason"] == "unsupported_template"
    assert am["active_version"] == "original"


def test_request_automotion_beta_idempotent_and_version_switch_persists(tmp_path, monkeypatch):
    """POST trigger is idempotent while running; PUT version persists across re-reads and validates MP4."""
    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args, **kwargs):
            submitted.append((fn, args, kwargs))

    monkeypatch.setattr(jobs, "render_executor", FakeExecutor())

    first = ab.request_automotion_beta(pid, vid)
    assert first["variant_id"] == vid
    assert first["automotion_beta"]["status"] == "running"
    assert len(submitted) == 1

    # Second call while running is idempotent (no duplicate submit)
    second = ab.request_automotion_beta(pid, vid)
    assert second["automotion_beta"]["status"] == "running"
    assert len(submitted) == 1

    # Switching to enhanced before MP4 exists must fail
    with pytest.raises(Exception):
        ab.switch_automotion_beta_version(pid, vid, "enhanced")

    # Simulate completed enhanced MP4 on disk
    enhanced_id = "enh-job-999"
    (store.directory(pid) / "output" / "studio" / f"{enhanced_id}.mp4").write_bytes(b"enhanced-video")
    store.change(
        pid,
        lambda d: d["output_variants"][0]["automotion_beta"].update(
            status="enhanced",
            active_version="enhanced",
            enhanced_job_id=enhanced_id,
        ),
    )

    sw_orig = ab.switch_automotion_beta_version(pid, vid, "original")
    assert sw_orig["automotion_beta"]["active_version"] == "original"
    assert store.read(pid)["output_variants"][0]["automotion_beta"]["active_version"] == "original"

    sw_enh = ab.switch_automotion_beta_version(pid, vid, "enhanced")
    assert sw_enh["automotion_beta"]["active_version"] == "enhanced"
    assert store.read(pid)["output_variants"][0]["automotion_beta"]["active_version"] == "enhanced"


def test_startup_recovery_clears_stale_running_automotion_beta(tmp_path, monkeypatch):
    """Restart recovery must settle stale automotion_beta.status=='running' from a dead instance to fallback."""
    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {
                "status": "running",
                "active_version": "original",
                "enhanced_job_id": None,
                "instance": "dead-previous-instance-id",
                "_run_token": "stale-token",
            },
        ),
    )

    recovered = store.recover(pid)
    am = recovered["output_variants"][0]["automotion_beta"]
    assert am["status"] == "fallback"
    assert am["stage"] == ""
    assert am["active_version"] == "original"
    assert am["reason"] == "service_restarted"
    assert "instance" not in am
    assert "_run_token" not in am


def test_preflight_llm_not_configured_returns_precise_reason_with_zero_llm_calls(tmp_path, monkeypatch):
    """Unconfigured text LLM must fail fast with reason='llm_not_configured' and zero LLM spend."""
    pid, vid, _orig_job_id, orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    fake_mgr = SimpleNamespace(_snapshot_call_route=lambda: SimpleNamespace(provider=None))
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: fake_mgr)
    # Restore real _is_llm_ready so we test the actual provider check
    monkeypatch.setattr(
        ab,
        "_is_llm_ready",
        lambda: fake_mgr._snapshot_call_route().provider is not None,
    )
    called = []
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: lambda *a, **k: called.append(1))

    run_token = "run-preflight-llm"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert called == []
    assert am["status"] == "fallback"
    assert am["reason"] == "llm_not_configured"
    assert am["stage"] == ""
    assert am["active_version"] == "original"
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_preflight_missing_packaging_runtime_returns_precise_reason_with_zero_llm_calls(tmp_path, monkeypatch):
    """Missing Chromium/Playwright runtime must fail fast with reason='missing_packaging_runtime' and zero LLM spend."""
    pid, vid, _orig_job_id, orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: False)
    called = []
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: lambda *a, **k: called.append(1))

    run_token = "run-preflight-pkg"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert called == []
    assert am["status"] == "fallback"
    assert am["reason"] == "missing_packaging_runtime"
    assert am["stage"] == ""
    assert am["active_version"] == "original"
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_preflight_missing_framing_runtime_when_no_shot_states_returns_precise_reason(tmp_path, monkeypatch):
    """When scenes lack shot_states and framing detector is missing, fail fast with reason='missing_framing_runtime'."""
    pid, vid, _orig_job_id, orig_mp4, _video = _setup_studio_project(
        tmp_path, monkeypatch, shot_states=[]
    )
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: False)
    called = []
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: lambda *a, **k: called.append(1))

    run_token = "run-preflight-framing"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert called == []
    assert am["status"] == "fallback"
    assert am["reason"] == "missing_framing_runtime"
    assert am["stage"] == ""
    assert am["active_version"] == "original"
    assert orig_mp4.read_bytes() == b"original-final-mp4-bytes"


def test_legacy_remote_or_classic_template_falls_back_to_builtin_editorial_preserving_original(tmp_path, monkeypatch):
    """classic, templates outside ink_render.THEMES, or templates lacking caption_only auto-switch to built-in editorial/editorial_landscape."""
    # 1. Classic portrait -> editorial; classic landscape -> editorial_landscape
    assert ab._resolve_variant_template_id({"html_template": "classic"}, None, "portrait") == "editorial"
    assert ab._resolve_variant_template_id({"html_template": "classic"}, None, "landscape") == "editorial_landscape"

    # 2. Installed remote template NOT in ink_render.THEMES (even if it mentions caption_only!) -> built-in editorial
    external_dir = tmp_path / "external_custom_tpl"
    external_dir.mkdir()
    (external_dir / "template.js").write_text(
        "window.renderFrame = function(t){ return data.automotion && data.automotion.mode === 'caption_only' ? 'co' : 'x'; };",
        encoding="utf-8",
    )

    # 3. Template IN ink_render.THEMES (podcast_dark) WITHOUT caption_only -> built-in editorial
    legacy_theme_dir = tmp_path / "podcast_dark_legacy"
    legacy_theme_dir.mkdir()
    (legacy_theme_dir / "template.js").write_text("window.renderFrame = function(t){ return 'x'; };", encoding="utf-8")

    # 4. Template IN ink_render.THEMES (dialogue_turns) WITH caption_only -> preserved for portrait, fallback for landscape
    modern_theme_dir = tmp_path / "dialogue_turns_modern"
    modern_theme_dir.mkdir()
    (modern_theme_dir / "template.js").write_text(
        "window.renderFrame = function(t){ return data.automotion && data.automotion.mode === 'caption_only' ? 'co' : 'x'; };",
        encoding="utf-8",
    )

    from backend.services.studio.templates import registry as template_registry

    monkeypatch.setattr(
        template_registry,
        "is_html_template",
        lambda tid: tid in ("editorial", "editorial_landscape", "external_custom_tpl", "podcast_dark", "dialogue_turns"),
    )
    dir_map = {
        "external_custom_tpl": external_dir,
        "podcast_dark": legacy_theme_dir,
        "dialogue_turns": modern_theme_dir,
    }
    monkeypatch.setattr(template_registry, "resolve_dir", lambda tid: dir_map[tid])

    assert ab._resolve_variant_template_id({"html_template": "external_custom_tpl"}, None, "portrait") == "editorial"
    assert ab._resolve_variant_template_id({"html_template": "external_custom_tpl"}, None, "landscape") == "editorial_landscape"
    assert ab._resolve_variant_template_id({"html_template": "podcast_dark"}, None, "portrait") == "editorial"
    assert ab._resolve_variant_template_id({"html_template": "dialogue_turns"}, None, "portrait") == "dialogue_turns"
    assert ab._resolve_variant_template_id({"html_template": "dialogue_turns"}, None, "landscape") == "editorial_landscape"


def test_clean_layered_plate_preserves_fit_layout_via_filter_complex(tmp_path, monkeypatch):
    """_render_clean_layered_plate must consume _build_filter's (graph, last) tuple and preserve fit layout without cropping."""
    video = tmp_path / "src.mp4"
    video.write_bytes(b"video")
    dest = tmp_path / "plate.mp4"
    draft = Draft(
        id="d-fit",
        title="Fit Demo",
        aspect="portrait",
        layout="fit",
        language="zh",
        subtitles=True,
        original_audio=True,
        scenes=[Scene(id="s1", start=0.0, end=5.0)],
    )
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 1920, "height": 1080, "audio": True})
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)

    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        # Touch output file so subsequent trim step has input
        Path(cmd[-1]).write_bytes(b"fake-mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("backend.core.project_cancellation.run", fake_run)
    monkeypatch.setattr("backend.core.project_cancellation.checkpoint", lambda *_a, **_k: None)

    ab._render_clean_layered_plate(
        "proj-fit",
        video,
        draft,
        dest,
        width=1080,
        height=1920,
        fps=30,
        total_frames=150,
    )
    assert len(seen_cmds) >= 1
    first_cmd = seen_cmds[0]
    assert "-filter_complex" in first_cmd
    fc_val = first_cmd[first_cmd.index("-filter_complex") + 1]
    assert "force_original_aspect_ratio=decrease" in fc_val
    assert "pad=1080:1920" in fc_val
    assert "force_original_aspect_ratio=increase" not in fc_val
    assert "-map" in first_cmd and "[plate_v]" in first_cmd


def test_stage_progression_analyzing_designing_rendering_and_clear_on_settle(tmp_path, monkeypatch):
    """Verify request sets stage='analyzing', worker transitions analyzing->designing->rendering, and terminal clears stage."""
    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)

    class NoopExecutor:
        def submit(self, fn, *args, **kwargs):
            pass

    monkeypatch.setattr(jobs, "render_executor", NoopExecutor())
    req = ab.request_automotion_beta(pid, vid)
    assert req["automotion_beta"]["status"] == "running"
    assert req["automotion_beta"]["stage"] == "analyzing"

    observed_stages: list[str] = []
    orig_update = ab._update_automotion_beta_stage

    def spy_stage(project_id, variant_id, run_token, stage):
        observed_stages.append(stage)
        return orig_update(project_id, variant_id, run_token, stage)

    monkeypatch.setattr(ab, "_update_automotion_beta_stage", spy_stage)
    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: _valid_mock_director_response)
    monkeypatch.setattr(
        packaging_html,
        "measure_template_occupancy",
        lambda _tpl, _fill, windows, **_kw: [
            {
                "start": a,
                "end": b,
                "occupied": {
                    "status": "reported",
                    "has_rendered_layers": True,
                    "rects": [{"kind": "caption", "slot": "subtitle", "x": 0.05, "y": 0.81, "w": 0.90, "h": 0.06}],
                },
            }
            for a, b in windows
        ],
    )
    monkeypatch.setattr(ink_render, "render", lambda cut, direction, target, theme: target.write_bytes(b"ink"))
    monkeypatch.setattr(
        ab,
        "_render_clean_layered_plate",
        lambda _pid, _vid, _draft, dest, **_kw: (dest.write_bytes(b"plate"), dest)[1],
    )
    fake_ov = tmp_path / "ov.mkv"
    fake_ov.write_bytes(b"ov")
    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *a, **k: packaging_html.OverlayJob(fake_ov, "editorial", False, "none", "none", "completed", requested_template="editorial"),
    )
    monkeypatch.setattr(
        ab,
        "_composite_single_caption_pass",
        lambda plate_in, out_mp4, **_kw: (
            out_mp4.write_bytes(b"enhanced"),
            {"status": "enhanced", "width": 1080, "height": 1920, "duration": 12.0, "audio": True},
        )[1],
    )
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)
    monkeypatch.setattr(
        jobs,
        "apply_layered_cutaway_hook",
        lambda **kw: (
            Path(kw["output_path"]).write_bytes(b"sub"),
            kw["caption_pass_fn"](Path(kw["output_path"]), Path(kw["final_output_path"])),
            LayeredCutawayResult(
                outcome="applied",
                stage="layered",
                caption_owner="html_template",
                output_path=Path(kw["output_path"]),
                original_plate_path=Path(kw["live_plate_path"]),
                applied_intervals=tuple(kw["intervals"]),
                clock=kw["clock"],
                reason="ok",
            ),
        )[2],
    )

    run_token = store.read(pid)["output_variants"][0]["automotion_beta"]["_run_token"]
    ab._run_automotion_beta_job(pid, vid, run_token)

    assert observed_stages == ["analyzing", "designing", "rendering"]
    final_am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert final_am["status"] == "enhanced"
    assert final_am["stage"] == ""


def test_event_catalog_contains_synced_automotion_beta_events():
    root = Path(__file__).resolve().parents[2]
    docs_raw = (root / "docs" / "analytics" / "event_catalog.json").read_bytes()
    pkg_raw = (root / "backend" / "core" / "event_catalog.json").read_bytes()
    assert docs_raw == pkg_raw
    assert (
        validate_event(
            "automotion_beta_requested",
            {"source_surface": "output_variant_card", "template_id": "editorial"},
        )
        == []
    )
    assert (
        validate_event(
            "automotion_beta_finished",
            {
                "outcome": "enhanced",
                "reason": "ok",
                "cutaway_count": 1,
                "duration_ms": 4200,
                "aspect": "portrait",
                "template_id": "editorial",
            },
        )
        == []
    )
    assert validate_event("automotion_beta_version_switched", {"version": "enhanced"}) == []


def test_extract_exact_frames_pins_automotion_interval_boundaries():
    fill = {
        "automotion_intervals": [
            {"start_frame": 90, "end_frame": 210, "caption_safe_rect": {"x": 0, "y": 0.74, "w": 1, "h": 0.26}}
        ]
    }
    exact = packaging_html.extract_exact_frames(fill, 360, 30)
    assert 90 in exact
    assert 210 in exact


def test_builtin_editorial_and_editorial_landscape_caption_only_real_browser():
    """Verify built-in editorial & editorial_landscape hide decorations in caption_only and restore outside."""
    playwright = pytest.importorskip("playwright.sync_api")
    from backend.services.packaging_runtime import launch_kwargs
    from backend.services.studio.templates.registry import resolve_dir

    try:
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs())
            try:
                # 1. Portrait editorial (1080x1920)
                ed_page = browser.new_page(viewport={"width": 1080, "height": 1920})
                ed_page.goto((resolve_dir("editorial") / "index.html").as_uri())
                ed_fill = {
                    "fps": 30,
                    "T": 10,
                    "deck": "导读眉标",
                    "credit": "署名来源",
                    "issue": "ISSUE 01",
                    "moments": [{"t0": 0.0, "t1": 10.0, "zh": [{"s": "这是正文单层字幕", "t0": 0.0, "t1": 10.0}]}],
                    "gloss": [{"start_frame": 0, "end_frame": 300, "title": "术语卡"}],
                }
                ed_page.evaluate("(f) => window.setData(f)", ed_fill)
                full_hash = ed_page.evaluate("() => window.renderFrame(1.0)")
                full_rects = ed_page.evaluate("() => window.occupiedRects(1.0)")
                assert any(r.get("slot") == "kicker" for r in full_rects)
                assert any(r.get("slot") == "gloss" for r in full_rects)

                # Switch to caption_only
                co_fill = {
                    **ed_fill,
                    "automotion": {
                        "mode": "caption_only",
                        "caption_safe_rect": {"x": 0.0, "y": 0.74, "w": 1.0, "h": 0.26},
                    },
                }
                ed_page.evaluate("(f) => window.setData(f)", co_fill)
                co_hash = ed_page.evaluate("() => window.renderFrame(1.0)")
                co_rects = ed_page.evaluate("() => window.occupiedRects(1.0)")
                assert co_hash != full_hash
                assert all(r.get("slot") in ("subtitle", "source") for r in co_rects)
                assert all(r["y"] / 1920.0 >= 0.74 for r in co_rects)
                assert ed_page.evaluate("() => getComputedStyle(document.getElementById('hook')).display") == "none"
                assert ed_page.evaluate("() => getComputedStyle(document.getElementById('folio')).display") == "none"

                # Restore normal mode outside interval
                ed_page.evaluate("(f) => window.setData(f)", ed_fill)
                ed_page.evaluate("() => window.renderFrame(1.0)")
                restored_rects = ed_page.evaluate("() => window.occupiedRects(1.0)")
                assert any(r.get("slot") == "kicker" for r in restored_rects)
                assert ed_page.evaluate("() => getComputedStyle(document.getElementById('hook')).display") != "none"

                # 2. Landscape editorial_landscape (1920x1080)
                el_page = browser.new_page(viewport={"width": 1920, "height": 1080})
                el_page.goto((resolve_dir("editorial_landscape") / "index.html").as_uri())
                el_fill = {
                    "fps": 30,
                    "T": 10,
                    "title_lines": ["Inside the AI Revolution"],
                    "kicker": "FEATURE",
                    "moments": [{"t0": 0.0, "t1": 10.0, "zh": [{"s": "Bottom cinema subtitle", "t0": 0.0, "t1": 10.0}]}],
                }
                el_page.evaluate("(f) => window.setData(f)", el_fill)
                el_full_hash = el_page.evaluate("() => window.renderFrame(1.5)")
                el_full_rects = el_page.evaluate("() => window.occupiedRects(1.5)")
                assert len(el_full_rects) >= 2  # lower-third + cap

                el_co_fill = {
                    **el_fill,
                    "automotion": {
                        "mode": "caption_only",
                        "caption_safe_rect": {"x": 0.0, "y": 0.84, "w": 1.0, "h": 0.16},
                    },
                }
                el_page.evaluate("(f) => window.setData(f)", el_co_fill)
                el_co_hash = el_page.evaluate("() => window.renderFrame(1.5)")
                el_co_rects = el_page.evaluate("() => window.occupiedRects(1.5)")
                assert el_co_hash != el_full_hash
                assert len(el_co_rects) == 1
                assert el_co_rects[0]["y"] / 1080.0 >= 0.84
            finally:
                browser.close()
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):
            pytest.skip("Playwright Chromium binary not installed in this environment")
        raise


def _build_real_openai_compat_manager(handler):
    """Build a real LLMManager + OpenAICompatibleProvider + openai.OpenAI SDK backed by httpx.MockTransport."""
    import httpx
    import openai

    from backend.core.llm_manager import LLMManager
    from backend.core.llm_providers import OpenAIProvider

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAIProvider(api_key="sk-test-fake-key", model_name="gpt-4o-mini")
    # Keep default SDK max_retries=2 to prove single_attempt_cap overrides it to 0 at transport time!
    provider.client = openai.OpenAI(
        api_key="sk-test-fake-key",
        base_url="https://api.example.invalid/v1",
        max_retries=2,
        http_client=http_client,
    )
    provider.base_url = "https://api.example.invalid/v1"
    mgr = LLMManager.__new__(LLMManager)
    mgr.current_provider = provider
    mgr.settings = {"llm_provider": "openai", "openai_model": "gpt-4o-mini", "model_source": "user"}
    mgr._route_identity = {"provider": "openai", "config_source": "test"}
    mgr._reload_if_settings_changed = lambda: None
    mgr.get_current_provider_info = lambda: {
        "available": True,
        "provider": "openai",
        "model": "gpt-4o-mini",
        "base_url": "https://api.example.invalid/v1",
    }
    return mgr, http_client


def test_single_shot_llm_call_real_openai_sdk_200_inherits_short_budget(monkeypatch):
    """Real LLMManager -> OpenAIProvider -> openai.OpenAI SDK -> httpx.MockTransport: 200 sends 1 request, zero TypeError, honors short parent budget."""
    import httpx

    from backend.core import llm_usage
    from backend.core.job_budget import bound_clip_job

    seen_requests: list[httpx.Request] = []
    seen_timeouts: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        seen_timeouts.append(request.extensions.get("timeout"))
        sse = (
            'data: {"id":"cmpl-1","object":"chat.completion.chunk","created":1,"model":"gpt-4o-mini",'
            '"choices":[{"index":0,"delta":{"role":"assistant","content":"{\\"scenes\\":[]}"},"finish_reason":null}]}\n\n'
            'data: {"id":"cmpl-1","object":"chat.completion.chunk","created":1,"model":"gpt-4o-mini",'
            '"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode("utf-8"))

    mgr, http_client = _build_real_openai_compat_manager(handler)
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: mgr)
    try:
        call = ab._make_single_shot_llm_call()
        with bound_clip_job(5.0), llm_usage.timed("render"):
            out = call("Direct one scene", {"windows": {}}, timeout_s=25.0)
        assert json.loads(out) == {"scenes": []}
        assert len(seen_requests) == 1
        # Verify the shorter 5.0s parent clip budget was inherited by transport timeout
        timeout_ext = seen_timeouts[0]
        assert isinstance(timeout_ext, dict)
        assert timeout_ext.get("read") is not None and float(timeout_ext["read"]) <= 5.5
    finally:
        http_client.close()


@pytest.mark.parametrize("status_code,body", [
    (500, '{"error":{"message":"internal server error","type":"server_error"}}'),
    (429, '{"error":{"message":"rate limit exceeded","type":"rate_limit_error"}}'),
    (400, '{"error":{"message":"stream is not supported for this model","type":"invalid_request_error"}}'),
])
def test_single_shot_llm_call_real_openai_sdk_never_retries_in_render_stage(monkeypatch, status_code, body):
    """Under render stage + single_attempt_cap, HTTP 500/429/stream-400 must issue strictly 1 HTTP transport request."""
    import httpx

    from backend.core import llm_usage
    from backend.core.job_budget import bound_clip_job

    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(
            status_code,
            headers={"content-type": "application/json"},
            content=body.encode("utf-8"),
        )

    mgr, http_client = _build_real_openai_compat_manager(handler)
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: mgr)
    try:
        call = ab._make_single_shot_llm_call()
        with bound_clip_job(30.0), llm_usage.timed("render"):
            with pytest.raises(Exception):
                call("Direct one scene", {"windows": {}}, timeout_s=25.0)
        assert len(seen_requests) == 1, f"expected strictly 1 HTTP transport for {status_code}, got {len(seen_requests)}"
    finally:
        http_client.close()


def test_ink_bridge_does_not_misclassify_typeerror_with_timeout_text_as_llm_timeout(tmp_path, monkeypatch):
    """A Python TypeError mentioning 'timeout' must be recorded as fallback/llm_error, not kept_live/llm_timeout."""
    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)

    def raise_sig_error(prompt, data, *, timeout_s=25.0):
        raise TypeError("create() got multiple values for keyword argument 'timeout'")

    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: raise_sig_error)
    run_token = "run-typeerror-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert am["status"] == "fallback"
    assert am["reason"] == "llm_error"


def test_single_shot_llm_call_real_openai_sdk_empty_sse_200_never_retries_under_single_attempt_cap(monkeypatch):
    """Empty HTTP 200 SSE stream must NOT trigger a second non-streaming POST under single_attempt_cap."""
    import httpx

    from backend.core import llm_usage
    from backend.core.job_budget import bound_clip_job

    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"data: [DONE]\n\n")

    mgr, http_client = _build_real_openai_compat_manager(handler)
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: mgr)
    try:
        call = ab._make_single_shot_llm_call()
        with bound_clip_job(30.0), llm_usage.timed("render"):
            out = call("Direct one scene", {"windows": {}}, timeout_s=25.0)
        assert out == ""
        assert len(seen_requests) == 1
    finally:
        http_client.close()


def _make_synthetic_media(
    ffmpeg_bin: str,
    dest: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: str = "30",
    video_sec: float = 3.0,
    audio_sec: float | None = 3.0,
    color: str = "navy",
) -> Path:
    import subprocess

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={width}x{height}:r={fps}:d={video_sec:.3f}",
    ]
    if audio_sec is not None:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:sample_rate=48000:duration={audio_sec:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
                "-ac",
                "2",
            ]
        )
    else:
        cmd.append("-an")
    cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(dest)])
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return dest


def _make_transparent_overlay(
    ffmpeg_bin: str,
    dest: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: int = 30,
    duration_sec: float = 3.0,
) -> Path:
    import subprocess

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=black@0.0:s={width}x{height}:r={fps}:d={duration_sec:.3f},format=yuva444p",
        "-c:v",
        "ffv1",
        "-level",
        "3",
        "-pix_fmt",
        "yuva444p",
        "-f",
        "matroska",
        str(dest),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
    return dest


@pytest.mark.parametrize(
    "case_name,video_sec,audio_sec,scenes_spec,fps_in,expected_frames,expect_audio",
    [
        ("short_aac_keeps_tail_frames", 3.0, 2.82, [(0.0, 3.0)], "30", 90, True),
        ("long_aac_does_not_stretch", 3.0, 4.20, [(0.0, 3.0)], "30", 90, True),
        ("multi_scene_concat_exact_frames", 4.5, 4.50, [(0.0, 1.5), (2.0, 3.5)], "30", 90, True),
        ("silent_video_strict_frame_check", 3.0, None, [(0.0, 3.0)], "30", 90, False),
        ("fractional_2997_short_aac", 3.0, 2.85, [(0.0, 3.0)], "30000/1001", 90, True),
    ],
)
def test_real_ffmpeg_clean_plate_and_caption_pass_strict_probe(
    tmp_path,
    case_name,
    video_sec,
    audio_sec,
    scenes_spec,
    fps_in,
    expected_frames,
    expect_audio,
):
    """Real FFmpeg + ffprobe regression: short audio, long audio, multi-scene concat, silent, and 29.97fps."""
    from backend.services.studio.automotion.studio_bridge import _probe_media_stats
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

    ffmpeg_bin = get_ffmpeg_path()
    ffprobe_bin = get_ffprobe_path()
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe unavailable")

    src = _make_synthetic_media(
        ffmpeg_bin,
        tmp_path / f"{case_name}_src.mp4",
        width=320,
        height=180,
        fps=fps_in,
        video_sec=video_sec,
        audio_sec=audio_sec,
    )
    overlay = _make_transparent_overlay(
        ffmpeg_bin,
        tmp_path / f"{case_name}_ov.mkv",
        width=320,
        height=180,
        fps=30,
        duration_sec=expected_frames / 30.0,
    )
    draft = Draft(
        id=f"d-{case_name}",
        title=case_name,
        aspect="landscape",
        layout="fit",
        language="zh",
        subtitles=True,
        original_audio=True,
        scenes=[Scene(id=f"s{i}", start=a, end=b) for i, (a, b) in enumerate(scenes_spec, start=1)],
    )

    plate = ab._render_clean_layered_plate(
        f"proj-{case_name}",
        src,
        draft,
        tmp_path / f"{case_name}_plate.mp4",
        width=320,
        height=180,
        fps=30,
        total_frames=expected_frames,
    )
    plate_stats = _probe_media_stats(plate, ffprobe_bin=ffprobe_bin)
    assert plate_stats is not None
    assert int(plate_stats["nb_read_frames"]) == expected_frames
    assert bool(plate_stats["has_audio"]) is expect_audio
    # Long audio must never stretch video or audio duration beyond video clock (+small mux tolerance)
    assert float(plate_stats["video_duration"]) <= (expected_frames / 30.0) + 0.15
    if expect_audio:
        assert float(plate_stats["audio_duration"]) <= (expected_frames / 30.0) + 0.15

    final_mp4 = tmp_path / f"{case_name}_final.mp4"
    meta = ab._composite_single_caption_pass(
        plate,
        final_mp4,
        overlay_path=overlay,
        expected_frames=expected_frames,
        has_audio=expect_audio,
        project_id=f"proj-{case_name}",
    )
    assert final_mp4.is_file()
    assert meta["frames"] == expected_frames
    assert meta["audio"] is expect_audio

    final_stats = _probe_media_stats(final_mp4, ffprobe_bin=ffprobe_bin)
    assert final_stats is not None
    assert int(final_stats["nb_read_frames"]) == expected_frames
    assert bool(final_stats["has_audio"]) is expect_audio

    # Strict frame-count guard: mismatched expected_frames must fail and NEVER publish output
    bad_out = tmp_path / f"{case_name}_bad.mp4"
    with pytest.raises(RuntimeError, match="caption_pass_frame_mismatch"):
        ab._composite_single_caption_pass(
            plate,
            bad_out,
            overlay_path=overlay,
            expected_frames=expected_frames + 5,
            has_audio=expect_audio,
            project_id=f"proj-{case_name}",
        )
    assert not bad_out.exists()


def test_real_ffmpeg_full_worker_publishes_distinct_enhanced_job_and_short_circuits_hook_fallback(tmp_path, monkeypatch):
    """End-to-end real FFmpeg + ffprobe worker test verifying distinct enhanced_job_id SHA-256 and hook fallback short-circuit."""
    import hashlib

    from backend.services.studio.automotion.studio_bridge import _probe_media_stats
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

    ffmpeg_bin = get_ffmpeg_path()
    ffprobe_bin = get_ffprobe_path()
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe unavailable")

    pid, vid, orig_job_id, orig_mp4, src_video = _setup_studio_project(
        tmp_path, monkeypatch, aspect="landscape", template_id="editorial_landscape"
    )
    # Replace fake bytes with real 12s source video (with short 11.82s AAC audio) and real original MP4
    _make_synthetic_media(ffmpeg_bin, src_video, width=320, height=180, fps="30", video_sec=12.0, audio_sec=11.82, color="navy")
    _make_synthetic_media(ffmpeg_bin, orig_mp4, width=320, height=180, fps="30", video_sec=12.0, audio_sec=11.82, color="navy")
    orig_sha = hashlib.sha256(orig_mp4.read_bytes()).hexdigest()

    # Use 1920x1080 cutaway + 1920x1080 overlay for real landscape canvas contract
    overlay_mkv = _make_transparent_overlay(ffmpeg_bin, tmp_path / "ov_1080p.mkv", width=1920, height=1080, fps=30, duration_sec=12.0)

    monkeypatch.setattr(ab, "_make_single_shot_llm_call", lambda: _valid_mock_director_response)
    monkeypatch.setattr(
        packaging_html,
        "measure_template_occupancy",
        lambda _tpl, _fill, windows, **_kw: [
            {
                "start": a,
                "end": b,
                "occupied": {
                    "status": "reported",
                    "has_rendered_layers": True,
                    "rects": [{"kind": "caption", "slot": "cap", "x": 0.05, "y": 0.86, "w": 0.90, "h": 0.08}],
                },
            }
            for a, b in windows
        ],
    )

    def real_cutaway_render(cut, direction, target: Path, theme: dict):
        frames = cut.window.end - cut.window.start
        _make_synthetic_media(
            ffmpeg_bin,
            target,
            width=1920,
            height=1080,
            fps="30",
            video_sec=frames / 30.0,
            audio_sec=None,
            color="darkred",
        )

    monkeypatch.setattr(ink_render, "render", real_cutaway_render)
    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *a, **k: packaging_html.OverlayJob(
            overlay_mkv, "editorial_landscape", False, "none", "none", "completed", requested_template="editorial_landscape"
        ),
    )

    # 1. Verify full REAL FFmpeg + ffprobe pipeline succeeds and produces distinct enhanced_job_id
    run_token = "run-real-ffmpeg-1"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    saved = store.read(pid)
    variant = saved["output_variants"][0]
    am = variant["automotion_beta"]
    assert am["status"] == "enhanced"
    assert am["active_version"] == "enhanced"
    assert am["enhanced_job_id"] and am["enhanced_job_id"] != orig_job_id
    assert variant["render_job_id"] == orig_job_id
    assert hashlib.sha256(orig_mp4.read_bytes()).hexdigest() == orig_sha

    enh_mp4 = store.directory(pid) / "output" / "studio" / f"{am['enhanced_job_id']}.mp4"
    assert enh_mp4.is_file()
    assert hashlib.sha256(enh_mp4.read_bytes()).hexdigest() != orig_sha
    enh_stats = _probe_media_stats(enh_mp4, ffprobe_bin=ffprobe_bin)
    assert enh_stats is not None
    assert int(enh_stats["nb_read_frames"]) == 360
    assert bool(enh_stats["has_audio"]) is True

    # The detail page immediately serializes the completed export for publishing.
    import json

    from backend.services.studio import publishing

    raw = json.loads((store.directory(pid) / "metadata" / "studio.json").read_text(encoding="utf-8"))
    enhanced = publishing.completed_job(raw, am["enhanced_job_id"])
    public = publishing.public_job(pid, enhanced)
    assert public["post"]["title"] == enhanced["title"] == enhanced["snapshot"]["title"]
    assert public["revision"] == enhanced["snapshot"]["revision"]
    meta = publishing.export_meta(pid, "studio-" + am["enhanced_job_id"])
    assert (meta["title"], meta["revision"]) == (enhanced["title"], enhanced["revision"])

    # 2. Verify layered-hook fallback short-circuits caption_pass and propagates real reason
    caption_calls = []
    monkeypatch.setattr(
        ab,
        "_composite_single_caption_pass",
        lambda *a, **k: caption_calls.append(1),
    )
    monkeypatch.setattr(
        jobs,
        "apply_layered_cutaway_hook",
        lambda **kw: (
            kw["caption_pass_fn"](Path(kw["live_plate_path"]), Path(kw["final_output_path"])),
            LayeredCutawayResult(
                outcome="fallback",
                stage="layered",
                caption_owner="html_template",
                output_path=Path(kw["live_plate_path"]),
                original_plate_path=Path(kw["live_plate_path"]),
                applied_intervals=(),
                clock=kw["clock"],
                reason="frame_count_mismatch",
            ),
        )[1],
    )
    run_token2 = "run-hook-fallback-2"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "active_version": "original", "instance": store.INSTANCE, "_run_token": run_token2},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token2)

    assert caption_calls == [], "caption_pass must short-circuit when hook falls back to live_plate"
    am2 = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert am2["status"] == "fallback"
    assert am2["reason"] == "frame_count_mismatch"
    assert am2["active_version"] == "original"
    assert hashlib.sha256(orig_mp4.read_bytes()).hexdigest() == orig_sha


def test_previous_automotion_export_reopens_without_rewriting_the_project(tmp_path, monkeypatch):
    from backend.services.studio import publishing
    from backend.services.studio.store_parts.persistence import read_unlocked_snapshot

    pid, *_ = _setup_studio_project(tmp_path, monkeypatch)
    job = {
        "job_id": "e" * 32, "automotion_beta": True, "status": "completed",
        "snapshot": {"revision": 4, "title": "Original"}, "result": {"title": "Enhanced"},
    }
    store.change(pid, lambda state: state["jobs"].append(job))
    path = store.directory(pid) / "metadata" / "studio.json"
    before = path.read_bytes()
    for state in (read_unlocked_snapshot(pid), store.read(pid)):
        public = publishing.public_job(pid, publishing.completed_job(state, job["job_id"]))
        assert public["post"]["title"] == public["title"] == "Enhanced"
        assert public["revision"] == 4
    assert path.read_bytes() == before
