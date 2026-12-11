from __future__ import annotations

import asyncio
import errno
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api.v1.studio_routes import intake
from backend.core.failure_codes import UserFacingError
from backend.services.studio.templates import cloner


class _FakeUploadFile:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)

    async def read(self, _size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""


def test_stage_upload_converts_enospc_during_write_to_http_507_and_cleans_partial_file(tmp_path: Path, monkeypatch):
    projects_dir = tmp_path / "projects"
    projects_dir.mkdir()
    monkeypatch.setattr(
        intake,
        "_studio",
        lambda: SimpleNamespace(store=SimpleNamespace(get_projects_directory=lambda: projects_dir)),
    )

    real_open = Path.open

    class _DiskFullWriter:
        def __init__(self, f):
            self._f = f
            self._writes = 0

        def write(self, data: bytes) -> int:
            self._writes += 1
            if self._writes >= 2:
                raise OSError(errno.ENOSPC, "No space left on device")
            return self._f.write(data)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._f.close()

    def _patched_open(self, mode="r", *args, **kwargs):
        f = real_open(self, mode, *args, **kwargs)
        if "w" in mode and "import-staging" in str(self):
            return _DiskFullWriter(f)
        return f

    monkeypatch.setattr(Path, "open", _patched_open)

    upload = _FakeUploadFile([b"second-chunk-triggers-enospc"])
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(intake.stage_upload(upload, b"first-chunk", ".mp4"))

    assert exc_info.value.status_code == 507
    assert exc_info.value.detail["code"] == "disk_full"
    staging_dir = tmp_path / "import-staging"
    assert list(staging_dir.glob("*")) == [], "Partial staged file must be removed on ENOSPC"


def test_extract_reference_frames_skips_timeout_and_raises_user_facing_on_enospc(tmp_path: Path, monkeypatch):
    video = tmp_path / "ref.mp4"
    video.write_bytes(b"fake")
    out_dir = tmp_path / "frames"
    monkeypatch.setattr(cloner, "_ffmpeg_bin", lambda: "ffmpeg")
    monkeypatch.setattr(cloner, "_ffprobe_bin", lambda: None)

    def _timeout_run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=20)

    monkeypatch.setattr(cloner.subprocess, "run", _timeout_run)
    assert cloner.extract_reference_frames(video, out_dir, count=2) == []

    def _enospc_run(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(cloner.subprocess, "run", _enospc_run)
    with pytest.raises(UserFacingError):
        cloner.extract_reference_frames(video, out_dir, count=2)


def test_start_clone_job_handles_enospc_and_timeout_gracefully(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(cloner, "clone_jobs_root", lambda: tmp_path)
    monkeypatch.setattr(
        cloner,
        "infer_blueprint",
        lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")),
    )
    job = cloner.start_clone_job(prompt_hint="clean editorial", render_preview=False, sync_run=True)
    assert job["status"] == "failed"
    assert "磁盘空间不足" in (job.get("error") or "")

    monkeypatch.setattr(
        cloner,
        "infer_blueprint",
        lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd="ffmpeg", timeout=20)),
    )
    job2 = cloner.start_clone_job(prompt_hint="clean editorial", render_preview=False, sync_run=True)
    assert job2["status"] == "failed"
    assert "超时" in (job2.get("error") or "")
