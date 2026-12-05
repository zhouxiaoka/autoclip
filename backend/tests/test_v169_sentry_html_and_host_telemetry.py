"""Regression tests for v1.6.9 Plan A fixes:
1. PYTHON-FASTAPI-62: HTML overlay encode_ffv1 tail timeout floor + no Sentry error on expected timeout downgrade.
2. PostHog 0-2: preserve base_url_host on successful studio_generation_finished events without stitching across sources.
3. PYTHON-FASTAPI-V/T: suppress harmless Windows asyncio.windows_events / proactor_events accept/teardown OSError noise.
"""
from __future__ import annotations

import subprocess

from backend.core import sentry_setup
from backend.services.studio import attempts, failure_identity, packaging_html, store


def test_python_fastapi_62_ffv1_gets_encode_tail_floor_and_timeout_skips_sentry(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("AUTOCLIP_TEMPLATE_BUDGET_SEC", raising=False)
    monkeypatch.setattr("backend.services.studio.template_choice.runtime_is_ready", lambda: True)
    monkeypatch.setattr(packaging_html, "load_project_word_timing", lambda _pid: [])
    monkeypatch.setattr(packaging_html, "load_project_transcript", lambda _pid: [])

    # Simulate Playwright capture taking 80s out of 90s default budget (leaving 10s).
    ticks = iter([0.0, 0.0, 80.0, 80.0])
    seen_timeout: list[float] = []

    def fake_encode(_holds, _dest, fps=30, *, timeout, run=None):
        seen_timeout.append(timeout)
        raise packaging_html.OverlayEncodeError("timeout")

    monkeypatch.setattr(packaging_html, "encode_ffv1", fake_encode)
    job = packaging_html.prepare_overlay(
        "p_ffv1_tail",
        "editorial",
        None,
        1.0,
        features={"pkg_templates_v1": True},
        capture=lambda count, _fps: [{"index": 0, "count": count, "png": b"png"}],
        clock=lambda: next(ticks),
    )
    assert job.downgraded is True
    assert job.downgrade_reason == "over_budget"
    # Instead of starving ffv1 with 10s, it receives the 60s encode floor (capped by 90s budget).
    assert seen_timeout == [60.0]

    # Direct encode_ffv1 TimeoutExpired must downgrade cleanly without firing report_overlay_failure (PYTHON-FASTAPI-62).
    reported: list[BaseException] = []
    monkeypatch.setattr(packaging_html, "report_overlay_failure", lambda err: reported.append(err))
    png = tmp_path / "f.png"
    png.write_bytes(b"png")

    def raise_timeout(_cmd):
        raise subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=10)

    try:
        packaging_html.encode_ffv1([(png, 1)], tmp_path / "out.mkv", fps=30, timeout=10, run=raise_timeout)
        assert False, "expected OverlayEncodeError"
    except packaging_html.OverlayEncodeError as err:
        assert err.reason == "timeout"
    assert reported == []


def test_0_2_frozen_identity_preserves_base_url_host_for_completed_terminal_events(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_host_ok"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)

    # frozen() stays strictly (provider, config_source); carry_phase() carries phase_connection cleanly.
    start_analysis = {
        "provider": "compatible",
        "config_source": "customized",
        "phase_connection": {
            "provider": "compatible",
            "config_source": "customized",
            "model": "llama-3.3-70b",
            "base_url_host": "api.groq.com",
        },
        "status": "running",
        "phase": "rendering",
        "run_id": "run_ok",
        "instance": store.INSTANCE,
    }
    assert failure_identity.frozen(start_analysis) == {
        "provider": "compatible",
        "config_source": "customized",
    }
    assert failure_identity.carry_phase(start_analysis) == {
        "phase_connection": {
            "provider": "compatible",
            "config_source": "customized",
            "model": "llama-3.3-70b",
            "base_url_host": "api.groq.com",
        }
    }

    # End-to-end settle_generation -> studio_generation_finished carries base_url_host on success.
    def seed(data):
        receipt = attempts.open_attempt(data, "generation", run_id="run_ok", now=store.now())
        data["analysis"] = start_analysis
        data["generation"] = {
            **failure_identity.frozen(start_analysis),
            **failure_identity.carry_phase(start_analysis),
            "status": "rendering",
            "attempt_id": receipt["attempt_id"],
            "auto_start": True,
            "instance": store.INSTANCE,
        }
        variants = [
            {
                "id": "v1",
                "draft_id": "d1",
                "strategy_id": "douyin",
                "status": "completed",
            }
        ]
        attempts.own_outputs(data, variants)
        data["output_variants"] = variants

    store.change(pid, seed)
    store.change(pid, lambda d: store.settle_attempt(d, kind="finish"))
    after = store.read(pid)
    assert after["generation"]["status"] == "completed"
    settled = next(a for a in after["attempts"] if a["state"] == "completed")
    event = attempts._terminal_event(settled)
    assert event["event"] == "studio_generation_finished"
    assert event["properties"]["outcome"] == "success"
    assert event["properties"]["base_url_host"] == "api.groq.com"

    # Mismatched phase_connection provider must NEVER be stitched onto a different provider's summary.
    mismatched_receipt = {"attempt_id": "a_mis", "kind": "generation", "flow_id": "f1", "sequence": 1}
    attempts.settle(
        mismatched_receipt,
        "completed",
        {
            "provider": "deepseek",
            "config_source": "preset",
            "phase_connection": {
                "provider": "glm",
                "config_source": "customized",
                "base_url_host": "glm.example",
            },
        },
        now=store.now(),
    )
    assert "base_url_host" not in mismatched_receipt["summary"]


def test_python_fastapi_v_and_t_windows_events_proactor_noise_suppressed():
    class _WinOSError(OSError):
        def __init__(self, winerror: int):
            super().__init__(f"winerror {winerror}")
            self.winerror = winerror

    # PYTHON-FASTAPI-V: asyncio.windows_events.finish_accept OSError (WinError 64 / 10038)
    event_v = {
        "exception": {
            "values": [
                {
                    "type": "OSError",
                    "stacktrace": {
                        "frames": [
                            {"filename": "asyncio/windows_events.py", "module": "asyncio.windows_events", "function": "finish_accept"},
                            {"filename": "asyncio/windows_events.py", "module": "asyncio.windows_events", "function": "_poll"},
                        ]
                    },
                }
            ]
        }
    }
    exc_v = _WinOSError(10038)
    assert sentry_setup._is_harmless_proactor_disconnect(event_v, {"exc_info": (type(exc_v), exc_v, None)}) is True

    # PYTHON-FASTAPI-T: asyncio.proactor_events.loop OSError (WinError 6 / 995)
    event_t = {
        "exception": {
            "values": [
                {
                    "type": "OSError",
                    "stacktrace": {
                        "frames": [
                            {"filename": "asyncio/proactor_events.py", "module": "asyncio.proactor_events", "function": "loop"},
                        ]
                    },
                }
            ]
        }
    }
    exc_t = _WinOSError(6)
    assert sentry_setup._is_harmless_proactor_disconnect(event_t, {"exc_info": (type(exc_t), exc_t, None)}) is True

    # Backend frame on stack MUST still be reported even with matching winerror
    event_backend = {
        "exception": {
            "values": [
                {
                    "type": "OSError",
                    "stacktrace": {
                        "frames": [
                            {"filename": "asyncio/windows_events.py", "module": "asyncio.windows_events", "function": "finish_accept"},
                            {"filename": "backend/api/v1/studio.py", "module": "backend.api.v1.studio", "function": "workspace"},
                        ]
                    },
                }
            ]
        }
    }
    assert sentry_setup._is_harmless_proactor_disconnect(event_backend, {"exc_info": (type(exc_v), exc_v, None)}) is False
