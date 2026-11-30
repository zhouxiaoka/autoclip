"""Tests for v1.6.5 Phase 1 features:
1. Whisper ModelScope fallback & stall protection
2. Tight Cut silence removal (silence_trim + POST /studio/{pid}/trim-silences)
3. Local Ollama auto-detect (GET /settings/ollama/detect)
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import types
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services import whisper_model_manager as wmm, whisper_runtime
from backend.services.studio import silence_trim
from backend.services.studio.models import CropPoint, Draft, Packaging, PackagingCue, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path


# ---- 1. Whisper ModelScope fallback ----

def test_whisper_download_plan_prefers_modelscope_when_huggingface_unreachable(monkeypatch):
    for name in ("AUTOCLIP_WHISPER_MODEL_SOURCE", "HF_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wmm, "saved_model_source", lambda: "auto")
    monkeypatch.setattr(
        wmm,
        "_reachable",
        lambda endpoint, timeout=0: endpoint in (wmm.MODELSCOPE_ENDPOINT, wmm.MIRROR_ENDPOINT),
    )

    plan = wmm.download_plan()
    assert [src for src, _ in plan] == ["modelscope", "hf-mirror", "huggingface"]


def test_whisper_modelscope_direct_download_creates_valid_offline_snapshot(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_WHISPER_MODEL_SOURCE", "modelscope")
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path)

    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda **kwargs: (_ for _ in ()).throw(AssertionError("should not call HF hub"))
    utils = types.ModuleType("huggingface_hub.utils")
    utils.disable_progress_bars = lambda: None
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.utils", utils)

    fake_files = {
        "config.json": b'{"model_type":"whisper"}',
        "tokenizer.json": b'{"version":"1.0"}',
        "vocabulary.txt": b"hello\nworld\n",
        "model.bin": b"FAKE_CT2_WEIGHTS_BYTES" * 100,
    }
    manifest = {
        "Code": 200,
        "Data": {
            "Files": [
                {"Name": name, "Size": len(content)}
                for name, content in fake_files.items()
            ]
        },
    }

    class FakeResp:
        def __init__(self, data: bytes):
            self._buf = io.BytesIO(data)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n=-1):
            return self._buf.read(n)

    seen_urls: list[str] = []

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        seen_urls.append(url)
        if url.endswith("/repo/files"):
            return FakeResp(json.dumps(manifest).encode("utf-8"))
        fname = url.rsplit("/", 1)[-1]
        return FakeResp(fake_files[fname])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    manager = wmm.WhisperModelManager()
    manager._download_blocking("base")

    info = manager.get_model_info("base")
    assert info is not None
    assert info.status == wmm.ModelStatus.DOWNLOADED
    assert info.source == "modelscope"
    snap = manager.get_local_model_path("base")
    assert snap is not None and snap.name == "modelscope"
    assert (snap / "model.bin").read_bytes() == fake_files["model.bin"]
    assert any("modelscope.cn/models/Systran/faster-whisper-base/resolve/master/model.bin" in u for u in seen_urls)


# ---- 2. Tight Cut silence removal ----

def test_silence_trim_splits_long_pauses_protects_cues_and_rebases_crop_track():
    scene = Scene(
        id="s1",
        label="Clip 1",
        start=0.0,
        end=12.0,
        crop_x=0.5,
        crop_track=[
            CropPoint(start=0.0, crop_x=0.25, mode="crop", ease=0.0),
            CropPoint(start=6.5, crop_x=0.75, mode="crop", ease=0.3),
            CropPoint(start=9.0, crop_x=0.60, mode="fit", ease=0.0),
        ],
    )
    pkg = Packaging(
        version=2,
        template="editorial",
        audience_language="en",
        title_lines=["Demo"],
        cues=[
            # Speech overlapping 2.0-3.2 protects that interval from being chopped
            PackagingCue(start=2.0, end=3.2, text="Soft whispered sentence"),
        ],
    )
    draft = Draft(id="d1", title="Demo", scenes=[scene], packaging=pkg)

    # Silences: 2.1-3.1 is inside cue (must be protected!); 4.5-6.5 is a real 2.0s pause (must be trimmed!)
    result = silence_trim.trim_draft_silences(
        video=Path("unused.mp4"),
        draft=draft,
        silences_fn=lambda lo, hi: [(2.1, 3.1), (4.5, 6.5)],
    )

    assert result["removed_count"] == 1
    assert result["removed_sec"] > 1.5
    scenes = result["scenes"]
    assert len(scenes) == 2
    assert scenes[0]["start"] == 0.0
    assert abs(scenes[0]["end"] - 4.64) < 0.02
    assert abs(scenes[1]["start"] - 6.36) < 0.02
    assert scenes[1]["end"] == 12.0
    # Rebased crop_track on second sub-scene starts at 0.0 with crop_x=0.25, then switches at 6.5-6.36=0.14s and 9.0-6.36=2.64s
    track2 = scenes[1]["crop_track"]
    assert track2[0]["start"] == 0.0 and track2[0]["crop_x"] == 0.25
    assert any(abs(pt["start"] - 0.14) < 0.02 and pt["crop_x"] == 0.75 for pt in track2)
    assert any(abs(pt["start"] - 2.64) < 0.02 and pt["mode"] == "fit" for pt in track2)


def test_silence_trim_real_ffmpeg_audio_detects_and_cuts_pause(tmp_path):
    """End-to-end FFmpeg silencedetect verification on a synthetic speech-pause-speech clip."""
    mp4 = tmp_path / "speech_pause_speech.mp4"
    ffmpeg = get_ffmpeg_path()
    # 2s tone + 2s silence + 2s tone (total 6s)
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x240:d=6:r=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=2",
            "-f", "lavfi", "-i", "sine=frequency=520:duration=2",
            "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
            str(mp4),
        ],
        check=True,
    )
    draft = Draft(id="d_real", title="Real", scenes=[Scene(id="s1", start=0.0, end=6.0)])
    res = silence_trim.trim_draft_silences(mp4, draft)
    assert res["removed_count"] == 1
    assert 1.4 <= res["removed_sec"] <= 2.0
    assert len(res["scenes"]) == 2
    assert res["new_duration_sec"] < 4.7


# ---- 3. Local Ollama auto-detect ----

def test_ollama_detect_endpoint_filters_embeddings_and_rejects_remote(monkeypatch):
    from backend.api.v1 import settings as settings_api

    app = FastAPI()
    app.include_router(settings_api.router)

    class FakeResp:
        status_code = 200
        content = b"ok"

        def json(self):
            return {
                "models": [
                    {"name": "nomic-embed-text:latest"},
                    {"name": "llama3.2:3b"},
                    {"name": "qwen3.5:4b"},
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url):
            assert url == "http://127.0.0.1:11434/api/tags"
            return FakeResp()

    monkeypatch.setattr("httpx.Client", FakeClient)

    with TestClient(app) as client:
        r_ok = client.get("/settings/ollama/detect")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["available"] is True
        assert body["base_url"] == "http://127.0.0.1:11434/v1"
        assert body["recommended_model"] == "qwen3.5:4b"
        assert "nomic-embed-text:latest" in body["models"]

        r_bad = client.get("/settings/ollama/detect", params={"base_url": "https://evil.example.com/v1"})
        assert r_bad.status_code == 400
