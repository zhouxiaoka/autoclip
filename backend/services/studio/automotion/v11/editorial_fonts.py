"""Offline OFL 1.1 Editorial Font Asset Loader for AutoMotion v11/v12.

Provides all 5 verified OFL 1.1 editorial font families with zero network access
and minimal bundle footprint (~232 KB incremental):
- Instrument Serif (regular woff2 in `assets/fonts/editorial/files/` + italic in `preview/`)
- Inter (variable woff2 in `assets/fonts/editorial/files/`)
- JetBrains Mono (variable woff2 in `assets/fonts/editorial/files/`, with `tabular-nums`)
- Noto Sans SC (variable TTF already bundled at `assets/fonts/NotoSansSC.ttf`)
- Noto Serif SC (woff2 slices already bundled at `assets/fonts/preview/faces.css`)

Strict portable-Python contract: pure stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

REQUIRED_EDITORIAL_FAMILIES: tuple[str, ...] = (
    "Instrument Serif",
    "Noto Serif SC",
    "Inter",
    "Noto Sans SC",
    "JetBrains Mono",
)

_FONT_URL_RE = re.compile(r"url\(([^)]+)\)")


def fonts_root() -> Path:
    """Return `backend/assets/fonts` directory."""
    return Path(__file__).resolve().parents[4] / "assets" / "fonts"


def editorial_fonts_dir() -> Path:
    """Return `backend/assets/fonts/editorial` directory."""
    return fonts_root() / "editorial"


def load_editorial_licenses() -> list[dict[str, Any]]:
    """Load `LICENSES.json` metadata for all 5 OFL 1.1 editorial font families."""
    lic_path = editorial_fonts_dir() / "LICENSES.json"
    if not lic_path.is_file():
        return []
    data = json.loads(lic_path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def list_editorial_font_paths() -> dict[str, list[Path]]:
    """Return resolved local font file paths grouped by canonical editorial family name."""
    root = fonts_root()
    ed_files = editorial_fonts_dir() / "files"
    preview_dir = root / "preview"

    instrument = [
        p for p in [
            ed_files / "instrument-serif-latin-400-normal.woff2",
        ]
        if p.is_file()
    ]
    inter = [
        p for p in [
            ed_files / "inter-latin-wght-normal.woff2",
            ed_files / "inter-latin-ext-wght-normal.woff2",
        ]
        if p.is_file()
    ]
    jetbrains = [
        p for p in [
            ed_files / "jetbrains-mono-latin-wght-normal.woff2",
            ed_files / "jetbrains-mono-latin-ext-wght-normal.woff2",
        ]
        if p.is_file()
    ]
    noto_sans = [p for p in [root / "NotoSansSC.ttf", root / "NotoSansSC-Medium.ttf"] if p.is_file()]

    noto_serif: list[Path] = []
    faces_css = preview_dir / "faces.css"
    if faces_css.is_file():
        css_text = faces_css.read_text(encoding="utf-8", errors="ignore")
        for block in css_text.split("@font-face"):
            if "'Noto Serif SC'" not in block and '"Noto Serif SC"' not in block:
                continue
            for m in _FONT_URL_RE.finditer(block):
                rel = m.group(1).strip().strip("'\"")
                cand = preview_dir / rel
                if cand.is_file() and cand not in noto_serif:
                    noto_serif.append(cand)

    return {
        "Instrument Serif": instrument,
        "Inter": inter,
        "JetBrains Mono": jetbrains,
        "Noto Sans SC": noto_sans,
        "Noto Serif SC": noto_serif,
    }


def _rewrite_preview_faces_for_families(preview_dir: Path, families: set[str]) -> str:
    """Extract `@font-face` blocks for `families` from `preview/faces.css` with absolute `file://` URLs."""
    faces_css = preview_dir / "faces.css"
    if not faces_css.is_file():
        return ""
    raw = faces_css.read_text(encoding="utf-8", errors="ignore")
    out_blocks: list[str] = []
    for chunk in raw.split("@font-face"):
        if "{" not in chunk or "}" not in chunk:
            continue
        body = chunk[: chunk.index("}") + 1]
        if not any(f"'{fam}'" in body or f'"{fam}"' in body for fam in families):
            continue

        def _repl(match: re.Match[str]) -> str:
            rel = match.group(1).strip().strip("'\"")
            if rel.startswith(("http://", "https://", "file://", "data:")):
                return match.group(0)
            abs_path = (preview_dir / rel).resolve()
            return f"url('{abs_path.as_uri()}')"

        rewritten = _FONT_URL_RE.sub(_repl, body)
        out_blocks.append("@font-face" + rewritten)
    return "\n".join(out_blocks)


def build_editorial_font_face_css() -> str:
    """Generate self-contained offline `@font-face` CSS for all 5 OFL 1.1 editorial families.

    Uses absolute `file://` URIs so headless Chromium resolves every font cleanly
    regardless of which temporary `work_dir` holds the rendered HTML overlay.
    """
    root = fonts_root()
    ed_files = editorial_fonts_dir() / "files"
    preview_dir = root / "preview"
    rules: list[str] = []

    # 1. Instrument Serif (Regular 400 from editorial/files + Italic 400 from preview/)
    inst_reg = ed_files / "instrument-serif-latin-400-normal.woff2"
    if inst_reg.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'Instrument Serif';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 400;\n"
            f"  font-display: block;\n"
            f"  src: url('{inst_reg.resolve().as_uri()}') format('woff2');\n"
            f"}}"
        )

    # 2. Inter (Variable 100..900)
    inter_latin = ed_files / "inter-latin-wght-normal.woff2"
    inter_ext = ed_files / "inter-latin-ext-wght-normal.woff2"
    if inter_ext.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'Inter';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 100 900;\n"
            f"  font-display: block;\n"
            f"  src: url('{inter_ext.resolve().as_uri()}') format('woff2-variations');\n"
            f"  unicode-range: U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+1E00-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0;\n"
            f"}}"
        )
    if inter_latin.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'Inter';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 100 900;\n"
            f"  font-display: block;\n"
            f"  src: url('{inter_latin.resolve().as_uri()}') format('woff2-variations');\n"
            f"  unicode-range: U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD;\n"
            f"}}"
        )

    # 3. JetBrains Mono (Variable 100..900, tabular figures)
    jb_latin = ed_files / "jetbrains-mono-latin-wght-normal.woff2"
    jb_ext = ed_files / "jetbrains-mono-latin-ext-wght-normal.woff2"
    if jb_ext.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'JetBrains Mono';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 100 900;\n"
            f"  font-display: block;\n"
            f"  src: url('{jb_ext.resolve().as_uri()}') format('woff2-variations');\n"
            f"  unicode-range: U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+1E00-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0;\n"
            f"}}"
        )
    if jb_latin.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'JetBrains Mono';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 100 900;\n"
            f"  font-display: block;\n"
            f"  src: url('{jb_latin.resolve().as_uri()}') format('woff2-variations');\n"
            f"  unicode-range: U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD;\n"
            f"}}"
        )

    # 4. Noto Sans SC (Variable TTF already bundled in backend/assets/fonts/NotoSansSC.ttf)
    noto_sans = root / "NotoSansSC.ttf"
    if noto_sans.is_file():
        rules.append(
            f"@font-face {{\n"
            f"  font-family: 'Noto Sans SC';\n"
            f"  font-style: normal;\n"
            f"  font-weight: 100 900;\n"
            f"  font-display: block;\n"
            f"  src: url('{noto_sans.resolve().as_uri()}') format('truetype');\n"
            f"}}"
        )

    # 5. Noto Serif SC + Instrument Serif italic (reused from bundled preview/faces.css)
    preview_css = _rewrite_preview_faces_for_families(preview_dir, {"Noto Serif SC", "Instrument Serif"})
    if preview_css:
        rules.append(preview_css)

    # Editorial typography tokens + guaranteed tabular-nums helper
    rules.append(
        ":root {\n"
        "  --font-editorial-serif: 'Instrument Serif', 'Noto Serif SC', Georgia, serif;\n"
        "  --font-editorial-sans: 'Inter', 'Noto Sans SC', -apple-system, sans-serif;\n"
        "  --font-editorial-mono: 'JetBrains Mono', 'Inter', monospace;\n"
        "}\n"
        ".tabular-nums {\n"
        "  font-family: var(--font-editorial-mono);\n"
        "  font-variant-numeric: tabular-nums;\n"
        "  font-feature-settings: 'tnum' 1;\n"
        "}"
    )
    return "\n".join(rules)
