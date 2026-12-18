"""Regression tests for production incidents observed on v1.6.9 in Sentry."""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from backend.core import sentry_setup
from backend.core.local_origin_guard import LocalOriginGuard
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
from backend.pipeline.failures import PipelineFailure


def test_capture_studio_exception_skips_job_stopped(monkeypatch, tmp_path):
    """JobStopped is a benign user cancellation and must never be sent to Sentry."""
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(sentry_setup, "_initialized", True)
    sent = []

    class _FakeScope:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def set_tag(self, *_args, **_kwargs):
            pass

        def set_context(self, *_args, **_kwargs):
            pass

    fake_sdk = MagicMock()
    fake_sdk.new_scope.return_value = _FakeScope()
    fake_sdk.capture_exception.side_effect = lambda err: sent.append(err) or "ev-id"
    monkeypatch.setitem(__import__("sys").modules, "sentry_sdk", fake_sdk)

    assert sentry_setup.capture_studio_exception(JobStopped("p1"), "screening") is None
    assert sentry_setup.capture_studio_exception(ProjectDeleted("p1"), "auto_frame") is None
    assert sent == []
    assert sentry_setup.capture_studio_exception(RuntimeError("boom"), "screening") == "ev-id"
    assert len(sent) == 1


def test_frame_for_strategy_reraises_job_stopped_without_sentry(monkeypatch):
    """User-stopped speaker framing must abort cleanly instead of falling back or calling Sentry."""
    from backend.services.studio import jobs

    strategy = MagicMock(aspect="portrait", template="classic")
    monkeypatch.setattr(jobs, "_project_strategy", lambda *_a, **_k: strategy)
    monkeypatch.setattr(jobs, "_caption_mask", lambda *_a, **_k: False)
    monkeypatch.setattr(jobs, "_framing_cues", lambda *_a, **_k: [])
    monkeypatch.setattr(
        jobs,
        "_speaker_framing",
        lambda *_a, **_k: (_ for _ in ()).throw(JobStopped("proj-1")),
    )
    reported = []
    monkeypatch.setattr(jobs, "capture_studio_exception", lambda err, phase, **kw: reported.append((err, phase)))

    with pytest.raises(JobStopped):
        jobs._apply_framing(
            "proj-1",
            {"scenes": [{"start": 0.0, "end": 5.0}]},
            "douyin",
            Path("/tmp/nonexistent.mp4"),
            False,
            {},
        )
    assert reported == []


def test_prepare_overlay_reraises_job_stopped_and_service_restarted(monkeypatch, tmp_path):
    """HTML overlay capture must propagate JobStopped and ServiceRestarted instead of downgrading."""
    from backend.services.studio import packaging_html

    reported = []
    monkeypatch.setattr(packaging_html, "report_overlay_failure", lambda err: reported.append(err))
    monkeypatch.setattr(packaging_html, "overlay_cache_path", lambda *_a, **_k: tmp_path / "overlay.mkv")
    monkeypatch.setattr(packaging_html, "load_project_word_timing", lambda _pid: [])
    monkeypatch.setattr(packaging_html, "load_project_transcript", lambda _pid: [])

    for exc_cls in (JobStopped, ServiceRestarted):
        async def _raise_cancel(_frames, _fps, _cls=exc_cls):
            raise _cls()

        with pytest.raises(exc_cls):
            packaging_html.prepare_overlay(
                project_id="p1",
                packaging={"title": "Demo", "captions": []},
                duration=2.0,
                template="editorial",
                features={"html_packaging": True},
                capture=_raise_cancel,
            )
    assert reported == []


def test_import_options_accepts_all_14_platforms_and_converts_validation_error_to_422():
    """All 14 registered platforms fit ImportOptions; invalid inputs produce HTTP 422 instead of 500."""
    from backend.api.v1.studio import _build_import_options
    from backend.services.platform_strategy import list_platform_strategies

    all_ids = [item["id"] for item in list_platform_strategies()]
    assert len(all_ids) == 14
    opts = _build_import_options(
        source_window_start=None,
        source_window_end=None,
        platforms=all_ids,
    )
    assert opts.platforms == all_ids

    with pytest.raises(HTTPException) as exc_info:
        _build_import_options(
            source_window_start=60.0,
            source_window_end=30.0,
            platforms=["douyin"],
        )
    assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as bad_platform:
        _build_import_options(
            source_window_start=None,
            source_window_end=None,
            platforms=["unknown_platform_xyz"],
        )
    assert bad_platform.value.status_code == 422


def test_scan_speakers_subprocess_preserves_timeout_expired_for_telemetry(monkeypatch, tmp_path):
    """Framing worker timeout preserves subprocess.TimeoutExpired so telemetry classifies it as timeout."""
    from backend.services.studio import framing
    from backend.services.studio.models import Scene

    video = tmp_path / "in.mp4"
    video.write_bytes(b"video")
    monkeypatch.delenv("AUTOCLIP_FRAMING_IN_PROCESS", raising=False)
    monkeypatch.setattr(framing, "is_installed", lambda: True)

    def _raise_timeout(cmd, *, timeout, env):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    monkeypatch.setattr(framing, "_run_worker_subprocess", _raise_timeout)

    from backend.core.failure_codes import UserFacingError

    with pytest.raises(UserFacingError) as exc_info:
        framing.scan_speakers(video, [Scene(id="s1", start=0.0, end=5.0, label="intro")])
    assert sentry_setup.studio_error_code(exc_info.value) == "timeout"


def test_local_origin_guard_handles_vanished_file_before_and_after_headers():
    """Concurrent file deletion during FileResponse streaming never bubbles an unhandled 500."""
    async def _vanished_before_headers(scope, receive, send):
        raise FileNotFoundError("gone before start")

    async def _vanished_after_headers(scope, receive, send):
        await send({
            "type": "http.response.start",
            "status": 206,
            "headers": [(b"content-type", b"video/mp4")],
        })
        raise FileNotFoundError("gone after 206 headers")

    async def _vanished_stat_runtime_error(scope, receive, send):
        raise RuntimeError("File at path /tmp/gone.mp4 does not exist.")

    guard_before = LocalOriginGuard(_vanished_before_headers, origins=[], enforce_local_host=False)
    guard_stat = LocalOriginGuard(_vanished_stat_runtime_error, origins=[], enforce_local_host=False)
    guard_after = LocalOriginGuard(_vanished_after_headers, origins=[], enforce_local_host=False)

    sent_before = []
    sent_stat = []
    sent_after = []

    async def _run():
        scope = {"type": "http", "method": "GET", "path": "/video.mp4", "headers": []}

        async def _recv():
            return {"type": "http.request", "body": b"", "more_body": False}

        await guard_before(scope, _recv, lambda m: sent_before.append(m) or asyncio.sleep(0))
        await guard_stat(scope, _recv, lambda m: sent_stat.append(m) or asyncio.sleep(0))
        await guard_after(scope, _recv, lambda m: sent_after.append(m) or asyncio.sleep(0))

    asyncio.run(_run())
    assert sent_before[0]["type"] == "http.response.start"
    assert sent_before[0]["status"] == 404
    assert sent_stat[0]["type"] == "http.response.start"
    assert sent_stat[0]["status"] == 404
    assert sent_after[0]["type"] == "http.response.start"
    assert sent_after[0]["status"] == 206
    assert sent_after[-1] == {"type": "http.response.body", "body": b"", "more_body": False}


def test_preflight_llm_converts_require_analysis_value_error_to_llm_not_configured(monkeypatch):
    """Missing analysis binding in ai_models.json must raise llm_not_configured instead of ValueError."""
    from backend.core import llm_manager
    from backend.services.simple_pipeline_adapter import SimplePipelineAdapter

    monkeypatch.delenv("AUTOCLIP_LLM_CACHE_DIR", raising=False)
    monkeypatch.setattr(
        llm_manager,
        "get_llm_manager",
        lambda: (_ for _ in ()).throw(ValueError("分析模型配置需要修复")),
    )

    with pytest.raises(PipelineFailure) as exc_info:
        SimplePipelineAdapter._preflight_llm()
    assert exc_info.value.code == "llm_not_configured"
    assert exc_info.value.code in sentry_setup.POSTHOG_ONLY_STUDIO_ERROR_CODES


def test_unsafe_extension_download_error_classifies_as_source_unsupported():
    """yt-dlp _UnsafeExtensionError maps to source_unsupported and stays PostHog-only."""
    from backend.utils.download_failure_observe import observe_download_failure

    obs = observe_download_failure(
        "ERROR: The extracted extension ('html') is unusual and will be skipped for safety reasons."
    )
    assert obs == {"token": "unsupported", "code": "source_unsupported"}
    assert "source_unsupported" in sentry_setup.POSTHOG_ONLY_STUDIO_ERROR_CODES


def test_polling_dedup_covers_obs_status_replays_and_rendered_video():
    """OBS status/replays and rendered_video endpoints are capped to one report per process."""
    for mod, fn in (
        ("backend.api.v1.obs", "status"),
        ("backend.api.v1.obs", "list_replays"),
        ("backend.services.obs.worker", "latest"),
        ("backend.services.obs.worker", "replays"),
        ("backend.api.v1.studio", "rendered_video"),
    ):
        event = {
            "exception": {
                "values": [
                    {
                        "type": "OperationalError",
                        "stacktrace": {"frames": [{"module": mod, "function": fn}]},
                    }
                ]
            }
        }
        assert sentry_setup._polling_endpoint(event) is not None
