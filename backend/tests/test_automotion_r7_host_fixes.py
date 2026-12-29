"""Regression tests for Grok Round 7 AutoMotion Host fixes.

Covers:
1. packaging_html `overlay_capture_failed` error transparency (OverlayJob.error_detail -> export_receipt)
2. Enhanced MP4 preserves brand outro (`output_branding.append_outro`)
3. Manual re-run failure preserves previous valid `enhanced_job_id` & `active_version`
4. Portrait interview nameplate/watermark no longer misclassified as `demo_preserved`
   while Case 09/16 slide/demo/screen/burned_caption/manual protections remain strict,
   plus partial-generation progressive `top1` auto-dispatch.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.services.studio import jobs, packaging_html, store
from backend.services.studio.automotion import prepare_ink_cutaways
from backend.services.studio.composition_protocol import ProtectedRegion
from backend.services.studio.framing_parts.shot_solver import ShotFramingState
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.packaging_html import OverlayJob, _sanitize_overlay_error


# ---------------------------------------------------------------------------
# 1. overlay_capture_failed error transparency
# ---------------------------------------------------------------------------


def test_sanitize_overlay_error_redacts_home_paths_and_truncates():
    err = RuntimeError(
        "browserType.launch: Executable doesn't exist at /Users/alice/.cache/ms-playwright/chromium/chrome\n"
        "second line ignored"
    )
    detail = _sanitize_overlay_error(err)
    assert detail.startswith("RuntimeError: browserType.launch:")
    assert "/Users/alice" not in detail
    assert "<home>" in detail
    assert "second line" not in detail

    win_err = RuntimeError(r"Failed opening C:\Users\bob\AppData\Local\chrome.exe")
    win_detail = _sanitize_overlay_error(win_err)
    assert r"C:\Users\bob" not in win_detail
    assert "<home>" in win_detail

    long_err = RuntimeError("x" * 500)
    assert len(_sanitize_overlay_error(long_err)) <= 240


def test_prepare_overlay_populates_error_detail_and_logs_real_message(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(packaging_html, "overlay_cache_path", lambda *a, **kw: tmp_path / "ov.mkv")
    monkeypatch.setattr(packaging_html, "load_project_word_timing", lambda _pid: None)
    monkeypatch.setattr(packaging_html, "load_project_transcript", lambda _pid: None)
    monkeypatch.setattr(
        "backend.services.studio.templates.registry.is_html_template",
        lambda tpl: tpl == "editorial",
    )

    async def boom_capture(_frame_count, _fps):
        raise RuntimeError("browserType.launch: failed to spawn chromium at /home/tester/pw")

    with caplog.at_level(logging.WARNING, logger="backend.services.studio.packaging_html"):
        job = packaging_html.prepare_overlay(
            "proj-r7-1",
            "editorial",
            {"captions_enabled": True, "cues": []},
            4.0,
            features={"pkg_templates_v1": True},
            capture=boom_capture,
        )

    assert job.path is None
    assert job.failure_reason == "capture"
    assert job.error_detail is not None
    assert "browserType.launch" in job.error_detail
    assert "/home/tester" not in job.error_detail
    assert any("browserType.launch" in rec.getMessage() for rec in caplog.records)


def _setup_project(tmp_path: Path, monkeypatch, *, outro_applied: bool = False) -> tuple[str, str, Path]:
    """Create a minimal isolated studio project with 1 completed variant."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_r7_host"
    vid = "var_r7_1"
    orig_job_id = "orig_job_r7"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    src_video = pdir / "source.mp4"
    src_video.write_bytes(b"fake-source")
    (studio_out / f"{orig_job_id}.mp4").write_bytes(b"fake-orig-mp4")

    draft_dict = {
        "id": "draft_r7_1",
        "title": "Test Clip",
        "aspect": "portrait",
        "layout": "crop",
        "subtitles": True,
        "language": "zh",
        "original_audio": False,
        "scenes": [
            {
                "id": "sc1",
                "start": 0.0,
                "end": 12.0,
                "shot_states": [
                    {
                        "shot_start": 0.0,
                        "shot_end": 12.0,
                        "narrative_role": "speaking",
                        "person_count": "solo",
                        "shot_scale": "medium",
                        "primary_subject": "face",
                        "speaker_confidence": "high",
                        "protected_regions": [],
                    }
                ],
            }
        ],
    }
    data = {
        "drafts": [draft_dict],
        "jobs": [
            {
                "job_id": orig_job_id,
                "draft_id": "draft_r7_1",
                "status": "completed",
                "snapshot": draft_dict,
                "result": {
                    "title": "Test Clip",
                    "width": 1080,
                    "height": 1920,
                    "duration": 12.0,
                    "outro_applied": outro_applied,
                    "template_render": {"template": "editorial", "outcome": "completed"},
                },
            }
        ],
        "output_variants": [
            {
                "id": vid,
                "draft_id": "draft_r7_1",
                "aspect": "portrait",
                "html_template": "editorial",
                "status": "completed",
                "render_job_id": orig_job_id,
            }
        ],
        "generation": {"status": "completed", "created_at": "2026-12-24T00:00:00Z"},
    }
    store.write(pid, data)
    monkeypatch.setattr(jobs, "source", lambda _pid: src_video)
    return pid, vid, studio_out


def test_automotion_beta_writes_overlay_error_detail_to_export_receipt(tmp_path, monkeypatch):
    pid, vid, _studio_out = _setup_project(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_render_clean_layered_plate", lambda *a, **kw: tmp_path / "plate.mp4")

    fake_plan = SimpleNamespace(
        receipt=SimpleNamespace(status="enhanced", reason="ok", to_dict=lambda: {"status": "enhanced"}),
        render=lambda **kw: SimpleNamespace(
            status="prepared",
            intervals=[SimpleNamespace(start_frame=120, end_frame=240)],
        ),
    )
    monkeypatch.setattr("backend.services.studio.automotion.prepare_ink_cutaways", lambda *a, **kw: fake_plan)
    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *a, **kw: OverlayJob(
            None,
            "classic",
            True,
            "capture",
            "capture",
            "downgraded",
            requested_template="editorial",
            error_detail="RuntimeError: Page.screenshot failed (GPU OOM)",
        ),
    )

    run_token = "tok_overlay_err"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    state = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert state["status"] == "fallback"
    assert state["reason"] == "overlay_capture_failed"
    assert state["export_receipt"]["error_detail"] == "RuntimeError: Page.screenshot failed (GPU OOM)"


# ---------------------------------------------------------------------------
# 2. Brand outro preservation on enhanced MP4
# ---------------------------------------------------------------------------


def _patch_successful_enhanced_pipeline(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)
    plate = tmp_path / "plate.mp4"
    plate.write_bytes(b"clean-plate")
    monkeypatch.setattr(ab, "_render_clean_layered_plate", lambda *a, **kw: plate)

    ov_file = tmp_path / "overlay.mkv"
    ov_file.write_bytes(b"fake-ov")
    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *a, **kw: OverlayJob(ov_file, "editorial", False, "none", "none", "completed", requested_template="editorial"),
    )
    fake_plan = SimpleNamespace(
        receipt=SimpleNamespace(status="enhanced", reason="ok", to_dict=lambda: {"status": "enhanced"}),
        render=lambda **kw: SimpleNamespace(
            status="prepared",
            intervals=[SimpleNamespace(start_frame=120, end_frame=240)],
        ),
    )
    monkeypatch.setattr("backend.services.studio.automotion.prepare_ink_cutaways", lambda *a, **kw: fake_plan)

    def fake_hook(*, final_output_path, **kw):
        Path(final_output_path).write_bytes(b"enhanced-body-mp4")
        return SimpleNamespace(outcome="applied", reason="ok")

    monkeypatch.setattr(jobs, "apply_layered_cutaway_hook", fake_hook)


def test_enhanced_mp4_appends_brand_outro_when_original_had_outro(tmp_path, monkeypatch):
    pid, vid, studio_out = _setup_project(tmp_path, monkeypatch, outro_applied=True)
    _patch_successful_enhanced_pipeline(tmp_path, monkeypatch)

    calls = []

    def fake_append_outro(source: Path, destination: Path, *, width: int, height: int, enabled: bool = True, report=None):
        calls.append((source.read_bytes(), width, height, enabled))
        destination.write_bytes(source.read_bytes() + b"+OUTRO")
        if report is not None:
            report["outro_seconds"] = 1.8
        return True

    monkeypatch.setattr("backend.services.output_branding.append_outro", fake_append_outro)

    run_token = "tok_outro_ok"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    data = store.read(pid)
    state = data["output_variants"][0]["automotion_beta"]
    assert state["status"] == "enhanced"
    assert state["export_receipt"]["outro_applied"] is True
    assert state["export_receipt"]["outro_seconds"] == pytest.approx(1.8)
    assert len(calls) == 1
    assert calls[0][1:] == (1080, 1920, True)

    enh_id = state["enhanced_job_id"]
    assert (studio_out / f"{enh_id}.mp4").read_bytes() == b"enhanced-body-mp4+OUTRO"
    enh_job = next(j for j in data["jobs"] if j["job_id"] == enh_id)
    assert enh_job["result"]["outro_applied"] is True
    assert enh_job["result"]["duration"] == pytest.approx(13.8)


def test_enhanced_mp4_survives_brand_outro_exception(tmp_path, monkeypatch):
    pid, vid, studio_out = _setup_project(tmp_path, monkeypatch, outro_applied=True)
    _patch_successful_enhanced_pipeline(tmp_path, monkeypatch)

    def broken_outro(*a, **kw):
        raise RuntimeError("outro_boom")

    monkeypatch.setattr("backend.services.output_branding.append_outro", broken_outro)

    run_token = "tok_outro_fail"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    data = store.read(pid)
    state = data["output_variants"][0]["automotion_beta"]
    assert state["status"] == "enhanced"
    enh_id = state["enhanced_job_id"]
    assert (studio_out / f"{enh_id}.mp4").read_bytes() == b"enhanced-body-mp4"
    enh_job = next(j for j in data["jobs"] if j["job_id"] == enh_id)
    assert enh_job["result"]["outro_applied"] is False


def test_enhanced_mp4_skips_brand_outro_when_original_disabled_it(tmp_path, monkeypatch):
    pid, vid, _studio_out = _setup_project(tmp_path, monkeypatch, outro_applied=False)
    _patch_successful_enhanced_pipeline(tmp_path, monkeypatch)
    outro_mock = Mock()
    monkeypatch.setattr("backend.services.output_branding.append_outro", outro_mock)

    run_token = "tok_no_outro"
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {"status": "running", "stage": "analyzing", "_run_token": run_token},
        ),
    )
    ab._run_automotion_beta_job(pid, vid, run_token)

    outro_mock.assert_not_called()
    state = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert state["status"] == "enhanced"


# ---------------------------------------------------------------------------
# 3. Manual re-run failure preserves previous valid enhanced_job_id & active_version
# ---------------------------------------------------------------------------


def test_manual_rerun_failure_restores_previous_enhanced_version(tmp_path, monkeypatch):
    pid, vid, studio_out = _setup_project(tmp_path, monkeypatch)
    prev_enh_id = "prev_enh_valid_123"
    (studio_out / f"{prev_enh_id}.mp4").write_bytes(b"valid-previous-enhanced")

    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {
                "status": "enhanced",
                "stage": "",
                "trigger": "manual",
                "active_version": "enhanced",
                "enhanced_job_id": prev_enh_id,
                "reason": "ok",
                "cutaway_count": 2,
                "elapsed_ms": 5000,
                "template_id": "editorial",
                "prepare_receipt": {"status": "enhanced"},
                "export_receipt": {"status": "enhanced", "applied": True},
                "updated_at": "2026-12-24T00:00:00Z",
            },
        ),
    )

    submitted_tokens: list[str] = []

    class _DummyExec:
        def submit(self, fn, _pid, _vid, run_token, **kw):
            submitted_tokens.append(run_token)

    monkeypatch.setattr(jobs, "render_executor", _DummyExec())

    resp = ab.request_automotion_beta(pid, vid, trigger="manual")
    assert resp["automotion_beta"]["status"] == "running"
    # Active version must stay "enhanced" while re-run is in progress.
    assert resp["automotion_beta"]["active_version"] == "enhanced"
    assert resp["automotion_beta"]["enhanced_job_id"] == prev_enh_id
    assert len(submitted_tokens) == 1

    # Now simulate the re-run failing with schema_invalid.
    ab._settle_automotion_beta(
        pid,
        vid,
        submitted_tokens[0],
        status="fallback",
        active_version="original",
        reason="schema_invalid",
        cutaway_count=0,
        elapsed_ms=3200,
        template_id="editorial",
        prepare_receipt={"status": "fallback", "reason": "schema_invalid"},
        export_receipt={},
        trigger="manual",
    )

    settled = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert settled["status"] == "enhanced"
    assert settled["active_version"] == "enhanced"
    assert settled["enhanced_job_id"] == prev_enh_id
    assert settled["cutaway_count"] == 2
    assert settled["reason"] == "preserved_previous_enhanced"
    assert settled["prepare_receipt"]["last_retry_status"] == "fallback"
    assert settled["prepare_receipt"]["last_retry_reason"] == "schema_invalid"
    assert settled["export_receipt"]["last_retry_status"] == "fallback"
    assert settled["export_receipt"]["last_retry_reason"] == "schema_invalid"


def test_manual_rerun_failure_does_not_restore_missing_enhanced_file(tmp_path, monkeypatch):
    pid, vid, _studio_out = _setup_project(tmp_path, monkeypatch)
    missing_enh_id = "missing_enh_999"

    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {
                "status": "enhanced",
                "active_version": "enhanced",
                "enhanced_job_id": missing_enh_id,
                "cutaway_count": 1,
            },
        ),
    )

    submitted_tokens: list[str] = []

    class _DummyExec:
        def submit(self, fn, _pid, _vid, run_token, **kw):
            submitted_tokens.append(run_token)

    monkeypatch.setattr(jobs, "render_executor", _DummyExec())

    resp = ab.request_automotion_beta(pid, vid, trigger="manual")
    assert resp["automotion_beta"]["active_version"] == "original"

    ab._settle_automotion_beta(
        pid,
        vid,
        submitted_tokens[0],
        status="fallback",
        active_version="original",
        reason="schema_invalid",
        cutaway_count=0,
        elapsed_ms=1000,
        template_id="editorial",
        prepare_receipt={},
        export_receipt={},
        trigger="manual",
    )
    settled = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert settled["status"] == "fallback"
    assert settled["active_version"] == "original"


# ---------------------------------------------------------------------------
# 4. Portrait interview nameplate filtering + Case 09/16 guardrails + partial dispatch
# ---------------------------------------------------------------------------


def _portrait_clip_with_regions(regions: tuple[ProtectedRegion, ...], *, narrative_role: str = "speaking") -> dict:
    speech = ShotFramingState(
        shot_start=0.0,
        shot_end=15.0,
        narrative_role=narrative_role,
        person_count="solo",
        shot_scale="medium",
        speaker_confidence="high",
        active_speaker="guest",
        protected_regions=regions,
    )
    return {
        "base": {
            "revision": "r7_portrait",
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 450,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_1",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
        },
        "template_id": "editorial",
        "template_digest": "a" * 64,
        "llm_policy": {"allow_cloud_llm": True, "max_calls": 1, "timeout_s": 40.0},
        "caption_safe_rect": {"x": 0.0, "y": 0.74, "w": 1.0, "h": 0.26},
        "language": "en",
        "clip_title": "Interview Clip",
        "shot_states": [speech],
        "source_cues": [
            {"start": 0.5, "end": 4.0, "text": "Opening speaker intro."},
            {"start": 4.2, "end": 12.0, "text": "Ten times faster agent workflows."},
        ],
    }


def test_lower_third_nameplate_and_top_watermark_do_not_trigger_demo_preserved():
    nameplate = ProtectedRegion(x=0.04, y=0.76, w=0.34, h=0.10, kind="nameplate_lower_third", source="framing_evidence")
    watermark = ProtectedRegion(x=0.03, y=0.04, w=0.14, h=0.05, kind="nameplate_lower_third", source="framing_evidence")
    clip = _portrait_clip_with_regions((nameplate, watermark))

    called = []

    def fake_llm(prompt, data):
        called.append(True)
        return {"opening": None, "scenes": []}

    plan = prepare_ink_cutaways(clip, None, fake_llm)
    assert called == [True]
    assert plan.receipt.reason != "demo_preserved"


@pytest.mark.parametrize(
    "region",
    [
        # Case 09 / Case 16 large slide or screen recording
        ProtectedRegion(x=0.05, y=0.15, w=0.80, h=0.55, kind="slide_or_demo", source="framing_evidence"),
        # Burned-in subtitles
        ProtectedRegion(x=0.15, y=0.80, w=0.70, h=0.10, kind="burned_caption", source="burned_detector"),
        # Manual user-protected nameplate
        ProtectedRegion(x=0.04, y=0.76, w=0.30, h=0.10, kind="nameplate_lower_third", source="manual"),
    ],
)
def test_real_demo_burned_caption_and_manual_still_preserved_with_zero_llm(region):
    clip = _portrait_clip_with_regions((region,))
    llm = Mock()
    plan = prepare_ink_cutaways(clip, None, llm)
    assert plan.receipt.status == "kept_live"
    assert plan.receipt.reason == "demo_preserved"
    llm.assert_not_called()


def test_partial_generation_still_schedules_progressive_automotion(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_r7_partial"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    studio_out = pdir / "output" / "studio"
    studio_out.mkdir(parents=True, exist_ok=True)
    (studio_out / "job_ok.mp4").write_bytes(b"mp4-ok")

    store.write(
        pid,
        {
            "jobs": [
                {"job_id": "job_ok", "status": "completed"},
                {"job_id": "job_fail", "status": "running"},
            ],
            "output_variants": [
                {"id": "v_ok", "status": "completed", "render_job_id": "job_ok"},
                {"id": "v_fail", "status": "rendering", "render_job_id": "job_fail"},
            ],
            "generation": {"status": "rendering", "created_at": "2026-12-24T00:00:00Z"},
        },
    )

    submitted: list[tuple] = []

    class _DummyAutoExec:
        def submit(self, fn, *args, **kwargs):
            submitted.append((fn, args))

    monkeypatch.setattr(jobs, "automotion_auto_executor", _DummyAutoExec())
    monkeypatch.setattr(jobs, "sync_project_completion", lambda _pid: None)

    # Last variant fails -> generation settles to 'partial' (v_ok is completed with MP4 on disk).
    jobs._sync_variant_status(pid, "job_fail", "failed", error="encoder_err")
    assert any(fn is jobs.schedule_progressive_automotion and args == (pid,) for fn, args in submitted)
