"""Wave 5 (W5-1): Subtitle-route ANALYZE transient LLM failures rescue via local_quick_cut when input.srt exists."""

from pathlib import Path
from unittest.mock import patch

import pytest

from backend.services.studio import jobs
from backend.services.studio.jobs_parts import content_analysis


def _write_sample_srt(directory: Path) -> Path:
    srt = directory / "input.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:18,000\n今天聊聊为什么大多数团队的自动化工作流都会卡在最后一步。\n\n"
        "2\n00:00:18,500 --> 00:00:42,000\n核心原因在于异常恢复链路缺失，一旦模型限流就直接整单报错。\n\n"
        "3\n00:00:42,500 --> 00:01:08,000\n只要本地字幕已经落盘，完全可以用确定性切片兜底交付可编辑成片。\n",
        encoding="utf-8",
    )
    return srt


def _make_plan() -> dict:
    return {
        "route": "subtitle",
        "source_duration": 120.0,
        "content_type": "talk",
        "preferences": {"goal": "content", "aspect": "portrait", "language": "zh"},
        "overrides": {"goal": "content", "aspect": "portrait", "language": "zh"},
        "analysis_preferences": {"analysis_mode": "auto"},
    }


@pytest.mark.parametrize(
    ("code", "http_status", "message"),
    [
        ("provider_error", 502, "Upstream provider 502 Bad Gateway"),
        ("rate_limited", 429, "Rate limit exceeded, please retry later"),
        ("timeout", None, "Read timed out waiting for LLM response"),
        ("invalid_response", None, "Invalid JSON payload from model"),
        ("upstream_unavailable", 503, "Service temporarily unavailable"),
    ],
)
def test_w5_1_subtitle_analyze_transient_failure_salvages_local_quick_cut(
    tmp_path: Path,
    monkeypatch,
    code: str,
    http_status: int | None,
    message: str,
) -> None:
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    _write_sample_srt(tmp_path)

    err = jobs.ContentPipelineFailure("ANALYZE", message, code=code)
    if http_status is not None:
        err.http_status = http_status

    monkeypatch.setattr(jobs, "run_content", lambda *a, **kw: (_ for _ in ()).throw(err))
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 120.0, "audio": True})
    monkeypatch.setattr(jobs.intelligence, "validate_scenes", lambda scenes, dur: None)
    monkeypatch.setattr(jobs, "_complete_thought_bounds", lambda _pid, spans, **kw: list(spans))
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})

    drafts = content_analysis._content_drafts("proj-w5-1", _make_plan(), video)
    assert drafts, f"Expected local_quick_cut rescue drafts for code={code}"
    assert all(d.get("fallback_origin") == "local_quick_cut" for d in drafts)


@pytest.mark.parametrize(
    ("code", "http_status", "upstream_type", "message"),
    [
        ("authentication", 401, "invalid_key", "Incorrect API key provided"),
        ("provider_error", 402, "insufficient_quota", "Insufficient balance"),
        ("forbidden", 403, "permission_denied", "Forbidden"),
        ("rate_limited", 429, "insufficient_quota", "You exceeded your current quota, please check your plan and billing details"),
        ("job_budget", None, "", "Job budget exceeded"),
        ("cancelled", None, "", "Cancelled by user"),
    ],
)
def test_w5_1_subtitle_analyze_auth_billing_and_budget_never_rescue(
    tmp_path: Path,
    monkeypatch,
    code: str,
    http_status: int | None,
    upstream_type: str,
    message: str,
) -> None:
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    _write_sample_srt(tmp_path)

    err = jobs.ContentPipelineFailure("ANALYZE", message, code=code, upstream_error_type=upstream_type)
    if http_status is not None:
        err.http_status = http_status

    assert content_analysis._should_rescue_subtitle_analyze_with_local_quick_cut(err) is False

    monkeypatch.setattr(jobs, "run_content", lambda *a, **kw: (_ for _ in ()).throw(err))
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 120.0, "audio": True})
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})

    with pytest.raises(jobs.ContentPipelineFailure) as exc_info:
        content_analysis._content_drafts("proj-w5-1-auth", _make_plan(), video)
    assert exc_info.value is err


def test_w5_1_subtitle_analyze_transient_failure_without_srt_rescues_visually_unless_too_short(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    # No input.srt on disk

    err = jobs.ContentPipelineFailure("ANALYZE", "502 Bad Gateway", code="provider_error")
    err.http_status = 502

    monkeypatch.setattr(jobs, "run_content", lambda *a, **kw: (_ for _ in ()).throw(err))
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})
    with patch.object(jobs, "_can_fallback_subtitle_to_visual", return_value=False):
        # Wave 6 P0-3: playable duration (>= 6s) rescues via deterministic visual local_quick_cut
        monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 120.0, "audio": True})
        drafts = content_analysis._content_drafts("proj-w5-1-nosrt", _make_plan(), video)
        assert drafts

        # Too short (< 6s) still re-raises the original failure
        monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 3.0, "audio": True})
        with pytest.raises(jobs.ContentPipelineFailure) as exc_info:
            content_analysis._content_drafts("proj-w5-1-nosrt-short", _make_plan(), video)
        assert exc_info.value is err
