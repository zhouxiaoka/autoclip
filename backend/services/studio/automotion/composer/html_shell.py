"""Deterministic HTML/CSS/JS shell builder for AutoMotion v8 Code-as-IR documents."""
from __future__ import annotations

import json
from typing import Any

from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    SANDBOX_CSP,
    _load_sdk_js_bundle,
    _resolve_font_css_and_allowlist,
    _resolve_texture_data_uri,
)

def _build_html_document(
    *,
    tokens: dict[str, Any],
    texture_uri: str,
    font_css: str,
    sdk_js: str,
    duration_sec: float,
    extra_css: str,
    body_html: str,
    seek_js: str,
    lang_attr: str = "zh-CN",
) -> str:
    grammar = tokens["layout_grammar"]
    top_border_css = (
        f"border-top: 4px solid {tokens['accent']}; border-bottom: 1px solid {tokens['hairline_strong']};"
        if grammar in ("architectural_data_journalism", "high_tension_poster_callout")
        else f"border: 1px solid {tokens['hairline_strong']};"
    )
    return f"""<!DOCTYPE html>
<html lang="{lang_attr}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{SANDBOX_CSP}">
<style>
{font_css}
:root {{
  --ac-bg: {tokens['bg']};
  --ac-bg-rgba: {tokens['bg_rgba_94']};
  --ac-bg-sec: {tokens['bg_sec']};
  --ac-ink: {tokens['ink']};
  --ac-muted: {tokens['muted']};
  --ac-accent: {tokens['accent']};
  --ac-accent-text: {tokens['accent_text']};
  --ac-on-accent: {tokens['on_accent']};
  --ac-ocean-grid: {tokens['ocean_grid']};
  --ac-hairline: {tokens['hairline']};
  --ac-hairline-strong: {tokens['hairline_strong']};
  --ac-accent-tint: {tokens['accent_tint']};
  --ac-font-primary: {tokens['font_primary']};
  --ac-font-data: {tokens['font_data']};
  --ac-font-serif: {tokens['font_serif']};
}}
*, *::before, *::after {{
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  animation: none !important;
  transition: none !important;
}}
html, body {{
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  overflow: hidden;
  background: transparent;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}}
#ac-root {{
  position: relative;
  width: {CANVAS_W}px;
  height: {CANVAS_H}px;
  overflow: hidden;
}}
.ac-split-sheet {{
  position: fixed;
  left: 36px;
  top: 84px;
  width: 1008px;
  height: 970px;
  padding: 32px 40px 26px;
  background-color: {tokens['bg']};
  {top_border_css}
  color: var(--ac-ink);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
}}
.ac-texture-layer {{
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: url('{texture_uri}');
  background-repeat: repeat;
  opacity: 0.75;
}}
.ac-content-z {{
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  width: 100%;
  height: 100%;
  overflow: hidden;
}}
.ac-mast {{
  border-bottom: 2px solid var(--ac-ink);
  padding-bottom: 14px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  flex-shrink: 0;
}}
.ac-kicker {{
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: 0.12em;
  color: var(--ac-accent-text);
  margin-bottom: 14px;
  font-variant-numeric: tabular-nums;
}}
.ac-headline {{
  font-family: var(--ac-font-primary);
  font-size: 46px;
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.02em;
  color: var(--ac-ink);
}}
.ac-mast-stat {{
  text-align: right;
  flex-shrink: 0;
}}
.ac-mast-num {{
  font-family: var(--ac-font-data);
  font-size: 52px;
  font-weight: 700;
  line-height: 0.92;
  color: var(--ac-accent-text);
  font-variant-numeric: tabular-nums;
}}
.ac-mast-unit {{
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ac-muted);
  margin-top: 6px;
}}
.ac-footer {{
  border-top: 1.5px solid var(--ac-ink);
  padding-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-shrink: 0;
}}
.ac-footer-tag {{
  background: transparent;
  color: var(--ac-accent-text);
  border-top: 2px solid var(--ac-accent);
  border-bottom: 1px solid var(--ac-accent);
  font-family: var(--ac-font-data);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 4px 4px;
  white-space: nowrap;
  flex-shrink: 0;
}}
.ac-footer-thesis {{
  font-family: var(--ac-font-primary);
  font-size: 23px;
  font-weight: 800;
  line-height: 1.25;
  color: var(--ac-ink);
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}}
{extra_css}
</style>
</head>
<body>
<div id="ac-root">
{body_html}
</div>
<script>
{sdk_js}
ACRuntime.setDuration({duration_sec:.3f});
{seek_js}
window.__AC_SEEK__(0);
</script>
</body>
</html>"""
