"""本地 Whisper 转写失败要留在进程里，并变成客户端能读的错误。

PYTHON-FASTAPI-5：faster-whisper 1.2.1 在 detect_language → encode，
以及 vad_filter 的 onnxruntime，把 RuntimeError / Fail 抛回
``_generate_subtitle_whisper_local``。
"""
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import whisper_runtime
from backend.services.whisper_model_manager import WhisperModelManager
from backend.utils.speech_recognizer import (
    SpeechRecognitionConfig,
    SpeechRecognitionError,
    SpeechRecognizer,
    describe_whisper_failure,
    generate_subtitle_for_video,
    resolve_local_whisper_backend,
    vad_backend_failed,
)


class Fail(Exception):
    """与 onnxruntime 的异常类名一致。"""


@pytest.mark.parametrize('kind', ['cancel', 'restart', 'budget'])
def test_stop_during_whisper_is_not_a_runtime_failure_or_gpu_retry(tmp_path, monkeypatch, kind):
    from backend.core.project_cancellation import JobStopped, ServiceRestarted
    from backend.core.job_budget import JobDurationExceeded
    error = {'cancel': JobStopped(), 'restart': ServiceRestarted(), 'budget': JobDurationExceeded()}[kind]
    calls = []
    monkeypatch.setenv('AUTOCLIP_WHISPER_DEVICE', 'cuda')
    class FakeModel:
        def __init__(self, *a, **k):
            calls.append('load')
        def transcribe(self, *a, **k):
            calls.append('transcribe')
            raise error
    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video')
    output = tmp_path / 'clip.srt'
    with pytest.raises(type(error)) as caught:
        _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())
    assert caught.value is error
    assert calls == ['load', 'transcribe']
    assert not output.exists()


@pytest.mark.parametrize('kind', ['cancel', 'restart', 'budget'])
def test_transcription_progress_preserves_stop_signals(kind):
    from backend.core.project_cancellation import JobStopped, ServiceRestarted
    from backend.core.job_budget import JobDurationExceeded
    from backend.utils.transcription_progress import report, reporting
    error = {'cancel': JobStopped(), 'restart': ServiceRestarted(), 'budget': JobDurationExceeded()}[kind]
    def stopped(_fraction):
        raise error
    with reporting(stopped), pytest.raises(type(error)) as caught:
        report(1, 10)
    assert caught.value is error


@pytest.mark.parametrize('kind', ['cancel', 'restart', 'budget'])
def test_model_download_preserves_stop_signals(tmp_path, monkeypatch, kind):
    from backend.core.project_cancellation import JobStopped, ServiceRestarted
    from backend.core.job_budget import JobDurationExceeded
    from backend.services import whisper_model_manager
    error = {'cancel': JobStopped(), 'restart': ServiceRestarted(), 'budget': JobDurationExceeded()}[kind]
    _install_fake_whisper(monkeypatch, lambda *a, **k: pytest.fail('do not load after stopping download'))
    def stopped(_name):
        raise error
    manager = SimpleNamespace(model_configs={'base': {}}, get_local_model_path=lambda _: None, ensure_downloaded=stopped)
    monkeypatch.setattr(whisper_model_manager, 'get_model_manager', lambda: manager)
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video')
    with pytest.raises(type(error)) as caught:
        _recognizer()._generate_subtitle_whisper_local(video, tmp_path / 'out.srt', SpeechRecognitionConfig(model='base'))
    assert caught.value is error


def test_default_backend_is_cpu_int8(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    assert resolve_local_whisper_backend() == ("cpu", "int8")


def test_cuda_opt_in_does_not_force_int8(monkeypatch):
    monkeypatch.setenv("AUTOCLIP_WHISPER_DEVICE", "cuda")
    assert resolve_local_whisper_backend() == ("cuda", "float16")
    assert resolve_local_whisper_backend("auto") == ("auto", "default")
    assert resolve_local_whisper_backend("CUDA") == ("cuda", "float16")


def test_mps_is_opt_in_and_uses_int8_float16(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    assert resolve_local_whisper_backend() == ("cpu", "int8")
    assert resolve_local_whisper_backend("mps") == ("mps", "int8_float16")


def test_vad_failure_is_classified_without_treating_encode_as_vad():
    assert vad_backend_failed(Fail("session.run"))
    encode = RuntimeError("cuBLAS failed with status CUBLAS_STATUS_NOT_SUPPORTED")
    assert vad_backend_failed(encode) is False

    code = compile("def boom():\n    raise RuntimeError('vad')\n", "faster_whisper/vad.py", "exec")
    ns: dict = {}
    exec(code, ns)
    with pytest.raises(RuntimeError) as exc:
        ns["boom"]()
    assert vad_backend_failed(exc.value)


@pytest.mark.own_whisper_status  # simulates its own Whisper runtime / model state
def test_install_error_is_not_reported_as_not_installed(monkeypatch):
    """设置页靠 status=error 显示「重试安装」。轮询不能把它盖成 not_installed。"""
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: False)
    whisper_runtime._set_state(status="error", progress=12, message="安装失败（pip 退出码 1）", log_tail="boom")
    try:
        status = whisper_runtime.get_status()
        assert status["status"] == "error"
        assert "退出码" in status["message"]
    finally:
        whisper_runtime._set_state(status="unknown", progress=0, message="", log_tail="")


@pytest.mark.own_whisper_status  # simulates its own Whisper runtime / model state (#165)
def test_installed_runtime_still_reports_installed_after_a_previous_error(monkeypatch):
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    whisper_runtime._set_state(status="error", progress=12, message="安装失败", log_tail="")
    try:
        assert whisper_runtime.get_status()["status"] == "installed"
    finally:
        whisper_runtime._set_state(status="unknown", progress=0, message="", log_tail="")


@pytest.mark.own_whisper_status  # simulates its own Whisper runtime / model state
def test_install_error_is_remembered_after_the_process_forgets(tmp_path, monkeypatch):
    monkeypatch.setattr(whisper_runtime, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: False)
    whisper_runtime._set_state(status="unknown", progress=0, message="", log_tail="")
    whisper_runtime._write_install_error("安装失败（pip 退出码 1）")
    try:
        status = whisper_runtime.get_status()
        assert status["status"] == "error"
        assert "退出码" in status["message"]
    finally:
        whisper_runtime._clear_install_error()
        whisper_runtime._set_state(status="unknown", progress=0, message="", log_tail="")


def test_missing_runtime_points_at_transcription_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: False)
    recognizer = _recognizer()
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    with pytest.raises(SpeechRecognitionError) as exc:
        recognizer._generate_subtitle_whisper_local(video, tmp_path / "clip.srt", SpeechRecognitionConfig())
    assert "设置 → 默认模型 → 语音转字幕" in str(exc.value)
    assert "语音识别" not in str(exc.value)
    assert ".srt" in str(exc.value)


def test_failure_text_has_no_local_path():
    message = describe_whisper_failure(RuntimeError(r"failed to open C:\Users\secret\clip.mp4"))
    assert "secret" not in message
    assert "clip.mp4" not in message
    assert "设置 → 默认模型 → 语音转字幕" in message


@pytest.mark.parametrize("error,expected", [
    (ImportError(r"DLL load failed C:\Users\secret\runtime.pyd"), "依赖加载失败"),
    (MemoryError("allocation failed"), "内存不足"),
    (RuntimeError("Unable to open model.bin"), "模型文件缺失或不完整"),
    (ConnectionError("https://huggingface.co/model.bin?token=secret"), "下载连接失败"),
    (PermissionError(r"C:\Users\secret\model.bin"), "访问权限"),
    (ValueError("File does not have any audio stream"), "音轨"),
    (RuntimeError("unknown error secret"), "本地 Whisper 生成字幕失败。"),
    (IndexError("tuple index out of range"), "本地 Whisper 生成字幕失败。"),
])
def test_whisper_failure_has_actionable_category_without_raw_details(error, expected):
    message = describe_whisper_failure(error)
    assert expected in message
    assert "secret" not in message
    # RC156 Win QA #11: internal exception names stay in the log, never in the UI text.
    assert type(error).__name__ not in message


def test_transcription_uses_complete_cached_snapshot_without_downloading(tmp_path, monkeypatch):
    cached = tmp_path / "hub/models--Systran--faster-whisper-base/snapshots/revision"
    cached.mkdir(parents=True)
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.json"):
        (cached / name).write_bytes(b"fixture")
    loaded = []

    class FakeModel:
        def __init__(self, model, **kwargs):
            loaded.append(model)
            assert Path(model).is_dir(), "Named model would contact the Hub again"

        def transcribe(self, path, **kwargs):
            return [SimpleNamespace(start=0, end=1, text="cached")], None

    _install_fake_whisper(monkeypatch, FakeModel)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"
    _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())
    assert loaded == [str(cached)]
    assert "cached" in output.read_text(encoding="utf-8")


def _install_fake_whisper(monkeypatch, factory):
    module = types.ModuleType("faster_whisper")
    module.WhisperModel = factory
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(whisper_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: Path("/tmp/autoclip-whisper-models"))
    # No model on disk in these tests: the manager "downloads" a synthetic snapshot path.
    monkeypatch.setattr(WhisperModelManager, "ensure_downloaded", lambda self, name: Path("/tmp/autoclip-whisper-models/snapshot"))


def test_missing_model_is_downloaded_by_the_manager_not_by_faster_whisper(tmp_path, monkeypatch):
    # RC156 Win QA #6: faster-whisper's own download ignores the mirror fallback.
    loaded, ensured = [], []
    snapshot = tmp_path / "snapshot"

    class FakeModel:
        def __init__(self, model, **kwargs):
            loaded.append(model)

        def transcribe(self, path, **kwargs):
            return [SimpleNamespace(start=0, end=1, text="mirrored")], None

    _install_fake_whisper(monkeypatch, FakeModel)
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path)
    monkeypatch.setattr(WhisperModelManager, "ensure_downloaded", lambda self, name: ensured.append(name) or snapshot)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    _recognizer()._generate_subtitle_whisper_local(video, tmp_path / "clip.srt", SpeechRecognitionConfig())
    assert ensured == ["base"]
    assert loaded == [str(snapshot)]


def test_failed_model_download_is_a_readable_settings_error(tmp_path, monkeypatch):
    def fail(self, name):
        raise RuntimeError("huggingface: ConnectTimeout；hf-mirror: ConnectTimeout")

    _install_fake_whisper(monkeypatch, lambda *a, **k: pytest.fail("faster-whisper must not download by name"))
    monkeypatch.setattr(whisper_runtime, "get_models_dir", lambda: tmp_path)
    monkeypatch.setattr(WhisperModelManager, "ensure_downloaded", fail)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    with pytest.raises(SpeechRecognitionError) as caught:
        _recognizer()._generate_subtitle_whisper_local(video, tmp_path / "clip.srt", SpeechRecognitionConfig())
    assert "设置 → 默认模型 → 语音转字幕" in str(caught.value)
    assert "未安装" not in str(caught.value)


def _recognizer():
    # 跳过 __init__ 里对其它识别后端的探测
    recognizer = SpeechRecognizer.__new__(SpeechRecognizer)
    recognizer.config = SpeechRecognitionConfig()
    recognizer.available_methods = {}
    return recognizer


@pytest.mark.parametrize('cores,expected', [(64, 4), (2, 2), (1, 1), (None, 1)])
def test_model_constructor_bounds_cpu_threads_and_worker_count(tmp_path, monkeypatch, cores, expected):
    monkeypatch.delenv('AUTOCLIP_WHISPER_DEVICE', raising=False)
    monkeypatch.delenv('AUTOCLIP_WHISPER_CPU_THREADS', raising=False)
    monkeypatch.setattr('backend.utils.speech_recognizer.os.cpu_count', lambda: cores)
    monkeypatch.setattr('backend.core.memory_guard._macos_performance_core_count', lambda: None)
    constructed = []
    class FakeModel:
        def __init__(self, _model, **kwargs):
            constructed.append(kwargs)
        def transcribe(self, _path, **kwargs):
            return [SimpleNamespace(start=0, end=1, text='bounded')], None
    _install_fake_whisper(monkeypatch, FakeModel)
    monkeypatch.setattr(whisper_runtime, 'get_models_dir', lambda: tmp_path)
    video = tmp_path / 'sample.mp4'
    video.write_bytes(b'video')
    _recognizer()._generate_subtitle_whisper_local(video, tmp_path / 'output.srt', SpeechRecognitionConfig())
    assert len(constructed) == 1
    assert constructed[0].get('cpu_threads') == expected
    assert constructed[0].get('num_workers') == 1


def test_cpu_encode_error_becomes_readable_and_is_not_logged_with_traceback(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    calls = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            calls.append((device, compute_type))

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            assert word_timestamps is True
            raise RuntimeError("cuBLAS failed with status CUBLAS_STATUS_NOT_SUPPORTED")

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    with caplog.at_level("ERROR"):
        with pytest.raises(SpeechRecognitionError) as exc:
            _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert calls == [("cpu", "int8")]
    assert "显卡" in str(exc.value)
    assert not output.exists()
    assert all(record.exc_info in (None, (None, None, None)) for record in caplog.records)


def test_vad_fail_retries_without_filter_and_still_writes_srt(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    vad_flags = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            assert (device, compute_type) == ("cpu", "int8")

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            assert word_timestamps is True
            vad_flags.append(vad_filter)
            if vad_filter:
                raise Fail("Non-zero status code returned while running")
            return [SimpleNamespace(start=0.0, end=1.5, text="你好",
                                    words=[SimpleNamespace(word="你好", start=0.0, end=1.5)])], SimpleNamespace(language="zh")

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert vad_flags == [True, False]
    assert result == output
    assert "你好" in output.read_text(encoding="utf-8")
    from backend.utils.word_timing import load_word_timing
    assert load_word_timing(output)[0]["words"] == [{"text": "你好", "start": 0.0, "end": 1.5}]


def test_generate_subtitle_accepts_import_keyword_arguments(tmp_path):
    """导入任务会传入时间戳、超时和密钥。这些参数不能在进到 Whisper 之前变成 TypeError。"""
    missing = tmp_path / "missing.mp4"
    with pytest.raises(SpeechRecognitionError, match="视频文件不存在"):
        generate_subtitle_for_video(
            missing,
            language="auto",
            model="base",
            method="whisper_local",
            enable_timestamps=True,
            enable_punctuation=True,
            enable_speaker_diarization=False,
            timeout=1800,
        )
    with pytest.raises(SpeechRecognitionError, match="视频文件不存在"):
        generate_subtitle_for_video(
            missing,
            method="openai_api",
            language="auto",
            api_key="sk-test",
            enable_timestamps=True,
            enable_punctuation=True,
        )


def test_blank_segments_are_not_written_as_success(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            pass

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            assert word_timestamps is True
            return [
                SimpleNamespace(start=0.0, end=1.0, text="   "),
                SimpleNamespace(start=1.0, end=2.0, text=""),
            ], None

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    with pytest.raises(SpeechRecognitionError, match="未识别出任何语音"):
        _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert not output.exists()


def test_existing_blank_srt_is_transcribed_again(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOCLIP_WHISPER_DEVICE", raising=False)
    calls = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            pass

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            assert word_timestamps is True
            calls.append(vad_filter)
            return [SimpleNamespace(start=0.0, end=1.2, text="有人声")], None

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"
    output.write_text("\n", encoding="utf-8")

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert calls == [True]
    assert result == output
    assert "有人声" in output.read_text(encoding="utf-8")


def test_existing_srt_with_cue_text_skips_whisper(tmp_path, monkeypatch):
    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            raise AssertionError("已有字幕正文时不应再加载 Whisper")

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"
    output.write_text("1\n00:00:00,000 --> 00:00:01,000\n已有\n", encoding="utf-8")

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert result == output
    assert "已有" in output.read_text(encoding="utf-8")


def test_gpu_runtime_error_retries_on_cpu(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_WHISPER_DEVICE", "cuda")
    monkeypatch.setattr("backend.core.memory_guard.recommended_whisper_cpu_threads", lambda: 2)
    constructed = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            self.device = device
            assert kwargs['cpu_threads'] == 2 and kwargs['num_workers'] == 1
            constructed.append((device, compute_type))

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            assert word_timestamps is True
            if self.device != "cpu":
                raise RuntimeError("CUDA failed with error out of memory")
            return [SimpleNamespace(start=0.2, end=0.8, text="ok")], None

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert constructed[0] == ("cuda", "float16")
    assert ("cpu", "int8") in constructed
    assert result == output
    assert "ok" in output.read_text(encoding="utf-8")


def test_mps_warmup_failure_falls_back_to_cpu(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_WHISPER_DEVICE", "mps")
    constructed = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            self.device = device
            constructed.append((device, compute_type))

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            if self.device == "mps":
                raise RuntimeError("MPS encode failed")
            return [SimpleNamespace(start=0.0, end=1.0, text="ok")], None

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert constructed == [("mps", "int8_float16"), ("cpu", "int8")]
    assert result == output
    assert "ok" in output.read_text(encoding="utf-8")


def test_mps_warmup_releases_model_before_cpu_load(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_WHISPER_DEVICE", "mps")
    events = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            self.device = device
            events.append(("init", device))

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            if self.device == "mps":
                raise RuntimeError("MPS warm-up failed")
            return [SimpleNamespace(start=0.0, end=1.0, text="ok")], None

        def __del__(self):
            events.append(("del", self.device))

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert ("del", "mps") in events
    assert events.index(("del", "mps")) < events.index(("init", "cpu"))
    assert result == output


def test_mps_transcribe_error_releases_model_before_cpu_load(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_WHISPER_DEVICE", "mps")
    events = []

    class FakeModel:
        def __init__(self, model, device="auto", compute_type="int8", download_root=None, **kwargs):
            self.device = device
            events.append(("init", device))

        def transcribe(self, path, language=None, vad_filter=False, word_timestamps=False):
            if self.device == "mps":
                if str(path).endswith(".wav"):
                    return [], None  # warm-up succeeds
                raise RuntimeError("MPS transcription failed")
            return [SimpleNamespace(start=0.0, end=1.0, text="ok")], None

        def __del__(self):
            events.append(("del", self.device))

    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    output = tmp_path / "clip.srt"

    result = _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())

    assert ("del", "mps") in events
    assert events.index(("del", "mps")) < events.index(("init", "cpu"))
    assert result == output
    assert output.read_text(encoding="utf-8").count("ok") == 1


def test_pyav19_metadata_api_failure_recovers_via_real_ffmpeg(tmp_path, monkeypatch):
    import subprocess
    np = pytest.importorskip('numpy')
    from backend.utils.ffmpeg_utils import get_ffmpeg_path
    calls = []
    class FakeModel:
        def __init__(self, *args, **kwargs): pass
        def transcribe(self, audio, **kwargs):
            calls.append(audio)
            if isinstance(audio, str):
                raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
            assert isinstance(audio, np.ndarray)
            assert audio.dtype == np.float32 and 15000 <= len(audio) <= 17000
            return [SimpleNamespace(start=0, end=1, text='recovered')], None
    _install_fake_whisper(monkeypatch, FakeModel)
    video = tmp_path / '中文 sample.wav'
    subprocess.run([get_ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', str(video)], check=True)
    output = tmp_path / 'output.srt'
    _recognizer()._generate_subtitle_whisper_local(video, output, SpeechRecognitionConfig())
    assert len(calls) == 2
    assert 'recovered' in output.read_text()
