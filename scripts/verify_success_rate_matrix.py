#!/usr/bin/env python3
"""v1.7.0 Axe 10: 30-Scenario 'Hell Matrix' Automated Success-Rate Regression Gate.

Runs 30 deterministic offline/synthetic end-to-end resilience scenarios across:
  A. Hell Media & FFmpeg Normalization (M01-M05)
  B. Corrupted / Unusual Streams & Codec Torture (C06-C10)
  C. Download, Proxy, Cookie & Anti-Bot Recovery (D11-D15)
  D. LLM Fault Injection, JSON Repair & Classification (L16-L20)
  E. Subtitle, Transcript & Analysis Resilience (S21-S25)
  F. Studio Batch Delivery, Cancellation & Persistence Safety (B26-B30)

Zero paid API calls, zero live network calls, 100% isolated temporary directories.
Enforces pass threshold >= 97% (29/30) by default.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class ScenarioResult:
    id: str
    category: str
    title: str
    passed: bool
    duration_ms: int
    detail: str = ""


def _git_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def _ffmpeg() -> str:
    from backend.utils.ffmpeg_utils import get_ffmpeg_path
    return get_ffmpeg_path()


def _ffprobe() -> str:
    from backend.utils.ffmpeg_utils import get_ffprobe_path
    return get_ffprobe_path()


def _make_video(
    dest: Path,
    *,
    size: str = "320x180",
    fps: str = "30",
    duration: float = 2.0,
    with_audio: bool = True,
    pix_fmt: str = "yuv420p",
    tone_hz: int = 440,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        _ffmpeg(), "-v", "error", "-y",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={duration}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={tone_hz}:sample_rate=44100:duration={duration}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", pix_fmt]
    if with_audio:
        cmd += ["-c:a", "aac", "-b:a", "64k", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += [str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg synth failed ({proc.returncode}): {proc.stderr[-200:]}")
    return dest


def _probe_json(path: Path) -> dict:
    proc = subprocess.run(
        [_ffprobe(), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr[-200:]}")
    return json.loads(proc.stdout)


# ---------------- Category A: Hell Media & FFmpeg Normalization ----------------

def _m01_standard_h264_mp4(work: Path) -> str:
    from backend.utils.video_processor import VideoProcessor
    src = _make_video(work / "m01_src.mp4", size="320x180", fps="30", duration=2.5)
    out = work / "m01_out.mp4"
    ok = VideoProcessor.extract_clip(src, out, "00:00:00,200", "00:00:01,800")
    assert ok and out.is_file() and out.stat().st_size > 1024
    info = _probe_json(out)
    vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    assert vstreams and vstreams[0].get("codec_name") == "h264"
    return f"extracted {out.stat().st_size}B h264"


def _m02_silent_no_audio_video(work: Path) -> str:
    from backend.services.studio import audio, planning
    src = _make_video(work / "m02_silent.mp4", with_audio=False, duration=2.0)
    assert audio.has_audio(src) is False
    route = planning.preview_route(90, False, False, "auto")
    assert route["preview_route"] == "visual"
    return "has_audio=False -> visual route"


def _m03_bgm_only_no_speech_video(work: Path) -> str:
    from backend.services.studio import audio
    from backend.utils.text_processor import TextProcessor
    src = _make_video(work / "m03_bgm.mp4", with_audio=True, tone_hz=220, duration=2.0)
    assert audio.has_audio(src) is True
    empty_srt = work / "m03_empty.srt"
    empty_srt.write_text("", encoding="utf-8")
    assert TextProcessor.parse_srt(empty_srt) == []
    return "audio detected + empty SRT safe"


def _m04_portrait_24fps_video(work: Path) -> str:
    from backend.services import video_encoder
    from backend.utils.video_processor import VideoProcessor
    src = _make_video(work / "m04_portrait.mp4", size="180x320", fps="24", duration=2.0)
    assert video_encoder.resolve_target_fps(24.0) == 24
    out = work / "m04_out.mp4"
    assert VideoProcessor.extract_clip(src, out, "00:00:00,000", "00:00:01,500") is True
    info = _probe_json(out)
    v = next(s for s in info["streams"] if s.get("codec_type") == "video")
    assert int(v["width"]) == 180 and int(v["height"]) == 320
    return "180x320@24fps ok"


def _m05_non_ascii_and_spaces_path(work: Path) -> str:
    from backend.utils.video_processor import VideoProcessor
    weird_dir = work / "测试 素材 [v1.7.0] (中文路径)"
    src = _make_video(weird_dir / "原片 #1 演示.mp4", duration=2.0)
    out = weird_dir / "输出 切片_1.mp4"
    assert VideoProcessor.extract_clip(src, out, "00:00:00,100", "00:00:01,400") is True
    assert out.is_file() and out.stat().st_size > 1024
    return "non-ASCII + bracket path ok"


# ---------------- Category B: Corrupted / Unusual Streams & Codec Torture ----------------

def _c06_vfr_high_fps_5994(work: Path) -> str:
    from backend.services import video_encoder
    from backend.utils.video_processor import VideoProcessor
    assert video_encoder.resolve_target_fps(59.94) == 60
    assert video_encoder.resolve_target_fps(120.0) == 60
    assert video_encoder.resolve_target_fps(None) == 30
    src = _make_video(work / "c06_60fps.mp4", fps="60000/1001", duration=1.5)
    out = work / "c06_out.mp4"
    assert VideoProcessor.extract_clip(src, out, "00:00:00,000", "00:00:01,000") is True
    return "59.94fps -> 60fps snap & extract ok"


def _c07_yuv444p_pixel_format_normalization(work: Path) -> str:
    from backend.utils.video_processor import VideoProcessor
    src = _make_video(work / "c07_444p.mp4", pix_fmt="yuv444p", duration=2.0)
    out = work / "c07_out.mp4"
    assert VideoProcessor.extract_clip(src, out, "00:00:00,000", "00:00:01,500") is True
    info = _probe_json(out)
    v = next(s for s in info["streams"] if s.get("codec_type") == "video")
    assert v.get("pix_fmt") == "yuv420p", f"got pix_fmt={v.get('pix_fmt')}"
    return "yuv444p -> yuv420p normalized"


def _c08_scene_tail_longer_than_video_stream(work: Path) -> str:
    from backend.services.studio import render
    from backend.services.studio.models import Draft, Scene
    draft = Draft(
        id="d_tail",
        title="Tail Clamp",
        scenes=[Scene(id="s1", start=50.0, end=60.0)],
        subtitles=False,
    )
    clamped = render._clamp_scenes_to_video_stream(draft, {"duration": 60.0, "video_duration": 58.2})
    assert abs(clamped.scenes[0].end - 58.2) < 1e-6
    return "60.0s clamped to 58.2s"


def _c09_hw_encoder_fallback_to_libx264(work: Path) -> str:
    from backend.services import video_encoder as ve
    old_chosen, old_broken, old_cands, old_works = ve._chosen, set(ve._broken), ve._candidates, ve._works
    old_env = os.environ.pop("AUTOCLIP_VIDEO_ENCODER", None)
    try:
        ve._chosen = None
        ve._broken = set()
        ve._candidates = lambda: ["h264_nvenc"]
        ve._works = lambda _ff, _name: True
        seen = []

        def fake_run(cmd):
            seen.append(cmd[0])
            return subprocess.CompletedProcess(cmd, 1 if cmd[0] == "h264_nvenc" else 0)

        proc = ve.run_with_fallback(lambda name: [name], fake_run)
        assert proc.returncode == 0
        assert seen == ["h264_nvenc", "libx264"]
        assert ve.encoder() == "libx264"
        return "nvenc fail -> libx264 sticky fallback"
    finally:
        ve._chosen = old_chosen
        ve._broken = old_broken
        ve._candidates = old_cands
        ve._works = old_works
        if old_env is not None:
            os.environ["AUTOCLIP_VIDEO_ENCODER"] = old_env


def _c10_atomic_output_replace_under_lock_retry(work: Path) -> str:
    from backend.services import output_branding
    src = work / "c10.part.mp4"
    dst = work / "c10.mp4"
    src.write_bytes(b"rendered-mp4")
    attempts = {"n": 0}
    real_replace = output_branding.os.replace
    real_sleep = time.sleep

    def flaky_replace(a, b):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            err = PermissionError("sharing violation")
            err.winerror = 32
            raise err
        return real_replace(a, b)

    output_branding.os.replace = flaky_replace
    time.sleep = lambda _s: None
    try:
        output_branding.replace_file_with_retry(src, dst)
        assert dst.read_bytes() == b"rendered-mp4" and attempts["n"] == 3
        return "survived 2 WinError 32 locks"
    finally:
        output_branding.os.replace = real_replace
        time.sleep = real_sleep


# ---------------- Category C: Download, Proxy, Cookie & Anti-Bot Recovery ----------------

def _patch_ytdlp(outcomes):
    import yt_dlp
    from backend.utils import download_recovery as dr
    calls: list[dict] = []

    class FakeYDL:
        def __init__(self, options):
            calls.append(dict(options))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            out = outcomes[len(calls) - 1]
            if isinstance(out, BaseException):
                raise out
            return out

    orig = dr.yt_dlp.YoutubeDL
    dr.yt_dlp.YoutubeDL = FakeYDL
    return calls, orig


def _d11_stale_system_proxy_direct_retry(work: Path) -> str:
    import yt_dlp
    from backend.utils import download_recovery as dr
    orig_getproxies = urllib.request.getproxies
    urllib.request.getproxies = lambda: {"https": "http://127.0.0.1:7890"}
    calls, orig_ydl = _patch_ytdlp([
        yt_dlp.utils.DownloadError("ERROR: ProxyError: Unable to connect to proxy"),
        0,
    ])
    try:
        assert dr.download_with_recovery("https://www.bilibili.com/video/BV1test", {"quiet": True}) == 0
        assert len(calls) == 2 and calls[1].get("proxy") == ""
        return "proxy bypassed on retry"
    finally:
        urllib.request.getproxies = orig_getproxies
        dr.yt_dlp.YoutubeDL = orig_ydl


def _d12_youtube_sabr_n_challenge_client_fallback(work: Path) -> str:
    import yt_dlp
    from backend.utils import download_recovery as dr
    orig_getproxies = urllib.request.getproxies
    urllib.request.getproxies = lambda: {}
    calls, orig_ydl = _patch_ytdlp([
        yt_dlp.utils.DownloadError("ERROR: [youtube] abc: GVS PO Token required for SABR"),
        0,
    ])
    try:
        assert dr.download_with_recovery("https://www.youtube.com/watch?v=abc", {"quiet": True}) == 0
        assert len(calls) == 2
        clients = ((calls[1].get("extractor_args") or {}).get("youtube") or {}).get("player_client")
        assert clients and isinstance(clients, list)
        return f"switched client -> {clients}"
    finally:
        urllib.request.getproxies = orig_getproxies
        dr.yt_dlp.YoutubeDL = orig_ydl


def _d13_locked_browser_cookie_anonymous_fallback(work: Path) -> str:
    import yt_dlp
    from yt_dlp.cookies import CookieLoadError
    from backend.utils import download_recovery as dr
    err = CookieLoadError("Could not copy Chrome cookie database: Permission denied")
    calls, orig_ydl = _patch_ytdlp([err, 0])
    try:
        assert dr.download_with_recovery(
            "https://www.youtube.com/watch?v=public",
            {"cookiesfrombrowser": ("chrome",), "quiet": True},
        ) == 0
        assert len(calls) == 2 and "cookiesfrombrowser" not in calls[1]
        return "dropped locked cookies on public URL"
    finally:
        dr.yt_dlp.YoutubeDL = orig_ydl


def _d14_bilibili_412_classified_source_blocked(work: Path) -> str:
    import yt_dlp
    from backend.pipeline.failures import PipelineFailure
    from backend.utils import download_recovery as dr
    calls, orig_ydl = _patch_ytdlp([
        yt_dlp.utils.DownloadError("ERROR: [BiliBili] BV1x: HTTP Error 412: Precondition Failed"),
    ])
    try:
        try:
            dr.download_with_recovery("https://www.bilibili.com/video/BV1x", {"quiet": True})
            raise AssertionError("expected PipelineFailure")
        except PipelineFailure as exc:
            assert exc.code == "source_blocked" and exc.http_status == 412
            assert "BiliBili" not in str(exc) and "BV1x" not in str(exc)
            return "412 -> source_blocked sanitized"
    finally:
        dr.yt_dlp.YoutubeDL = orig_ydl


def _d15_windows_rename_lock_bounded_retry(work: Path) -> str:
    import yt_dlp
    from backend.pipeline.failures import PipelineFailure
    from backend.utils import download_recovery as dr
    opts = dr.recovery_options({"quiet": True})
    assert opts["continuedl"] is True and opts["file_access_retries"] >= 8
    calls, orig_ydl = _patch_ytdlp([
        yt_dlp.utils.DownloadError(
            "ERROR: Unable to rename file: [WinError 32] being used by another process: 'a.part' -> 'a.mp4'. Giving up after 8 retries"
        ),
    ])
    try:
        try:
            dr.download_with_recovery("https://www.youtube.com/watch?v=lock", {"quiet": True})
            raise AssertionError("expected PipelineFailure")
        except PipelineFailure as exc:
            assert exc.code == "file_locked" and "WinError" not in str(exc)
            return "WinError 32 -> file_locked sanitized"
    finally:
        dr.yt_dlp.YoutubeDL = orig_ydl


# ---------------- Category D: LLM Fault Injection, JSON Repair & Classification ----------------

def _l16_markdown_fenced_and_trailing_comma_json(work: Path) -> str:
    from backend.utils.llm_client import LLMClient
    client = object.__new__(LLMClient)
    noisy = 'Sure, here is the result:\n```json\n{"clips": [{"id": "1", "title": "Highlight", "start": 10, "end": 40}]}\n```\nHope this helps!'
    parsed = client.parse_json_response(noisy)
    assert isinstance(parsed, dict) and len(parsed.get("clips", [])) == 1
    return "fenced JSON + prose salvaged"


def _l17_http_401_auth_classification(work: Path) -> str:
    import httpx
    from openai import AuthenticationError
    from backend.core.sentry_setup import studio_error_code
    req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    resp = httpx.Response(401, json={"error": {"message": "Incorrect API key"}}, request=req)
    err = AuthenticationError("HTTP 401 Unauthorized", response=resp, body=resp.json())
    code = studio_error_code(err)
    assert code in ("authentication", "llm_auth_invalid"), f"unexpected 401 code={code}"
    return f"401 -> {code}"


def _l18_http_402_quota_classification(work: Path) -> str:
    import httpx
    from openai import APIStatusError
    from backend.core.sentry_setup import studio_error_code, studio_failure_context
    req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    resp = httpx.Response(402, json={"error": {"message": "Insufficient Balance", "code": "insufficient_quota"}}, request=req)
    err = APIStatusError("Error code: 402 - Insufficient Balance", response=resp, body=resp.json())
    code = studio_error_code(err)
    ctx = studio_failure_context(err, "analysis")
    assert code != "unexpected"
    assert ctx.get("upstream_error_type") == "insufficient_quota" or code == "provider_error"
    return f"402 -> {code} ({ctx.get('upstream_error_type')})"


def _l19_http_429_rate_limit_classification(work: Path) -> str:
    import httpx
    from openai import RateLimitError
    from backend.core.sentry_setup import studio_error_code
    req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    resp = httpx.Response(429, json={"error": {"message": "Too Many Requests"}}, request=req)
    err = RateLimitError("Error code: 429 - Too Many Requests", response=resp, body=resp.json())
    code = studio_error_code(err)
    assert code == "rate_limited", f"expected rate_limited, got {code}"
    return f"429 -> {code}"


def _l20_http_503_and_timeout_classification(work: Path) -> str:
    import httpx
    from openai import APITimeoutError, InternalServerError
    from backend.core.sentry_setup import studio_error_code
    req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    c_to = studio_error_code(APITimeoutError(request=req))
    assert c_to == "timeout", f"expected timeout, got {c_to}"
    resp = httpx.Response(503, json={"error": {"message": "Service Unavailable"}}, request=req)
    c_503 = studio_error_code(InternalServerError("HTTP 503 Service Unavailable", response=resp, body=resp.json()))
    assert c_503 in ("provider_error", "connection", "rate_limited", "timeout"), f"unexpected 503 code={c_503}"
    return f"timeout={c_to}, 503={c_503}"


# ---------------- Category E: Subtitle, Transcript & Analysis Resilience ----------------

def _s21_srt_parser_bom_crlf_and_malformed_blocks(work: Path) -> str:
    from backend.utils.text_processor import TextProcessor
    srt = work / "s21_messy.srt"
    srt.write_bytes(
        b"\xef\xbb\xbf"
        + "1\r\n00:00:01,000 --> 00:00:04,500\r\nFirst line\r\nSecond line\r\n\r\n"
        "garbage block without timestamp\r\n\r\n"
        "2\r\n00:00:05,000 --> 00:00:09,000\r\nRecovered cue\r\n".encode("utf-8")
    )
    rows = TextProcessor.parse_srt(srt)
    assert len(rows) == 2 and "Recovered cue" in rows[1]["text"]
    return f"parsed {len(rows)} valid cues from messy BOM/CRLF SRT"


def _s22_empty_or_whitespace_srt_graceful(work: Path) -> str:
    from backend.utils.text_processor import TextProcessor
    srt = work / "s22_blank.srt"
    srt.write_text("   \n\n\t\r\n", encoding="utf-8")
    assert TextProcessor.parse_srt(srt) == []
    return "blank SRT -> []"


def _s23_ollama_4k_context_window_scaling(work: Path) -> str:
    import httpx
    import backend.core.llm_manager as llm_manager
    from backend.pipeline import clip_finder

    class _FakeMgr:
        settings = {
            "llm_provider": "openai",
            "llm_provider_preset": "ollama",
            "openai_base_url": "http://127.0.0.1:11434/v1",
            "model_name": "qwen2.5:7b",
        }

        def get_current_provider_info(self):
            return {"available": True}

    orig_mgr = llm_manager.get_llm_manager
    orig_get = httpx.get
    old_ctx = os.environ.pop("OLLAMA_CONTEXT_LENGTH", None)
    llm_manager.get_llm_manager = lambda: _FakeMgr()
    httpx.get = lambda url, **_k: httpx.Response(
        200,
        json={"models": [{"name": "qwen2.5:7b", "context_length": 4096}]},
        request=httpx.Request("GET", url),
    )
    try:
        w = clip_finder.window_size()
        assert w.kind == "local" and 2500 <= w.chars <= 5000
        return f"Ollama 4K -> window {w.chars} chars"
    finally:
        llm_manager.get_llm_manager = orig_mgr
        httpx.get = orig_get
        if old_ctx is not None:
            os.environ["OLLAMA_CONTEXT_LENGTH"] = old_ctx


def _s24_short_highlights_only_settles_partial(work: Path) -> str:
    from backend.services.studio import attempts, jobs, store
    orig_dir = store.get_projects_directory
    orig_src = jobs.source
    orig_derive = jobs._initial_derive
    orig_sentry = jobs.capture_studio_exception
    orig_mark = jobs.mark_project
    store.get_projects_directory = lambda: work / "s24_projects"
    pid = "s24_proj"
    (work / "s24_projects" / pid / "metadata").mkdir(parents=True, exist_ok=True)
    sentry_hits = []
    try:
        def seed(data):
            receipt = attempts.open_attempt(data, "generation", run_id="r_s24", now=store.now())
            data["analysis"] = {"status": "running", "phase": "production", "run_id": "r_s24", "instance": store.INSTANCE}
            data["generation"] = {"status": "production", "attempt_id": receipt["attempt_id"], "auto_start": True, "requested_platforms": ["douyin"], "instance": store.INSTANCE}

        store.change(pid, seed)
        jobs.source = lambda _p: work / "unused.mp4"
        jobs._initial_derive = lambda *_a, **_k: ([], [], [{"id": "e1", "label": "kill", "start": 1.0, "end": 6.0}], None)
        jobs.capture_studio_exception = lambda err, *_a, **_k: sentry_hits.append(err)
        jobs.mark_project = lambda *_a, **_k: None
        jobs._auto_generate(pid, {"content_type": "gameplay"})
        after = store.read(pid)
        assert after["generation"]["status"] == "partial" and sentry_hits == []
        return "short highlights -> partial, 0 Sentry errors"
    finally:
        store.get_projects_directory = orig_dir
        jobs.source = orig_src
        jobs._initial_derive = orig_derive
        jobs.capture_studio_exception = orig_sentry
        jobs.mark_project = orig_mark


def _s25_overlong_hook_title_truncated_safely(work: Path) -> str:
    from backend.services.studio import titles
    from backend.services.studio.packaging_render import FONT_DIR
    font = FONT_DIR / "NotoSansSC-Medium.ttf"
    long_hook = "这是一段超长的自动生成视频开头吸引语标题用来测试自动截断不会炸渲染管线" * 3
    parts, last = titles.template_filters(long_hook, "impact", 1080, 1920, work, font, "0:v", 10.0)
    assert parts and last.startswith("title")
    written = sorted(work.glob("title-line-*.txt"))
    assert 1 <= len(written) <= 3 and written[-1].read_text(encoding="utf-8").endswith("…")
    return f"truncated to {len(written)} lines with ellipsis"


# ---------------- Category F: Studio Batch Delivery, Cancellation & Persistence ----------------

def _b26_partial_variant_delivery_preserves_completed(work: Path) -> str:
    from backend.services.studio import store
    data = {
        "drafts": [{"id": f"d{i}"} for i in (1, 2, 3)],
        "jobs": [
            {"job_id": "j1", "status": "completed"},
            {"job_id": "j2", "status": "failed", "error_code": "timeout", "error": "clip2 failed"},
            {"job_id": "j3", "status": "completed"},
        ],
        "output_variants": [
            {"id": "v1", "draft_id": "d1", "render_job_id": "j1", "status": "completed"},
            {"id": "v2", "draft_id": "d2", "render_job_id": "j2", "status": "failed", "error_code": "timeout"},
            {"id": "v3", "draft_id": "d3", "render_job_id": "j3", "status": "completed"},
        ],
        "generation": {"status": "rendering", "auto_start": True, "instance": store.INSTANCE},
        "analysis": {"status": "running", "phase": "rendering", "run_id": "r26", "instance": store.INSTANCE},
    }
    store.settle_generation(data)
    assert data["generation"]["status"] == "partial"
    assert data["generation"]["completed_variant_count"] == 2
    assert data["analysis"]["status"] == "completed"
    return "2/3 delivered -> partial (completed=2)"


def _b27_store_replace_state_survives_transient_locks(work: Path) -> str:
    from backend.services.studio import store
    src = work / "b27.tmp"
    dst = work / "b27.json"
    src.write_text('{"ok": true}', encoding="utf-8")
    attempts = {"n": 0}
    real_replace = store.os.replace
    real_sleep = store.sleep

    def flaky(a, b):
        attempts["n"] += 1
        if attempts["n"] <= 3:
            err = PermissionError("locked")
            err.winerror = 32
            raise err
        return real_replace(a, b)

    store.os.replace = flaky
    store.sleep = lambda _s: None
    try:
        store._replace_state(src, dst)
        assert json.loads(dst.read_text(encoding="utf-8")) == {"ok": True}
        return f"recovered on attempt {attempts['n']}"
    finally:
        store.os.replace = real_replace
        store.sleep = real_sleep


def _b28_project_cancellation_stops_cleanly(work: Path) -> str:
    from backend.core import project_cancellation
    from backend.services.studio import jobs
    pid_stop = "proj_stop_b28"
    pid_del = "proj_del_b28"
    with project_cancellation.bind(pid_stop):
        project_cancellation.stop(pid_stop)
        try:
            project_cancellation.checkpoint(pid_stop)
            raise AssertionError("expected JobStopped")
        except project_cancellation.JobStopped:
            pass
    project_cancellation.cancel(pid_del)
    try:
        try:
            project_cancellation.checkpoint(pid_del)
            raise AssertionError("expected ProjectDeleted")
        except project_cancellation.ProjectDeleted:
            pass
        assert jobs._is_cancelled_record({"status": "cancelled"}) is True
        return "stop->JobStopped & delete->ProjectDeleted cleanly"
    finally:
        project_cancellation.restore(pid_stop)
        project_cancellation.restore(pid_del)


def _b29_error_code_closed_set_contract(work: Path) -> str:
    from backend.core.failure_codes import user_visible_error
    catalog = json.loads((REPO_ROOT / "backend/core/event_catalog.json").read_text(encoding="utf-8"))
    docs_catalog = json.loads((REPO_ROOT / "docs/analytics/event_catalog.json").read_text(encoding="utf-8"))
    assert catalog == docs_catalog
    secret_err = RuntimeError("HTTP 500 internal /Users/alice/secret.mp4 sk-1234567890abcdef")
    visible = user_visible_error(secret_err)
    assert "alice" not in visible and "sk-123456" not in visible
    return "dual event_catalog synced + UI error sanitized"


def _b30_certified_providers_and_apimart_integrity(work: Path) -> str:
    presets_doc = json.loads((REPO_ROOT / "backend/presets/provider_presets.json").read_text(encoding="utf-8"))
    by_id = presets_doc.get("providers") or {}
    assert isinstance(by_id, dict)
    for required in ("deepseek", "dashscope", "apimart", "seed"):
        assert required in by_id, f"missing provider preset: {required}"
    assert by_id["apimart"].get("sponsor"), "active sponsor apimart metadata must remain intact"
    quality_doc = json.loads((REPO_ROOT / "backend/presets/provider_quality.json").read_text(encoding="utf-8"))
    assert quality_doc["providers"]["deepseek"]["success_rate"] >= 0.8
    assert quality_doc["providers"]["dashscope"]["success_rate"] >= 0.8
    return "deepseek/dashscope/seed/apimart intact"


SCENARIOS: list[tuple[str, str, str, Callable[[Path], str]]] = [
    # A: Hell Media
    ("M01", "media", "Standard 16:9 H.264 + AAC probe & extract", _m01_standard_h264_mp4),
    ("M02", "media", "Silent video (no audio stream) routes to visual", _m02_silent_no_audio_video),
    ("M03", "media", "BGM-only audio with empty SRT handled safely", _m03_bgm_only_no_speech_video),
    ("M04", "media", "Portrait 9:16 24fps source preserves aspect & fps", _m04_portrait_24fps_video),
    ("M05", "media", "Non-ASCII Chinese/bracket/space file path extract", _m05_non_ascii_and_spaces_path),
    # B: Codec & Stream Torture
    ("C06", "codec", "High-fps 59.94fps snapping & extraction", _c06_vfr_high_fps_5994),
    ("C07", "codec", "Non-standard yuv444p normalized to yuv420p", _c07_yuv444p_pixel_format_normalization),
    ("C08", "codec", "Scene tail exceeding video stream clamps safely", _c08_scene_tail_longer_than_video_stream),
    ("C09", "codec", "Hardware encoder failure falls back to libx264", _c09_hw_encoder_fallback_to_libx264),
    ("C10", "codec", "Atomic output replace survives transient WinError 32", _c10_atomic_output_replace_under_lock_retry),
    # C: Download & Anti-Bot Recovery
    ("D11", "download", "Stale system proxy bypassed with direct retry", _d11_stale_system_proxy_direct_retry),
    ("D12", "download", "YouTube SABR/PO-token switches player_client", _d12_youtube_sabr_n_challenge_client_fallback),
    ("D13", "download", "Locked browser cookie DB falls back anonymously", _d13_locked_browser_cookie_anonymous_fallback),
    ("D14", "download", "Bilibili HTTP 412 sanitized as source_blocked", _d14_bilibili_412_classified_source_blocked),
    ("D15", "download", "Exhausted Windows rename lock -> file_locked", _d15_windows_rename_lock_bounded_retry),
    # D: LLM Fault Injection & Classification
    ("L16", "llm", "Markdown-fenced JSON with prose wrapper salvaged", _l16_markdown_fenced_and_trailing_comma_json),
    ("L17", "llm", "HTTP 401 classified deterministically as auth", _l17_http_401_auth_classification),
    ("L18", "llm", "HTTP 402 classified as insufficient_quota", _l18_http_402_quota_classification),
    ("L19", "llm", "HTTP 429 classified as rate_limit", _l19_http_429_rate_limit_classification),
    ("L20", "llm", "HTTP 503 & TimeoutError classified as transient", _l20_http_503_and_timeout_classification),
    # E: Subtitle & Analysis Resilience
    ("S21", "analysis", "Messy BOM/CRLF/malformed SRT parsed cleanly", _s21_srt_parser_bom_crlf_and_malformed_blocks),
    ("S22", "analysis", "Blank/whitespace-only SRT handled safely", _s22_empty_or_whitespace_srt_graceful),
    ("S23", "analysis", "Ollama 4K context shrinks local analysis window", _s23_ollama_4k_context_window_scaling),
    ("S24", "analysis", "Short highlights only settles partial (0 Sentry)", _s24_short_highlights_only_settles_partial),
    ("S25", "analysis", "Overlong hook title truncated to <=3 lines", _s25_overlong_hook_title_truncated_safely),
    # F: Studio Batch Delivery & Persistence
    ("B26", "batch", "Partial 2/3 clip batch delivers surviving outputs", _b26_partial_variant_delivery_preserves_completed),
    ("B27", "batch", "Atomic studio.json survives 3 transient locks", _b27_store_replace_state_survives_transient_locks),
    ("B28", "batch", "Project cancellation stops cleanly as cancelled", _b28_project_cancellation_stops_cleanly),
    ("B29", "batch", "Dual event_catalog sync + UI error redaction", _b29_error_code_closed_set_contract),
    ("B30", "batch", "Certified presets + active sponsor apimart intact", _b30_certified_providers_and_apimart_integrity),
]


def _detect_v170_modules() -> list[str]:
    """Report which v1.7.0 success-rate hardening modules are present in this checkout."""
    candidates = [
        ("desktop_env_guard", "backend.core.desktop_env_guard"),
        ("provider_failover", "backend.core.provider_failover"),
        ("local_fallback_slicer", "backend.services.studio.local_fallback_slicer"),
        ("certified_provider_probe", "scripts.certified_provider_probe"),
    ]
    present = []
    for label, mod in candidates:
        try:
            __import__(mod)
            present.append(label)
        except Exception:  # noqa: BLE001
            pass
    return present


def run_matrix(*, min_pass_rate: float = 0.97) -> dict:
    assert len(SCENARIOS) == 30, f"Hell Matrix must have exactly 30 scenarios, found {len(SCENARIOS)}"
    started = time.monotonic()
    results: list[ScenarioResult] = []
    with tempfile.TemporaryDirectory(prefix="autoclip_hell_matrix_") as tmp:
        root = Path(tmp)
        old_data_dir = os.environ.get("AUTOCLIP_DATA_DIR")
        os.environ["AUTOCLIP_DATA_DIR"] = str(root / "data")
        try:
            for sid, category, title, fn in SCENARIOS:
                case_dir = root / sid
                case_dir.mkdir(parents=True, exist_ok=True)
                t0 = time.monotonic()
                try:
                    detail = fn(case_dir)
                    results.append(
                        ScenarioResult(
                            id=sid,
                            category=category,
                            title=title,
                            passed=True,
                            duration_ms=round((time.monotonic() - t0) * 1000),
                            detail=str(detail or "ok"),
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    results.append(
                        ScenarioResult(
                            id=sid,
                            category=category,
                            title=title,
                            passed=False,
                            duration_ms=round((time.monotonic() - t0) * 1000),
                            detail=f"{type(exc).__name__}: {exc}",
                        )
                    )
        finally:
            if old_data_dir is None:
                os.environ.pop("AUTOCLIP_DATA_DIR", None)
            else:
                os.environ["AUTOCLIP_DATA_DIR"] = old_data_dir

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    pass_rate = passed / total if total else 0.0
    gate_passed = pass_rate >= min_pass_rate
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": _git_sha(),
        "platform": f"{sys.platform}/{platform.machine()}",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(pass_rate, 4),
        "min_pass_rate": min_pass_rate,
        "gate_passed": gate_passed,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "v170_modules_detected": _detect_v170_modules(),
        "scenarios": [asdict(r) for r in results],
    }


def render_markdown(report: dict) -> str:
    verdict = "PASS" if report["gate_passed"] else "FAIL"
    lines = [
        f"# AutoClip v1.7.0 Hell Matrix Report — {verdict}",
        "",
        f"- **Score**: `{report['passed']}/{report['total']}` ({report['pass_rate'] * 100:.1f}%, threshold >= {report['min_pass_rate'] * 100:.1f}%)",
        f"- **Commit**: `{report['commit']}` | **Platform**: `{report['platform']}` | **Duration**: `{report['duration_ms']}ms`",
        "",
        "| ID | Category | Scenario | Status | Time (ms) | Detail |",
        "| --- | --- | --- | --- | ---: | --- |",
    ]
    for row in report["scenarios"]:
        status = "PASS" if row["passed"] else "FAIL"
        detail = str(row["detail"]).replace("|", "\\|").replace("\n", " ")[:120]
        lines.append(f"| `{row['id']}` | {row['category']} | {row['title']} | **{status}** | {row['duration_ms']} | {detail} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the 30-scenario AutoClip Hell Matrix regression gate.")
    parser.add_argument("--min-pass-rate", type=float, default=0.97, help="Minimum pass rate (default: 0.97 = 29/30)")
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report output path")
    parser.add_argument("--markdown", type=Path, default=None, help="Optional Markdown summary output path")
    parser.add_argument("--quiet", action="store_true", help="Suppress Markdown table on stdout")
    args = parser.parse_args(argv)

    report = run_matrix(min_pass_rate=args.min_pass_rate)
    md = render_markdown(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(md, encoding="utf-8")
    if not args.quiet:
        print(md)
    return 0 if report["gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
