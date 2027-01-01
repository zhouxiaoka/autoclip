"""Persistent user preference for AutoMotion progressive auto-enhancement.

Persisted atomically in ``<data_dir>/automotion-settings.json``.
Modes:
  - ``top1`` (default): after original clips finish rendering, silently enhance
    the top-1 best-fit talking-head clip in the background.
  - ``all``: serially queue all eligible clips (strict concurrency=1) after
    original clips are delivered.
  - ``off``: never auto-trigger; manual click remains available.
"""
from __future__ import annotations

import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

logger = logging.getLogger(__name__)
_lock = threading.RLock()

AutoMotionMode = Literal["top1", "all", "off"]
VALID_AUTO_MOTION_MODES = frozenset(("top1", "all", "off"))
DEFAULT_AUTO_MOTION_MODE: AutoMotionMode = "top1"


def normalize_auto_motion_mode(
    value: Any,
    *,
    default: AutoMotionMode = DEFAULT_AUTO_MOTION_MODE,
) -> AutoMotionMode:
    """Coerce any unknown/invalid value safely to `default` (`top1`)."""
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in VALID_AUTO_MOTION_MODES:
            return cleaned  # type: ignore[return-value]
    return default


class AutoMotionSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    auto_motion_mode: AutoMotionMode = DEFAULT_AUTO_MOTION_MODE

    @field_validator("auto_motion_mode", mode="before")
    @classmethod
    def _coerce_mode(cls, value: Any) -> AutoMotionMode:
        return normalize_auto_motion_mode(value)


def settings_path() -> Path:
    from backend.core.path_utils import get_data_directory

    return get_data_directory() / "automotion-settings.json"


def load_settings() -> AutoMotionSettings:
    with _lock:
        path = settings_path()
        if not path.exists():
            return AutoMotionSettings()
        try:
            return AutoMotionSettings.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("automotion-settings.json is unreadable; falling back to default top1")
            return AutoMotionSettings()


def save_settings(settings: AutoMotionSettings | dict[str, Any]) -> AutoMotionSettings:
    payload = settings.model_dump() if isinstance(settings, AutoMotionSettings) else dict(settings or {})
    validated = AutoMotionSettings.model_validate(payload)
    with _lock:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(validated.model_dump_json(indent=2), encoding="utf-8")
            from backend.services.output_branding import replace_file_with_retry

            replace_file_with_retry(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return validated


def effective_mode(project_override: Any = None) -> AutoMotionMode:
    """Resolve effective mode: explicit project override (coerced if invalid) else global setting."""
    if project_override is not None and str(project_override).strip() != "":
        return normalize_auto_motion_mode(project_override)
    return load_settings().auto_motion_mode
