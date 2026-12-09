"""Offline @font-face CSS builder & Chromium file:// sandbox allowlist for AutoMotion v8."""
from __future__ import annotations

import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[5]
FONTS_DIR = ROOT / "backend" / "assets" / "fonts"
MACOS_SYSTEM_FONTS_DIR = Path("/System/Library/Fonts")
MACOS_SUPPLEMENTAL_FONTS_DIR = Path("/System/Library/Fonts/Supplemental")


@dataclass(frozen=True)
class FontFaceBinding:
    family: str
    path: Path
    weight: str = "400"
    style: str = "normal"

    @property
    def file_uri(self) -> str:
        return self.path.resolve().as_uri()

    def to_css(self) -> str:
        return (
            f"@font-face {{ font-family: '{self.family}'; "
            f"src: url('{self.file_uri}'); "
            f"font-weight: {self.weight}; font-style: {self.style}; "
            f"font-display: block; }}"
        )


def _first_existing(candidates: Sequence[Path]) -> Path | None:
    for p in candidates:
        try:
            if p.is_file():
                return p.resolve()
        except OSError:
            continue
    return None


def discover_font_bindings() -> list[FontFaceBinding]:
    """Discover bundled & verified local supplemental font files deterministically."""
    bindings: list[FontFaceBinding] = []

    # 1. Bundled CJK Sans-Serif primary display/body font (NotoSansSC-Bold or variable NotoSansSC).
    noto_bold = _first_existing((
        FONTS_DIR / "NotoSansSC-Bold.ttf",
        FONTS_DIR / "NotoSansSC.ttf",
        FONTS_DIR / "NotoSansSC-Medium.ttf",
    ))
    if noto_bold is not None:
        weight_range = "700 900" if noto_bold.name == "NotoSansSC-Bold.ttf" else "100 900"
        bindings.append(FontFaceBinding(family="ACNoto", path=noto_bold, weight=weight_range))

    # 2. Editorial CJK Serif narrative voice (Songti SC).
    songti = _first_existing((
        MACOS_SUPPLEMENTAL_FONTS_DIR / "Songti.ttc",
        MACOS_SYSTEM_FONTS_DIR / "STHeiti Medium.ttc",
    ))
    if songti is not None and songti.name == "Songti.ttc":
        bindings.append(FontFaceBinding(family="ACEdSerif", path=songti, weight="400 900"))

    # 3. Industrial condensed tabular data font (DIN Condensed Bold -> bundled BarlowCondensed).
    din = _first_existing((
        MACOS_SUPPLEMENTAL_FONTS_DIR / "DIN Condensed Bold.ttf",
        FONTS_DIR / "BarlowCondensed-Black.ttf",
        FONTS_DIR / "Anton-Regular.ttf",
    ))
    if din is not None:
        bindings.append(FontFaceBinding(family="ACDin", path=din, weight="700 900"))

    # 4. Cartographic & editorial Latin Serif (Georgia Regular / Italic / Bold).
    georgia_reg = _first_existing((MACOS_SUPPLEMENTAL_FONTS_DIR / "Georgia.ttf",))
    if georgia_reg is not None:
        bindings.append(
            FontFaceBinding(family="ACGeorgia", path=georgia_reg, weight="400", style="normal")
        )
    georgia_it = _first_existing((
        MACOS_SUPPLEMENTAL_FONTS_DIR / "Georgia Italic.ttf",
        FONTS_DIR / "BarlowCondensed-BlackItalic.ttf",
    ))
    if georgia_it is not None and "Georgia" in georgia_it.name:
        bindings.append(
            FontFaceBinding(family="ACGeorgia", path=georgia_it, weight="400", style="italic")
        )
    georgia_bold = _first_existing((MACOS_SUPPLEMENTAL_FONTS_DIR / "Georgia Bold.ttf",))
    if georgia_bold is not None:
        bindings.append(
            FontFaceBinding(family="ACGeorgia", path=georgia_bold, weight="700", style="normal")
        )

    # 5. Monospace micro-label & tabular metric fallback.
    mono = _first_existing((
        MACOS_SYSTEM_FONTS_DIR / "SFNSMono.ttf",
        MACOS_SYSTEM_FONTS_DIR / "Menlo.ttc",
        MACOS_SUPPLEMENTAL_FONTS_DIR / "Courier New Bold.ttf",
    ))
    if mono is not None:
        bindings.append(FontFaceBinding(family="ACMono", path=mono, weight="400 700"))

    return bindings


def resolved_font_files(extra_paths: Sequence[Path] | None = None) -> list[Path]:
    """Return deduplicated resolved font file paths active on this machine."""
    seen: set[Path] = set()
    files: list[Path] = []
    for b in discover_font_bindings():
        rp = b.path.resolve()
        if rp not in seen:
            seen.add(rp)
            files.append(rp)
    for extra in extra_paths or ():
        try:
            rp = Path(extra).resolve()
            if rp.is_file() and rp not in seen:
                seen.add(rp)
                files.append(rp)
        except OSError:
            continue
    return files


def allowed_font_directories(extra_dirs: Sequence[Path] | None = None) -> list[Path]:
    """Return allowlisted local font directories for Chromium offline sandboxing."""
    candidates: list[Path] = [
        FONTS_DIR,
        MACOS_SUPPLEMENTAL_FONTS_DIR,
        MACOS_SYSTEM_FONTS_DIR,
    ]
    if extra_dirs:
        candidates.extend(Path(d) for d in extra_dirs)
    seen: set[Path] = set()
    dirs: list[Path] = []
    for d in candidates:
        try:
            if d.is_dir():
                rd = d.resolve()
                if rd not in seen:
                    seen.add(rd)
                    dirs.append(rd)
        except OSError:
            continue
    return dirs


def allowed_font_file_uris(extra_paths: Sequence[Path] | None = None) -> set[str]:
    """Return exact file:// URIs permitted inside the offline Playwright route allowlist."""
    return {p.as_uri() for p in resolved_font_files(extra_paths)}


def is_sandbox_uri_allowed(
    url: str,
    *,
    allowed_uris: set[str] | None = None,
    allowed_dirs: Sequence[Path] | None = None,
) -> bool:
    """Validate a Chromium request URL against strict offline data: and file:// font rules."""
    u = str(url or "").strip()
    if u == "about:blank":
        return True
    if u.startswith((
        "data:image/",
        "data:font/",
        "data:application/font",
        "data:application/x-font",
        "data:application/octet-stream;base64,",
    )):
        return True
    if not u.startswith("file://"):
        return False
    try:
        parsed = urllib.parse.urlsplit(u)
        if parsed.netloc not in ("", "localhost"):
            return False
        candidate = Path(urllib.parse.unquote(parsed.path)).resolve()
        uris = allowed_uris if allowed_uris is not None else allowed_font_file_uris()
        if candidate.as_uri() in uris:
            return True
        dirs = [Path(d).resolve() for d in (allowed_dirs or allowed_font_directories())]
        return candidate.is_file() and any(
            candidate.is_relative_to(ad) for ad in dirs
        )
    except (OSError, ValueError):
        return False


def resolve_typography_stacks(art_direction: Any | None = None) -> dict[str, str]:
    """Resolve register-switched CSS font-family stacks from optional ArtDirectionSpec."""
    art: dict[str, Any] = {}
    if art_direction is not None:
        if hasattr(art_direction, "model_dump"):
            art = art_direction.model_dump()
        elif isinstance(art_direction, dict):
            art = dict(art_direction)

    default_primary = "'ACEdSerif', 'Songti SC', 'ACNoto', 'PingFang SC', serif"
    default_sans = "'ACNoto', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif"
    default_data = "'ACDin', 'DIN Condensed', 'Barlow Condensed', 'ACMono', sans-serif"
    default_serif = "'ACGeorgia', 'Georgia', 'ACEdSerif', 'Songti SC', serif"
    default_mono = "'ACMono', 'SF Mono', 'Menlo', 'Consolas', 'ACNoto', monospace"

    raw_primary = str(art.get("primary_font_family") or "").strip()
    raw_data = str(art.get("data_font_family") or "").strip()
    raw_serif = str(art.get("serif_accent_family") or "").strip()

    if not raw_primary:
        primary_stack = default_primary
    elif "'" in raw_primary or "," in raw_primary:
        primary_stack = f"{raw_primary}, {default_sans}"
    elif "sans" in raw_primary.lower() or "noto" in raw_primary.lower():
        primary_stack = f"'{raw_primary}', {default_sans}"
    else:
        primary_stack = f"'{raw_primary}', {default_primary}"

    if not raw_data:
        data_stack = default_data
    elif "'" in raw_data or "," in raw_data:
        data_stack = f"{raw_data}, {default_data}"
    else:
        data_stack = f"'{raw_data}', {default_data}"

    if not raw_serif:
        serif_stack = default_serif
    elif "'" in raw_serif or "," in raw_serif:
        serif_stack = f"{raw_serif}, {default_serif}"
    else:
        serif_stack = f"'{raw_serif}', {default_serif}"

    return {
        "primary": primary_stack,
        "sans": default_sans,
        "data": data_stack,
        "serif": serif_stack,
        "mono": default_mono,
    }


def build_font_face_css(
    art_direction: Any | None = None,
    *,
    include_variables: bool = True,
) -> str:
    """Build offline @font-face declarations with file:// URIs & tabular-nums helpers."""
    bindings = discover_font_bindings()
    lines = [b.to_css() for b in bindings]
    if include_variables:
        stacks = resolve_typography_stacks(art_direction)
        lines.append(
            ":root {\n"
            f"  --ac-font-primary: {stacks['primary']};\n"
            f"  --ac-font-sans: {stacks['sans']};\n"
            f"  --ac-font-data: {stacks['data']};\n"
            f"  --ac-font-serif: {stacks['serif']};\n"
            f"  --ac-font-mono: {stacks['mono']};\n"
            "}"
        )
        lines.append(
            ".ac-tabular { font-variant-numeric: tabular-nums lining-nums; "
            'font-feature-settings: "tnum" 1, "lnum" 1; }'
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "FONTS_DIR",
    "MACOS_SUPPLEMENTAL_FONTS_DIR",
    "MACOS_SYSTEM_FONTS_DIR",
    "FontFaceBinding",
    "allowed_font_directories",
    "allowed_font_file_uris",
    "build_font_face_css",
    "discover_font_bindings",
    "is_sandbox_uri_allowed",
    "resolve_typography_stacks",
    "resolved_font_files",
]
