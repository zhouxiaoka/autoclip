"""Loader for the standalone ``assets/caption_renderer.js`` Style Clone renderer."""
from __future__ import annotations

from pathlib import Path

ASSET_PATH = Path(__file__).resolve().parent / 'assets' / 'caption_renderer.js'
CAPTION_JS = ASSET_PATH.read_text(encoding='utf-8')
