"""Regression tests for v1.7.7 T+24h P1 defects: PYTHON-FASTAPI-CQ, D6, and D8."""
from __future__ import annotations

import builtins
import importlib
import sys
from types import SimpleNamespace

import pytest
import yt_dlp
from yt_dlp.networking.exceptions import RequestError

from backend.pipeline.failures import PipelineFailure


def test_cq_srt_acoustics_handles_runtime_error_on_numpy_import(monkeypatch):
    """PYTHON-FASTAPI-CQ: broken numpy raising RuntimeError must degrade cleanly via safe_import_optional."""
    mod_name = "backend.pipeline.editorial_v2.discourse_index_parts.srt_acoustics"
    saved_mod = sys.modules.pop(mod_name, None)
    real_import = builtins.__import__

    def _failing_import(name, *args, **kwargs):
        if name == "numpy":
            raise RuntimeError("broken OpenBLAS DLL")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _failing_import)
    try:
        mod = importlib.import_module(mod_name)
        assert mod.np is None
        assert mod._F0_WINDOW is None
        valleys, bgm_ratio, pcm = mod.build_voice_valley_index("nonexistent.mp4")
        assert (valleys, bgm_ratio, pcm) == ([], 0.0, None)
    finally:
        sys.modules.pop(mod_name, None)
        if saved_mod is not None:
            sys.modules[mod_name] = saved_mod


def test_d6_build_voice_valley_index_degrades_on_memory_error(monkeypatch, tmp_path, caplog):
    """PYTHON-FASTAPI-D6: low-memory Windows _ArrayMemoryError / MemoryError degrades to ([], 0.0, None)."""
    from backend.pipeline.editorial_v2 import discourse_index
    from backend.pipeline.editorial_v2.discourse_index_parts import srt_acoustics

    dummy_video = tmp_path / "long_video.mp4"
    dummy_video.write_bytes(b"fake")

    fake_proc = SimpleNamespace(returncode=0, stdout=b"\x00\x00" * 20_000)
    monkeypatch.setattr(discourse_index, "_resolve_ffmpeg_bin", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(srt_acoustics.subprocess, "run", lambda *a, **kw: fake_proc)

    class _OomNumpy:
        int16 = "int16"
        float32 = "float32"

        @staticmethod
        def frombuffer(*args, **kwargs):
            raise MemoryError("Unable to allocate 1.2 GiB for an array with shape (300000000,) and data type float32")

    monkeypatch.setattr(discourse_index, "np", _OomNumpy())
    monkeypatch.setattr(srt_acoustics, "np", _OomNumpy())

    with caplog.at_level("WARNING", logger="backend.pipeline.editorial_v2.discourse_index"):
        valleys, bgm_ratio, pcm = srt_acoustics.build_voice_valley_index(dummy_video)

    assert valleys == []
    assert bgm_ratio == 0.0
    assert pcm is None
    assert "voice-band acoustic array allocation failed" in caplog.text


def test_d8_download_recovery_strips_bad_cookies_and_headers_on_request_unicode_error(monkeypatch):
    """PYTHON-FASTAPI-D8: yt-dlp RequestError wrapping UnicodeEncodeError retries without cookies/bad headers."""
    from backend.utils import download_recovery

    seen_opts: list[dict] = []

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            seen_opts.append(dict(opts))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            if len(seen_opts) == 1:
                cause = UnicodeEncodeError("latin-1", "中文cookie", 0, 2, "ordinal not in range(256)")
                raise RequestError(cause=cause)
            return 0

    monkeypatch.setattr(yt_dlp, "YoutubeDL", _FakeYDL)

    result = download_recovery.download_with_recovery(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        {
            "cookiesfrombrowser": ("chrome",),
            "http_headers": {"User-Agent": "AutoClip/1.7.8", "X-Bad": "中文头"},
        },
    )
    assert result == 0
    assert len(seen_opts) == 2
    assert "cookiesfrombrowser" not in seen_opts[1]
    assert seen_opts[1]["http_headers"] == {"User-Agent": "AutoClip/1.7.8"}


def test_d8_download_recovery_raises_pipeline_failure_when_unicode_error_persists(monkeypatch):
    """PYTHON-FASTAPI-D8: persistent RequestError(UnicodeEncodeError) raises structured PipelineFailure."""
    from backend.utils import download_recovery

    class _AlwaysUnicodeFailYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            cause = UnicodeEncodeError("latin-1", "中文", 0, 2, "ordinal not in range(256)")
            raise RequestError(cause=cause)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", _AlwaysUnicodeFailYDL)

    with pytest.raises(PipelineFailure) as exc_info:
        download_recovery.download_with_recovery("https://example.com/video", {})
    assert exc_info.value.code == "invalid_input"
