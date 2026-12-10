"""Dreamina Canvas CLI video-generation adapter (pluggable local Labs provider).

Pure stdlib wrapper around the optional ``dreamina-canvas`` CLI. Never blocks
or raises on import when the CLI is absent; ``is_configured()`` returns False
cleanly so ``VideoGenRouter`` falls back to another provider or pure-local blocks.

Security & safety rules:
- Never writes ``creditConfirmationToken`` or signed download URLs to logs/files.
- Parses JSON from ``stdout.strip() or stderr.strip()`` because CLI error JSON
  may be emitted on stderr.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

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


def _find_dreamina_cli(explicit_path: str | None = None) -> str | None:
    if explicit_path:
        p = Path(explicit_path)
        return str(p) if p.is_file() else None
    env_bin = (os.environ.get("DREAMINA_CANVAS_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("dreamina-canvas")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "dreamina-canvas"
    return str(local_bin) if local_bin.is_file() else None


@register_video_provider
class DreaminaCliVideoProvider(VideoGenProvider):
    """Pluggable local adapter for ``dreamina-canvas`` CLI (Seedance 2.0 / 2.0 Fast)."""

    provider_id = "dreamina_cli"
    display_name = "Dreamina Canvas CLI (Local Labs)"
    default_model = "seedance_2.0_fast"
    priority = 40
    capabilities = VideoGenCapabilities(
        supports_text_to_video=True,
        supports_first_frame=True,
        supports_last_frame=True,
        supports_reference_images=True,
        supports_reference_video=False,
        supports_reference_audio=False,
        supports_audio_toggle=False,
        supports_cost_estimate=True,
        max_duration_sec=15,
    )

    def __init__(
        self,
        *,
        cli_path: str | None = None,
        profile: str = "default",
        canvas_id: str | None = None,
        credit_ceiling: int = 50,
    ) -> None:
        self._explicit_cli_path = cli_path
        self._profile = profile
        self._canvas_id = canvas_id or (os.environ.get("AUTOCLIP_DREAMINA_CANVAS_ID") or "").strip() or None
        self._credit_ceiling = max(1, int(credit_ceiling))

    def is_configured(self) -> bool:
        return bool(_find_dreamina_cli(self._explicit_cli_path) and self._canvas_id)

    def _run_cli(self, args: list[str], *, timeout: float = 60.0) -> dict[str, Any]:
        cli = _find_dreamina_cli(self._explicit_cli_path)
        if not cli:
            raise VideoProviderNotConfiguredError("dreamina-canvas CLI is not installed")
        cmd = [cli, "--profile", self._profile, "--non-interactive", "--format", "json", *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        raw = proc.stdout.strip() or proc.stderr.strip()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw[:300]}
        if proc.returncode != 0:
            err_msg = str(parsed.get("message") or parsed.get("error") or f"exit_code={proc.returncode}")
            raise VideoGenError(f"dreamina-canvas failed: {err_msg}")
        return parsed

    def list_models(self) -> list[VideoModelInfo]:
        return [
            VideoModelInfo(
                model_id="seedance_2.0_fast",
                provider_id=self.provider_id,
                display_name="Seedance 2.0 Fast",
                resolutions=("480p", "720p"),
                min_duration_sec=4,
                max_duration_sec=15,
            ),
            VideoModelInfo(
                model_id="seedance_2.0",
                provider_id=self.provider_id,
                display_name="Seedance 2.0",
                resolutions=("480p", "720p", "1080p"),
                min_duration_sec=4,
                max_duration_sec=15,
            ),
        ]

    def estimate_cost(self, req: VideoGenRequest) -> VideoCostEstimate | None:
        if not self._canvas_id:
            return None
        model_id = req.model or self.default_model
        try:
            data = self._run_cli(
                [
                    "node",
                    "quote",
                    "--canvas-id",
                    self._canvas_id,
                    "--type",
                    "video",
                    "--model",
                    model_id,
                    "--duration",
                    str(int(req.duration_sec)),
                    "--resolution",
                    str(req.resolution).lower(),
                ],
                timeout=30.0,
            )
        except Exception:  # noqa: BLE001 - quote is best-effort
            return None
        credits = data.get("credits") or data.get("estimatedCredits")
        return VideoCostEstimate(
            credits=float(credits) if isinstance(credits, (int, float)) else None,
            raw={"quoted": True},  # never retain confirmation tokens in telemetry/raw
        )

    def submit(self, req: VideoGenRequest) -> VideoTaskHandle:
        if not self._canvas_id:
            raise VideoProviderNotConfiguredError(
                "DreaminaCliVideoProvider requires an explicit experiment canvas_id"
            )
        model_id = req.model or self.default_model
        args = [
            "node",
            "create",
            "--canvas-id",
            self._canvas_id,
            "--type",
            "video",
            "--model",
            model_id,
            "--prompt",
            req.prompt,
            "--duration",
            str(int(req.duration_sec)),
            "--ratio",
            req.ratio,
            "--resolution",
            str(req.resolution).lower(),
            "--credit-ceiling",
            str(self._credit_ceiling),
        ]
        first_frames = [m.source for m in req.media_inputs if m.kind == "image" and m.role == "first_frame"]
        last_frames = [m.source for m in req.media_inputs if m.kind == "image" and m.role == "last_frame"]
        ref_images = [m.source for m in req.media_inputs if m.kind == "image" and m.role == "reference_image"]
        unsupported = [m for m in req.media_inputs if m.kind != "image"]
        if unsupported:
            raise VideoGenError(
                f"DreaminaCliVideoProvider does not support media input kinds: {[m.kind for m in unsupported]}"
            )
        if len(first_frames) > 1 or len(last_frames) > 1:
            raise VideoGenError("DreaminaCliVideoProvider accepts at most one first_frame and one last_frame")
        if (first_frames or last_frames) and ref_images:
            raise VideoGenError(
                "DreaminaCliVideoProvider cannot mix first_frame/last_frame with reference_image in one request"
            )
        if first_frames or last_frames:
            args += ["--mode", "first_last_frame"]
            if first_frames:
                args += ["--first-frame", first_frames[0]]
            if last_frames:
                args += ["--last-frame", last_frames[0]]
        elif ref_images:
            args += ["--mode", "multimodal_reference"]
            for ref in ref_images:
                args += ["--reference-image", ref]
        data = self._run_cli(args, timeout=60.0)
        node_id = str(data.get("nodeId") or data.get("node_id") or data.get("id") or "").strip()
        if not node_id:
            raise VideoGenError("dreamina-canvas create response missing nodeId")
        return VideoTaskHandle(provider_id=self.provider_id, task_id=node_id, model_id=model_id)

    def poll(self, handle: VideoTaskHandle) -> VideoTaskStatus:
        if not self._canvas_id:
            raise VideoProviderNotConfiguredError("DreaminaCliVideoProvider missing canvas_id")
        data = self._run_cli(
            ["node", "status", "--canvas-id", self._canvas_id, "--node-id", handle.task_id],
            timeout=30.0,
        )
        raw_state = str(data.get("status") or "running").strip().lower()
        state_map: dict[str, VideoTaskState] = {
            "queued": "queued",
            "pending": "queued",
            "running": "running",
            "processing": "running",
            "succeeded": "succeeded",
            "completed": "succeeded",
            "done": "succeeded",
            "failed": "failed",
            "cancelled": "cancelled",
        }
        return VideoTaskStatus(
            provider_id=self.provider_id,
            task_id=handle.task_id,
            state=state_map.get(raw_state, "running"),
            error_message=str(data.get("error") or ""),
        )

    def download(self, status: VideoTaskStatus, dest: Path) -> Path:
        if not self._canvas_id:
            raise VideoProviderNotConfiguredError("DreaminaCliVideoProvider missing canvas_id")
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        self._run_cli(
            [
                "node",
                "download",
                "--canvas-id",
                self._canvas_id,
                "--node-id",
                status.task_id,
                "--output",
                str(dest_path),
            ],
            timeout=120.0,
        )
        return dest_path
