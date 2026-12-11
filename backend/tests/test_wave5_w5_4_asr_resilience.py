"""Wave 5 (W5-4): SenseVoice RuntimeError -> whisper_local fallback and ModelDownloadFailed Sentry noise suppression."""

from pathlib import Path
from types import SimpleNamespace

from backend.utils.speech_parts import routing


def test_w5_4_sensevoice_runtime_error_falls_back_to_installed_whisper(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "sample.mp4"
    video.write_bytes(b"mp4")
    out_srt = tmp_path / "out.srt"

    monkeypatch.setattr("backend.pipeline.media_precheck.has_audio", lambda _p: True)
    monkeypatch.setattr(
        "backend.services.ai_model_settings.load",
        lambda: SimpleNamespace(transcription=SimpleNamespace(provider="sensevoice_local")),
    )
    monkeypatch.setattr(
        routing,
        "_run_sensevoice_local",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("SenseVoice worker exited with code 1")),
    )
    monkeypatch.setattr(routing, "_local_whisper_ready_model", lambda _pref=None: "base")

    called_whisper: list[str] = []

    class FakeRecognizer:
        def generate_subtitle(self, _vp, _op, config):
            called_whisper.append(f"{config.method.value}:{config.model}")
            out_srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nhello\n", encoding="utf-8")
            return out_srt

    sr = routing._sr()
    monkeypatch.setattr(sr, "SpeechRecognizer", FakeRecognizer)

    result = routing.generate_subtitle_for_video(video, output_path=out_srt, method="auto", language="zh")
    assert result == out_srt
    assert called_whisper == ["whisper_local:base"]


def test_w5_4_whisper_model_download_classifies_ssl_urllib_and_hub_errors_as_network() -> None:
    import errno
    import ssl
    import urllib.error
    from backend.services.whisper_model_manager import download_failure_code

    assert download_failure_code(ssl.SSLError("EOF occurred in violation of protocol")) == "network"
    assert download_failure_code(urllib.error.URLError("nodename nor servname provided")) == "network"
    assert download_failure_code(urllib.error.HTTPError("https://m", 503, "Unavailable", {}, None)) == "network"
    assert download_failure_code(urllib.error.HTTPError("https://m", 404, "Not Found", {}, None)) == "unexpected"
    assert download_failure_code(OSError(errno.ECONNRESET, "Connection reset by peer")) == "network"
