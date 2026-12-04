"""Regression tests for #824: preserve sanitized FFmpeg/render diagnostics in logs without leaking paths."""
from __future__ import annotations

import logging
import subprocess

from backend.services.studio import jobs


def test_sanitize_render_error_detail_strips_paths_and_keeps_ffmpeg_reason():
    win_err = RuntimeError(
        r"渲染镜头失败：[in#0 @ 000001] C:\Users\alice\Videos\standup_1.5h.mp4: Cannot allocate memory\n"
        r"Error reinitializing filters! Failed to inject frame into filter network: Out of memory"
    )
    summary = jobs._sanitize_render_error_detail(win_err)
    assert "alice" not in summary
    assert "standup_1.5h.mp4" not in summary
    assert "Cannot allocate memory" in summary or "Out of memory" in summary

    posix_err = subprocess.CalledProcessError(
        1,
        ["/usr/local/bin/ffmpeg", "-i", "/Users/bob/private/clip.mp4"],
        stderr="/Users/bob/private/clip.mp4: Invalid data found when processing input",
    )
    summary2 = jobs._sanitize_render_error_detail(posix_err)
    assert "/Users/bob" not in summary2
    assert "Invalid data found when processing input" in summary2


def test_run_render_logs_sanitized_ffmpeg_detail_on_failure(monkeypatch, caplog):
    monkeypatch.setattr(jobs, "source", lambda _pid: "unused.mp4")
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {"generation": {}})
    monkeypatch.setattr(jobs.store, "change", lambda _pid, fn: None)
    monkeypatch.setattr(jobs.store, "mark_worker_error_reported", lambda: None)
    monkeypatch.setattr(jobs, "capture_studio_exception", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "_sync_variant_status", lambda *a, **k: None)

    def boom(*_args, **_kwargs):
        raise RuntimeError(r"渲染镜头失败：C:\Users\secret_user\clip.mp4: Cannot allocate memory")

    monkeypatch.setattr(jobs, "render_draft", boom)

    from backend.services.studio.models import Draft, Scene

    draft = Draft(id="d1", title="t", scenes=[Scene(id="s1", start=0, end=5)])
    with caplog.at_level(logging.WARNING, logger="backend.services.studio.jobs"):
        jobs._render("p1", draft, "j1", brand_outro=False)

    joined = "\n".join(rec.getMessage() for rec in caplog.records if rec.name == "backend.services.studio.jobs")
    assert "Studio render failed" in joined
    assert "Cannot allocate memory" in joined
    assert "secret_user" not in joined
