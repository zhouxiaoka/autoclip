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


# ---- 4. OpenAI httpx2 timeout, Gemini free-tier 429 fallback, hardware profile, VAD-off empty retry ----

def test_openai_provider_uses_native_sdk_timeout_and_http_client():
    import openai
    from backend.core import llm_providers as lp

    provider = lp.OpenAIProvider(api_key="sk-test", model_name="gpt-4o-mini", base_url="http://127.0.0.1:11434/v1")
    assert provider.client is not None
    timeout = lp._openai_timeout(600.0, connect=15.0)
    assert isinstance(timeout, openai.Timeout)
    assert timeout.read == 600.0 and timeout.connect == 15.0


def test_gemini_free_tier_sequential_and_429_fallback_to_lite_in_clip_job(monkeypatch):
    import json as _json
    import requests
    from backend.core import llm_providers as lp
    from backend.core.job_budget import bound_clip_job
    from backend.pipeline import concurrency

    assert concurrency.GEMINI_WORKERS == 1

    called_urls: list[str] = []

    class FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._content = _json.dumps(body).encode("utf-8")
            self.content = self._content
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            if self.status_code >= 400:
                err = requests.HTTPError(f"HTTP {self.status_code}", response=self)
                raise err

    def fake_post(url, *args, **kwargs):
        called_urls.append(url)
        if "gemini-2.5-flash:" in url:
            return FakeResp(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota"}})
        return FakeResp(200, {
            "candidates": [{"content": {"parts": [{"text": "ok-from-lite"}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2, "totalTokenCount": 5},
        })

    monkeypatch.setattr(requests, "post", fake_post)
    with bound_clip_job(30):
        resp = lp.GeminiProvider("AQ.test-key", "gemini-2.5-flash").call("hi")
    assert resp.content == "ok-from-lite"
    assert len(called_urls) == 2
    assert "gemini-2.5-flash:" in called_urls[0]
    assert "gemini-2.5-flash-lite:" in called_urls[1]


def test_hardware_profile_and_low_spec_ollama_guard(monkeypatch):
    from backend.core import hardware_profile
    from backend.api.v1 import settings as settings_api

    assert hardware_profile._ram_tier_from_bytes(8 * 1024**3) == "<=8gb"
    assert hardware_profile._ram_tier_from_bytes(16 * 1024**3) == "16gb"
    assert hardware_profile._ram_tier_from_bytes(32 * 1024**3) == "32gb+"
    assert hardware_profile.ollama_model_fits_low_spec("qwen3.5:4b") is True
    assert hardware_profile.ollama_model_fits_low_spec("llama3.2:3b") is True
    assert hardware_profile.ollama_model_fits_low_spec("qwen2.5:7b") is False
    assert hardware_profile.ollama_model_fits_low_spec("deepseek-r1:14b") is False
    assert hardware_profile.ollama_model_fits_low_spec("llama3.1:latest") is False

    # On low-spec machines, 7B/14B models are skipped; only <=4.5B models are recommended.
    assert settings_api._pick_recommended_ollama_model(["qwen2.5:14b", "llama3:8b"], low_spec=True) is None
    assert settings_api._pick_recommended_ollama_model(["qwen2.5:14b", "qwen3.5:4b"], low_spec=True) == "qwen3.5:4b"
    assert settings_api._pick_recommended_ollama_model(["qwen2.5:14b", "llama3:8b"], low_spec=False) == "qwen2.5:14b"

    monkeypatch.setenv("AUTOCLIP_LOW_SPEC", "1")
    assert hardware_profile.is_low_spec() is True
    monkeypatch.setenv("AUTOCLIP_LOW_SPEC", "0")
    assert hardware_profile.is_low_spec() is False


def test_whisper_empty_vad_result_retries_without_vad(tmp_path, monkeypatch):
    import sys
    from types import ModuleType, SimpleNamespace
    from backend.utils import speech_recognizer as sr

    calls: list[bool] = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            calls.append(bool(vad_filter))
            if vad_filter:
                return [], SimpleNamespace(language="en", duration=3.0)
            return [
                SimpleNamespace(
                    start=0.2,
                    end=2.5,
                    text="Recovered quiet speech",
                    words=[SimpleNamespace(word="Recovered", start=0.2, end=1.0)],
                )
            ], SimpleNamespace(language="en", duration=3.0)

    fake_fw = ModuleType("faster_whisper")
    fake_fw.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    monkeypatch.setattr("backend.services.whisper_runtime.is_installed", lambda: True)
    monkeypatch.setattr("backend.services.whisper_runtime.ensure_on_path", lambda: None)
    monkeypatch.setattr("backend.services.whisper_runtime.get_models_dir", lambda: tmp_path)
    monkeypatch.setattr("backend.services.whisper_model_manager.WhisperModelManager.ensure_downloaded", lambda self, name: tmp_path / "snapshot")

    video = tmp_path / "quiet.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "out.srt"

    rec = sr.SpeechRecognizer()
    srt_path = rec._generate_subtitle_whisper_local(video, output, sr.SpeechRecognitionConfig())
    assert calls == [True, False]
    assert "Recovered quiet speech" in srt_path.read_text(encoding="utf-8")
