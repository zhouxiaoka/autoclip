"""Auto-register all built-in pluggable video-generation provider adapters."""
from __future__ import annotations

from backend.services.video_gen.providers.dreamina_cli import DreaminaCliVideoProvider
from backend.services.video_gen.providers.metaso import MetasoVideoProvider

__all__ = [
    "DreaminaCliVideoProvider",
    "MetasoVideoProvider",
]
