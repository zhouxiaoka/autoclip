"""Regression tests for Gemini thinking/probe auto-heal, non-Latin cover font fallback, and Round 3 stability fixes."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import requests

from backend.core import gemini_transport
from backend.core.llm_providers import GeminiProvider, gemini_low_thinking_kwargs
from backend.core.provider_model_fetch import AccountModelList
from backend.core.upstream_errors import ClassifiedUpstreamError, UpstreamErrorType
from backend.services import ai_model_settings as ai_models
from backend.services import cover_brief, provider_validation, zernio_publisher
from backend.services.studio import framing


def test_gemini_transport_serializes_thinking_level_and_budget():
    url, _headers, body = gemini_transport.request(
        "https://generativelanguage.googleapis.com/v1beta",
        "fake-key",
        {
            "model": "gemini-4-hydrogen",
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 256,
            "thinking_level": "low",
        },
    )
    assert url.endswith("/models/gemini-4-hydrogen:generateContent")
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert gemini_low_thinking_kwargs("gemini-2.5-flash") == {"thinking_budget": 0}
    assert gemini_low_thinking_kwargs("gemini-3.8-flash") == {"thinking_level": "LOW"}
    assert gemini_low_thinking_kwargs("gemini-4-hydrogen") == {"thinking_level": "LOW"}


def test_gemini_provider_call_uses_low_thinking_level_and_retries_if_400_rejected(monkeypatch):
    seen_bodies: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._raw = json.dumps(body).encode("utf-8")
            self.text = self._raw.decode("utf-8")
            self.content = self._raw

        def raise_for_status(self):
            if self.status_code >= 400:
                err = requests.HTTPError(f"HTTP {self.status_code}", response=self)
                raise err

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_post(url, *, headers=None, json=None, auth=None, timeout=None, stream=True):
        seen_bodies.append(json)
        if len(seen_bodies) == 1:
            return _FakeResp(400, {"error": {"message": "Thinking level LOW is not supported for this model"}})
        return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}, "finishReason": "STOP"}]})

    monkeypatch.setattr("requests.post", _fake_post)
    monkeypatch.setattr("backend.core.job_budget.clip_job_active", lambda: True)
    monkeypatch.setattr("backend.core.model_recovery.remembered_model", lambda *a, **kw: None)

    prov = GeminiProvider(api_key="test-key", model_name="gemini-4-hydrogen")
    resp = prov.call("hello")
    assert resp.content == '{"ok": true}'
    assert len(seen_bodies) == 2
    assert seen_bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert "thinkingConfig" not in (seen_bodies[1].get("generationConfig") or {})


def test_validate_connection_auto_heals_promoted_live_gemini_model_on_429_and_404(monkeypatch):
    live_models = [
        "gemini-4-neon",
        "gemini-4-argon",
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
    ]
    fetched = AccountModelList(
        ok=True,
        models=live_models,
        recommended={"analysis": ["gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-2.5-flash"]},
        source="live",
        base_url_host="generativelanguage.googleapis.com",
    )
    probed: list[str] = []

    def _fake_get_models(base, api_key, provider="compatible", **kwargs):
        return live_models, None, fetched

    def _fake_probe(base, api_key, model, provider="compatible", *, options=None):
        probed.append(model)
        if model == "gemini-4-neon":
            return ClassifiedUpstreamError(error_type=UpstreamErrorType.RATE_LIMITED, retryable=True, hint_key="rate_limited")
        if model == "gemini-4-argon":
            return ClassifiedUpstreamError(error_type=UpstreamErrorType.BAD_ENDPOINT, retryable=False, hint_key="bad_endpoint")
        return None

    monkeypatch.setattr(provider_validation, "fetch_account_models", _fake_get_models)
    monkeypatch.setattr(provider_validation, "_probe", _fake_probe)

    conn = ai_models.Connection(
        id="gemini",
        name="Google Gemini",
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-key",
    )
    res = provider_validation.validate_connection(conn, model="gemini-4-neon", purpose="analysis")
    assert res.ok is True
    assert res.validated_model == "gemini-4-hydrogen"
    assert probed == ["gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen"]


def test_cover_brief_renders_japanese_kana_title_without_missing_glyph_crash():
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1080, 1920), (24, 28, 36)).save(buf, format="JPEG")
    frame_bytes = buf.getvalue()
    brief = cover_brief.plan(
        frame_bytes,
        title="ショート・テスト？",
        strategy="portrait",
        size=(1080, 1920),
        origin={"kind": "source_frame"},
        locked=True,
    )
    rendered_bytes, meta = cover_brief.render(frame_bytes, brief)
    assert isinstance(rendered_bytes, bytes) and len(rendered_bytes) > 1000
    assert "Noto Sans" in meta["font"][0]

    # Latin-extended titles (e.g. Azerbaijani ə) keep Latin display font instead of being treated as CJK.
    latin_ext_brief = cover_brief.plan(
        frame_bytes,
        title="Azərbaycan dili",
        strategy="portrait",
        size=(1080, 1920),
        origin={"kind": "source_frame"},
        locked=True,
    )
    latin_bytes, latin_meta = cover_brief.render(frame_bytes, latin_ext_brief)
    assert isinstance(latin_bytes, bytes) and len(latin_bytes) > 1000
    assert "Barlow" in latin_meta["font"][0]


def test_framing_get_install_dir_recovers_from_file_collision_and_file_exists_error(monkeypatch, tmp_path):
    monkeypatch.setattr(framing, "_data_dir", lambda: tmp_path)
    stray = tmp_path / "framing-runtime"
    stray.write_text("stray file", encoding="utf-8")

    install_dir = framing.get_install_dir()
    assert install_dir.is_dir()

    # Simulate Windows junction/OneDrive quirk where mkdir(exist_ok=True) still raises FileExistsError
    # even when the directory already exists.
    real_mkdir = Path.mkdir

    def _flaky_mkdir(self, *args, **kwargs):
        if self == install_dir:
            raise FileExistsError("junction already exists")
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", _flaky_mkdir)
    assert framing.get_install_dir() == install_dir


def test_zernio_presigned_upload_retries_connect_timeout_and_wraps_as_zernio_error(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake-mp4-data")
    cfg = zernio_publisher.ZernioConfig(api_key="zk-test", base_url="https://zernio.example/api")

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
            self.status_code = status_code
            self._payload = payload or {}
            self.text = text or json.dumps(self._payload)

        def json(self):
            return self._payload

    put_attempts = 0

    class _TransientThenOkHttp:
        def post(self, *args, **kwargs):
            return _FakeResp(200, {"id": "upl_1", "uploadUrl": "https://storage.example/up", "url": "https://cdn.example/clip.mp4"})

        def put(self, *args, **kwargs):
            nonlocal put_attempts
            put_attempts += 1
            if put_attempts == 1:
                raise requests.exceptions.ConnectTimeout("timed out once")
            return _FakeResp(200)

    url = zernio_publisher._upload_presigned_video(_TransientThenOkHttp(), cfg, clip)
    assert url == "https://cdn.example/clip.mp4"
    assert put_attempts == 2

    class _AlwaysTimeoutHttp:
        def post(self, *args, **kwargs):
            return _FakeResp(200, {"id": "upl_1", "uploadUrl": "https://storage.example/up", "url": "https://cdn.example/clip.mp4"})

        def put(self, *args, **kwargs):
            raise requests.exceptions.ConnectTimeout("persistent timeout")

    with pytest.raises(zernio_publisher.ZernioError):
        zernio_publisher._upload_presigned_video(_AlwaysTimeoutHttp(), cfg, clip)


def test_backend_subprocess_text_calls_specify_utf8_encoding():
    backend_root = Path(__file__).resolve().parents[1]
    offenders: list[str] = []
    call_re = re.compile(r"subprocess\.(run|Popen|check_output)\(")
    for py_file in sorted(backend_root.rglob("*.py")):
        if "tests" in py_file.parts:
            continue
        lines = py_file.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines):
            if not call_re.search(line):
                continue
            window = " ".join(lines[idx : idx + 8])
            if ("text=True" in window or "universal_newlines=True" in window) and "encoding=" not in window:
                offenders.append(f"{py_file.relative_to(backend_root)}:{idx + 1}")
    assert offenders == []
