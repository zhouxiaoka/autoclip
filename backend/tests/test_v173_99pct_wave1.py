"""Regression tests for v1.7.3 99% Success Rate Wave 1 fixes."""
from __future__ import annotations

import shutil
import sqlite3
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError as SAOperationalError

from backend.core import database, llm_providers
from backend.pipeline.failures import PipelineFailure
from backend.services import simple_pipeline_adapter
from backend.services.studio import import_queue, readiness
from backend.core.failure_codes import UserFacingError
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts import content_analysis

_DiskUsage = namedtuple("_DiskUsage", ["total", "used", "free"])


def test_disk_space_pre_submit_guard_blocks_low_disk_and_allows_healthy_disk(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: _DiskUsage(10**11, 10**11 - 120 * 1024 * 1024, 120 * 1024 * 1024))
    with pytest.raises(UserFacingError) as exc_info:
        readiness.ensure_disk_space_usable(data_dir=tmp_path)
    assert exc_info.value.code == "insufficient_disk_space"
    assert "可用空间不足" in str(exc_info.value)
    assert "更换数据目录" in str(exc_info.value)

    monkeypatch.setattr(shutil, "disk_usage", lambda _p: _DiskUsage(10**11, 10**10, 90 * 1024**3))
    readiness.ensure_disk_space_usable(data_dir=tmp_path)

    def _raise_oserror(_p):
        raise OSError("unreadable mount")

    monkeypatch.setattr(shutil, "disk_usage", _raise_oserror)
    readiness.ensure_disk_space_usable(data_dir=tmp_path)


def test_ollama_model_matching_and_cloud_404_fallback() -> None:
    installed = ("nomic-embed-text:latest", "qwen3:8b", "llama3.2:latest")
    # Exact match
    assert llm_providers._match_ollama_installed_model("qwen3:8b", installed) == "qwen3:8b"
    # Base name matches :latest
    assert llm_providers._match_ollama_installed_model("llama3.2", installed) == "llama3.2:latest"
    # Missing tag falls back to same family
    assert llm_providers._match_ollama_installed_model("qwen3:14b", installed) == "qwen3:8b"
    # Completely missing model skips embedding models and picks first chat model
    assert llm_providers._match_ollama_installed_model("deepseek-r1:32b", installed) == "qwen3:8b"

    # Cloud OpenAI 404 fallback picks a different preset candidate
    fallback = llm_providers._fallback_model_for_404("https://api.openai.com/v1", "gpt-4-nonexistent-999")
    assert fallback is not None and fallback != "gpt-4-nonexistent-999"


def test_vision_stage_degrades_transient_and_truncated_errors_to_subtitle(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    (tmp_path / "input.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nhello\n", encoding="utf-8")

    plan = {"analysis_preferences": {"analysis_mode": "visual"}}
    # Rate limited / upstream unavailable / output_truncated should all degrade cleanly to subtitle
    assert content_analysis._can_fallback_visual_to_subtitle(
        VisionRequestError("rate_limited", "429 rate limited"), video, plan
    ) is True
    assert content_analysis._can_fallback_visual_to_subtitle(
        VisionRequestError("upstream_unavailable", "503 unavailable"), video, plan
    ) is True
    assert content_analysis._can_fallback_visual_to_subtitle(
        PipelineFailure("VISION", "truncated", code="output_truncated"), video, plan
    ) is True
    # Auth / quota errors must NEVER silently degrade
    assert content_analysis._can_fallback_visual_to_subtitle(
        VisionRequestError("invalid_key", "bad key"), video, plan
    ) is False
    assert content_analysis._can_fallback_visual_to_subtitle(
        VisionRequestError("insufficient_quota", "no quota"), video, plan
    ) is False


def test_retrying_sqlite_session_retries_subsequent_readonly_select(monkeypatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    monkeypatch.setattr(database, "_SQLITE_RETRY_DELAYS", (0.0, 0.0))
    session = database.RetryingSQLiteSession(bind=engine)
    try:
        # First SELECT starts SQLAlchemy's autobegin read-only transaction
        assert session.execute(text("SELECT 1")).scalar() == 1
        assert session.in_transaction() is True

        # Simulate transient lock on a SECOND SELECT inside the same read-only session
        calls = {"n": 0}
        real_exec = database.Session.execute

        def _flaky_exec(self, statement, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise SAOperationalError("SELECT 2", {}, sqlite3.OperationalError("database is locked"))
            return real_exec(self, statement, *args, **kwargs)

        monkeypatch.setattr(database.Session, "execute", _flaky_exec)
        assert session.execute(text("SELECT 2")).scalar() == 2
        assert calls["n"] == 2
    finally:
        session.close()
        engine.dispose()


def test_import_queue_create_schema_retries_transient_sqlite_lock(monkeypatch) -> None:
    monkeypatch.setattr(database, "_SQLITE_RETRY_DELAYS", (0.0, 0.0))
    real_conn = sqlite3.connect(":memory:")
    attempts = {"n": 0}

    class _FlakyConn:
        def execute(self, sql, *args, **kwargs):
            return real_conn.execute(sql, *args, **kwargs)

        def executescript(self, sql):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise sqlite3.OperationalError("database is locked")
            return real_conn.executescript(sql)

    try:
        import_queue._create_schema(_FlakyConn())  # type: ignore[arg-type]
        assert attempts["n"] == 2
        tables = {row[0] for row in real_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"control", "batches", "items"} <= tables
    finally:
        real_conn.close()


def test_desktop_main_port_file_guard_and_zernio_timeouts() -> None:
    dm_src = Path("backend/desktop_main.py").read_text(encoding="utf-8")
    assert 'port_file = self.config.paths.data_dir / "backend.port"' in dm_src
    assert "except OSError as port_err:" in dm_src

    zp_src = Path("backend/services/zernio_publisher.py").read_text(encoding="utf-8")
    assert "timeout=(30, 900)" in zp_src
    assert "timeout=(15, 60)" in zp_src


def test_transcription_empty_distinguishes_silent_vs_asr_miss_and_anti_spam(tmp_path: Path, monkeypatch) -> None:
    simple_pipeline_adapter._EMPTY_ASR_STREAK.clear()
    silent_vid = tmp_path / "silent_gameplay.mp4"
    silent_vid.write_bytes(b"0" * 64)
    monkeypatch.setattr(simple_pipeline_adapter, "_probe_audio_mean_volume_db", lambda _p: -72.5)
    err_silent = simple_pipeline_adapter._transcription_empty_failure(silent_vid)
    assert err_silent.code == "transcription_empty"
    assert "跳过转写" in str(err_silent)

    noisy_vid = tmp_path / "music_vlog.mp4"
    noisy_vid.write_bytes(b"1" * 128)
    monkeypatch.setattr(simple_pipeline_adapter, "_probe_audio_mean_volume_db", lambda _p: -18.2)
    err_first = simple_pipeline_adapter._transcription_empty_failure(noisy_vid)
    assert err_first.code == "transcription_empty"
    assert "云端转写" in str(err_first)

    err_repeat = simple_pipeline_adapter._transcription_empty_failure(noisy_vid)
    assert err_repeat.code == "transcription_empty"
    assert "请勿重复重试" in str(err_repeat)
