"""Wave 4 PR #6 regressions (PYTHON-FASTAPI-5Z): async routes must not block the Uvicorn
event loop with synchronous network/ffprobe/ffmpeg work so /health stays responsive during analyze.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace


def test_template_recommend_offloads_blocking_work_off_event_loop(monkeypatch):
    from backend.api.v1.studio_routes import templates
    from backend.services.studio import template_recommend as tr_mod

    def slow_recommend(*, url=None, header=None, locale=None):
        time.sleep(0.25)
        return {"template": "editorial", "reason": "ok"}

    monkeypatch.setattr(tr_mod, "recommend_template", slow_recommend)

    async def _run():
        ping_elapsed = []

        async def health_ping():
            await asyncio.sleep(0.02)
            t0 = time.monotonic()
            await asyncio.sleep(0.01)
            ping_elapsed.append(time.monotonic() - t0)

        res, _ = await asyncio.gather(
            templates.template_recommend(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", header=None),
            health_ping(),
        )
        return res, ping_elapsed[0]

    res, ping_sec = asyncio.run(_run())
    assert res["template"] == "editorial"
    assert ping_sec < 0.12, f"event loop was blocked by template_recommend ({ping_sec:.3f}s)"


def test_test_api_connection_offloads_blocking_work_off_event_loop(monkeypatch):
    from backend.api.v1 import settings as settings_api
    from backend.core import llm_providers

    class _SlowProvider:
        def __init__(self, *args, **kwargs):
            pass

        def test_connection(self):
            time.sleep(0.25)
            return True

    monkeypatch.setattr(llm_providers, "OpenAIProvider", _SlowProvider)

    async def _run():
        ping_elapsed = []

        async def health_ping():
            await asyncio.sleep(0.02)
            t0 = time.monotonic()
            await asyncio.sleep(0.01)
            ping_elapsed.append(time.monotonic() - t0)

        req = settings_api.TestApiRequest(
            provider="openai",
            api_key="sk-test-1234567890",
            base_url="https://example.invalid/v1",
            model="gpt-4o-mini",
        )
        res, _ = await asyncio.gather(settings_api.test_api_connection(req), health_ping())
        return res, ping_elapsed[0]

    res, ping_sec = asyncio.run(_run())
    assert res["success"] is True
    assert ping_sec < 0.12, f"event loop was blocked by test_api_connection ({ping_sec:.3f}s)"


def test_generate_project_thumbnail_offloads_ffmpeg_off_event_loop(monkeypatch, tmp_path):
    from backend.api.v1 import projects as projects_api
    from backend.utils import thumbnail_generator

    video = tmp_path / "sample.mp4"
    video.write_bytes(b"fake")

    def slow_thumb(project_id, video_path):
        time.sleep(0.25)
        return "data:image/jpeg;base64,AAAA"

    monkeypatch.setattr(thumbnail_generator, "generate_project_thumbnail", slow_thumb)

    fake_project = SimpleNamespace(video_path=str(video), thumbnail=None)
    fake_service = SimpleNamespace(
        get=lambda _pid: fake_project,
        db=SimpleNamespace(commit=lambda: None),
    )

    async def _run():
        ping_elapsed = []

        async def health_ping():
            await asyncio.sleep(0.02)
            t0 = time.monotonic()
            await asyncio.sleep(0.01)
            ping_elapsed.append(time.monotonic() - t0)

        res, _ = await asyncio.gather(
            projects_api.generate_project_thumbnail("p1", project_service=fake_service),
            health_ping(),
        )
        return res, ping_elapsed[0]

    res, ping_sec = asyncio.run(_run())
    assert res["success"] is True
    assert ping_sec < 0.12, f"event loop was blocked by generate_project_thumbnail ({ping_sec:.3f}s)"
