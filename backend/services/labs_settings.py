"""Experimental Labs feature toggles. All default off.

Persisted atomically in ``<data_dir>/labs-settings.json``.
"""
from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, StrictBool

logger = logging.getLogger(__name__)
_unreadable_logged = False

_ENV_TRUE = frozenset({'1', 'true', 'yes', 'on'})
_ENV_FALSE = frozenset({'0', 'false', 'no', 'off'})


class LabsSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    automotion_enabled: StrictBool = False
    style_clone_enabled: StrictBool = False


def settings_path() -> Path:
    from backend.core.path_utils import get_data_directory
    return get_data_directory() / 'labs-settings.json'


def load_settings() -> LabsSettings:
    path = settings_path()
    if not path.exists():
        return LabsSettings()
    try:
        return LabsSettings.model_validate_json(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        _warn_unreadable()
        return LabsSettings()


def _warn_unreadable() -> None:
    global _unreadable_logged
    if _unreadable_logged:
        return
    _unreadable_logged = True
    logger.warning('labs-settings.json is unreadable; labs features stay off')


def save_settings(settings: LabsSettings) -> LabsSettings:
    settings = LabsSettings.model_validate(settings.model_dump())
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f'.{uuid.uuid4().hex}.tmp')
    try:
        temporary.write_text(settings.model_dump_json(), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return settings


def is_automotion_enabled() -> bool:
    """Return True if AutoMotion post-packaging is enabled via env override or LabsSettings."""
    raw = os.environ.get('AUTOCLIP_AUTOMOTION', '').strip().lower()
    if raw in _ENV_FALSE:
        return False
    if raw in _ENV_TRUE:
        return True
    return load_settings().automotion_enabled is True


def is_labs_ui_forced() -> bool:
    """Return True only when local QA/dev explicitly sets ``AUTOCLIP_LABS_UI=1``."""
    raw = os.environ.get('AUTOCLIP_LABS_UI', '').strip().lower()
    return raw in _ENV_TRUE
