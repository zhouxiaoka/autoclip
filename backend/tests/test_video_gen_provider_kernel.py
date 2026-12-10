"""Unit & portable-Python tests for pluggable VideoGenProvider kernel + Metaso/Dreamina adapters + v10.2 profiles."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import backend.services.video_gen.providers  # noqa: F401
from backend.services.studio.automotion.v10 import ProfileRegistry
from backend.services.video_gen import (
    GLOBAL_VIDEO_GEN_REGISTRY,
    MediaInputRef,
    VideoBudgetExceededError,
    VideoCostEstimate,
    VideoGenBudgetPolicy,
    VideoGenCapabilities,
    VideoGenProvider,
    VideoGenRegistry,
    VideoGenRequest,
    VideoGenRouter,
    VideoModelInfo,
    VideoProviderNotConfiguredError,
    VideoTaskHandle,
    VideoTaskStatus,
    compute_video_cache_key,
)
from backend.services.video_gen.providers.dreamina_cli import DreaminaCliVideoProvider
from backend.services.video_gen.providers.metaso import (
    MetasoVideoProvider,
    normalize_metaso_resolution,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeCustomProvider(VideoGenProvider):
    """Proves any future vendor (Kling/Veo/Runway/Sora) plugs in with zero core edits."""

    provider_id = "fake_kling"
    display_name = "Fake Kling"
    default_model = "kling-v2"
    priority = 10
    capabilities = VideoGenCapabilities(
        supports_text_to_video=True,
        supports_first_frame=True,
        supports_cost_estimate=True,
    )

    def __init__(self, *, configured: bool = True, est_credits: float = 25.0) -> None:
        self._configured = configured
        self._est_credits = est_credits
        self.submit_calls = 0
        self.poll_calls = 0

    def is_configured(self) -> bool:
        return self._configured

    def list_models(self) -> list[VideoModelInfo]:
        return [VideoModelInfo(model_id="kling-v2", provider_id=self.provider_id, display_name="Kling V2")]

    def estimate_cost(self, req: VideoGenRequest) -> VideoCostEstimate | None:
        del req
        return VideoCostEstimate(credits=self._est_credits)

    def submit(self, req: VideoGenRequest) -> VideoTaskHandle:
        self.submit_calls += 1
        return VideoTaskHandle(provider_id=self.provider_id, task_id=f"tk-{self.submit_calls}", model_id=req.model or self.default_model)

    def poll(self, handle: VideoTaskHandle) -> VideoTaskStatus:
        self.poll_calls += 1
        return VideoTaskStatus(
            provider_id=self.provider_id,
            task_id=handle.task_id,
            state="succeeded",
            download_url="https://example.invalid/fake.mp4",
        )

    def download(self, status: VideoTaskStatus, dest: Path) -> Path:
        del status
        dest.write_bytes(b"FAKE-MP4-BYTES")
        return dest


def test_global_registry_registers_multiple_providers_without_vendor_lockin() -> None:
    meta = {m["provider_id"]: m for m in GLOBAL_VIDEO_GEN_REGISTRY.list_metadata()}
    assert "metaso" in meta
    assert "dreamina_cli" in meta
    assert meta["metaso"]["default_model"] == "MiniMax-H3"
    assert meta["dreamina_cli"]["default_model"] == "seedance_2.0_fast"


def test_pluggable_third_party_provider_cache_and_budget_guardrails(tmp_path: Path) -> None:
    reg = VideoGenRegistry()
    kling = _FakeCustomProvider(configured=True, est_credits=30.0)
    reg.register(kling)
    router = VideoGenRouter(registry=reg, default_cache_dir=tmp_path / "cache")

    req = VideoGenRequest(prompt="Macro light beam across obsidian glass", duration_sec=5, ratio="16:9")

    # 1. Default policy blocks paid calls
    with pytest.raises(VideoBudgetExceededError):
        router.generate_cached(req, provider_id="auto")
    assert kling.submit_calls == 0

    # 2. Credit cap blocks calls exceeding max_credits_per_request AND fails closed on missing estimate
    with pytest.raises(VideoBudgetExceededError):
        router.generate_cached(
            req,
            provider_id="auto",
            budget=VideoGenBudgetPolicy(allow_paid_calls=True, max_credits_per_request=20.0),
        )
    kling_no_est = _FakeCustomProvider(configured=True, est_credits=0.0)
    kling_no_est.provider_id = "fake_no_est"
    kling_no_est.estimate_cost = lambda _req: None  # type: ignore[method-assign]
    reg.register(kling_no_est)
    with pytest.raises(VideoBudgetExceededError):
        router.generate_cached(
            req,
            provider_id="fake_no_est",
            budget=VideoGenBudgetPolicy(allow_paid_calls=True, max_credits_per_request=50.0),
        )
    assert kling.submit_calls == 0

    # 3. Opt-in within budget succeeds and writes cached artifact
    art1 = router.generate_cached(
        req,
        provider_id="auto",
        budget=VideoGenBudgetPolicy(allow_paid_calls=True, max_credits_per_request=50.0),
        poll_interval_sec=0.01,
    )
    assert art1.cached is False
    assert art1.provider_id == "fake_kling"
    assert art1.path.is_file() and art1.path.read_bytes() == b"FAKE-MP4-BYTES"
    assert kling.submit_calls == 1

    # 4. Identical request hits disk cache even when allow_paid_calls=False (zero extra spend!)
    art2 = router.generate_cached(
        req,
        provider_id="fake_kling",
        budget=VideoGenBudgetPolicy(allow_paid_calls=False),
    )
    assert art2.cached is True
    assert art2.path == art1.path
    assert kling.submit_calls == 1


def test_router_try_generate_broll_fails_safe_when_unconfigured() -> None:
    reg = VideoGenRegistry()
    reg.register(_FakeCustomProvider(configured=False))
    router = VideoGenRouter(registry=reg)
    with pytest.raises(VideoProviderNotConfiguredError):
        reg.resolve("auto")
    assert router.try_generate_broll("Some B-roll prompt") is None


def test_metaso_provider_resolution_normalization_and_signed_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert normalize_metaso_resolution("MiniMax-H3", "768p") == "768P"
    assert normalize_metaso_resolution("MiniMax-H3", "2k") == "2K"
    assert normalize_metaso_resolution("MiniMax-H3", "1080P") == "1080p"
    assert normalize_metaso_resolution("seedance-2.0", "768P") == "720p"
    assert normalize_metaso_resolution("seedance-2.0", "4K") == "4k"

    # Security: non-HTTPS base_url must be rejected before attaching Bearer key
    from backend.services.video_gen import VideoGenError
    http_provider = MetasoVideoProvider(api_key="sk-fake", base_url="http://metaso.test")
    with pytest.raises(VideoGenError, match="https://"):
        http_provider.list_models()

    provider = MetasoVideoProvider(api_key="sk-fake-metaso", base_url="https://metaso.test")
    assert provider.is_configured() is True

    calls: list[tuple[str, str, dict | None]] = []

    def _fake_request_json(method: str, path: str, *, body=None, extra_headers=None, timeout=60.0):
        del extra_headers, timeout
        calls.append((method, path, body))
        if path == "/api/minimax/v2/credits/balance":
            return {"balance": 100.0 if len(calls) <= 2 else 49.0}
        if path == "/api/minimax/v2/video_generation":
            assert body["resolution"] == "768P"
            assert body["generate_audio"] is False
            return {"task_id": "task-123"}
        if path == "/api/minimax/v2/query/video_generation/task-123":
            return {
                "task": {
                    "id": "task-123",
                    "status": "succeeded",
                    "content": {"url": "https://files.metaso.test/signed?sig=abc"},
                }
            }
        raise AssertionError(f"Unexpected path: {path}")

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return b"SIGNED-METASO-MP4"

    def _fake_urlopen(req, timeout=180.0):
        del timeout
        # Pre-signed URL download must NOT carry Authorization header
        assert "Authorization" not in req.headers
        assert req.full_url == "https://files.metaso.test/signed?sig=abc"
        return _FakeResp()

    monkeypatch.setattr(provider, "_request_json", _fake_request_json)
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    req = VideoGenRequest(
        prompt="Darkroom amber light beam",
        model="MiniMax-H3",
        duration_sec=5,
        ratio="16:9",
        resolution="768p",
        generate_audio=False,
        media_inputs=[MediaInputRef(kind="image", source="https://cdn.example/frame.png", role="first_frame")],
    )
    art = provider.generate(req, tmp_path / "out.mp4", poll_interval_sec=0.01)
    assert art.path.read_bytes() == b"SIGNED-METASO-MP4"
    assert art.credits_used == pytest.approx(51.0)
    assert compute_video_cache_key("metaso", "MiniMax-H3", req)


def test_dreamina_cli_provider_fails_cleanly_when_cli_or_canvas_missing() -> None:
    p = DreaminaCliVideoProvider(cli_path="/nonexistent/dreamina-canvas", canvas_id=None)
    assert p.is_configured() is False
    with pytest.raises(VideoProviderNotConfiguredError):
        p.submit(VideoGenRequest(prompt="Test clip"))


def test_all_six_declarative_genre_profiles_load_without_kernel_changes() -> None:
    reg = ProfileRegistry()
    ids = set(reg.list_ids())
    assert {"explainer", "documentary", "interview", "commentary", "gaming", "short_drama"}.issubset(ids)
    for pid in ("commentary", "gaming", "short_drama"):
        prof = reg.get(pid)
        assert prof.max_sfx_per_45s <= 5
        assert prof.face_first_sacred_enabled is True


def test_video_gen_package_portable_python_no_numpy_pil_cv2() -> None:
    prelude = """
import sys
from importlib.abc import MetaPathFinder

class _BlockNativeMediaDeps(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split('.')[0]
        if root in {'numpy', 'PIL', 'cv2'}:
            raise ModuleNotFoundError(f"No module named '{root}'")
        return None

sys.meta_path.insert(0, _BlockNativeMediaDeps())
"""
    script = """
import json
import backend.services.video_gen as vg
import backend.services.video_gen.providers
ids = sorted(m["provider_id"] for m in vg.GLOBAL_VIDEO_GEN_REGISTRY.list_metadata())
assert "metaso" in ids and "dreamina_cli" in ids
print(json.dumps({"ok": True, "providers": ids}))
"""
    env = {**os.environ, "PYTHONPATH": str(_REPO_ROOT)}
    proc = subprocess.run(
        [sys.executable, "-c", prelude + "\n" + script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Portable Python video_gen check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True
