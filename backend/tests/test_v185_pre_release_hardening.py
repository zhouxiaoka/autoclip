"""Regression tests for v1.8.5 pre-release hardening (4 audit items)."""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# 1. P0: studio_automotion_beta_v1 remote kill-switch enforcement
# ---------------------------------------------------------------------------


def test_automotion_beta_enabled_respects_snapshot_safe_mode_and_env(monkeypatch):
    from backend.services.studio import features

    monkeypatch.delenv("AUTOCLIP_FLAGS", raising=False)
    assert features.automotion_beta_enabled(None) is True
    assert features.automotion_beta_enabled({"studio_automotion_beta_v1": True}) is True
    assert features.automotion_beta_enabled({"studio_automotion_beta_v1": False}) is False
    assert features.automotion_beta_enabled({"studio_automotion_beta_v1": True, "autoclip_safe_mode": True}) is False

    monkeypatch.setenv("AUTOCLIP_FLAGS", "studio_automotion_beta_v1=off")
    assert features.automotion_beta_enabled({"studio_automotion_beta_v1": True}) is False

    monkeypatch.setenv("AUTOCLIP_FLAGS", "autoclip_safe_mode=on")
    assert features.automotion_beta_enabled({"studio_automotion_beta_v1": True}) is False


def test_automotion_scheduling_and_manual_trigger_blocked_when_flag_off(tmp_path, monkeypatch):
    from backend.core.failure_codes import UserFacingError
    from backend.services.studio import jobs, store
    from backend.services.studio.jobs_parts import automotion_beta as ab

    monkeypatch.delenv("AUTOCLIP_FLAGS", raising=False)
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))

    pid = "proj-am-killswitch"
    vid = "var-1"
    rjid = "job-render-1"
    proj_dir = store.directory(pid)
    raw_dir = proj_dir / "raw"
    out_dir = proj_dir / "output" / "studio"
    raw_dir.mkdir(parents=True)
    out_dir.mkdir(parents=True)
    src_video = raw_dir / "input.mp4"
    src_video.write_bytes(b"mp4")
    (out_dir / f"{rjid}.mp4").write_bytes(b"mp4")

    data = {
        "generation": {
            "status": "completed",
            "created_at": "2026-12-29T00:00:00Z",
            "auto_motion_mode": "top1",
            "automotion_auto_pending": True,
            "features": {"studio_automotion_beta_v1": False},
        },
        "drafts": [
            {
                "id": "draft-1",
                "title": "Test",
                "subtitles": True,
                "scenes": [{"id": "s1", "start": 0.0, "end": 5.0}],
            }
        ],
        "jobs": [{"job_id": rjid, "status": "completed", "result": {"width": 1080, "height": 1920}}],
        "output_variants": [
            {
                "id": vid,
                "draft_id": "draft-1",
                "status": "completed",
                "render_job_id": rjid,
                "aspect": "portrait",
            }
        ],
    }
    store.write(pid, data)
    monkeypatch.setattr(jobs, "source", lambda _pid: src_video)

    # 1) Mode resolution returns "off" even with explicit mode_override="top1"/"all"
    assert ab._project_auto_motion_mode(pid, data) == "off"
    assert ab._project_auto_motion_mode(pid, data, mode_override="top1") == "off"
    assert ab._project_auto_motion_mode(pid, data, mode_override="all") == "off"

    # 2) Candidate selection returns []
    assert ab._select_progressive_candidates(data, pid, "top1") == []

    # 3) Progressive scheduler returns False and clears automotion_auto_pending
    assert ab.schedule_progressive_automotion(pid, mode_override="top1") is False
    saved = store.read(pid)
    assert saved["generation"]["automotion_auto_pending"] is False
    assert "automotion_beta" not in saved["output_variants"][0]

    # 4) Manual trigger rejects without mutating variant state (even when source is missing!)
    with pytest.raises(UserFacingError):
        ab.request_automotion_beta(pid, vid, trigger="manual")
    assert "automotion_beta" not in store.read(pid)["output_variants"][0]

    monkeypatch.setattr(jobs, "source", lambda _pid: None)
    with pytest.raises(UserFacingError):
        ab.request_automotion_beta(pid, vid, trigger="manual")
    monkeypatch.setattr(jobs, "source", lambda _pid: src_video)

    # 5) Project with flag=True still blocked by caller features override or AUTOCLIP_FLAGS
    data["generation"]["features"] = {"studio_automotion_beta_v1": True}
    store.write(pid, data)
    with pytest.raises(UserFacingError):
        ab.request_automotion_beta(pid, vid, trigger="manual", features={"studio_automotion_beta_v1": False})

    monkeypatch.setenv("AUTOCLIP_FLAGS", "studio_automotion_beta_v1=off")
    assert ab._project_auto_motion_mode(pid, data, mode_override="top1") == "off"
    with pytest.raises(UserFacingError):
        ab.request_automotion_beta(pid, vid, trigger="manual")

    # 6) Queued progressive batch must not claim variants once AutoMotion is disabled
    called_workers: list[str] = []
    monkeypatch.setattr(jobs, "_run_automotion_beta_job", lambda _p, v, *_a, **_kw: called_workers.append(v))
    ab._run_progressive_automotion_batch(pid, [vid], mode="all")
    assert called_workers == []
    assert "automotion_beta" not in store.read(pid)["output_variants"][0]


# ---------------------------------------------------------------------------
# 2. P1: Issue #1470 stdin=DEVNULL & local ASR failure warning logs
# ---------------------------------------------------------------------------


def test_media_precheck_and_zero_key_pass_stdin_devnull(tmp_path, monkeypatch):
    from backend.pipeline import media_precheck
    from backend.services import sensevoice_runtime, zero_key_pipeline

    seen: list[dict] = []

    def fake_run(cmd, **kwargs):
        seen.append({"cmd": cmd, "stdin": kwargs.get("stdin")})
        return SimpleNamespace(returncode=0, stdout=b'{"streams":[],"format":{}}' if not kwargs.get("text") else '{"streams":[],"format":{}}', stderr="")

    monkeypatch.setattr(media_precheck.subprocess, "run", fake_run)
    monkeypatch.setattr(zero_key_pipeline.subprocess, "run", fake_run)
    monkeypatch.setattr(sensevoice_runtime.subprocess, "run", fake_run)

    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"0")
    media_precheck.probe(vid)
    media_precheck.ffmpeg_decode_duration(vid)
    zero_key_pipeline._extract_keyframes(vid, tmp_path / "kf", duration=10.0, count=1)
    zero_key_pipeline._grab_frame_jpeg(vid, 1.0)
    sensevoice_runtime._run_subprocess(["echo", "ok"])

    assert len(seen) == 5
    for call in seen:
        assert call["stdin"] is subprocess.DEVNULL, f"Missing stdin=DEVNULL for {call['cmd']}"


def test_zero_key_local_transcription_failure_logs_warning_without_leaking_path(tmp_path, monkeypatch, caplog):
    from backend.services import sensevoice_runtime, zero_key_pipeline
    from backend.utils import speech_recognizer

    secret_path = tmp_path / "private_secret_folder" / "sensitive_video.mp4"
    secret_path.parent.mkdir(parents=True)
    secret_path.write_bytes(b"0")
    out_srt = tmp_path / "out.srt"

    monkeypatch.setattr(sensevoice_runtime, "status", lambda: {"status": "ready"})
    monkeypatch.setattr(
        sensevoice_runtime,
        "transcribe",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError(f"boom at {secret_path}")),
    )
    monkeypatch.setattr(
        speech_recognizer,
        "generate_subtitle_for_video",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError(f"whisper crashed at {secret_path}")),
    )

    with caplog.at_level(logging.WARNING, logger="backend.services.zero_key_pipeline"):
        engine = zero_key_pipeline._run_local_transcription(secret_path, out_srt)

    assert engine is None
    warnings = [rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING]
    assert any("SenseVoice local transcription failed: RuntimeError" in m for m in warnings)
    assert any("Local ASR transcription failed: OSError" in m for m in warnings)
    for msg in warnings:
        assert "private_secret_folder" not in msg
        assert "sensitive_video.mp4" not in msg


# ---------------------------------------------------------------------------
# 3. P1: chatgpt_oauth_finished callback_received: bool
# ---------------------------------------------------------------------------


def test_chatgpt_oauth_finished_emits_callback_received_and_catalog_in_sync(monkeypatch):
    import json
    from backend.services import chatgpt_siwc
    from backend.services.chatgpt_siwc_parts import oauth_flow

    root = Path(__file__).resolve().parents[2]
    docs_cat = root / "docs" / "analytics" / "event_catalog.json"
    core_cat = root / "backend" / "core" / "event_catalog.json"
    assert docs_cat.read_bytes() == core_cat.read_bytes()

    schema = json.loads(docs_cat.read_text(encoding="utf-8"))["events"]["chatgpt_oauth_finished"]
    assert schema["properties"]["callback_received"]["type"] == "boolean"
    assert "callback_received" in schema["required"]

    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(oauth_flow, "_emit_siwc_event", lambda ev, props: emitted.append((ev, dict(props))))

    # Early failure before loopback callback -> callback_received=False
    monkeypatch.setattr(chatgpt_siwc, "keychain_available", lambda: False)
    with pytest.raises(chatgpt_siwc.SIWCError):
        oauth_flow.begin_sign_in()
    finished = [props for ev, props in emitted if ev == "chatgpt_oauth_finished"]
    assert len(finished) == 1
    assert finished[0]["outcome"] == "error"
    assert finished[0]["callback_received"] is False

    # Flow finishing without callback vs with callback
    import threading
    import time

    emitted.clear()
    flow_no_cb = {"lock": threading.Lock(), "started_at": time.monotonic(), "callback_received": False}
    oauth_flow._emit_siwc_finished(flow_no_cb, "expired", reason="attempt_expired")
    assert emitted[-1][1]["callback_received"] is False

    flow_with_cb = {"lock": threading.Lock(), "started_at": time.monotonic(), "callback_received": True}
    oauth_flow._emit_siwc_finished(flow_with_cb, "success")
    assert emitted[-1][1]["callback_received"] is True

    # Callback arrived at loopback listener (even if state check returned 400) -> callback_received=True
    flow_arrived_bad_state = {
        "lock": threading.Lock(),
        "started_at": time.monotonic(),
        "callback_received": False,
        "callback_arrived": True,
    }
    oauth_flow._emit_siwc_finished(flow_arrived_bad_state, "expired", reason="attempt_expired")
    assert emitted[-1][1]["callback_received"] is True
