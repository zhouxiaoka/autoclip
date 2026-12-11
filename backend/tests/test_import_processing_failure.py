"""Single-kernel import error classification, subtitle preflight, and exception typing."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from backend.pipeline import import_errors as mod
from backend.pipeline.import_errors import (
    ImportMissingCredential,
    ImportProcessingError,
    ImportSubtitleUnavailable,
    classify_import_failure,
    process_import_task,
)


class _Query:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _DB:
    def query(self, *args, **kwargs):
        return _Query()

    def close(self):
        return None


class _Project:
    def __init__(self):
        self.thumbnail = "already-set"
        self.project_metadata: dict[str, Any] = {}
        self.status = "pending"


class _ProjectService:
    def __init__(self, db=None):
        self.project = _Project()

    def get(self, project_id):
        return self.project

    def update_project_status(self, project_id, status):
        self.project.status = status
        return True

    def update(self, project_id, **kwargs):
        for key, value in kwargs.items():
            setattr(self.project, key, value)
        return self.project


@pytest.fixture
def project_service(monkeypatch):
    service = _ProjectService()

    @contextmanager
    def _scope():
        db = _DB()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(mod, "session_scope", _scope)
    monkeypatch.setattr(mod, "ProjectService", lambda db: service)
    return service


def _whisper_not_installed(monkeypatch):
    monkeypatch.setattr(
        "backend.services.whisper_runtime.get_status",
        lambda: {"status": "not_installed"},
    )


def _run_import(project_id: str, video_path: str, srt_file_path: str | None):
    try:
        retval = process_import_task(project_id, video_path, srt_file_path)
        return None, {"status": "SUCCESS", "result": retval}
    except Exception as exc:
        return exc, {"status": "FAILURE", "result": exc}


def test_missing_subtitle_failure_roundtrips_with_exc_type(
    project_service, tmp_path, monkeypatch, caplog
):
    _whisper_not_installed(monkeypatch)
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")

    with caplog.at_level("ERROR"):
        raised, meta = _run_import(
            "proj-1",
            str(video),
            str(tmp_path / "missing.srt"),
        )

    assert type(raised) is ImportSubtitleUnavailable
    assert "kind=missing-subtitle" in caplog.text
    assert type(meta["result"]) is ImportSubtitleUnavailable
    message = str(raised)
    assert "没有字幕可分析" in message
    assert "设置 → 默认模型 → 语音转字幕" in message
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"
    assert (
        project_service.project.project_metadata["last_error_code"]
        == "whisper_not_installed"
    )
    assert (
        "设置 → 默认模型 → 语音转字幕"
        in project_service.project.project_metadata["last_error"]
    )


def test_speech_error_roundtrips_as_structured_subtitle_failure(
    project_service, tmp_path, monkeypatch
):
    _whisper_not_installed(monkeypatch)
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    monkeypatch.setattr(
        mod,
        "_generate_import_subtitle",
        lambda task, project_id, video_path: (None, "没有可用的语音识别"),
    )

    raised, meta = _run_import("proj-speech", str(video), None)

    assert type(raised) is ImportSubtitleUnavailable
    assert type(meta["result"]) is ImportSubtitleUnavailable
    assert "还没安装" in str(raised)
    assert "设置 → 默认模型 → 语音转字幕" in str(raised)
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"
    assert (
        project_service.project.project_metadata["last_error_code"]
        == "whisper_not_installed"
    )


def test_pipeline_submit_error_is_kept_on_the_project(
    project_service, tmp_path, monkeypatch
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    monkeypatch.setattr(
        mod,
        "submit_video_pipeline_task",
        lambda **kwargs: {"success": False, "error": "队列已满"},
    )

    raised, meta = _run_import("proj-2", str(video), str(srt))

    assert type(raised) is ImportProcessingError
    assert not isinstance(raised, (ImportSubtitleUnavailable, ImportMissingCredential))
    assert str(raised) == "队列已满"
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"
    assert project_service.project.project_metadata["last_error"] == "队列已满"


def test_unexpected_import_error_does_not_store_bare_failure_meta(
    project_service, tmp_path, monkeypatch, caplog
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    def boom(**kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr(mod, "submit_video_pipeline_task", boom)

    with caplog.at_level("ERROR"):
        raised, meta = _run_import("proj-3", str(video), str(srt))

    assert type(raised) is ImportProcessingError
    assert "broker down" in str(raised)
    assert "kind=unexpected" in caplog.text
    assert "exc=ImportProcessingError" in caplog.text
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"
    assert project_service.project.project_metadata["last_error"] == "broker down"


def test_successful_import_still_completes(project_service, tmp_path, monkeypatch):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    monkeypatch.setattr(
        mod,
        "submit_video_pipeline_task",
        lambda **kwargs: {"success": True, "task_id": "pipe-1"},
    )

    raised, meta = _run_import("proj-ok", str(video), str(srt))

    assert raised is None
    assert meta["status"] == "SUCCESS"
    assert meta["result"]["status"] == "completed"
    assert meta["result"]["project_id"] == "proj-ok"
    assert project_service.project.status == "processing"
    assert "last_error" not in project_service.project.project_metadata


def test_unhandled_exception_is_stored_as_a_real_failure(project_service, tmp_path):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")

    def broken_get(project_id):
        raise RuntimeError("db down")

    project_service.get = broken_get
    raised, meta = _run_import("proj-4", str(video), None)

    assert isinstance(raised, RuntimeError)
    assert str(raised) == "db down"
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"


def test_import_whisper_options_reach_the_recognizer(tmp_path, monkeypatch):
    _whisper_not_installed(monkeypatch)
    monkeypatch.setattr("backend.services.whisper_runtime.is_installed", lambda: False)
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")

    class _Task:
        def update_state(self, **kwargs):
            return None

    srt_path, speech_error = mod._generate_import_subtitle(
        _Task(), "proj-whisper", str(video)
    )

    assert srt_path is None
    assert speech_error is not None
    assert "unexpected keyword" not in speech_error
    assert "未安装" in speech_error
    assert "设置 → 默认模型 → 语音转字幕" in speech_error
    failure = mod.import_subtitle_failure(speech_error)
    assert failure.code == "whisper_not_installed"


def test_import_blank_whisper_result_is_transcription_empty(tmp_path, monkeypatch):
    import sys
    import types
    from types import SimpleNamespace

    from backend.services import whisper_runtime

    module = types.ModuleType("faster_whisper")

    class FakeModel:
        def __init__(
            self,
            model,
            device="auto",
            compute_type="int8",
            download_root=None,
            **kwargs,
        ):
            pass

        def transcribe(
            self, path, language=None, vad_filter=False, word_timestamps=False
        ):
            assert word_timestamps is True
            return [SimpleNamespace(start=0.0, end=1.0, text="   ")], None

    module.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path / "models")
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    snapshot = (
        tmp_path / "models/hub/models--Systran--faster-whisper-base/snapshots/fixture"
    )
    snapshot.mkdir(parents=True)
    for name in (
        "model.bin",
        "config.json",
        "tokenizer.json",
        "vocabulary.json",
    ):
        (snapshot / name).write_bytes(b"fixture")

    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")

    class _Task:
        def update_state(self, **kwargs):
            return None

    srt_path, speech_error = mod._generate_import_subtitle(
        _Task(), "proj-blank", str(video)
    )

    assert srt_path is None
    assert "未识别出任何语音" in speech_error
    assert not list(tmp_path.glob("*.srt"))
    failure = mod.import_subtitle_failure(speech_error)
    assert failure.code == "transcription_empty"


def test_import_task_source_does_not_set_failure_state_by_hand():
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "state='FAILURE'" not in src
    assert 'state="FAILURE"' not in src


def test_speech_api_key_is_missing_credential_without_changing_guidance(
    project_service, tmp_path, monkeypatch, caplog
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    monkeypatch.setattr(
        mod,
        "_generate_import_subtitle",
        lambda task, project_id, video_path: (
            None,
            "阿里云语音识别不可用，请配置API Key",
        ),
    )

    with caplog.at_level("ERROR"):
        raised, meta = _run_import("proj-key", str(video), None)

    assert type(raised) is ImportMissingCredential
    assert type(meta["result"]) is ImportMissingCredential
    assert "请配置API Key" in str(raised)
    assert "设置 → 默认模型 → 语音转字幕" in str(raised)
    assert (
        project_service.project.project_metadata["last_error_code"] == "subtitle_setup"
    )
    assert "kind=missing-key" in caplog.text
    assert "exc=ImportMissingCredential" in caplog.text


def test_llm_not_configured_keeps_message_and_code(project_service, caplog):
    message = "没有可用的 LLM 提供商（当前选择：通义千问 · qwen），缺少 API Key 或本地服务地址。"
    with caplog.at_level("ERROR"):
        with pytest.raises(ImportMissingCredential) as caught:
            mod._fail_import(
                project_service,
                "proj-llm",
                message,
                error_code="llm_not_configured",
            )

    assert str(caught.value) == message
    assert project_service.project.status == "failed"
    assert project_service.project.project_metadata["last_error"] == message
    assert (
        project_service.project.project_metadata["last_error_code"]
        == "llm_not_configured"
    )
    assert "kind=missing-key" in caplog.text


@pytest.mark.parametrize(
    "code",
    [
        "whisper_not_installed",
        "whisper_install_failed",
        "transcription_empty",
        "subtitle_setup",
    ],
)
def test_subtitle_codes_classify_as_subtitle(code):
    exc_cls = classify_import_failure(
        "没有字幕可分析。到「设置 → 默认模型 → 语音转字幕」重试。", code
    )
    assert exc_cls is ImportSubtitleUnavailable
    assert exc_cls.kind == "missing-subtitle"


def test_whisper_state_stays_subtitle_even_if_text_mentions_a_key():
    exc_cls = classify_import_failure("请配置API Key", "whisper_not_installed")
    assert exc_cls is ImportSubtitleUnavailable


def test_timeline_empty_stays_unexpected_import_failure():
    message = "时间线提取为空：2 个话题在对齐并按时长筛选后没有留下可用片段。"
    assert classify_import_failure(message, "timeline_empty") is ImportProcessingError


def test_unexpected_and_key_messages_do_not_share_a_type():
    assert classify_import_failure("队列已满") is ImportProcessingError
    assert classify_import_failure("broker down") is ImportProcessingError
    assert classify_import_failure("401 Unauthorized") is ImportProcessingError
    key = classify_import_failure(
        "OpenAI API不可用，请设置OPENAI_API_KEY环境变量", "subtitle_setup"
    )
    assert key is ImportMissingCredential
    assert key.kind == "missing-key"


@pytest.mark.real_media_probe
def test_silent_or_short_source_fails_before_transcription_and_is_not_a_crash(
    project_service, tmp_path, monkeypatch
):
    import shutil
    import subprocess
    from backend.pipeline import media_precheck

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg unavailable")
    video = tmp_path / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=64x36:r=5:d=21",
            "-y",
            str(video),
        ],
        check=True,
    )
    monkeypatch.setattr(
        mod,
        "_generate_import_subtitle",
        lambda *a: pytest.fail("no transcription for a silent source"),
    )
    monkeypatch.setattr(
        mod,
        "submit_video_pipeline_task",
        lambda **k: pytest.fail("no pipeline for a silent source"),
    )
    monkeypatch.setattr(mod, "generate_project_thumbnail", lambda *a: None)

    raised, meta = _run_import("proj-silent", str(video), None)

    assert type(raised) is mod.ImportSourceUnusable and raised.kind == "source-input"
    assert (
        meta["status"] == "FAILURE" and type(meta["result"]) is mod.ImportSourceUnusable
    )
    assert project_service.project.status == "failed"
    assert (
        project_service.project.project_metadata["last_error_code"] == "source_no_audio"
    )
    assert (
        project_service.project.project_metadata["last_error"]
        == media_precheck.NO_AUDIO_MESSAGE
    )
    assert (
        mod.classify_import_failure("x", "source_too_short") is mod.ImportSourceUnusable
    )


def test_import_handoff_closes_session_before_submit_and_passes_from_import(
    tmp_path, monkeypatch
):
    """Regression for PYTHON-FASTAPI-B2: handoff must not hold a nested session_scope and must pass from_import=True."""
    service = _ProjectService()
    active_sessions = 0
    observed: dict[str, Any] = {}

    @contextmanager
    def _tracking_scope():
        nonlocal active_sessions
        active_sessions += 1
        db = _DB()
        try:
            yield db
        finally:
            db.close()
            active_sessions -= 1

    monkeypatch.setattr(mod, "session_scope", _tracking_scope)
    monkeypatch.setattr(mod, "ProjectService", lambda db: service)

    def _capture_submit(**kwargs):
        observed["active_sessions"] = active_sessions
        observed["kwargs"] = kwargs
        return {"success": True, "task_id": "pipe-handoff"}

    monkeypatch.setattr(mod, "submit_video_pipeline_task", _capture_submit)

    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    raised, meta = _run_import("proj-handoff", str(video), str(srt))
    assert raised is None
    assert meta["status"] == "SUCCESS"
    assert observed["active_sessions"] == 0
    assert observed["kwargs"]["from_import"] is True
    assert observed["kwargs"]["mark_project_processing"] is True
    assert service.project.status == "processing"


def test_import_handoff_treats_skipped_duplicate_as_idempotent(
    project_service, tmp_path, monkeypatch
):
    """If the project already has a pipeline queued/running, import handoff must not mark it failed."""
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    monkeypatch.setattr(
        mod,
        "submit_video_pipeline_task",
        lambda **kwargs: {
            "success": False,
            "skipped": True,
            "error": "项目已有流水线在运行或排队中",
            "reason_code": "pipeline_already_active",
        },
    )

    raised, meta = _run_import("proj-dup", str(video), str(srt))
    assert raised is None
    assert meta["status"] == "SUCCESS"
    assert project_service.project.status == "processing"
    assert "last_error" not in project_service.project.project_metadata


@pytest.mark.parametrize(
    "submit_result,expected_reason",
    [
        (
            {"success": False, "busy": True, "error": "服务正在关闭，请稍后重试", "reason_code": "queue_shutting_down"},
            "import_queue_shutting_down",
        ),
        (
            {"success": False, "busy": True, "error": "队列已满，请稍后重试", "reason_code": "queue_full"},
            "import_queue_full",
        ),
        (
            {"success": False, "error": "database is locked", "reason_code": "task_persist_failed"},
            "import_task_persist_failed",
        ),
    ],
)
def test_import_handoff_records_structured_error_codes(
    project_service, tmp_path, monkeypatch, submit_result, expected_reason
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    monkeypatch.setattr(mod, "submit_video_pipeline_task", lambda **kwargs: submit_result)

    raised, meta = _run_import("proj-code", str(video), str(srt))
    assert type(raised) is ImportProcessingError
    assert meta["status"] == "FAILURE"
    assert project_service.project.status == "failed"
    assert project_service.project.project_metadata["last_error_code"] == "unexpected"
    assert project_service.project.project_metadata["last_submit_reason"] == expected_reason
    assert getattr(raised, "submit_reason", None) == expected_reason


def test_import_handoff_exception_preserves_cause_and_error_code(
    project_service, tmp_path, monkeypatch
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    def boom(**kwargs):
        raise RuntimeError("sqlite busy")

    monkeypatch.setattr(mod, "submit_video_pipeline_task", boom)

    raised, _ = _run_import("proj-cause", str(video), str(srt))
    assert type(raised) is ImportProcessingError
    assert isinstance(raised.__cause__, RuntimeError)
    assert str(raised.__cause__) == "sqlite busy"
    assert project_service.project.project_metadata["last_error_code"] == "unexpected"
    assert (
        project_service.project.project_metadata["last_submit_reason"]
        == "import_queue_submit_exception"
    )


def test_real_import_submit_wrapper_forwards_from_import_and_mark_processing(
    project_service, tmp_path, monkeypatch
):
    """Un-mocked wrapper test: process_import_task -> import_errors.submit_video_pipeline_task -> runner."""
    from backend.pipeline import runner

    forwarded: dict[str, Any] = {}

    def _capture_runner_submit(**kwargs):
        forwarded.update(kwargs)
        return {"success": True, "task_id": "pipe-real-wrapper"}

    monkeypatch.setattr(runner, "submit_video_pipeline_task", _capture_runner_submit)

    video = tmp_path / "input.mp4"
    video.write_bytes(b"not-a-real-video")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    raised, meta = _run_import("proj-wrapper", str(video), str(srt))
    assert raised is None
    assert meta["status"] == "SUCCESS"
    assert forwarded["project_id"] == "proj-wrapper"
    assert forwarded["from_import"] is True
    assert forwarded["mark_project_processing"] is True
