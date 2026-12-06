"""Regression tests for Round 2 Sentry production incidents and quota hygiene."""
from __future__ import annotations

import errno
import io
import logging
import sqlite3
import zipfile
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError as SAOperationalError
from sqlalchemy.orm import sessionmaker

from backend.core import database, parent_watch, sentry_setup
from backend.services.studio.templates import catalog, cloner


def test_retrying_sqlite_session_retries_standalone_select_and_repo_create_safely(monkeypatch):
    """Standalone SELECT retries on transient SQLite IO error; open transactions never rollback earlier writes; BaseRepository.create retries atomically."""
    from backend.repositories.base import BaseRepository

    monkeypatch.setattr(database.time, "sleep", lambda _s: None)
    eng = sa.create_engine("sqlite:///:memory:")
    Base = sa.orm.declarative_base()

    class _Item(Base):
        __tablename__ = "items"
        id = sa.Column(sa.String, primary_key=True)
        name = sa.Column(sa.String, nullable=False)

    Base.metadata.create_all(eng)
    SessionCls = sessionmaker(class_=database.RetryingSQLiteSession, bind=eng)

    # 1. Standalone SELECT retries cleanly on transient disk I/O error.
    exec_calls = {"n": 0}
    orig_exec = sa.orm.Session.execute

    def flaky_select(self, statement, *args, **kwargs):
        exec_calls["n"] += 1
        if exec_calls["n"] == 1:
            raise SAOperationalError("SELECT", {}, sqlite3.OperationalError("disk I/O error"))
        return orig_exec(self, statement, *args, **kwargs)

    monkeypatch.setattr(sa.orm.Session, "execute", flaky_select)
    with SessionCls() as db:
        rows = db.execute(sa.select(_Item)).all()
    assert rows == []
    assert exec_calls["n"] == 2

    # 2. Already inside an open transaction: execute() must NOT rollback earlier writes.
    monkeypatch.setattr(sa.orm.Session, "execute", orig_exec)
    with SessionCls() as db:
        db.execute(sa.insert(_Item).values(id="k1", name="first"))

        def fail_inside_tx(self, statement, *args, **kwargs):
            raise SAOperationalError("SELECT", {}, sqlite3.OperationalError("database is locked"))

        monkeypatch.setattr(sa.orm.Session, "execute", fail_inside_tx)
        with pytest.raises(SAOperationalError):
            db.execute(sa.select(_Item))
        monkeypatch.setattr(sa.orm.Session, "execute", orig_exec)
        db.commit()
    with SessionCls() as db:
        assert db.execute(sa.select(_Item.name).where(_Item.id == "k1")).scalar() == "first"

    # 3. BaseRepository.create(auto_commit=True) retries full add+commit and persists the row.
    commit_calls = {"n": 0}
    orig_commit = database.RetryingSQLiteSession.commit

    def flaky_create_commit(self):
        commit_calls["n"] += 1
        if commit_calls["n"] == 1:
            self.rollback()
            raise SAOperationalError("INSERT", {}, sqlite3.OperationalError("database is locked"))
        return orig_commit(self)

    monkeypatch.setattr(database.RetryingSQLiteSession, "commit", flaky_create_commit)
    with SessionCls() as db:
        repo = BaseRepository(_Item, db)
        created = repo.create(id="k2", name="second")
        assert created.id == "k2"
    assert commit_calls["n"] == 2
    with SessionCls() as db:
        assert db.execute(sa.select(_Item.name).where(_Item.id == "k2")).scalar() == "second"


def test_retrying_sqlite_session_never_retries_corrupt_database(monkeypatch):
    """Corrupt SQLite errors must fail fast without useless retries."""
    monkeypatch.setattr(database.time, "sleep", lambda _s: None)
    eng = sa.create_engine("sqlite:///:memory:")
    SessionCls = sessionmaker(class_=database.RetryingSQLiteSession, bind=eng)

    calls = {"n": 0}

    def corrupt_exec(self, statement, *args, **kwargs):
        calls["n"] += 1
        raise SAOperationalError("SELECT 1", {}, sqlite3.OperationalError("database disk image is malformed"))

    monkeypatch.setattr(sa.orm.Session, "execute", corrupt_exec)
    with SessionCls() as db:
        with pytest.raises(SAOperationalError):
            db.execute(sa.text("SELECT 1"))
    assert calls["n"] == 1


def test_cloner_synthesize_preserves_preview_dir_and_retries_replace(tmp_path, monkeypatch):
    """Refreshing a cloned template in place avoids deleting an open preview/ directory on Windows."""
    monkeypatch.setattr(cloner.time, "sleep", lambda _s: None)
    dest = tmp_path / "my_clone"
    prev_dir = dest / "preview"
    prev_dir.mkdir(parents=True)
    locked_video = prev_dir / "preview.mp4"
    locked_video.write_bytes(b"playing-video")
    stale_file = dest / "obsolete.txt"
    stale_file.write_text("old", encoding="utf-8")

    bp = cloner.StyleBlueprint()
    cloner.synthesize_template_dir("my_clone", bp, dest)

    assert locked_video.is_file()
    assert locked_video.read_bytes() == b"playing-video"
    assert not stale_file.exists()
    assert (dest / "template.yaml").is_file()
    assert (dest / "index.html").is_file()

    src_tmp = prev_dir / ".preview.tmp.mp4"
    src_tmp.write_bytes(b"new-video")
    attempts = {"n": 0}
    real_replace = cloner.os.replace

    def flaky_replace(src, dst):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise PermissionError(errno.EACCES, "file in use")
        return real_replace(src, dst)

    monkeypatch.setattr(cloner.os, "replace", flaky_replace)
    cloner._replace_with_retry(src_tmp, locked_video)
    assert attempts["n"] == 2
    assert locked_video.read_bytes() == b"new-video"


def test_parent_watch_alive_survives_windows_psutil_memory_error():
    """Windows psutil MemoryError / OSError in status() must not kill the parent-watch daemon."""
    import psutil

    probe = object.__new__(parent_watch.ParentProbe)
    probe.pid = 99999
    probe.direct_child = False

    fake_proc = MagicMock()
    fake_proc.is_running.return_value = True
    fake_proc.status.side_effect = MemoryError("NtQuerySystemInformation failed")
    probe._process = fake_proc
    assert probe.alive() is True

    fake_proc.status.side_effect = OSError("transient win32 error")
    assert probe.alive() is True

    fake_proc.status.side_effect = psutil.NoSuchProcess(99999)
    assert probe.alive() is False


def test_publisher_expected_errors_log_warning_not_exception(monkeypatch, caplog):
    """ZernioError and BilibiliError must log at WARNING so Sentry does not capture upstream API rejections."""
    from backend.services import bilibili_publisher, zernio_publisher

    recorded_z = {}
    monkeypatch.setattr(zernio_publisher, "_read_job", lambda _id: None)
    monkeypatch.setattr(zernio_publisher, "_remember_job", lambda job, **_kw: recorded_z.update(job))
    monkeypatch.setattr(
        zernio_publisher,
        "publish_clip",
        lambda _req: (_ for _ in ()).throw(
            zernio_publisher.ZernioError("quota exceeded", status_code=429, payload={"accepted_post_id": "p-99"})
        ),
    )
    req_z = MagicMock(project_id="p1", clip_id="c1")
    with caplog.at_level(logging.WARNING, logger=zernio_publisher.logger.name):
        zernio_publisher._run_job("jz1", req_z)
    assert recorded_z["status"] == "failed"
    assert recorded_z["accepted_post_id"] == "p-99"
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)

    caplog.clear()
    recorded_b = {}
    monkeypatch.setattr(bilibili_publisher, "_read_job", lambda _id: None)
    monkeypatch.setattr(bilibili_publisher, "_remember_job", lambda job: recorded_b.update(job))
    monkeypatch.setattr(
        bilibili_publisher,
        "publish_clip",
        lambda _req: (_ for _ in ()).throw(bilibili_publisher.BilibiliError("登录已过期", 401)),
    )
    req_b = MagicMock(project_id="p1", clip_id="c1")
    with caplog.at_level(logging.WARNING, logger=bilibili_publisher.logger.name):
        bilibili_publisher._run_job("jb1", req_b)
    assert recorded_b["status"] == "failed"
    assert "登录已过期" in recorded_b["error"]
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


def test_catalog_safe_extract_zip_converts_disk_full_oserror_to_catalog_error(tmp_path, monkeypatch):
    """Disk full / permission OSError during template zip extract becomes TemplateCatalogError (HTTP 422)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("demo/template.yaml", "id: demo\n")
    archive = buf.getvalue()

    def boom_copy(_src, _dst):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(catalog.shutil, "copyfileobj", boom_copy)
    with pytest.raises(catalog.TemplateCatalogError, match="磁盘空间不足"):
        catalog._safe_extract_zip(archive, tmp_path / "stage")


def test_packaging_html_target_closed_error_downgrades_without_sentry_report(monkeypatch, tmp_path):
    """Playwright TargetClosedError downgrades cleanly to classic without firing report_overlay_failure."""
    from backend.services.studio import packaging_html

    class TargetClosedError(Exception):
        pass

    reported = []
    monkeypatch.setattr(packaging_html, "report_overlay_failure", lambda err: reported.append(err))
    monkeypatch.setattr(packaging_html, "overlay_cache_path", lambda *_a, **_kw: tmp_path / "overlay.mkv")
    monkeypatch.setattr(packaging_html, "load_project_word_timing", lambda _pid: [])
    monkeypatch.setattr(packaging_html, "load_project_transcript", lambda _pid: [])

    async def crash_browser(_frames, _fps):
        raise TargetClosedError("Target page, context or browser has been closed")

    job = packaging_html.prepare_overlay(
        project_id="p1",
        packaging={"title": "Demo", "captions": []},
        duration=2.0,
        template="editorial",
        features={"html_packaging": True},
        capture=crash_browser,
    )
    assert job.downgraded is True
    assert job.downgrade_reason == "capture"
    assert reported == []


def test_sentry_drops_provider_http_400_and_render_disk_guard_but_keeps_model_download_disk(monkeypatch, tmp_path):
    """Provider HTTP 400 and pre-render disk guard stay PostHog-only; model_download disk stays reported."""
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))

    ev_400 = {
        "exception": {"values": [{"type": "AttributedPipelineFailure", "value": "bad request"}]},
        "tags": {
            "area": "studio",
            "phase": "production",
            "error_code": "provider_error",
            "http_status": "400",
            "provider": "compatible",
        },
    }
    assert sentry_setup.before_send(ev_400) is None

    ev_render_disk = {
        "exception": {"values": [{"type": "OSError", "value": "no space"}]},
        "tags": {"area": "studio", "phase": "render", "error_code": "disk"},
    }
    assert sentry_setup.before_send(ev_render_disk) is None

    ev_model_disk = {
        "exception": {"values": [{"type": "ModelDownloadFailed", "value": "no space"}]},
        "tags": {"area": "studio", "phase": "model_download", "error_code": "disk"},
    }
    assert sentry_setup.before_send(ev_model_disk) is not None

    ev_get_project = {
        "exception": {
            "values": [
                {
                    "type": "OperationalError",
                    "stacktrace": {"frames": [{"module": "backend.api.v1.projects", "function": "get_project"}]},
                }
            ]
        }
    }
    assert sentry_setup._polling_endpoint(ev_get_project) == "get_project"
