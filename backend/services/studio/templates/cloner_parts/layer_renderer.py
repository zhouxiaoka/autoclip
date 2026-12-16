"""Loader for the standalone ``assets/layer_renderer.js`` Style Clone layer layout engine."""
from __future__ import annotations

from pathlib import Path

ASSET_PATH = Path(__file__).resolve().parent / 'assets' / 'layer_renderer.js'
LAYER_JS = ASSET_PATH.read_text(encoding='utf-8')
