"""Regression tests for AutoMotion Phase 1 PR 1:
- Eliminate cutaway_asset_too_short (1ms rounding + fail-fast before plate/overlay)
- Eliminate output_verification_failed (-count_packets + +/-1 frame tolerance + detail_reason)
- Zero-PII diagnostic telemetry on automotion_beta_finished + byte-identical event_catalog.json
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from backend.core import event_catalog
from backend.services.studio import jobs, packaging_html, store
from backend.services.studio.automotion import infographic as am
from backend.services.studio.automotion import ink_bridge, studio_bridge
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.models import Draft, Scene


# ---------------------------------------------------------------------------
# 1. cutaway_asset_too_short: 1ms container rounding + fail-fast guard
# ---------------------------------------------------------------------------


def test_available_frames_tolerates_1ms_container_rounding_but_rejects_short_assets():
    clock = studio_bridge.LayeredFrameClock(fps_num=30, fps_den=1, frames=1800, width=1080, height=1920)

    # 120 CFR frames at 30fps with MP4 container duration rounded down to 3.999s (119.97 frames)
    # Previously returned 119 -> false cutaway_asset_too_short!
    assert studio_bridge._available_frames_at_target_fps({"nb_read_frames": 120, "video_duration": 3.999}, clock) == 120

    # Genuinely 1 frame short (119 frames, 3.967s) must still be rejected (< 120)
    assert studio_bridge._available_frames_at_target_fps({"nb_read_frames": 119, "video_duration": 3.967}, clock) == 119

    # Lower-fps asset (24fps x 4s = 96 frames) must still be conservative (96 < 120)
    assert studio_bridge._available_frames_at_target_fps({"nb_read_frames": 96, "video_duration": 4.0}, clock) == 96

    # Higher-fps asset (60fps x 2s = 120 frames -> 60 frames at 30fps) must cap at 60
    assert studio_bridge._available_frames_at_target_fps({"nb_read_frames": 120, "video_duration": 2.0}, clock) == 60


def test_automotion_fails_fast_on_short_cutaway_before_plate_or_overlay(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_FLAGS", raising=False)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)

    pid = "proj-fastfail"
    vid = "var-1"
    rjid = "orig-job-1"
    proj_dir = store.directory(pid)
    (proj_dir / "raw").mkdir(parents=True)
    (proj_dir / "output" / "studio").mkdir(parents=True)
    src = proj_dir / "raw" / "input.mp4"
    src.write_bytes(b"mp4")
    (proj_dir / "output" / "studio" / f"{rjid}.mp4").write_bytes(b"mp4")

    draft = Draft(
        id="draft-1",
        title="Fast Fail",
        aspect="portrait",
        subtitles=True,
        scenes=[Scene(id="s1", start=0.0, end=20.0, shot_states=[{"shot_start": 0.0, "shot_end": 20.0, "narrative_role": "speaking", "person_count": "solo", "shot_scale": "medium", "protected_regions": []}])],
    )
    store.write(
        pid,
        {
            "generation": {"status": "completed", "features": {"studio_automotion_beta_v1": True}},
            "drafts": [draft.model_dump()],
            "jobs": [{"job_id": rjid, "status": "completed", "result": {"width": 1080, "height": 1920}}],
            "output_variants": [
                {
                    "id": vid,
                    "draft_id": "draft-1",
                    "status": "completed",
                    "render_job_id": rjid,
                    "aspect": "portrait",
                    "automotion_beta": {"status": "running", "_run_token": "tok-1"},
                }
            ],
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: src)
    monkeypatch.setattr(ab, "_extract_source_cues", lambda _p, _d: [{"start": 1.0, "end": 5.0, "text": "hello world"}])

    short_mp4 = tmp_path / "short_cutaway.mp4"
    short_mp4.write_bytes(b"short-mp4")

    class FakePlan:
        receipt = ink_bridge.RenderReceipt(status="enhanced", reason="ok", elapsed_ms=100, candidate_windows=1)

        def render(self, *, measure, folder):
            return SimpleNamespace(
                status="prepared",
                intervals=(studio_bridge.CutawayInterval(90, 210, short_mp4, "s0", "ac_editorial_ink_v1", "w0"),),
            )

    monkeypatch.setattr("backend.services.studio.automotion.prepare_ink_cutaways", lambda *_a, **_kw: FakePlan())
    monkeypatch.setattr(studio_bridge, "_resolve_ffprobe_bin", lambda _f: "/usr/bin/ffprobe")
    monkeypatch.setattr(
        studio_bridge,
        "_probe_media_stats",
        lambda _p, **_kw: {"nb_read_frames": 80, "video_duration": 2.67, "has_audio": False, "audio_duration": 0.0},
    )

    # Assert neither expensive full-clip plate render nor full-clip overlay capture is called!
    plate_called = []
    overlay_called = []
    monkeypatch.setattr(ab, "_render_clean_layered_plate", lambda *_a, **_kw: plate_called.append(True))
    monkeypatch.setattr(packaging_html, "prepare_overlay", lambda *_a, **_kw: overlay_called.append(True))

    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(ab, "_emit_beta_event", lambda ev, props: emitted.append((ev, dict(props))))

    ab._run_automotion_beta_job(pid, vid, "tok-1", trigger="auto", auto_motion_mode="top1")

    assert plate_called == []
    assert overlay_called == []
    fin = [p for ev, p in emitted if ev == "automotion_beta_finished"]
    assert len(fin) == 1
    assert fin[0]["reason"] == "cutaway_asset_too_short"
    assert fin[0]["detail_reason"] == "preflight_frame_short"
    assert "prepare_ms" in fin[0] and "render_ms" in fin[0]


# ---------------------------------------------------------------------------
# 2. output_verification_failed: -count_packets, +/-1 tolerance, detail_reason
# ---------------------------------------------------------------------------


def test_probe_media_stats_uses_count_packets_and_stdin_devnull(tmp_path, monkeypatch):
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"mp4")
    cmds: list[tuple[list[str], object]] = []

    def fake_check_output(cmd, **kwargs):
        cmds.append((list(cmd), kwargs.get("stdin")))
        if "-count_packets" in cmd:
            return json.dumps({
                "streams": [{"nb_read_packets": "1800", "r_frame_rate": "30/1"}],
                "format": {"duration": "60.0"},
            })
        return json.dumps({"streams": [{"codec_type": "audio", "duration": "60.0"}]})

    monkeypatch.setattr(studio_bridge.subprocess, "check_output", fake_check_output)
    stats = studio_bridge._probe_media_stats(mp4, ffprobe_bin="/usr/bin/ffprobe")

    assert stats is not None
    assert stats["nb_read_frames"] == 1800
    assert stats["video_duration"] == 60.0
    assert stats["has_audio"] is True
    assert "-count_packets" in cmds[0][0]
    assert "-count_frames" not in cmds[0][0]
    assert all(stdin is subprocess.DEVNULL for _, stdin in cmds)


def test_layered_cutaway_post_check_tolerates_1_frame_and_reports_detail_reason(tmp_path, monkeypatch):
    plate = tmp_path / "plate.mp4"
    cut = tmp_path / "cut.mp4"
    out = tmp_path / "out.mp4"
    plate.write_bytes(b"plate")
    cut.write_bytes(b"cut")
    clock = studio_bridge.LayeredFrameClock(fps_num=30, fps_den=1, frames=300, width=1080, height=1920)
    iv = studio_bridge.CutawayInterval(90, 180, cut, "s0", "ac_editorial_ink_v1", "w0")

    monkeypatch.setattr(studio_bridge, "_resolve_ffmpeg_bin", lambda _b: "/usr/bin/ffmpeg")
    monkeypatch.setattr(studio_bridge, "_resolve_ffprobe_bin", lambda _b: "/usr/bin/ffprobe")

    def fake_run(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"encoded")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(studio_bridge.subprocess, "run", fake_run)

    # Case A: 299 frames vs expected 300 (1-frame PTS rounding) -> accepted!
    def probe_299(path, **_kw):
        if Path(path) == cut:
            return {"nb_read_frames": 90, "video_duration": 3.0, "has_audio": False, "audio_duration": 0.0}
        if Path(path) == plate:
            return {"nb_read_frames": 300, "video_duration": 10.0, "has_audio": True, "audio_duration": 10.0}
        return {"nb_read_frames": 299, "video_duration": 9.97, "has_audio": True, "audio_duration": 10.0}

    monkeypatch.setattr(studio_bridge, "_probe_media_stats", probe_299)
    res_ok = studio_bridge.apply_layered_cutaway_before_captions(
        live_plate_path=plate, output_path=out, intervals=[iv], clock=clock, stage="layered", enabled=True
    )
    assert res_ok.outcome == "applied"

    # Case B: probe timeout / returns None -> output_verification_failed with detail_reason="probe_failed"
    out2 = tmp_path / "out2.mp4"

    def probe_timeout(path, **_kw):
        if Path(path) == cut:
            return {"nb_read_frames": 90, "video_duration": 3.0, "has_audio": False, "audio_duration": 0.0}
        if Path(path) == plate:
            return {"nb_read_frames": 300, "video_duration": 10.0, "has_audio": True, "audio_duration": 10.0}
        return None

    monkeypatch.setattr(studio_bridge, "_probe_media_stats", probe_timeout)
    res_probe_fail = studio_bridge.apply_layered_cutaway_before_captions(
        live_plate_path=plate, output_path=out2, intervals=[iv], clock=clock, stage="layered", enabled=True
    )
    assert res_probe_fail.outcome == "fallback"
    assert res_probe_fail.reason == "output_verification_failed"
    assert res_probe_fail.detail_reason == "probe_failed"

    # Case C: genuinely truncated (250 vs 300 frames) -> frame_mismatch
    out3 = tmp_path / "out3.mp4"

    def probe_trunc(path, **_kw):
        if Path(path) == cut:
            return {"nb_read_frames": 90, "video_duration": 3.0, "has_audio": False, "audio_duration": 0.0}
        if Path(path) == plate:
            return {"nb_read_frames": 300, "video_duration": 10.0, "has_audio": True, "audio_duration": 10.0}
        return {"nb_read_frames": 250, "video_duration": 8.33, "has_audio": True, "audio_duration": 10.0}

    monkeypatch.setattr(studio_bridge, "_probe_media_stats", probe_trunc)
    res_trunc = studio_bridge.apply_layered_cutaway_before_captions(
        live_plate_path=plate, output_path=out3, intervals=[iv], clock=clock, stage="layered", enabled=True
    )
    assert res_trunc.outcome == "fallback"
    assert res_trunc.reason == "output_verification_failed"
    assert res_trunc.detail_reason == "frame_mismatch"


# ---------------------------------------------------------------------------
# 3. Zero-PII telemetry sanitizers, no_window_subreason & byte-identical catalogs
# ---------------------------------------------------------------------------


def test_zero_pii_telemetry_sanitizers_and_event_catalog_sync():
    repo_root = Path(__file__).resolve().parents[2]
    docs_bytes = (repo_root / "docs" / "analytics" / "event_catalog.json").read_bytes()
    pkg_bytes = (repo_root / "backend" / "core" / "event_catalog.json").read_bytes()
    assert docs_bytes == pkg_bytes

    # Model family allowlist never leaks private endpoints, keys, or custom names
    assert ab._classify_model_family("gpt-4o-mini-2025-04-14") == "gpt-4o"
    assert ab._classify_model_family("deepseek-chat") == "deepseek-chat"
    assert ab._classify_model_family("gemini-2.5-flash-preview") == "gemini-2.5-flash"
    assert ab._classify_model_family("https://my-secret-proxy.internal/sk-12345/custom-v1") == "other"
    assert ab._classify_provider_tier("custom_openai_compatible") == "openai_compatible"
    assert ab._classify_provider_tier("unknown_vendor_xyz") == "other"

    # Detail reason sanitizer never leaks raw transcript, file paths, or authorization tokens
    assert ab._sanitize_detail_reason("missing_quote") == "missing_quote"
    assert ab._sanitize_detail_reason("authorization_failed") is None
    assert ab._sanitize_detail_reason("failed at /Users/alice/secret.mp4") is None
    assert ab._sanitize_detail_reason("Extra inputs are not permitted (extra_forbidden)") == "extra_forbidden"

    # Event catalog validates full diagnostic payload cleanly
    payload = {
        "outcome": "fallback",
        "reason": "no_window",
        "detail_reason": "all_shots_too_short",
        "no_window_subreason": "all_shots_too_short",
        "llm_provider_tier": "deepseek",
        "model_family": "deepseek-chat",
        "cutaway_count": 0,
        "duration_ms": 1240,
        "prepare_ms": 800,
        "render_ms": 0,
        "splice_ms": 0,
        "aspect": "landscape",
        "template_id": "editorial_landscape",
        "trigger": "auto",
        "auto_motion_mode": "top1",
    }
    assert not event_catalog.validate_event("automotion_beta_finished", payload)


def test_no_window_subreason_classification():
    from backend.services.studio.automotion.director import Context

    base = {
        "revision": "rev1",
        "aspect": "portrait",
        "width": 1080,
        "height": 1920,
        "fps_num": 30,
        "fps_den": 1,
        "frames": 150,
        "stage": "layered",
        "capabilities": ["live", "cutaway"],
        "plate_ref": "plate1",
        "matte_ref": None,
        "caption_owner": "html_template",
        "caption_enabled": True,
        "motion_allowed": True,
        "locked_template": "editorial",
        "timing": "cue",
        "cues": [{"id": "q0", "start": 10, "end": 40, "text": "hello"}],
    }

    # 1) shot_states_missing (protection_known=False)
    ctx_missing = Context.model_validate({
        **base,
        "shots": [{
            "id": "s0", "start": 0, "end": 150, "source_start_us": 0, "source_end_us": 5_000_000,
            "track_ref": "scene0", "manual": False, "people_count": "solo", "shot_scale": "medium",
            "narrative_role": "speaking", "primary_subject": "face", "speaker_confidence": "high",
            "speaker_id": None, "protection_known": False, "protected_regions": [],
        }],
    })
    assert am._classify_no_window(ctx_missing) == "shot_states_missing"

    # 2) all_shots_too_short (5s clip: 3s lead + 1s tail leaves only 1s < 3s min)
    ctx_short = Context.model_validate({
        **base,
        "shots": [{
            "id": "s0", "start": 0, "end": 150, "source_start_us": 0, "source_end_us": 5_000_000,
            "track_ref": "scene0", "manual": False, "people_count": "solo", "shot_scale": "medium",
            "narrative_role": "speaking", "primary_subject": "face", "speaker_confidence": "high",
            "speaker_id": None, "protection_known": True, "protected_regions": [],
        }],
    })
    assert am._classify_no_window(ctx_short) == "all_shots_too_short"


def test_snapshot_llm_telemetry_meta_reads_route_info_backend_provider(monkeypatch):
    fake_route = SimpleNamespace(
        provider=object(),
        info={"backend_provider": "deepseek", "model_name": "deepseek-chat"},
        identity={"provider": "deepseek"},
    )
    fake_mgr = SimpleNamespace(_snapshot_call_route=lambda: fake_route)
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: fake_mgr)
    tier, family = ab._snapshot_llm_telemetry_meta()
    assert tier == "deepseek"
    assert family == "deepseek-chat"


def test_caption_pass_frame_mismatch_records_detail_reason_in_telemetry(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_FLAGS", raising=False)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(ab, "_is_llm_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_packaging_runtime_ready", lambda: True)
    monkeypatch.setattr(ab, "_is_framing_runtime_ready", lambda: True)

    pid = "proj-cap-mismatch"
    vid = "var-1"
    rjid = "orig-job-1"
    proj_dir = store.directory(pid)
    (proj_dir / "raw").mkdir(parents=True)
    (proj_dir / "output" / "studio").mkdir(parents=True)
    src = proj_dir / "raw" / "input.mp4"
    src.write_bytes(b"mp4")
    (proj_dir / "output" / "studio" / f"{rjid}.mp4").write_bytes(b"mp4")

    draft = Draft(
        id="draft-1",
        title="Caption Mismatch",
        aspect="portrait",
        subtitles=True,
        scenes=[Scene(id="s1", start=0.0, end=10.0, shot_states=[{"shot_start": 0.0, "shot_end": 10.0, "narrative_role": "speaking", "person_count": "solo", "shot_scale": "medium", "protected_regions": []}])],
    )
    store.write(
        pid,
        {
            "generation": {"status": "completed", "features": {"studio_automotion_beta_v1": True}},
            "drafts": [draft.model_dump()],
            "jobs": [{"job_id": rjid, "status": "completed", "result": {"width": 1080, "height": 1920}}],
            "output_variants": [
                {
                    "id": vid,
                    "draft_id": "draft-1",
                    "status": "completed",
                    "render_job_id": rjid,
                    "aspect": "portrait",
                    "automotion_beta": {"status": "running", "_run_token": "tok-cm"},
                }
            ],
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: src)
    monkeypatch.setattr(ab, "_extract_source_cues", lambda _p, _d: [{"start": 1.0, "end": 5.0, "text": "hello world"}])
    monkeypatch.setattr(ab, "_render_clean_layered_plate", lambda _p, _v, _d, dest, **_kw: (dest.write_bytes(b"plate"), dest)[1])
    fake_overlay = tmp_path / "ov.mkv"
    fake_overlay.write_bytes(b"ov")
    monkeypatch.setattr(
        packaging_html,
        "prepare_overlay",
        lambda *_a, **_kw: packaging_html.OverlayJob(fake_overlay, "editorial", False, "none", "none", "completed", requested_template="editorial"),
    )
    monkeypatch.setattr("backend.services.studio.audio.has_audio", lambda _v: True)

    class FakePlan:
        receipt = ink_bridge.RenderReceipt(status="enhanced", reason="ok", elapsed_ms=100, candidate_windows=1)

        def render(self, *, measure, folder):
            return SimpleNamespace(status="prepared", intervals=(SimpleNamespace(start_frame=30, end_frame=120),))

    monkeypatch.setattr("backend.services.studio.automotion.prepare_ink_cutaways", lambda *_a, **_kw: FakePlan())
    monkeypatch.setattr(
        ab,
        "_composite_single_caption_pass",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("caption_pass_frame_mismatch:290!=300")),
    )

    def fake_hook(*, output_path, final_output_path, caption_pass_fn, **_kw):
        output_path.write_bytes(b"sub-plate")
        caption_pass_fn(output_path, final_output_path)
        return SimpleNamespace(outcome="applied", reason="ok")

    monkeypatch.setattr(jobs, "apply_layered_cutaway_hook", fake_hook)

    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(ab, "_emit_beta_event", lambda ev, props: emitted.append((ev, dict(props))))

    ab._run_automotion_beta_job(pid, vid, "tok-cm", trigger="auto", auto_motion_mode="top1")
    fin = [p for ev, p in emitted if ev == "automotion_beta_finished"]
    assert len(fin) == 1
    assert fin[0]["outcome"] == "failed"
    assert fin[0]["detail_reason"] == "frame_mismatch"
