"""Regression tests for v1.7.3 99% Success Rate Wave 2 fixes."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import memory_guard
from backend.pipeline import clip_finder, json_salvage
from backend.pipeline.editorial_v2.discourse_index import build_discourse_document
from backend.pipeline.editorial_v2.narrative_finder import _parse_window_candidates
from backend.pipeline.quality import profile_for
from backend.services.studio import jobs, models
from backend.services.studio.jobs_parts import content_analysis, render_export


def test_json_salvage_recovers_fenced_trailing_comma_unescaped_newlines_and_truncated_arrays() -> None:
    # 1. Markdown fence + trailing comma + raw newline inside string
    dirty = """Here is your JSON output:
```json
{
  "clips": [
    {
      "start": 0,
      "end": 3,
      "title": "第一段完整观点\n带换行",
      "score": 0.91,
    },
  ],
}
```
Hope this helps!"""
    parsed = json_salvage.salvage_json_payload(dirty)
    assert isinstance(parsed, dict)
    assert len(parsed["clips"]) == 1
    assert "第一段完整观点" in parsed["clips"][0]["title"]

    # 2. Truncated mid-array after 2 complete objects (typical Gemini/Ollama max_tokens cutoff)
    truncated = (
        '{"clips": ['
        '{"start": 0, "end": 2, "title": "第一个完整片段", "score": 0.9}, '
        '{"start": 3, "end": 5, "title": "第二个完整片段", "score": 0.85}, '
        '{"start": 6, "end": 9, "title": "第三个被截断'
    )
    salvaged = json_salvage.salvage_json_payload(truncated)
    assert isinstance(salvaged, dict)
    assert len(salvaged["clips"]) == 2
    assert salvaged["clips"][0]["title"] == "第一个完整片段"
    assert salvaged["clips"][1]["title"] == "第二个完整片段"

    # 3. Pure garbage still fails loudly
    with pytest.raises(ValueError):
        json_salvage.salvage_json_payload("not json at all without any objects")


def test_editorial_v2_and_clip_finder_parse_salvage_truncated_json_strings() -> None:
    subtitles = [
        {"index": 1, "start_time": "00:00:00,000", "end_time": "00:00:12,000", "text": "为什么很多产品在第一周就流失了大量用户？"},
        {"index": 2, "start_time": "00:00:12,200", "end_time": "00:00:26,000", "text": "因为它们在用户看到价值之前就设置了很重的安装门槛。"},
        {"index": 3, "start_time": "00:00:26,400", "end_time": "00:00:42,000", "text": "当我们把安装步骤延后到真正需要时，首单转化直接翻倍。"},
    ]
    doc = build_discourse_document(subtitles, video_path=None)
    truncated = (
        '```json\n{"clips": ['
        '{"start": 0, "end": 2, "title": "消除首分钟门槛", "thesis": "先给价值再装组件", "standalone_score": 0.92}, '
        '{"start": 1, "title": "截断'
    )
    cands = _parse_window_candidates(truncated, 0, 2, doc, window_index=0)
    assert len(cands) == 1
    assert cands[0].title == "消除首分钟门槛"

    rows = [{"start": r.start, "end": r.end, "text": r.text} for r in doc.rows]
    v1_clips = clip_finder._parse(truncated, 0, 2, rows, profile_for(doc.total_sec))
    assert len(v1_clips) == 1
    assert v1_clips[0]["title"] == "消除首分钟门槛"


def test_memory_guard_clamps_whisper_threads_under_low_ram(monkeypatch) -> None:
    monkeypatch.setattr(memory_guard, "available_memory_mb", lambda: 1800)
    assert memory_guard.is_memory_constrained() is True
    assert memory_guard.recommended_whisper_cpu_threads() == 1

    monkeypatch.setattr(memory_guard, "available_memory_mb", lambda: 12000)
    monkeypatch.setattr(memory_guard, "total_memory_mb", lambda: 32768)
    assert memory_guard.is_memory_constrained() is False
    assert memory_guard.recommended_whisper_cpu_threads() >= 1


def test_whisper_threads_use_macos_performance_cores_and_env_override(monkeypatch) -> None:
    monkeypatch.setenv("AUTOCLIP_WHISPER_CPU_THREADS", "7")
    monkeypatch.setattr(memory_guard, "available_memory_mb", lambda: 12000)
    monkeypatch.setattr(memory_guard, "total_memory_mb", lambda: 32768)
    assert memory_guard.recommended_whisper_cpu_threads() == 7

    monkeypatch.delenv("AUTOCLIP_WHISPER_CPU_THREADS", raising=False)
    monkeypatch.setattr(memory_guard, "_macos_performance_core_count", lambda: 6)
    monkeypatch.setattr(memory_guard.sys, "platform", "darwin")
    monkeypatch.setattr(memory_guard.os, "cpu_count", lambda: 10)
    assert memory_guard.recommended_whisper_cpu_threads() == 6

    # Memory pressure still clamps to 1 even with an override or performance cores.
    monkeypatch.setenv("AUTOCLIP_WHISPER_CPU_THREADS", "7")
    monkeypatch.setattr(memory_guard, "available_memory_mb", lambda: 1800)
    assert memory_guard.recommended_whisper_cpu_threads() == 1


def test_render_export_reuses_completed_valid_mp4_and_rerenders_missing_file(tmp_path: Path, monkeypatch) -> None:
    draft = models.Draft(
        id="d-1",
        title="Reusable Clip",
        revision=1,
        aspect="portrait",
        scenes=[models.Scene(id="s-1", label="part", start=0.0, end=12.0)],
    )
    valid_mp4 = tmp_path / "done.mp4"
    valid_mp4.write_bytes(b"M" * 4096)

    completed_job = {
        "job_id": "job-existing",
        "status": "completed",
        "percent": 100,
        "draft_id": draft.id,
        "title": draft.title,
        "revision": draft.revision,
        "brand_outro": False,
        "automotion_enabled": False,
        "template": "classic",
        "requested_template": "classic",
        "output_path": str(valid_mp4),
        "snapshot": draft.model_dump(),
    }
    state = {"jobs": [completed_job]}
    submitted: list[tuple] = []

    class _FakeStore:
        INSTANCE = "test-inst"
        lock = __import__("threading").RLock()

        @staticmethod
        def now():
            return "2026-12-09T00:00:00Z"

        @staticmethod
        def change(_pid, fn):
            return fn(state)

    class _FakeExecutor:
        def submit(self, *args, **kwargs):
            submitted.append((args, kwargs))

    monkeypatch.setattr(jobs, "store", _FakeStore())
    monkeypatch.setattr(jobs, "render_executor", _FakeExecutor())
    monkeypatch.setattr(
        "backend.services.output_branding.load_settings",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr("backend.services.labs_settings.is_automotion_enabled", lambda: False)

    # 1. Existing completed job with valid MP4 on disk -> reused without dispatching FFmpeg
    res = render_export.export("proj-1", draft, brand_outro=False)
    assert res["job_id"] == "job-existing"
    assert res["status"] == "completed"
    assert len(submitted) == 0

    # 2. If the file on disk is missing, export must NOT reuse it and must dispatch a fresh render
    valid_mp4.unlink()
    res2 = render_export.export("proj-1", draft, brand_outro=False)
    assert res2["job_id"] != "job-existing"
    assert res2["status"] == "queued"
    assert len(submitted) == 1


def test_render_export_reuses_completed_job_without_stored_output_path(tmp_path: Path, monkeypatch) -> None:
    draft = models.Draft(
        id="d-canonical",
        title="Canonical Output Clip",
        revision=1,
        aspect="portrait",
        scenes=[models.Scene(id="s-1", label="part", start=0.0, end=12.0)],
    )
    job_id = "a" * 32
    project_dir = tmp_path / "projects" / "proj-real"
    output = project_dir / "output" / "studio" / f"{job_id}.mp4"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"M" * 4096)

    # Real jobs written by export()/render never carry output_path or file_path.
    completed_job = {
        "job_id": job_id,
        "status": "completed",
        "percent": 100,
        "draft_id": draft.id,
        "title": draft.title,
        "revision": draft.revision,
        "brand_outro": False,
        "automotion_enabled": False,
        "template": "classic",
        "requested_template": "classic",
        "snapshot": draft.model_dump(),
    }
    state = {"jobs": [completed_job]}
    submitted: list[tuple] = []

    class _FakeStore:
        INSTANCE = "test-inst"
        lock = __import__("threading").RLock()

        @staticmethod
        def now():
            return "2026-12-10T00:00:00Z"

        @staticmethod
        def directory(_pid):
            return project_dir

        @staticmethod
        def change(_pid, fn):
            return fn(state)

    class _FakeExecutor:
        def submit(self, *args, **kwargs):
            submitted.append((args, kwargs))

    monkeypatch.setattr(jobs, "store", _FakeStore())
    monkeypatch.setattr(jobs, "render_executor", _FakeExecutor())
    monkeypatch.setattr(
        "backend.services.output_branding.load_settings",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr("backend.services.labs_settings.is_automotion_enabled", lambda: False)

    res = render_export.export("proj-real", draft, brand_outro=False)
    assert res["job_id"] == job_id
    assert res["status"] == "completed"
    assert len(submitted) == 0

    output.unlink()
    res2 = render_export.export("proj-real", draft, brand_outro=False)
    assert res2["job_id"] != job_id
    assert res2["status"] == "queued"
    assert len(submitted) == 1


def test_render_export_does_not_reuse_degraded_or_outdated_automotion_completed_job(tmp_path: Path, monkeypatch) -> None:
    draft = models.Draft(
        id="d-degraded",
        title="Degraded Clip",
        revision=1,
        aspect="portrait",
        scenes=[models.Scene(id="s-1", label="part", start=0.0, end=12.0)],
    )
    job_id = "b" * 32
    project_dir = tmp_path / "projects" / "proj-degraded"
    output = project_dir / "output" / "studio" / f"{job_id}.mp4"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"M" * 4096)

    base_job = {
        "job_id": job_id,
        "status": "completed",
        "percent": 100,
        "draft_id": draft.id,
        "title": draft.title,
        "revision": draft.revision,
        "brand_outro": False,
        "template": "classic",
        "requested_template": "classic",
        "snapshot": draft.model_dump(),
    }
    state = {"jobs": [dict(base_job)]}
    submitted: list[tuple] = []

    class _FakeStore:
        INSTANCE = "test-inst"
        lock = __import__("threading").RLock()

        @staticmethod
        def now():
            return "2026-12-11T00:00:00Z"

        @staticmethod
        def directory(_pid):
            return project_dir

        @staticmethod
        def change(_pid, fn):
            return fn(state)

    class _FakeExecutor:
        def submit(self, *args, **kwargs):
            submitted.append((args, kwargs))

    monkeypatch.setattr(jobs, "store", _FakeStore())
    monkeypatch.setattr(jobs, "render_executor", _FakeExecutor())
    monkeypatch.setattr(
        "backend.services.output_branding.load_settings",
        lambda: SimpleNamespace(enabled=False),
    )
    automotion = {"enabled": False}
    monkeypatch.setattr("backend.services.labs_settings.is_automotion_enabled", lambda: automotion["enabled"])

    def _rerenders() -> bool:
        before = len(submitted)
        res = render_export.export("proj-degraded", draft, brand_outro=False)
        assert res["status"] == "queued"
        assert res["job_id"] != job_id
        assert len(submitted) == before + 1
        state["jobs"] = [dict(base_job)]
        return True

    # 1. Template fallback after a missing packaging runtime is never reused.
    state["jobs"] = [{**base_job, "automotion_enabled": False,
                      "result": {"template_render": {"template": "classic", "downgraded": True}}}]
    _rerenders()

    # 2. Plain-clip fallback is never reused.
    state["jobs"] = [{**base_job, "automotion_enabled": False,
                      "result": {"degraded_plain_render": True, "warnings": ["fallback"]}}]
    _rerenders()

    # 3. A completed job rendered under a different AutoMotion setting is not reused.
    state["jobs"] = [{**base_job, "automotion_enabled": False, "result": {"template_render": {"downgraded": False}}}]
    automotion["enabled"] = True
    _rerenders()
    automotion["enabled"] = False

    # 4. Legacy completed jobs without the AutoMotion identity are cache misses.
    state["jobs"] = [dict(base_job, result={"template_render": {"downgraded": False}})]
    _rerenders()

    # 5. A non-degraded completed job with matching identity is still reused.
    state["jobs"] = [{**base_job, "automotion_enabled": False,
                      "result": {"template_render": {"downgraded": False}}}]
    before = len(submitted)
    res = render_export.export("proj-degraded", draft, brand_outro=False)
    assert res["job_id"] == job_id
    assert res["status"] == "completed"
    assert len(submitted) == before


def test_content_drafts_rescues_empty_drafts_with_local_quick_cut_when_srt_exists(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake-video")
    (tmp_path / "input.srt").write_text(
        "1\n00:00:00,000 --> 00:00:15,000\n第一句完整讲解内容。\n\n"
        "2\n00:00:15,200 --> 00:00:32,000\n第二句完整讲解内容，给出核心结论。\n",
        encoding="utf-8",
    )

    plan = {
        "recommended_analysis": "subtitle",
        "preferences": {"goal": "content", "language": "source", "aspect": "portrait", "duration": 60},
        "source_duration": 35.0,
    }
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})
    monkeypatch.setattr(jobs, "run_content", lambda *args, **kwargs: [])
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 35.0, "audio": True})

    drafts = content_analysis._content_drafts("proj-rescue", plan, video, platforms=("douyin",))
    assert len(drafts) >= 1
    assert any(d.get("fallback_origin") == "local_quick_cut" for d in drafts)
