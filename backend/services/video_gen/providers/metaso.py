"""Metaso video-generation adapter (MiniMax-H3, HappyWan, Seedance 2.0/2.5).

Pure stdlib HTTP client (zero numpy/PIL/cv2 imports). Implements the generic
``VideoGenProvider`` contract so upstream code never depends on Metaso directly.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import urllib.request
import uuid

from backend.services.video_gen.contracts import (
    VideoCostEstimate,
    VideoGenCapabilities,
    VideoGenError,
    VideoGenRequest,
    VideoModelInfo,
    VideoProviderNotConfiguredError,
    VideoTaskHandle,
    VideoTaskState,
    VideoTaskStatus,
)
from backend.services.video_gen.registry import VideoGenProvider, register_video_provider

_DEFAULT_BASE_URL = "https://metaso.cn"
_DEFAULT_ENV_FILE = Path.home() / ".config" / "autoclip" / "metaso.env"

_H3_RESOLUTION_MAP: dict[str, str] = {
    "480p": "480p",
    "512p": "512p",
    "720p": "768P",
    "768p": "768P",
    "1080p": "1080p",
    "2k": "2K",
}

_LOWER_RESOLUTION_MAP: dict[str, str] = {
    "480p": "480p",
    "720p": "720p",
    "768p": "720p",
    "1080p": "1080p",
    "4k": "4k",
}


def normalize_metaso_resolution(model_id: str, resolution: str) -> str:
    """Map normalized resolution strings to Metaso's model-specific casing rules."""
    key = str(resolution or "768p").strip().lower()
    if model_id == "MiniMax-H3":
        return _H3_RESOLUTION_MAP.get(key, "768P")
    return _LOWER_RESOLUTION_MAP.get(key, "720p")


def _load_metaso_env(env_file: Path | None = None) -> tuple[str, str]:
    api_key = (
        os.environ.get("METASO_API_KEY")
        or os.environ.get("H3_API_KEY")
        or os.environ.get("MINIMAX_H3_API_KEY")
        or ""
    ).strip()
    base_url = (os.environ.get("METASO_BASE_URL") or "").strip()

    candidate = env_file if env_file is not None else _DEFAULT_ENV_FILE
    if (not api_key or not base_url) and candidate.is_file():
        try:
            for raw_line in candidate.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip().removeprefix("export ").strip()
                v = v.strip().strip('"').strip("'")
                if not api_key and k in {"METASO_API_KEY", "H3_API_KEY", "MINIMAX_H3_API_KEY"} and v:
                    api_key = v
                elif not base_url and k == "METASO_BASE_URL" and v:
                    base_url = v
        except OSError:
            pass

    return api_key, (base_url or _DEFAULT_BASE_URL).rstrip("/")


def _validate_https_url(url: str, *, label: str = "URL") -> tuple[str, str]:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise VideoGenError(f"Metaso {label} must use https://")
    return parsed.scheme.lower(), parsed.netloc.lower()


class _SameOriginHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent HTTPS downgrades and block off-origin redirects that could leak Bearer keys."""

    def __init__(self, allowed_netloc: str) -> None:
        super().__init__()
        self._allowed_netloc = allowed_netloc.lower()

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        if parsed.scheme.lower() != "https" or parsed.netloc.lower() != self._allowed_netloc:
            raise VideoGenError("Blocked cross-origin or non-HTTPS redirect on credentialed Metaso request")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@register_video_provider
class MetasoVideoProvider(VideoGenProvider):
    """Pluggable adapter for Metaso's V2 video generation API (MiniMax-H3 / HappyWan / Seedance)."""

    provider_id = "metaso"
    display_name = "Metaso Video (MiniMax-H3 / Seedance)"
    default_model = "MiniMax-H3"
    priority = 20
    capabilities = VideoGenCapabilities(
        supports_text_to_video=True,
        supports_first_frame=True,
        supports_last_frame=True,
        supports_reference_images=True,
        supports_reference_video=True,
        supports_reference_audio=True,
        supports_audio_toggle=True,
        supports_cost_estimate=True,
        max_duration_sec=30,
    )

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        env_file: Path | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._explicit_base_url = base_url.rstrip("/") if base_url else None
        self._env_file = env_file

    def _credentials(self) -> tuple[str, str]:
        if self._explicit_api_key is not None:
            return self._explicit_api_key.strip(), self._explicit_base_url or _DEFAULT_BASE_URL
        key, url = _load_metaso_env(self._env_file)
        return key, self._explicit_base_url or url

    def is_configured(self) -> bool:
        key, _ = self._credentials()
        return bool(key)

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        key, base_url = self._credentials()
        if not key:
            raise VideoProviderNotConfiguredError("Metaso API key is not configured")
        _, allowed_netloc = _validate_https_url(base_url, label="base_url")
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "AutoClip-VideoGen/1.0",
        }
        if extra_headers:
            headers.update(extra_headers)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
        opener = urllib.request.build_opener(_SameOriginHttpsRedirectHandler(allowed_netloc))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def list_models(self) -> list[VideoModelInfo]:
        data = self._request_json("GET", "/api/minimax/v1/models", timeout=30.0)
        models: list[VideoModelInfo] = []
        for item in data.get("data", []):
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            models.append(
                VideoModelInfo(
                    model_id=mid,
                    provider_id=self.provider_id,
                    display_name=mid,
                    resolutions=("480p", "512p", "768P", "1080p", "2K") if mid == "MiniMax-H3" else ("480p", "720p", "1080p"),
                    min_duration_sec=4,
                    max_duration_sec=30 if mid in {"MiniMax-H3", "seedance-2.5"} else 15,
                )
            )
        return models

    def get_balance(self) -> float | None:
        data = self._request_json("GET", "/api/minimax/v2/credits/balance", timeout=30.0)
        bal = data.get("balance")
        return float(bal) if isinstance(bal, (int, float)) else None

    def _build_payload(self, req: VideoGenRequest) -> tuple[str, dict[str, Any]]:
        model_id = req.model or self.default_model
        content: list[dict[str, Any]] = [{"type": "text", "text": req.prompt}]
        for item in req.media_inputs:
            if item.kind == "image":
                content.append({"type": "image_url", "image_url": {"url": item.source}, "role": item.role})
            elif item.kind == "video":
                content.append({"type": "video_url", "video_url": {"url": item.source}, "role": item.role})
            elif item.kind == "audio":
                content.append({"type": "audio_url", "audio_url": {"url": item.source}, "role": item.role})

        payload: dict[str, Any] = {
            "model": model_id,
            "content": content,
            "resolution": normalize_metaso_resolution(model_id, req.resolution),
            "duration": int(req.duration_sec),
            "ratio": req.ratio,
            "aigc_watermark": False,
        }
        if model_id == "MiniMax-H3":
            payload["fast_mode"] = bool(req.fast_mode)
            payload["generate_audio"] = bool(req.generate_audio)
            if "context_ir_enabled" in req.extra_params:
                payload["context_ir_enabled"] = bool(req.extra_params["context_ir_enabled"])
        return model_id, payload

    def estimate_cost(self, req: VideoGenRequest) -> VideoCostEstimate | None:
        _, payload = self._build_payload(req)
        est_payload = {**payload, "taskType": "generation"}
        try:
            data = self._request_json("POST", "/api/minimax/v2/credits/estimate", body=est_payload, timeout=30.0)
        except Exception:  # noqa: BLE001 - estimate is optional pre-flight
            return None
        for key in ("credits", "estimated_credits", "cost", "total_credits"):
            val = data.get(key)
            if isinstance(val, (int, float)):
                return VideoCostEstimate(credits=float(val), raw=data)
        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        for key in ("credits", "estimated_credits", "cost", "total_credits"):
            val = nested.get(key)
            if isinstance(val, (int, float)):
                return VideoCostEstimate(credits=float(val), raw=data)
        return VideoCostEstimate(credits=None, raw=data)

    def submit(self, req: VideoGenRequest) -> VideoTaskHandle:
        model_id, payload = self._build_payload(req)
        idem = req.idempotency_key or str(uuid.uuid4())
        data = self._request_json(
            "POST",
            "/api/minimax/v2/video_generation",
            body=payload,
            extra_headers={"Idempotency-Key": idem},
            timeout=60.0,
        )
        task_id = str(data.get("task_id") or "").strip()
        if not task_id:
            raise VideoGenError(f"Metaso submit response missing task_id: {data}")
        return VideoTaskHandle(provider_id=self.provider_id, task_id=task_id, model_id=model_id, raw=data)

    def poll(self, handle: VideoTaskHandle) -> VideoTaskStatus:
        data = self._request_json(
            "GET",
            f"/api/minimax/v2/query/video_generation/{handle.task_id}",
            timeout=30.0,
        )
        task = data.get("task") if isinstance(data.get("task"), dict) else data
        raw_state = str(task.get("status") or "running").strip().lower()
        state_map: dict[str, VideoTaskState] = {
            "queued": "queued",
            "pending": "queued",
            "running": "running",
            "processing": "running",
            "succeeded": "succeeded",
            "completed": "succeeded",
            "failed": "failed",
            "canceled": "cancelled",
            "cancelled": "cancelled",
        }
        state: VideoTaskState = state_map.get(raw_state, "running")
        content = task.get("content") if isinstance(task.get("content"), dict) else {}
        download_url = str(content.get("url") or "").strip()
        err_msg = str(task.get("error_message") or task.get("error") or "").strip()
        return VideoTaskStatus(
            provider_id=self.provider_id,
            task_id=handle.task_id,
            state=state,
            download_url=download_url,
            error_message=err_msg,
            raw=data,
        )

    def download(self, status: VideoTaskStatus, dest: Path) -> Path:
        if not status.download_url:
            raise VideoGenError(f"Metaso task {status.task_id} succeeded without signed content.url")
        _validate_https_url(status.download_url, label="download_url")
        # Download directly from the pre-signed files.metaso.cn URL (do not attach Bearer header)
        req = urllib.request.Request(status.download_url, headers={"User-Agent": "AutoClip-VideoGen/1.0"})
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(req, timeout=180.0) as resp:
            dest_path.write_bytes(resp.read())
        return dest_path
