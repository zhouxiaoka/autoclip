"""Regression tests for v1.7.9 forensic fixes:
1. PYTHON-FASTAPI-D9: unconditional _disable_xet() on Whisper downloads (including official HF).
2. PYTHON-FASTAPI-70: WinError 10022 / EINVAL muted in Windows Proactor socket shutdown.
3. local_quick_cut degrade_reason observability (no null degrade_reason on local_quick_cut).
4. Zernio auth preflight (needs_reconnect -> 401), HTTP error classification, and social_publish_finished catalog.
"""
from __future__ import annotations

import errno
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import windows_asyncio
from backend.services import whisper_model_manager as wmm
from backend.services import zernio_publisher as zernio
from backend.services.studio import attempts
from backend.services.studio.jobs_parts.recovery_policy import (
    _build_visual_local_quick_cut_drafts,
    _salvage_srt_local_quick_cut_drafts,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. PYTHON-FASTAPI-D9: unconditional _disable_xet() for official HF endpoint
# ---------------------------------------------------------------------------

def test_whisper_download_disables_xet_for_official_hf_endpoint(monkeypatch, tmp_path):
    import sys
    import types

    events: list[str] = []
    fake_hub = types.ModuleType("huggingface_hub")
    fake_hub.snapshot_download = lambda **kw: None  # type: ignore[attr-defined]
    fake_constants = types.ModuleType("huggingface_hub.constants")
    fake_constants.HF_HUB_DISABLE_XET = False  # type: ignore[attr-defined]
    fake_hub.constants = fake_constants  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", fake_constants)

    monkeypatch.setattr(wmm.whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(wmm.whisper_runtime, "get_models_dir", lambda: tmp_path)
    monkeypatch.setattr(wmm, "_silence_download_progress", lambda: None)
    monkeypatch.setattr(wmm, "download_plan", lambda: [("huggingface", wmm.OFFICIAL_ENDPOINT)])
    monkeypatch.setattr(wmm, "_disable_xet", lambda: events.append("disable_xet"))
    monkeypatch.setattr(
        wmm,
        "_fetch_snapshot",
        lambda _fn, _args, _repo, endpoint: events.append(f"fetch:{endpoint}"),
    )

    mgr = wmm.WhisperModelManager()
    mgr._download_state["tiny"] = {"status": "downloading", "progress": 0}
    mgr._download_blocking("tiny")

    assert "disable_xet" in events
    fetch_idx = events.index(f"fetch:{wmm.OFFICIAL_ENDPOINT}")
    assert events.index("disable_xet") < fetch_idx


# ---------------------------------------------------------------------------
# 2. PYTHON-FASTAPI-70: WinError 10022 / EINVAL benign shutdown
# ---------------------------------------------------------------------------

def test_windows_proactor_mutes_winerror_10022_and_einval():
    einval_exc = OSError(errno.EINVAL, "Invalid argument")
    assert windows_asyncio._is_benign_shutdown_error(einval_exc) is True

    wsa_einval = OSError(errno.EINVAL, "Invalid argument")
    wsa_einval.winerror = 10022  # type: ignore[attr-defined]
    assert windows_asyncio._is_benign_shutdown_error(wsa_einval) is True

    closed = False
    detached = False

    class FakeSock:
        def fileno(self):
            return 10

        def shutdown(self, _how):
            raise wsa_einval

        def close(self):
            nonlocal closed
            closed = True

    class FakeServer:
        def _detach(self, _transport):
            nonlocal detached
            detached = True

    transport = SimpleNamespace(
        _called_connection_lost=False,
        _protocol=SimpleNamespace(connection_lost=lambda _exc: None),
        _sock=FakeSock(),
        _server=FakeServer(),
    )
    windows_asyncio._call_connection_lost(transport, None)
    assert closed is True
    assert detached is True
    assert transport._called_connection_lost is True


# ---------------------------------------------------------------------------
# 3. local_quick_cut degrade_reason observability
# ---------------------------------------------------------------------------

def test_local_quick_cut_helpers_and_settle_always_record_degrade_reason(monkeypatch, tmp_path):
    video = tmp_path / "sample.mp4"
    video.write_bytes(b"fake")
    prefs = SimpleNamespace(aspect="portrait")

    monkeypatch.setattr("backend.services.studio.intelligence._probe", lambda _v: {"duration": 40.0})

    visual_plan: dict = {"id": "plan-1", "confirmed_analysis": "visual"}
    v_drafts = _build_visual_local_quick_cut_drafts("p1", video, prefs, visual_plan)
    assert v_drafts
    assert visual_plan["degrade_reason"] == "visual_local_quick_cut_fallback"
    assert visual_plan["fallback_origin"] == "local_quick_cut"

    sub_plan: dict = {"id": "plan-2", "confirmed_analysis": "subtitle"}
    s_drafts = _salvage_srt_local_quick_cut_drafts("p2", video, prefs, sub_plan, 40.0, reason="empty_drafts")
    assert s_drafts
    assert sub_plan["degrade_reason"] == "subtitle_local_quick_cut_fallback"
    assert sub_plan["fallback_origin"] == "local_quick_cut"

    # attempts.settle() preserves the new degrade_reason enums
    receipt = {"attempt_id": "a1", "plan_id": "plan-2", "kind": "generation"}
    attempts.settle(receipt, "completed", {"fallback_origin": "local_quick_cut"}, plan=sub_plan)
    assert receipt["degrade_reason"] == "subtitle_local_quick_cut_fallback"

    # Even if plan.degrade_reason was missing, local_quick_cut fallback_origin still gets a non-null enum
    receipt_missing_plan = {"attempt_id": "a2", "plan_id": "plan-3", "kind": "generation"}
    attempts.settle(
        receipt_missing_plan,
        "completed",
        {"fallback_origin": "local_quick_cut"},
        plan={"id": "plan-3", "confirmed_analysis": "visual"},
        base={"fallback_origin": "local_quick_cut"},
    )
    assert receipt_missing_plan["degrade_reason"] == "visual_local_quick_cut_fallback"

    # Catalog enum stays in lockstep with attempts.DEGRADE_REASONS
    catalog = json.loads((REPO_ROOT / "backend" / "core" / "event_catalog.json").read_text(encoding="utf-8"))
    assert tuple(catalog["enums"]["degrade_reason"]) == attempts.DEGRADE_REASONS


# ---------------------------------------------------------------------------
# 4. Zernio auth preflight, HTTP error classification & catalog contract
# ---------------------------------------------------------------------------

def test_zernio_error_classification_and_reauth_preflight(monkeypatch):
    assert zernio.classify_zernio_error_code(401) == "authentication"
    assert zernio.classify_zernio_error_code(403) == "permission_denied"
    assert zernio.classify_zernio_error_code(402) == "insufficient_quota"
    assert zernio.classify_zernio_error_code(404) == "missing_resource"
    assert zernio.classify_zernio_error_code(422) == "validation"
    assert zernio.classify_zernio_error_code(429) == "rate_limited"
    assert zernio.classify_zernio_error_code(502) == "http_5xx"
    assert zernio.classify_zernio_error_code(None, "request timed out") == "timeout"
    assert zernio.classify_zernio_error_code(None, "network connection reset") == "network"

    # Needs-reconnect account fails fast with 401 before export/upload
    cfg = zernio.ZernioConfig(api_key="zk-test", base_url="https://zernio.example/api")
    monkeypatch.setattr(
        zernio,
        "list_accounts",
        lambda **_kw: [{"platform": "youtube", "active": False, "needs_reconnect": True, "account_id": "acc1"}],
    )
    req = zernio.ZernioPublishRequest(project_id="p1", clip_id="c1", platforms=["youtube"])
    with pytest.raises(zernio.ZernioError) as exc_info:
        zernio.publish_clip(req, config=cfg)
    assert exc_info.value.status_code == 401
    assert "重新授权" in str(exc_info.value)

    # _run_job records platforms, http_status, and error_code on ZernioError
    recorded: dict = {}
    monkeypatch.setattr(zernio, "_read_job", lambda _id: None)
    monkeypatch.setattr(zernio, "_remember_job", lambda job, **_kw: recorded.update(job))
    monkeypatch.setattr(
        zernio,
        "publish_clip",
        lambda _r: (_ for _ in ()).throw(zernio.ZernioError("expired", status_code=401)),
    )
    zernio._run_job("jz-auth", req)
    assert recorded["status"] == "failed"
    assert recorded["http_status"] == 401
    assert recorded["error_code"] == "authentication"
    assert recorded["platforms"] == ["youtube"]

    # social_publish_finished catalog contract includes platform and http_status
    catalog = json.loads((REPO_ROOT / "backend" / "core" / "event_catalog.json").read_text(encoding="utf-8"))
    spf_props = catalog["events"]["social_publish_finished"]["properties"]
    assert "platform" in spf_props
    assert "http_status" in spf_props
