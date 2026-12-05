"""Regression tests for live v1.6.4 production defects fixed in v1.6.5."""
from __future__ import annotations

import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

ROOT = Path(__file__).resolve().parents[2]


def test_chatgpt_subscription_accepts_tuple_http_timeout_over_real_requests(monkeypatch):
    """v1.6.4 regression: ChatGPTSubscriptionProvider passed _http_timeout() tuple into
    _post_stream(..., timeout=(15.0, timeout)), crashing requests.post with ValueError('Invalid timeout').
    """
    from backend.core.llm_providers import ChatGPTSubscriptionProvider

    seen_bodies: list[dict] = []

    class FakeResponsesHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            seen_bodies.append(json.loads(raw))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            events = [
                {"type": "response.output_text.delta", "delta": '{"ok": true}'},
                {"type": "response.completed", "response": {"model": "gpt-5", "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8}}},
            ]
            for ev in events:
                self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode("utf-8"))
                self.wfile.flush()

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), FakeResponsesHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = ChatGPTSubscriptionProvider(
            model_name="gpt-5",
            base_url=f"http://127.0.0.1:{port}/v1",
            connection_id="chatgpt_subscription",
        )
        with patch("backend.services.chatgpt_siwc.ensure_access_token", return_value="tok-test-123"):
            res = provider.call("Reply JSON.")
        assert res.content == '{"ok": true}'
        assert res.model == "gpt-5"
        assert len(seen_bodies) == 1
        assert seen_bodies[0]["store"] is False and seen_bodies[0]["stream"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_responses_stream_maps_midstream_read_timeout():
    from backend.core import openai_responses_transport as ort

    class FakeResp:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        def iter_lines(self, decode_unicode=True):
            raise requests.exceptions.ReadTimeout("stream stalled")

        def close(self):
            pass

    with patch.object(ort, "_post_stream", return_value=FakeResp()):
        with pytest.raises(ort.ResponsesTransportError) as exc_info:
            ort.call_responses_stream(
                api_base="https://api.openai.com/v1",
                model="gpt-5",
                input_messages=[{"role": "user", "content": "hi"}],
                token_provider=lambda _force: "tok",
                timeout=(15.0, 60.0),
            )
    assert exc_info.value.code == "timeout"


def test_gemini_25_flash_validation_probe_sets_thinking_budget_zero():
    """v1.6.4 regression: Gemini 2.5 Flash connection probes spent maxOutputTokens=16 on thinking."""
    from backend.services import provider_validation as pv

    captured: list[dict] = []

    class FakeHttpResponse:
        status_code = 200
        text = ""
        headers = {"content-type": "application/json"}

        def json(self):
            return {
                "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 1, "totalTokenCount": 3},
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None, headers=None):
            captured.append({"url": url, "json": json})
            return FakeHttpResponse()

    with patch("httpx.Client", FakeClient):
        err = pv._probe(
            "https://generativelanguage.googleapis.com/v1beta",
            "AIzaFakeKeyForUnitTest",
            "gemini-2.5-flash",
            provider="gemini",
        )
    assert err is None, err
    assert len(captured) == 1
    assert captured[0]["json"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="ffprobe not available")
def test_all_catalog_preview_mp4s_use_windows_safe_yuv420p():
    """v1.6.4 regression: yuvj420p preview MP4s failed decoding on Windows WebView2."""
    catalog_dir = ROOT / "templates-catalog"
    mp4s = sorted(catalog_dir.glob("*/preview/preview.mp4"))
    assert len(mp4s) >= 20
    bad = []
    for mp4 in mp4s:
        fmt = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=pix_fmt", "-of", "csv=p=0", str(mp4),
            ],
            text=True,
        ).strip()
        if fmt != "yuv420p":
            bad.append(f"{mp4.relative_to(ROOT)}={fmt}")
    assert not bad, f"Non-yuv420p template previews break Windows playback: {bad}"
