"""Stage 5 — 3-Tier Deterministic & Viewer-Perspective VLM Quality Gate for AutoMotion v8.

Tier 1 (<50ms):  Static Constitutional AST/Token Gate + Dynamic RuleImmunizer Guards.
Tier 2 (<300ms): 4-Phase Real Headless Chromium DOM/SVG & Pixel WCAG Contrast Gate.
Tier 3 (<3s):    4-Frame Whole-Timeline Viewer-Perspective VLM Art Critic (with deterministic offline scorer).
"""
from __future__ import annotations

import atexit
import base64
import io
import logging
import math
import queue
import re
import subprocess
import tempfile
import threading
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CleanClipBundle,
    CognitiveCue,
    DiagnosticPatchSpec,
    FaceTrackSample,
    FootageProfile,
    RenderedCueArtifact,
    StageMode,
    ViolationItem,
)
from backend.services.studio.automotion.evolution.patch_compiler import (
    MAX_REPAIR_ROUNDS,
    RUBRIC_WEIGHTS,
    compile_diagnostic_patch,
    compute_weighted_rubric_score,
)
from backend.services.studio.automotion.evolution.rule_immunizer import RuleImmunizer
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

STAGE_W, STAGE_H = 1080, 1920
GOLDEN_SUBTITLE_Y_BOTTOM = 1500  # MarginV = 420 on 1080x1920 (68px bold subtitle band y = 1395..1505)
CAPTION_SAFE_CEILING_Y = 1372  # Hard ceiling (<= 1372px) above lifted 68px Golden-Band subtitles
VO_CAPTION_SAFE_CEILING_Y = 1372  # Synchronized <= 1372px ceiling for full_canvas_vo & canvas_corner_pip
DEFAULT_PIP_RECT_BR = (768, 1036, 256, 312)
DEFAULT_PIP_RECT_BL = (56, 1036, 256, 312)
SPLIT_TOP_RECT = (36, 84, 1008, 970)
SPLIT_SPEAKER_RECT = (36, 1084, 1008, 568)
TIER2_SEEK_PHASES: tuple[float, float, float, float] = (0.05, 0.35, 0.70, 0.92)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_BUNDLED_FONT_DIR = _REPO_ROOT / "backend" / "assets" / "fonts"
_BUNDLED_GEO_DIR = _REPO_ROOT / "backend" / "assets" / "geo"
_BUNDLED_SDK_DIR = _REPO_ROOT / "backend" / "assets" / "automotion_sdk"
_MACOS_SUPP_FONTS = Path("/System/Library/Fonts/Supplemental")
_MACOS_SYS_FONTS = Path("/System/Library/Fonts")

# ---------------------------------------------------------------------------
# Tier-1 Static Constitutional Patterns
# ---------------------------------------------------------------------------
_ALLOWED_XML_NAMESPACES = {
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xlink",
    "http://www.w3.org/1999/xhtml",
}
_HTTP_URL_RE = re.compile(r"https?://[^\s\"'<>)]+", re.IGNORECASE)
_PROTO_REL_URL_RE = re.compile(
    r"""(?:(?:src|href|xlink:href)\s*=\s*['"]//|url\(\s*['"]?//)""",
    re.IGNORECASE,
)
_CSS_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
_NONDET_JS_RE = re.compile(r"\b(?:Math\.random|Date\.now|performance\.now)\b")
_FETURBULENCE_RE = re.compile(r"<\s*feTurbulence\b", re.IGNORECASE)
_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\U0001F600-\U0001F64F\U0001F1E6-\U0001F1FF"
    r"\u2600-\u27BF\u231A-\u231B\u23E9-\u23FA\u2B50\u2B55]"
)
_BANNED_DARK_SLOP_RE = re.compile(
    r"(?:#11161f\b|rgb\(\s*17\s*,\s*22\s*,\s*31\s*\))",
    re.IGNORECASE,
)
_BANNED_CYAN_SLOP_RE = re.compile(
    r"(?:#38bdf8\b|rgb\(\s*56\s*,\s*189\s*,\s*248\s*\))",
    re.IGNORECASE,
)
_PIP_ZONE_RE = re.compile(
    r"""(?:class\s*=\s*['"][^'"]*\bpip-zone\b[^'"]*['"]|id\s*=\s*['"]pip-zone['"]|\.\bpip-zone\b)""",
    re.IGNORECASE,
)
_FAKE_DECORATIVE_LABEL_RE = re.compile(
    r"(?:\bFIG\.?\s*0?\d+\b|\bCLIPPING\b|\bSEQ\.\s*\d*|\bSEQ\s+0?\d+\b|^\s*QUOTE\s*$|\bQUOTE\s*(?://|·|\||:|\d))",
    re.IGNORECASE,
)
_POETIC_BANNED_PPT_CLUTTER_RE = re.compile(
    r"(?:(?<![\d.%])0[1-9](?![\d.%])|(?:^|\s)[1-9][.、)]\s*\S"
    r"|\b(?:STAGE|STEP|KEY\s+FINDING|KEY\s+TAKEAWAY|MECHANISM|BENCHMARK)\b"
    r"|核心机制|深层机制|机制拆解|对照基准|传导节点|核心跃迁|核心结论|认知转向|内在主体边界)",
    re.IGNORECASE,
)
_POETIC_ARCHETYPES: frozenset[str] = frozenset({"poetic_quote", "poetic_metaphor"})
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_ALPHA_OR_CJK_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")
_HEADING_CLASS_HINT_RE = re.compile(
    r"(?:headline|mast-h1|strap-ttl|ed-strap-ttl|hero-title|card-title|main-title|\bh1\b|\btitle\b)",
    re.IGNORECASE,
)


class _VisibleHTMLInspector(HTMLParser):
    """Fast `<2ms` single-pass HTML/SVG visible text & heading extractor for Tier-1 checks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._heading_depth = 0
        self._cur_heading_parts: list[str] = []
        self.headings: list[str] = []
        self.visible_texts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "defs", "title"}:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_id = f"{attr_map.get('class', '')} {attr_map.get('id', '')} {attr_map.get('data-role', '')}"
        is_heading = t in {"h1", "h2"} or bool(_HEADING_CLASS_HINT_RE.search(cls_id))
        if is_heading:
            self._heading_depth += 1
            if self._heading_depth == 1:
                self._cur_heading_parts = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "defs", "title"}:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._heading_depth > 0 and t in {"h1", "h2", "div", "header", "p", "text"}:
            txt = "".join(self._cur_heading_parts).strip()
            if txt and self._heading_depth == 1:
                self.headings.append(txt)
                self._cur_heading_parts = []
            if t in {"h1", "h2"} or txt:
                self._heading_depth = max(0, self._heading_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = data.strip()
        if cleaned:
            self.visible_texts.append(cleaned)
        if self._heading_depth > 0:
            self._cur_heading_parts.append(data)


def compute_cjk_ratio(text: str) -> float:
    """Compute CJK character ratio among alphabetic + CJK characters (ignoring numbers/punctuation)."""
    tokens = _ALPHA_OR_CJK_RE.findall(text or "")
    if not tokens:
        return 1.0
    cjk_count = len(_CJK_CHAR_RE.findall(text or ""))
    return round(cjk_count / float(len(tokens)), 4)


def run_tier1_constitutional_gate(
    html_code: str,
    *,
    language: str = "zh",
    rule_immunizer: RuleImmunizer | None = None,
    cue: CognitiveCue | None = None,
) -> list[ViolationItem]:
    """Tier 1 (<50ms): Static constitutional anti-slop, determinism, security & language lock checks."""
    violations: list[ViolationItem] = []
    src = html_code or ""

    # 1. External URLs & @import
    ext_urls = [u for u in _HTTP_URL_RE.findall(src) if u.rstrip("/\"'") not in _ALLOWED_XML_NAMESPACES]
    if ext_urls or _PROTO_REL_URL_RE.search(src) or _CSS_IMPORT_RE.search(src):
        sample = ext_urls[0] if ext_urls else ("@import" if _CSS_IMPORT_RE.search(src) else "//")
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_EXTERNAL_URL",
                selector="document",
                message=f"External network URL or @import forbidden in offline sandbox: {sample!r}",
                deterministic_hint="Remove all http://, https://, // URLs and @import rules; use embedded data: or local SDK font URIs.",
            )
        )

    # 2. Non-deterministic JS
    nd_match = _NONDET_JS_RE.search(src)
    if nd_match:
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_NONDETERMINISTIC_JS",
                selector="script",
                message=f"Non-deterministic JS API `{nd_match.group(0)}` violates pure `window.__AC_SEEK__(t)` contract",
                deterministic_hint="Replace Math.random / Date.now / performance.now with pure functions of seek timestamp `t`.",
            )
        )

    # 3. <feTurbulence> slow SVG filter ban
    if _FETURBULENCE_RE.search(src):
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_FETURBULENCE",
                selector="svg feTurbulence",
                message="SVG `<feTurbulence>` real-time noise filter banned (20x render slowdown)",
                deterministic_hint="Remove `<feTurbulence>` and use pre-baked `ac_texture` 128x128 PNG data-URI grain.",
            )
        )

    # 4. Unicode Emoji ban
    em_match = _EMOJI_RE.search(src)
    if em_match:
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_UNICODE_EMOJI",
                selector="body",
                message=f"Unicode Emoji `{em_match.group(0)}` banned by editorial visual journalism constitution",
                deterministic_hint="Strip all Unicode Emojis; use geometric hairline rules, typographic numerals, or clean vector marks.",
            )
        )

    # 5. Banned AI SaaS palette (#11161f + #38bdf8 or standalone cyan/dark slop tokens)
    has_dark_slop = bool(_BANNED_DARK_SLOP_RE.search(src))
    has_cyan_slop = bool(_BANNED_CYAN_SLOP_RE.search(src))
    if has_dark_slop or has_cyan_slop:
        detected = []
        if has_dark_slop:
            detected.append("#11161F")
        if has_cyan_slop:
            detected.append("#38BDF8")
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_BANNED_SAAS_PALETTE",
                selector=":root, body",
                message=f"Banned default AI SaaS dashboard color token(s) detected: {', '.join(detected)}",
                deterministic_hint="Replace #11161F / #38BDF8 with bespoke OKLCH `ArtDirectionSpec` surface_bg_hex and accent_hex.",
            )
        )

    # 6. .pip-zone placeholder box ban
    if _PIP_ZONE_RE.search(src):
        violations.append(
            ViolationItem(
                tier="tier1_ast",
                code="TIER1_PIP_PLACEHOLDER",
                selector=".pip-zone",
                message="Banned `.pip-zone` placeholder box found in HTML/CSS",
                deterministic_hint="Delete `.pip-zone` placeholder; `split_stage` lower 16:9 speaker window is composited natively by Stage 4.",
            )
        )

    # Parse visible text & headings for fake decorative labels and language lock
    parser = _VisibleHTMLInspector()
    try:
        parser.feed(src)
    except Exception:  # noqa: BLE001
        pass

    # 7. Fake decorative labels (`FIG. 01`, `CLIPPING`, `SEQ.`, `QUOTE`)
    for txt in parser.visible_texts:
        fk = _FAKE_DECORATIVE_LABEL_RE.search(txt)
        if fk:
            violations.append(
                ViolationItem(
                    tier="tier1_ast",
                    code="TIER1_FAKE_DECORATIVE_LABEL",
                    selector="body",
                    message=f"Fake pseudo-technical decorative label `{fk.group(0).strip()}` banned",
                    deterministic_hint="Remove meaningless `FIG. 01`, `CLIPPING`, `SEQ.`, `QUOTE` filler tags; use real domain metadata or omit.",
                )
            )
            break

    # 7b. Literary Cinema Anti-PPT Clutter Ban (`poetic_quote` & `poetic_metaphor`)
    if cue is not None and getattr(cue, "archetype", "") in _POETIC_ARCHETYPES:
        for txt in parser.visible_texts:
            pm = _POETIC_BANNED_PPT_CLUTTER_RE.search(txt)
            if pm:
                violations.append(
                    ViolationItem(
                        tier="tier1_ast",
                        code="TIER1_POETIC_PPT_CLUTTER",
                        selector="body",
                        message=(
                            f"Banned PPT/consulting marker `{pm.group(0).strip()}` inside literary `{cue.archetype}` "
                            f"cue ({txt[:36]!r})"
                        ),
                        deterministic_hint=(
                            "Remove all numbered badges (01/02/03), uppercase kickers (STAGE/KEY FINDING), "
                            "and consulting jargon (核心机制/对照基准/传导节点); render only verbatim spoken poetry."
                        ),
                    )
                )
                break

    # 8. Spoken-language mismatch (ZH clips must have >= 55% CJK in primary visible headings)
    if str(language or "").lower().startswith("zh"):
        candidate_headings = [h for h in parser.headings if _ALPHA_OR_CJK_RE.search(h)]
        if not candidate_headings:
            # Fallback: inspect first visible text chunk with >= 4 letters/ideographs
            candidate_headings = [
                t for t in parser.visible_texts if len(_ALPHA_OR_CJK_RE.findall(t)) >= 4
            ][:1]
        if candidate_headings:
            primary_h = candidate_headings[0]
            cjk_ratio = compute_cjk_ratio(primary_h)
            if cjk_ratio < 0.55:
                violations.append(
                    ViolationItem(
                        tier="tier1_ast",
                        code="TIER1_LANGUAGE_MISMATCH",
                        selector="h1, .headline",
                        message=(
                            f"Chinese clip primary heading {primary_h[:40]!r} has CJK ratio "
                            f"{cjk_ratio * 100:.1f}% (< 55.0% required)"
                        ),
                        deterministic_hint="Rewrite primary headline in concise idiomatic Chinese (>= 55% CJK characters).",
                        metrics={"cjk_ratio": cjk_ratio, "min_cjk_ratio": 0.55},
                    )
                )

    # 9. Dynamically promoted rules from RuleImmunizer
    if rule_immunizer is not None:
        for rule in rule_immunizer.get_active_rules(tier="tier1_ast"):
            kind = rule["check_kind"]
            payload = rule["check_payload"]
            matched = False
            if kind == "regex_ban" and payload.get("regex"):
                try:
                    matched = bool(re.search(str(payload["regex"]), src, flags=re.IGNORECASE))
                except re.error:
                    matched = False
            elif kind in {"literal_ban", "css_token_ban"} and payload.get("banned_token"):
                matched = str(payload["banned_token"]).lower() in src.lower()

            if matched:
                violations.append(
                    ViolationItem(
                        tier="tier1_ast",
                        code=f"IMMUNIZED_{rule['violation_code'].upper()}",
                        selector=str(payload.get("selector") or "document"),
                        message=(
                            f"Blocked by 3-strikes auto-immunized rule `{rule['rule_id']}` "
                            f"({rule['hit_count']} historical hits)"
                        ),
                        deterministic_hint=rule["deterministic_hint"],
                        metrics={"hit_count": float(rule["hit_count"])},
                    )
                )

    return violations


# ---------------------------------------------------------------------------
# Pooled Offline Headless Chromium Manager (<300ms Tier-2 execution)
# ---------------------------------------------------------------------------
class _ChromiumGatePool:
    """Dedicated worker-thread headless Chromium pool (<150ms Tier-2, zero main-thread asyncio loop leaks)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._task_q: queue.Queue[tuple[Callable[[Any], Any] | None, queue.Queue[tuple[bool, Any]]]] | None = None
        self._worker: threading.Thread | None = None

    def _ensure_worker(self) -> queue.Queue[tuple[Callable[[Any], Any] | None, queue.Queue[tuple[bool, Any]]]]:
        with self._lock:
            if self._worker is not None and self._worker.is_alive() and self._task_q is not None:
                return self._task_q
            q: queue.Queue[tuple[Callable[[Any], Any] | None, queue.Queue[tuple[bool, Any]]]] = queue.Queue()
            self._task_q = q
            t = threading.Thread(target=self._worker_loop, args=(q,), name="ac-v8-gate-chromium", daemon=True)
            t.start()
            self._worker = t
            return q

    @staticmethod
    def _worker_loop(
        q: queue.Queue[tuple[Callable[[Any], Any] | None, queue.Queue[tuple[bool, Any]]]],
    ) -> None:
        pw: Any = None
        browser: Any = None
        try:
            while True:
                fn, reply_q = q.get()
                if fn is None:
                    reply_q.put((True, None))
                    break
                try:
                    if browser is not None:
                        try:
                            if not browser.is_connected():
                                browser = None
                        except Exception:  # noqa: BLE001
                            browser = None
                    if browser is None:
                        from playwright.sync_api import sync_playwright

                        if pw is None:
                            pw = sync_playwright().start()
                        try:
                            browser = pw.chromium.launch(headless=True)
                        except Exception:  # noqa: BLE001
                            browser = pw.chromium.launch(headless=True, channel="chrome")
                    res = fn(browser)
                    reply_q.put((True, res))
                except Exception as exc:  # noqa: BLE001
                    reply_q.put((False, exc))
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
            if pw is not None:
                try:
                    pw.stop()
                except Exception:  # noqa: BLE001
                    pass

    def run_in_browser(self, fn: Callable[[Any], Any]) -> Any:
        q = self._ensure_worker()
        reply_q: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
        q.put((fn, reply_q))
        ok, payload = reply_q.get(timeout=90.0)
        if not ok:
            raise payload
        return payload

    def close(self) -> None:
        with self._lock:
            q = self._task_q
            worker = self._worker
            self._task_q = None
            self._worker = None
        if q is not None and worker is not None and worker.is_alive():
            reply_q: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
            q.put((None, reply_q))
            try:
                reply_q.get(timeout=5.0)
            except Exception:  # noqa: BLE001
                pass


_BROWSER_POOL = _ChromiumGatePool()
atexit.register(_BROWSER_POOL.close)


def _is_local_uri_allowed(url: str, extra_dirs: list[Path] | None = None) -> bool:
    u = str(url or "").strip()
    if u == "about:blank":
        return True
    if u.startswith(("data:image/", "data:font/", "data:application/font", "data:application/octet-stream")):
        return True
    if u.startswith("file://"):
        try:
            parsed = urllib.parse.urlsplit(u)
            if parsed.netloc not in ("", "localhost"):
                return False
            p = Path(urllib.parse.unquote(parsed.path)).resolve()
            allowed_roots = [
                _BUNDLED_FONT_DIR.resolve(),
                _BUNDLED_GEO_DIR.resolve(),
                _BUNDLED_SDK_DIR.resolve(),
                _MACOS_SUPP_FONTS.resolve() if _MACOS_SUPP_FONTS.exists() else _BUNDLED_FONT_DIR.resolve(),
                _MACOS_SYS_FONTS.resolve() if _MACOS_SYS_FONTS.exists() else _BUNDLED_FONT_DIR.resolve(),
            ]
            for ed in extra_dirs or []:
                allowed_roots.append(ed.resolve())
            return p.is_file() and any(
                p == root or root in p.parents for root in allowed_roots
            )
        except Exception:  # noqa: BLE001
            return False
    return False


# ---------------------------------------------------------------------------
# WCAG Contrast & Coordinate Mapping Helpers
# ---------------------------------------------------------------------------
def _srgb_rel_luminance(rgb: tuple[float, float, float]) -> float:
    channels: list[float] = []
    for val in rgb[:3]:
        x = max(0.0, min(1.0, float(val) / 255.0))
        channels.append(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def wcag_contrast_ratio(
    fg_rgb: tuple[float, float, float],
    bg_rgb: tuple[float, float, float],
) -> float:
    l1 = _srgb_rel_luminance(fg_rgb)
    l2 = _srgb_rel_luminance(bg_rgb)
    return round((max(l1, l2) + 0.05) / (min(l1, l2) + 0.05), 2)


def _hex_to_rgb_tuple(hex_color: str, default: tuple[int, int, int] = (23, 21, 19)) -> tuple[int, int, int]:
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) < 6:
        return default
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return default


def map_face_sample_to_1080x1920(
    sample: FaceTrackSample,
    footage_profile: FootageProfile | None,
) -> tuple[float, float, float, float]:
    """Map `FaceTrackSample.bbox` (normalized `[0..1]` or pixel coords) to `1080x1920` portrait space."""
    bx, by, bw, bh = (
        float(sample.bbox[0]),
        float(sample.bbox[1]),
        float(sample.bbox[2]),
        float(sample.bbox[3]),
    )
    # Direct pixel coordinates supplied
    if max(abs(bx), abs(by), abs(bw), abs(bh)) > 2.0:
        return (bx, by, bw, bh)

    src_w = float(footage_profile.width) if footage_profile and footage_profile.width > 0 else 1920.0
    src_h = float(footage_profile.height) if footage_profile and footage_profile.height > 0 else 1080.0
    scaled_w = STAGE_H * (src_w / max(1.0, src_h))
    if scaled_w <= STAGE_W + 1.0:
        scale_x = STAGE_W / max(1.0, src_w)
        return (bx * src_w * scale_x, by * STAGE_H, bw * src_w * scale_x, bh * STAGE_H)

    face_cx_px = (bx + bw * 0.5) * scaled_w
    crop_x0 = max(0.0, min(scaled_w - STAGE_W, face_cx_px - STAGE_W * 0.5))
    fx = max(0.0, bx * scaled_w - crop_x0)
    fw = min(STAGE_W - fx, bw * scaled_w)
    fy = max(0.0, float(sample.crown_y) * STAGE_H)
    fh = max(32.0, (float(sample.chin_y) - float(sample.crown_y)) * STAGE_H)
    return (fx, fy, fw, fh)


def rect_iou(
    rect_a: tuple[float, float, float, float],
    rect_b: tuple[float, float, float, float],
) -> tuple[float, float]:
    """Compute `(IoU, intersection_area_px)` between two `(x, y, w, h)` rectangles."""
    ax0, ay0, aw, ah = rect_a
    bx0, by0, bw, bh = rect_b
    ax1, ay1 = ax0 + max(0.0, aw), ay0 + max(0.0, ah)
    bx1, by1 = bx0 + max(0.0, bw), by0 + max(0.0, bh)
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0, 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    union = max(1.0, aw * ah + bw * bh - inter)
    return round(inter / union, 5), round(inter, 1)


_TIER2_DOM_PROBE_JS = """(args) => {
  const cw = args.cw;
  const ch = args.ch;
  const tol = 2.5;

  const parseColor = (s) => {
    const m = String(s || '').match(/rgba?\\((\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?)(?:,\\s*([\\d.]+))?\\)/i);
    if (!m) return null;
    return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1.0 : Number(m[4])];
  };

  const cssSelector = (el) => {
    if (!el || !el.tagName) return 'unknown';
    const tag = el.tagName.toLowerCase();
    if (el.id) return '#' + el.id;
    const cls = (typeof el.className === 'string' ? el.className : (el.getAttribute('class') || '')).trim();
    if (cls) return tag + '.' + cls.split(/\\s+/).slice(0, 2).join('.');
    return tag;
  };

  const effectiveOpacity = (el) => {
    let cur = el;
    let op = 1.0;
    while (cur && cur.nodeType === 1) {
      const st = getComputedStyle(cur);
      if (st.display === 'none' || st.visibility === 'hidden') return 0.0;
      op *= parseFloat(st.opacity || '1');
      if (op <= 0.03) return 0.0;
      cur = cur.parentElement;
    }
    return op;
  };

  const clippingBounds = (el) => {
    let bx0 = 0, by0 = 0, bx1 = cw, by1 = ch;
    const svgOwner = el.closest('svg');
    if (svgOwner) {
      const sr = svgOwner.getBoundingClientRect();
      if (sr.width > 8 && sr.height > 8) {
        bx0 = Math.max(bx0, sr.left);
        by0 = Math.max(by0, sr.top);
        bx1 = Math.min(bx1, sr.right);
        by1 = Math.min(by1, sr.bottom);
      }
    }
    let cur = el.parentElement;
    while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement) {
      const tag = cur.tagName.toLowerCase();
      if (tag !== 'svg') {
        const st = getComputedStyle(cur);
        const hasPadOrBorder = (parseFloat(st.paddingTop || '0') + parseFloat(st.paddingLeft || '0') + parseFloat(st.borderTopWidth || '0')) > 0.5;
        const clips = hasPadOrBorder && /(hidden|clip)/.test(st.overflow + ' ' + st.overflowX + ' ' + st.overflowY);
        if (clips) {
          const cr = cur.getBoundingClientRect();
          if (cr.width > 8 && cr.height > 8) {
            bx0 = Math.max(bx0, cr.left);
            by0 = Math.max(by0, cr.top);
            bx1 = Math.min(bx1, cr.right);
            by1 = Math.min(by1, cr.bottom);
          }
        }
      }
      cur = cur.parentElement;
    }
    return [bx0, by0, bx1, by1];
  };

  // 1. SVG viewBox aspect ratio checks
  const svgAspectIssues = [];
  for (const svg of document.querySelectorAll('svg')) {
    if (effectiveOpacity(svg) < 0.1) continue;
    const r = svg.getBoundingClientRect();
    if (r.width < 40 || r.height < 40) continue;
    const vb = (svg.getAttribute('viewBox') || '').trim().split(/[\\s,]+/).map(Number);
    if (vb.length === 4 && vb[2] > 0 && vb[3] > 0) {
      const vbAsp = vb[2] / vb[3];
      const cssAsp = r.width / r.height;
      const diff = Math.abs(vbAsp - cssAsp);
      if (diff > 0.025) {
        svgAspectIssues.push({
          selector: cssSelector(svg),
          vb_aspect: vbAsp,
          css_aspect: cssAsp,
          aspect_diff: diff,
          css_width: r.width,
          css_height: r.height
        });
      }
    }
  }

  // 2. Collect visible text items & check clipping
  const textItems = [];
  const clippingIssues = [];
  let fgMinX = cw, fgMinY = ch, fgMaxX = 0, fgMaxY = 0;
  let hasFg = false;

  const recordFg = (r) => {
    if (r.width >= cw * 0.96 && r.height >= ch * 0.96) return;
    if (r.width < 2 || r.height < 2) return;
    hasFg = true;
    fgMinX = Math.min(fgMinX, r.left);
    fgMinY = Math.min(fgMinY, r.top);
    fgMaxX = Math.max(fgMaxX, r.right);
    fgMaxY = Math.max(fgMaxY, r.bottom);
  };

  // Foreground container cards/callouts/straps for overlay bounding box
  for (const el of document.querySelectorAll('body *')) {
    const op = effectiveOpacity(el);
    if (op < 0.15) continue;
    const cls = String(el.getAttribute('class') || '');
    if (/\\bgrain\\b|\\bscrim\\b|\\bbackdrop\\b|\\bvignette\\b|\\bwash\\b/i.test(cls)) continue;
    const st = getComputedStyle(el);
    const bg = parseColor(st.backgroundColor);
    const r = el.getBoundingClientRect();
    if (bg && bg[3] > 0.12 && !(r.width >= cw * 0.97 && r.height >= ch * 0.97)) {
      recordFg(r);
    }
  }

  // Walk visible DOM text nodes using Range.getClientRects()
  const blockGroupOf = (el) => {
    let cur = el;
    while (cur && cur !== document.body) {
      const tag = cur.tagName ? cur.tagName.toLowerCase() : '';
      if (tag === 'text') return cur;
      const disp = getComputedStyle(cur).display;
      if (disp !== 'inline') return cur;
      cur = cur.parentElement;
    }
    return el;
  };

  const groupIdxMap = new Map();
  let nextGroupId = 1;
  const getGroupId = (el) => {
    const g = blockGroupOf(el);
    if (!groupIdxMap.has(g)) groupIdxMap.set(g, nextGroupId++);
    return groupIdxMap.get(g);
  };

  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const txt = (node.nodeValue || '').trim();
    if (!txt) continue;
    const el = node.parentElement;
    if (!el) continue;
    const tag = el.tagName.toLowerCase();
    if (tag === 'script' || tag === 'style' || tag === 'title' || el.closest('defs')) continue;
    const op = effectiveOpacity(el);
    if (op < 0.25) continue;

    const isSvgText = Boolean(el.closest('svg'));
    let rects = [];
    if (isSvgText) {
      const target = tag === 'tspan' && el.parentElement && el.parentElement.children.length === 1 ? el.parentElement : el;
      const br = target.getBoundingClientRect();
      if (br.width > 1 && br.height > 1) rects = [br];
    } else {
      const rng = document.createRange();
      rng.selectNodeContents(node);
      rects = Array.from(rng.getClientRects()).filter(r => r.width > 1 && r.height > 1);
    }
    if (!rects.length) continue;

    const st = getComputedStyle(el);
    const fs = parseFloat(st.fontSize || '0');
    const fgColor = parseColor(isSvgText ? (st.fill && st.fill !== 'none' ? st.fill : st.color) : st.color);
    const strokeColor = (st.stroke && st.stroke !== 'none') ? parseColor(st.stroke) : null;
    const paintOrder = String(st.paintOrder || '').trim().toLowerCase();
    const strokeWidth = parseFloat(st.strokeWidth || '0') || 0;
    const hasHalo = paintOrder.startsWith('stroke') && Boolean(strokeColor) && strokeWidth >= 5.0;
    const tsRaw = String(st.textShadow || '');
    const tsColor = (tsRaw && tsRaw !== 'none') ? parseColor(tsRaw) : null;
    const hasTextShadow = Boolean(tsColor && tsColor[3] >= 0.45);

    const clsAll = (String(el.id || '') + ' ' + String(el.getAttribute('class') || '') + ' ' + String(el.getAttribute('data-role') || '') + ' ' + (el.parentElement ? String(el.parentElement.getAttribute('class') || '') : '')).toLowerCase();
    const isHeadline = tag === 'h1' || (el.parentElement && el.parentElement.tagName.toLowerCase() === 'h1') || /(headline|mast-h1|strap-ttl|hero-title|main-title)/.test(clsAll);

    const [bx0, by0, bx1, by1] = clippingBounds(el);
    const gid = getGroupId(el);
    const sel = cssSelector(isSvgText && tag === 'tspan' && el.parentElement ? el.parentElement : el);

    for (const r of rects) {
      recordFg(r);
      if (r.left < bx0 - tol || r.right > bx1 + tol || r.top < by0 - tol || r.bottom > by1 + tol) {
        const dx = r.right > bx1 + tol ? (r.right - bx1) : (r.left < bx0 - tol ? (r.left - bx0) : 0);
        const dy = r.bottom > by1 + tol ? (r.bottom - by1) : (r.top < by0 - tol ? (r.top - by0) : 0);
        clippingIssues.push({
          selector: sel,
          text: txt.slice(0, 32),
          overflow_dx: Number(dx.toFixed(1)),
          overflow_dy: Number(dy.toFixed(1))
        });
      }
      textItems.push({
        selector: sel,
        text: txt.slice(0, 36),
        x: r.left,
        y: r.top,
        w: r.width,
        h: r.height,
        x1: r.right,
        y1: r.bottom,
        opacity: op,
        font_size: fs,
        is_headline: isHeadline,
        is_svg: isSvgText,
        has_halo: hasHalo,
        has_text_shadow: hasTextShadow,
        shadow_rgb: tsColor ? tsColor.slice(0, 3) : null,
        stroke_width: strokeWidth,
        stroke_rgb: strokeColor ? strokeColor.slice(0, 3) : null,
        fg_rgb: fgColor ? fgColor.slice(0, 3) : null,
        group_id: gid
      });
    }
  }

  // Key SVG shapes clipping & spatial occupancy check (circles, markers, rects, unclipped lines/paths)
  const keyShapeItems = [];
  for (const shp of document.querySelectorAll('svg circle, svg rect, svg polygon, svg line, svg polyline, svg path')) {
    if (shp.closest('defs') || shp.closest('clipPath') || shp.closest('pattern')) continue;
    if (effectiveOpacity(shp) < 0.25) continue;
    const r = shp.getBoundingClientRect();
    if (r.width < 3 && r.height < 3) continue;
    const svgRoot = shp.closest('svg');
    const sr = svgRoot ? svgRoot.getBoundingClientRect() : {left: 0, top: 0, right: cw, bottom: ch, width: cw, height: ch};
    // Skip full-bleed background ocean/land fill shapes or clipped coastline polygons
    if (r.width >= sr.width * 0.85 && r.height >= sr.height * 0.85) continue;
    if (r.width >= cw * 0.88 && r.height >= ch * 0.88) continue;
    if (shp.closest('[clip-path]') || shp.getAttribute('clip-path')) continue;
    const tagL = shp.tagName.toLowerCase();
    recordFg(r);
    keyShapeItems.push({
      selector: cssSelector(shp),
      x: Number(r.left.toFixed(1)),
      y: Number(r.top.toFixed(1)),
      w: Number(r.width.toFixed(1)),
      h: Number(r.height.toFixed(1)),
      x1: Number(r.right.toFixed(1)),
      y1: Number(r.bottom.toFixed(1))
    });
    if ((tagL === 'circle' || tagL === 'rect' || tagL === 'polygon') && r.width >= 3 && r.height >= 3) {
      if (r.left < -tol - 2 || r.right > cw + tol + 2 || r.top < -tol - 2 || r.bottom > ch + tol + 2) {
        const dx = r.right > cw + tol ? (r.right - cw) : (r.left < -tol ? r.left : 0);
        const dy = r.bottom > ch + tol ? (r.bottom - ch) : (r.top < -tol ? r.top : 0);
        clippingIssues.push({
          selector: cssSelector(shp),
          text: '',
          overflow_dx: Number(dx.toFixed(1)),
          overflow_dy: Number(dy.toFixed(1))
        });
      }
    }
  }

  // 3. Text-vs-text bounding box overlap check
  const textOverlaps = [];
  for (let i = 0; i < textItems.length; i++) {
    for (let j = i + 1; j < textItems.length; j++) {
      const a = textItems[i];
      const b = textItems[j];
      if (a.group_id === b.group_id) continue;
      if (a.opacity < 0.35 || b.opacity < 0.35) continue;
      const ix0 = Math.max(a.x, b.x);
      const iy0 = Math.max(a.y, b.y);
      const ix1 = Math.min(a.x1, b.x1);
      const iy1 = Math.min(a.y1, b.y1);
      if (ix1 - ix0 > 2.0 && iy1 - iy0 > 2.0) {
        textOverlaps.push({
          selector_a: a.selector,
          selector_b: b.selector,
          text_a: a.text,
          text_b: b.text,
          overlap_w: Number((ix1 - ix0).toFixed(1)),
          overlap_h: Number((iy1 - iy0).toFixed(1))
        });
      }
    }
  }

  // 4. Stroked SVG <path>/<line>/<polyline> crossing text without >=5px paint-order halo
  const unhaloedCrossings = [];
  const unhaloedTexts = textItems.filter(t => t.opacity >= 0.35 && !t.has_halo);
  if (unhaloedTexts.length > 0) {
    const strokedPaths = Array.from(document.querySelectorAll('svg path, svg line, svg polyline')).filter(el => {
      if (el.closest('defs') || el.closest('pattern') || el.closest('clipPath')) return false;
      if (effectiveOpacity(el) < 0.25) return false;
      const st = getComputedStyle(el);
      if (!st.stroke || st.stroke === 'none') return false;
      const sc = parseColor(st.stroke);
      if (sc && sc[3] < 0.22) return false;
      const sw = parseFloat(st.strokeWidth || '0');
      return sw >= 1.2;
    });

    for (const geom of strokedPaths) {
      const svgRoot = geom.closest('svg');
      if (!svgRoot) continue;
      const svgRect = svgRoot.getBoundingClientRect();
      if (svgRect.width < 8 || svgRect.height < 8) continue;
      let totalLen = 0;
      try { totalLen = geom.getTotalLength(); } catch (e) { totalLen = 0; }
      if (!totalLen || !isFinite(totalLen) || totalLen < 4) continue;
      const ctm = geom.getScreenCTM();
      if (!ctm) continue;
      const gr = geom.getBoundingClientRect();
      const visLeft = Math.max(svgRect.left, gr.left);
      const visTop = Math.max(svgRect.top, gr.top);
      const visRight = Math.min(svgRect.right, gr.right);
      const visBottom = Math.min(svgRect.bottom, gr.bottom);
      const candidates = unhaloedTexts.filter(t => !(t.x1 <= visLeft || t.x >= visRight || t.y1 <= visTop || t.y >= visBottom));
      if (!candidates.length) continue;

      const steps = Math.min(180, Math.max(8, Math.ceil(totalLen / 6)));
      for (let s = 0; s <= steps; s++) {
        let pt;
        try {
          pt = geom.getPointAtLength((s / steps) * totalLen).matrixTransform(ctm);
        } catch (e) { break; }
        if (pt.x < svgRect.left || pt.x > svgRect.right || pt.y < svgRect.top || pt.y > svgRect.bottom) continue;
        for (const t of candidates) {
          if (t._flaggedLine) continue;
          // Ignore crisp outer border hairlines grazing the outer 2px edge
          if (pt.x >= t.x + 2 && pt.x <= t.x1 - 2 && pt.y >= t.y + 2 && pt.y <= t.y1 - 2) {
            t._flaggedLine = true;
            unhaloedCrossings.push({
              selector: t.selector,
              line_selector: cssSelector(geom),
              text: t.text,
              stroke_width: t.stroke_width
            });
          }
        }
      }
    }
  }

  return {
    svgAspectIssues,
    clippingIssues,
    textOverlaps,
    unhaloedCrossings,
    textItems,
    keyShapeItems,
    fgRect: hasFg ? [Math.round(fgMinX), Math.round(fgMinY), Math.round(fgMaxX - fgMinX), Math.round(fgMaxY - fgMinY)] : null
  };
}"""


def _extract_video_frame_rgb(
    video_path: Path | None,
    ts_sec: float,
    *,
    target_w: int = STAGE_W,
    target_h: int = STAGE_H,
    fallback_rgb: tuple[int, int, int] = (28, 25, 22),
) -> Image.Image:
    """Extract a reframed portrait viewer frame from clean video, or fall back to warm studio slate."""
    if video_path is not None and video_path.is_file():
        try:
            raw = subprocess.check_output(
                [
                    get_ffmpeg_path(),
                    "-v",
                    "error",
                    "-ss",
                    f"{max(0.0, ts_sec):.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h}",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ],
                stderr=subprocess.DEVNULL,
            )
            if raw:
                return Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:  # noqa: BLE001
            pass
    return Image.new("RGB", (target_w, target_h), fallback_rgb)


def run_tier2_dom_geometry_gate(
    artifact: RenderedCueArtifact,
    *,
    cue: CognitiveCue | None = None,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    art_direction: ArtDirectionSpec | None = None,
    rule_immunizer: RuleImmunizer | None = None,
    capture_phase_screenshots: bool = True,
) -> tuple[list[ViolationItem], dict[str, Any]]:
    """Tier 2 (<300ms): 4-Phase Real Chromium DOM/SVG bounding-box, IoU, font-floor & pixel WCAG gate."""
    violations: list[ViolationItem] = []
    cw = max(120, int(artifact.canvas_width or STAGE_W))
    ch = max(80, int(artifact.canvas_height or STAGE_H))
    dur = max(0.25, float(artifact.end - artifact.start))
    blocked_requests: list[str] = []
    console_errors: list[str] = []

    def _probe_on_worker(
        browser: Any,
    ) -> tuple[bool, list[dict[str, Any]], dict[float, Image.Image], Image.Image | None]:
        ctx = browser.new_context(
            viewport={"width": cw, "height": ch},
            bypass_csp=False,
            offline=True,
        )

        def _route_guard(route: Any) -> None:
            req_url = route.request.url
            if _is_local_uri_allowed(req_url):
                route.continue_()
            else:
                blocked_requests.append(req_url)
                route.abort("blockedbyclient")

        ctx.route("**/*", _route_guard)
        page = ctx.new_page()
        page.on("pageerror", lambda err: console_errors.append(str(err)))

        local_reports: list[dict[str, Any]] = []
        local_rgba: dict[float, Image.Image] = {}
        local_bg_rgba: Image.Image | None = None

        try:
            page.set_content(artifact.html_code, wait_until="domcontentloaded")
            seek_ok = bool(page.evaluate("() => typeof window.__AC_SEEK__ === 'function'"))

            for frac in TIER2_SEEK_PHASES:
                if seek_ok:
                    page.evaluate(f"window.__AC_SEEK__({dur * frac:.4f})")
                rep = page.evaluate(_TIER2_DOM_PROBE_JS, {"cw": cw, "ch": ch})
                rep["phase"] = frac
                local_reports.append(rep)

                if frac == 0.70 or (capture_phase_screenshots and frac == 0.05):
                    png_bytes = page.screenshot(type="png", omit_background=True)
                    local_rgba[frac] = Image.open(io.BytesIO(png_bytes)).convert("RGBA")

                if frac == 0.70:
                    page.evaluate(
                        """() => {
                            const s = document.createElement('style');
                            s.id = '__ac_hide_glyphs';
                            s.textContent = '* { color: transparent !important; -webkit-text-fill-color: transparent !important; } svg text, svg tspan { opacity: 0 !important; }';
                            document.head.appendChild(s);
                        }"""
                    )
                    bg_png = page.screenshot(type="png", omit_background=True)
                    local_bg_rgba = Image.open(io.BytesIO(bg_png)).convert("RGBA")
                    page.evaluate(
                        """() => {
                            const s = document.getElementById('__ac_hide_glyphs');
                            if (s) s.remove();
                        }"""
                    )
            return seek_ok, local_reports, local_rgba, local_bg_rgba
        finally:
            ctx.close()

    has_seek, phase_reports, phase_rgba, peak_bg_only_rgba = _BROWSER_POOL.run_in_browser(_probe_on_worker)
    if not has_seek:
        violations.append(
            ViolationItem(
                tier="tier2_dom",
                code="TIER2_MISSING_AC_SEEK",
                selector="window.__AC_SEEK__",
                message="HTML does not expose deterministic `window.__AC_SEEK__(t)` function",
                deterministic_hint="Load `ac_beat.js` or define `window.__AC_SEEK__ = function(t) { ... }`.",
            )
        )

    if blocked_requests:
        violations.append(
            ViolationItem(
                tier="tier2_dom",
                code="TIER2_BLOCKED_NETWORK_REQUEST",
                selector="network",
                message=f"Sandbox blocked external network request: {blocked_requests[0][:120]}",
                deterministic_hint="Inline all assets via data: URIs or allowlisted offline SDK font file:// URIs.",
            )
        )

    # Deduplicate across the 4 phases while preserving exact worst metrics
    seen_keys: set[tuple[str, str]] = set()
    union_fg_1080: list[tuple[int, int, int, int]] = []

    for rep in phase_reports:
        frac = float(rep["phase"])

        # A. SVG viewBox aspect ratio mismatch
        for item in rep.get("svgAspectIssues") or []:
            key = ("TIER2_SVG_VIEWBOX_MISMATCH", item["selector"])
            if key not in seen_keys:
                seen_keys.add(key)
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_SVG_VIEWBOX_MISMATCH",
                        selector=item["selector"],
                        message=(
                            f"<svg> viewBox aspect ({item['vb_aspect']:.3f}) differs from rendered CSS box "
                            f"({item['css_aspect']:.3f}) by {item['aspect_diff']:.3f} (> 0.025)"
                        ),
                        deterministic_hint=(
                            f"Set exact 1:1 cover `viewBox=\"0 0 {round(item['css_width'])} {round(item['css_height'])}\"`."
                        ),
                        metrics={
                            "vb_aspect": round(float(item["vb_aspect"]), 4),
                            "css_aspect": round(float(item["css_aspect"]), 4),
                            "aspect_diff": round(float(item["aspect_diff"]), 4),
                            "css_width": round(float(item["css_width"]), 1),
                            "css_height": round(float(item["css_height"]), 1),
                        },
                    )
                )

        # B. Zero clipping
        for clip_it in rep.get("clippingIssues") or []:
            key = ("TIER2_CANVAS_CLIPPING", f"{clip_it['selector']}:{clip_it['text']}")
            if key not in seen_keys:
                seen_keys.add(key)
                dx = float(clip_it["overflow_dx"])
                dy = float(clip_it["overflow_dy"])
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_CANVAS_CLIPPING",
                        selector=clip_it["selector"],
                        message=(
                            f"Element `{clip_it['selector']}` ({clip_it['text']!r}) overflows bounds at phase "
                            f"{int(frac * 100)}% (dx={dx:+.1f}px, dy={dy:+.1f}px)"
                        ),
                        deterministic_hint=(
                            f"Shift `{clip_it['selector']}` inward (dx={-dx:+.1f}px, dy={-dy:+.1f}px) "
                            + ("and set `text-anchor: end`." if dx > 0 else "within safe padding.")
                        ),
                        metrics={"overflow_dx": dx, "overflow_dy": dy, "phase": frac},
                    )
                )

        # C. Zero text-vs-text overlap
        for ov in rep.get("textOverlaps") or []:
            key = ("TIER2_TEXT_OVERLAP", f"{ov['selector_a']}|{ov['selector_b']}|{ov['text_a']}")
            if key not in seen_keys:
                seen_keys.add(key)
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_TEXT_OVERLAP",
                        selector=ov["selector_a"],
                        message=(
                            f"Text overlap ({ov['overlap_w']}x{ov['overlap_h']}px) between "
                            f"{ov['text_a']!r} and {ov['text_b']!r} at phase {int(frac * 100)}%"
                        ),
                        deterministic_hint=(
                            f"Separate `{ov['selector_a']}` and `{ov['selector_b']}` by >= {ov['overlap_h'] + 8:.0f}px "
                            "or invoke 4-quadrant label collision solver."
                        ),
                        metrics={
                            "overlap_w": float(ov["overlap_w"]),
                            "overlap_h": float(ov["overlap_h"]),
                            "dy": float(ov["overlap_h"]),
                        },
                    )
                )

        # D. Zero unhaloed line crossing
        for cross in rep.get("unhaloedCrossings") or []:
            key = ("TIER2_UNHALOED_LINE_CROSSING", f"{cross['selector']}:{cross['text']}")
            if key not in seen_keys:
                seen_keys.add(key)
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_UNHALOED_LINE_CROSSING",
                        selector=cross["selector"],
                        message=(
                            f"Text {cross['text']!r} crosses SVG stroke `{cross['line_selector']}` without "
                            f"`paint-order: stroke fill` halo >= 5px (found strokeWidth={cross['stroke_width']}px)"
                        ),
                        deterministic_hint=(
                            f"Add `paint-order: stroke fill; stroke: <surface_bg>; stroke-width: 7px;` on `{cross['selector']}`."
                        ),
                        metrics={"stroke_width": float(cross["stroke_width"]), "required_halo_px": 5.0},
                    )
                )

        if rep.get("fgRect"):
            fg_r = rep["fgRect"]
            union_fg_1080.append((int(fg_r[0]), int(fg_r[1]), int(fg_r[2]), int(fg_r[3])))

    # E1. Zero Face/Subtitle Collision for `editorial_strap`, `in_frame_callout`, and `in_frame_kinetic`
    if artifact.stage_mode in ("editorial_strap", "in_frame_callout", "in_frame_kinetic"):
        candidate_rects: list[tuple[float, float, float, float]] = []
        if artifact.callout_rect_1080x1920 is not None:
            r4 = artifact.callout_rect_1080x1920
            candidate_rects.append((float(r4[0]), float(r4[1]), float(r4[2]), float(r4[3])))
        if union_fg_1080 and cw == STAGE_W and ch == STAGE_H and (
            artifact.callout_rect_1080x1920 is None or artifact.stage_mode == "in_frame_kinetic"
        ):
            x0 = min(r[0] for r in union_fg_1080)
            y0 = min(r[1] for r in union_fg_1080)
            x1 = max(r[0] + r[2] for r in union_fg_1080)
            y1 = max(r[1] + r[3] for r in union_fg_1080)
            dom_rect = (float(x0), float(y0), float(x1 - x0), float(y1 - y0))
            if not candidate_rects:
                candidate_rects.append(dom_rect)
            elif artifact.stage_mode == "in_frame_kinetic":
                # Prefer tight DOM kinetic text bbox when callout_rect was merely an estimate
                candidate_rects = [artifact.callout_rect_1080x1920] if artifact.callout_rect_1080x1920 else [dom_rect]
                if dom_rect not in candidate_rects:
                    candidate_rects.append(dom_rect)

        overlay_rect: tuple[float, float, float, float] | None = candidate_rects[0] if candidate_rects else None
        if artifact.stage_mode == "in_frame_kinetic" and len(candidate_rects) > 1 and artifact.callout_rect_1080x1920 is None:
            overlay_rect = candidate_rects[-1]

        if overlay_rect is not None:
            ox, oy, ow, oh = overlay_rect
            obottom = oy + oh
            if obottom > CAPTION_SAFE_CEILING_Y:
                over_dy = round(obottom - CAPTION_SAFE_CEILING_Y, 1)
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_SUBTITLE_COLLISION",
                        selector="#kinetic, #callout, #strap",
                        message=(
                            f"`{artifact.stage_mode}` bottom y={obottom:.0f}px exceeds caption safety ceiling "
                            f"{CAPTION_SAFE_CEILING_Y}px (>=16px clearance required)"
                        ),
                        deterministic_hint=(
                            f"Move `{artifact.stage_mode}` upward by {over_dy + 16:.0f}px so bottom <= {CAPTION_SAFE_CEILING_Y}px."
                        ),
                        metrics={
                            "overlay_bottom": obottom,
                            "safe_ceiling_y": float(CAPTION_SAFE_CEILING_Y),
                            "overflow_dy": over_dy,
                            "prefer_top_y": max(76.0, oy - over_dy - 20.0),
                        },
                    )
                )

            if footage_profile is not None and footage_profile.face_tracks:
                win_samples = [
                    s
                    for s in footage_profile.face_tracks
                    if artifact.start - 0.15 <= float(s.t) <= artifact.end + 0.15
                ]
                if not win_samples:
                    win_samples = footage_profile.face_tracks[:3]
                worst_iou = 0.0
                worst_face_box: tuple[float, float, float, float] | None = None
                for smp in win_samples:
                    fbox = map_face_sample_to_1080x1920(smp, footage_profile)
                    iou_val, inter_area = rect_iou(overlay_rect, fbox)
                    if inter_area > 1.0 and iou_val >= worst_iou:
                        worst_iou = max(iou_val, 0.001)
                        worst_face_box = fbox

                if worst_face_box is not None and worst_iou > 0.0:
                    fx, fy, fw, fh = worst_face_box
                    top_space = fy - 80.0
                    chest_top = fy + fh + 28.0
                    chest_space = CAPTION_SAFE_CEILING_Y - chest_top
                    prefer_y = 76.0 if top_space >= oh or top_space >= chest_space else min(
                        CAPTION_SAFE_CEILING_Y - oh - 8.0, chest_top
                    )
                    violations.append(
                        ViolationItem(
                            tier="tier2_dom",
                            code="TIER2_FACE_COLLISION",
                            selector="#kinetic, #callout, #strap",
                            message=(
                                f"`{artifact.stage_mode}` rect ({ox:.0f},{oy:.0f},{ow:.0f},{oh:.0f}) collides "
                                f"with speaker face box ({fx:.0f},{fy:.0f},{fw:.0f},{fh:.0f}), IoU={worst_iou:.3f} > 0"
                            ),
                            deterministic_hint=(
                                f"Re-dock `{artifact.stage_mode}` to safe y={max(68.0, prefer_y):.0f}px so IoU == 0."
                            ),
                            metrics={
                                "iou": worst_iou,
                                "prefer_top_y": round(max(68.0, prefer_y), 1),
                                "face_top_y": round(fy, 1),
                                "face_bottom_y": round(fy + fh, 1),
                            },
                        )
                    )

    # E2. `canvas_corner_pip` PiP-Collision Hard Gate (IoU == 0 across all 4 phases) & VO Caption Band (<= 1648px)
    if artifact.stage_mode == "canvas_corner_pip":
        pip_corner = getattr(artifact, "pip_corner", "none") or "none"
        if pip_corner == "none" and cue is not None:
            pip_corner = getattr(cue, "pip_corner", "none") or "none"
        raw_pip_rect = getattr(artifact, "pip_reserved_rect_1080x1920", None) or (
            getattr(cue, "pip_reserved_rect_1080x1920", None) if cue is not None else None
        )
        if raw_pip_rect is None:
            raw_pip_rect = DEFAULT_PIP_RECT_BL if pip_corner == "bottom_left" else DEFAULT_PIP_RECT_BR
        px, py, pw, ph = (
            float(raw_pip_rect[0]),
            float(raw_pip_rect[1]),
            float(raw_pip_rect[2]),
            float(raw_pip_rect[3]),
        )
        pip_box = (px, py, pw, ph)
        flagged_pip_sel: set[str] = set()
        worst_bottom_y = 0.0
        worst_bottom_sel = "#stage"

        for rep in phase_reports:
            frac = float(rep["phase"])
            probe_nodes = list(rep.get("textItems") or []) + list(rep.get("keyShapeItems") or [])
            for node_it in probe_nodes:
                nx = float(node_it["x"])
                ny = float(node_it["y"])
                nw = max(1.0, float(node_it["w"]))
                nh = max(1.0, float(node_it["h"]))
                ny1 = float(node_it["y1"])
                is_baseline_hairline = (
                    not node_it.get("text")
                    and nw >= cw * 0.60
                    and nh <= 3.0
                    and ny1 <= VO_CAPTION_SAFE_CEILING_Y + 3.0
                )
                if not is_baseline_hairline and ny1 > worst_bottom_y:
                    worst_bottom_y = ny1
                    worst_bottom_sel = str(node_it.get("selector") or "#stage")
                iou_p, inter_p = rect_iou((nx, ny, nw, nh), pip_box)
                sel_k = str(node_it.get("selector") or "element")
                if inter_p > 0.5 and sel_k not in flagged_pip_sel:
                    flagged_pip_sel.add(sel_k)
                    is_right_pip = (px + pw * 0.5) >= STAGE_W * 0.5
                    if is_right_pip:
                        shift_dx = round((nx + nw) - (px - 20.0), 1)
                        hint_txt = (
                            f"Keep `{sel_k}` left of bottom_right PiP window (`right <= {px - 20:.0f}px`, "
                            f"shift x by {-shift_dx:+.1f}px) or above `y <= {py - 16:.0f}px`."
                        )
                    else:
                        shift_dx = round(nx - (px + pw + 20.0), 1)
                        hint_txt = (
                            f"Keep `{sel_k}` right of bottom_left PiP window (`left >= {px + pw + 20:.0f}px`, "
                            f"shift x by {-shift_dx:+.1f}px) or above `y <= {py - 16:.0f}px`."
                        )
                    shift_dy = round((ny + nh) - (py - 16.0), 1)
                    violations.append(
                        ViolationItem(
                            tier="tier2_dom",
                            code="PIP_ZONE_OVERLAP",
                            selector=sel_k,
                            message=(
                                f"`canvas_corner_pip` element `{sel_k}` ({str(node_it.get('text', ''))[:24]!r}) "
                                f"intersects reserved PiP window ({px:.0f},{py:.0f},{pw:.0f},{ph:.0f}) at phase "
                                f"{int(frac * 100)}% (area={inter_p:.0f}px^2, IoU={max(iou_p, 0.001):.3f})"
                            ),
                            deterministic_hint=hint_txt,
                            metrics={
                                "iou": max(iou_p, 0.001),
                                "overlap_area_px": inter_p,
                                "overflow_dx": shift_dx,
                                "overflow_dy": shift_dy,
                                "pip_x": px,
                                "pip_y": py,
                            },
                        )
                    )

        if worst_bottom_y > VO_CAPTION_SAFE_CEILING_Y + 0.5:
            over_dy = round(worst_bottom_y - VO_CAPTION_SAFE_CEILING_Y, 1)
            violations.append(
                ViolationItem(
                    tier="tier2_dom",
                    code="TIER2_SUBTITLE_COLLISION",
                    selector=worst_bottom_sel,
                    message=(
                        f"`canvas_corner_pip` content `{worst_bottom_sel}` bottom y={worst_bottom_y:.0f}px "
                        f"exceeds voiceover caption ceiling {VO_CAPTION_SAFE_CEILING_Y}px"
                    ),
                    deterministic_hint=(
                        f"Raise `{worst_bottom_sel}` by {over_dy + 12:.0f}px so bottom <= {VO_CAPTION_SAFE_CEILING_Y}px."
                    ),
                    metrics={
                        "overlay_bottom": round(worst_bottom_y, 1),
                        "safe_ceiling_y": float(VO_CAPTION_SAFE_CEILING_Y),
                        "overflow_dy": over_dy,
                    },
                )
            )

    is_poetic_cue = bool(cue is not None and getattr(cue, "archetype", "") in _POETIC_ARCHETYPES)
    if is_poetic_cue:
        flagged_ppt = False
        for rep in phase_reports:
            if flagged_ppt:
                break
            for t_it in rep.get("textItems") or []:
                raw_t = str(t_it.get("text") or "")
                pm = _POETIC_BANNED_PPT_CLUTTER_RE.search(raw_t)
                if pm:
                    flagged_ppt = True
                    violations.append(
                        ViolationItem(
                            tier="tier2_dom",
                            code="TIER2_POETIC_PPT_CLUTTER",
                            selector=str(t_it.get("selector") or "body"),
                            message=(
                                f"Banned PPT/consulting marker `{pm.group(0).strip()}` rendered inside "
                                f"literary `{cue.archetype}` cue ({raw_t[:36]!r})"
                            ),
                            deterministic_hint=(
                                "Strip all 01/02/03 numbering, STAGE/KEY FINDING kickers, and 核心机制/对照基准/传导节点 labels."
                            ),
                        )
                    )
                    break

    # E3. `full_canvas_vo` Full-Canvas (1080x1920), VO Caption Band (<= 1372px) & Vertical Utilization Gate
    if artifact.stage_mode == "full_canvas_vo":
        if cw != STAGE_W or ch != STAGE_H:
            violations.append(
                ViolationItem(
                    tier="tier2_dom",
                    code="TIER2_FULL_CANVAS_DIMENSION_MISMATCH",
                    selector="html, body",
                    message=f"`full_canvas_vo` requires 1080x1920 full vertical canvas (got {cw}x{ch})",
                    deterministic_hint="Render `full_canvas_vo` at full 1080x1920 viewport dimensions.",
                    metrics={"canvas_width": float(cw), "canvas_height": float(ch)},
                )
            )

        vo_worst_y = 0.0
        vo_worst_sel = "#stage"
        for rep in phase_reports:
            for node_it in list(rep.get("textItems") or []) + list(rep.get("keyShapeItems") or []):
                ny1 = float(node_it["y1"])
                nw = float(node_it.get("w", 0.0))
                nh = float(node_it.get("h", 99.0))
                is_baseline_hairline = (
                    not node_it.get("text")
                    and nw >= cw * 0.60
                    and nh <= 3.0
                    and ny1 <= VO_CAPTION_SAFE_CEILING_Y + 3.0
                )
                if not is_baseline_hairline and ny1 > vo_worst_y:
                    vo_worst_y = ny1
                    vo_worst_sel = str(node_it.get("selector") or "#stage")

        if vo_worst_y > VO_CAPTION_SAFE_CEILING_Y + 0.5:
            over_dy = round(vo_worst_y - VO_CAPTION_SAFE_CEILING_Y, 1)
            violations.append(
                ViolationItem(
                    tier="tier2_dom",
                    code="TIER2_SUBTITLE_COLLISION",
                    selector=vo_worst_sel,
                    message=(
                        f"`full_canvas_vo` content `{vo_worst_sel}` bottom y={vo_worst_y:.0f}px "
                        f"exceeds voiceover caption ceiling {VO_CAPTION_SAFE_CEILING_Y}px"
                    ),
                    deterministic_hint=(
                        f"Keep `full_canvas_vo` content bottom <= {VO_CAPTION_SAFE_CEILING_Y}px "
                        f"(shift upward by {over_dy + 12:.0f}px)."
                    ),
                    metrics={
                        "overlay_bottom": round(vo_worst_y, 1),
                        "safe_ceiling_y": float(VO_CAPTION_SAFE_CEILING_Y),
                        "overflow_dy": over_dy,
                    },
                )
            )

        if not is_poetic_cue:
            peak_probe = next((r for r in phase_reports if abs(float(r["phase"]) - 0.70) < 0.01), phase_reports[-1])
            occ_nodes = [
                n for n in (list(peak_probe.get("textItems") or []) + list(peak_probe.get("keyShapeItems") or []))
                if float(n.get("opacity", 1.0)) >= 0.4
            ]
            if occ_nodes:
                min_occ_y = min(float(n["y"]) for n in occ_nodes)
                max_occ_y = max(float(n["y1"]) for n in occ_nodes)
                vert_span = max_occ_y - min_occ_y
                if vert_span < 480.0:
                    violations.append(
                        ViolationItem(
                            tier="tier2_dom",
                            code="TIER2_LOW_VERTICAL_UTILIZATION",
                            selector="#stage",
                            message=(
                                f"`full_canvas_vo` vertical content span is only {vert_span:.0f}px "
                                "(< 480px minimum for a 1080x1920 full-screen voiceover poster)"
                            ),
                            deterministic_hint=(
                                "Expand `full_canvas_vo` layout vertically across `y = 76..1356px` instead of cramping into a small box."
                            ),
                            metrics={"vertical_span_px": round(vert_span, 1), "min_required_span_px": 480.0},
                        )
                    )

    # F. Typography Floor & True Rendered Pixel WCAG Contrast (>= 4.5:1) at peak readability phase (70%)
    peak_rep = next((r for r in phase_reports if abs(float(r["phase"]) - 0.70) < 0.01), phase_reports[-1])
    peak_texts: list[dict[str, Any]] = [
        t for t in (peak_rep.get("textItems") or []) if float(t.get("opacity", 0.0)) >= 0.5
    ]

    if is_poetic_cue:
        min_headline_px = 42.0
    elif artifact.stage_mode == "full_canvas_vo":
        min_headline_px = 46.0
    elif artifact.stage_mode in ("split_stage", "canvas_corner_pip"):
        min_headline_px = 42.0
    else:
        min_headline_px = 34.0
    min_body_px = 18.0

    if peak_texts:
        explicit_headlines = [t for t in peak_texts if t.get("is_headline")]
        primary_item = (
            max(explicit_headlines, key=lambda x: float(x["font_size"]))
            if explicit_headlines
            else max(peak_texts, key=lambda x: float(x["font_size"]))
        )
        p_fs = float(primary_item["font_size"])
        if p_fs < min_headline_px - 0.2:
            violations.append(
                ViolationItem(
                    tier="tier2_dom",
                    code="TIER2_FONT_SIZE_FLOOR",
                    selector=primary_item["selector"],
                    message=(
                        f"Primary headline `{primary_item['selector']}` ({primary_item['text']!r}) fontSize "
                        f"{p_fs:.1f}px < {min_headline_px:.0f}px floor for `{artifact.stage_mode}`"
                    ),
                    deterministic_hint=f"Increase `{primary_item['selector']}` font-size to >= {min_headline_px:.0f}px.",
                    metrics={"font_size_px": p_fs, "required_font_px": min_headline_px},
                )
            )

        flagged_small_selectors: set[str] = set()
        for t_it in peak_texts:
            if t_it is primary_item:
                continue
            fs = float(t_it["font_size"])
            if fs < min_body_px - 0.2 and t_it["selector"] not in flagged_small_selectors:
                flagged_small_selectors.add(t_it["selector"])
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_FONT_SIZE_FLOOR",
                        selector=t_it["selector"],
                        message=(
                            f"Body/tick label `{t_it['selector']}` ({t_it['text']!r}) fontSize "
                            f"{fs:.1f}px < {min_body_px:.0f}px mobile readability floor"
                        ),
                        deterministic_hint=f"Increase `{t_it['selector']}` font-size to >= {min_body_px:.0f}px.",
                        metrics={"font_size_px": fs, "required_font_px": min_body_px},
                    )
                )

    # Composite glyph-free background over underlying surface/footage for true rendered pixel WCAG contrast
    min_measured_contrast = 21.0
    if peak_bg_only_rgba is not None and peak_texts:
        video_path = (
            Path(clean_clip.clean_video_path)
            if (clean_clip is not None and clean_clip.clean_video_path)
            else None
        )
        base_rgb_tuple = _hex_to_rgb_tuple(
            art_direction.surface_bg_hex if art_direction is not None else "#171513"
        )
        if (
            artifact.stage_mode in ("editorial_strap", "in_frame_callout", "in_frame_kinetic")
            and video_path
            and video_path.is_file()
        ):
            full_frame = _extract_video_frame_rgb(
                video_path,
                artifact.start + dur * 0.70,
                target_w=STAGE_W,
                target_h=STAGE_H,
                fallback_rgb=base_rgb_tuple,
            )
            if (cw, ch) == (STAGE_W, STAGE_H):
                underlay = full_frame.convert("RGBA")
            elif artifact.callout_rect_1080x1920 is not None:
                rx, ry, rw, rh = artifact.callout_rect_1080x1920
                cropped = full_frame.crop((rx, ry, min(STAGE_W, rx + rw), min(STAGE_H, ry + rh))).resize(
                    (cw, ch), Image.Resampling.BILINEAR
                )
                underlay = cropped.convert("RGBA")
            else:
                underlay = Image.new("RGBA", (cw, ch), (*base_rgb_tuple, 255))
        else:
            underlay = Image.new("RGBA", (cw, ch), (*base_rgb_tuple, 255))

        composited_bg = Image.alpha_composite(underlay, peak_bg_only_rgba).convert("RGB")
        iw, ih = composited_bg.size
        flagged_contrast_sel: set[str] = set()

        for t_it in peak_texts:
            fg = t_it.get("fg_rgb")
            if not fg or len(fg) < 3:
                continue
            fg_tuple = (float(fg[0]), float(fg[1]), float(fg[2]))

            if t_it.get("has_halo") and t_it.get("stroke_rgb"):
                sr = t_it["stroke_rgb"]
                bg_tuple = (float(sr[0]), float(sr[1]), float(sr[2]))
            elif (
                artifact.stage_mode == "in_frame_kinetic"
                and t_it.get("has_text_shadow")
                and t_it.get("shadow_rgb")
            ):
                sh_r = t_it["shadow_rgb"]
                bg_tuple = (float(sh_r[0]), float(sh_r[1]), float(sh_r[2]))
            else:
                x0 = max(0, min(iw - 2, int(round(t_it["x"]))))
                y0 = max(0, min(ih - 2, int(round(t_it["y"]))))
                x1 = max(x0 + 2, min(iw, int(round(t_it["x"] + t_it["w"]))))
                y1 = max(y0 + 2, min(ih, int(round(t_it["y"] + t_it["h"]))))
                patch = composited_bg.crop((x0, y0, x1, y1)).resize((12, 6), Image.Resampling.BILINEAR)
                arr = np.asarray(patch, dtype=np.float32)
                bg_tuple = (
                    float(arr[..., 0].mean()),
                    float(arr[..., 1].mean()),
                    float(arr[..., 2].mean()),
                )

            ratio = wcag_contrast_ratio(fg_tuple, bg_tuple)
            min_measured_contrast = min(min_measured_contrast, ratio)
            if ratio < 4.5 and t_it["selector"] not in flagged_contrast_sel:
                flagged_contrast_sel.add(t_it["selector"])
                violations.append(
                    ViolationItem(
                        tier="tier2_dom",
                        code="TIER2_PIXEL_CONTRAST_LOW",
                        selector=t_it["selector"],
                        message=(
                            f"Rendered pixel WCAG contrast {ratio:.2f}:1 < 4.5:1 floor on "
                            f"`{t_it['selector']}` ({t_it['text']!r})"
                        ),
                        deterministic_hint=(
                            f"Adjust `{t_it['selector']}` ink to high-contrast primary ink or add >=6px surface halo."
                        ),
                        metrics={"contrast_ratio": ratio, "min_contrast_ratio": 4.5},
                    )
                )

    # G. Dynamically promoted Tier-2 rules from RuleImmunizer
    if rule_immunizer is not None:
        for rule in rule_immunizer.get_active_rules(tier="tier2_dom"):
            kind = rule["check_kind"]
            payload = rule["check_payload"]
            if kind == "min_font_px":
                req = float(payload.get("min_font_px", 18.0))
                for t_it in peak_texts:
                    if float(t_it["font_size"]) < req:
                        violations.append(
                            ViolationItem(
                                tier="tier2_dom",
                                code=f"IMMUNIZED_{rule['violation_code'].upper()}",
                                selector=t_it["selector"],
                                message=f"Blocked by immunized font-size rule `{rule['rule_id']}` (< {req}px)",
                                deterministic_hint=rule["deterministic_hint"],
                                metrics={"font_size_px": float(t_it["font_size"]), "required_font_px": req},
                            )
                        )
                        break
            elif kind == "contrast_floor":
                req_c = float(payload.get("min_contrast", 4.5))
                if min_measured_contrast < req_c:
                    violations.append(
                        ViolationItem(
                            tier="tier2_dom",
                            code=f"IMMUNIZED_{rule['violation_code'].upper()}",
                            selector=str(payload.get("selector") or "body"),
                            message=f"Blocked by immunized contrast rule `{rule['rule_id']}` ({min_measured_contrast:.2f} < {req_c})",
                            deterministic_hint=rule["deterministic_hint"],
                            metrics={"contrast_ratio": min_measured_contrast},
                        )
                    )

    telemetry = {
        "phase_reports": phase_reports,
        "phase_rgba": phase_rgba,
        "peak_text_count": len(peak_texts),
        "min_measured_contrast": round(min_measured_contrast, 2),
    }
    return violations, telemetry


# ---------------------------------------------------------------------------
# Tier 3 · Whole-Timeline Viewer-Perspective VLM Art Critic
# ---------------------------------------------------------------------------
def _load_critic_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fname in ("NotoSansSC-Bold.ttf", "NotoSansSC-Medium.ttf", "NotoSansSC.ttf"):
        candidate = _BUNDLED_FONT_DIR / fname
        if candidate.is_file():
            try:
                return ImageFont.truetype(str(candidate), size=size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def build_4frame_viewer_composite_strip(
    artifact: RenderedCueArtifact,
    *,
    clean_clip: CleanClipBundle | None = None,
    art_direction: ArtDirectionSpec | None = None,
    phase_rgba: dict[float, Image.Image] | None = None,
    output_strip_path: Path | None = None,
) -> Path:
    """Build 4-frame viewer composite strip: pre-entry + entry transition + peak composite + post-exit."""
    video_path = (
        Path(clean_clip.clean_video_path)
        if (clean_clip is not None and clean_clip.clean_video_path)
        else None
    )
    clip_dur = (
        float(clean_clip.duration_sec)
        if clean_clip is not None
        else max(artifact.end + 1.0, 10.0)
    )
    cue_dur = max(0.25, float(artifact.end - artifact.start))
    bg_rgb = _hex_to_rgb_tuple(
        art_direction.surface_bg_hex if art_direction is not None else "#171513"
    )

    panel_w, panel_h = 270, 480
    hdr_h, pad = 34, 10
    strip_w = pad + 4 * (panel_w + pad)
    strip_h = hdr_h + panel_h + pad
    strip = Image.new("RGB", (strip_w, strip_h), (18, 16, 15))
    draw = ImageDraw.Draw(strip)
    font_hdr = _load_critic_font(13)
    font_stage_cjk = _load_critic_font(68)
    font_stage_en = _load_critic_font(62)

    stages = [
        ("1. PRE-ENTRY", max(0.0, artifact.start - 0.55), None),
        ("2. ENTRY (5%)", artifact.start + cue_dur * 0.05, 0.05),
        ("3. PEAK (70%)", artifact.start + cue_dur * 0.70, 0.70),
        ("4. POST-EXIT", min(max(0.0, clip_dur - 0.05), artifact.end + 0.45), None),
    ]

    for idx, (label, ts, phase_key) in enumerate(stages):
        portrait = _extract_video_frame_rgb(
            video_path, ts, target_w=STAGE_W, target_h=STAGE_H, fallback_rgb=bg_rgb
        )
        canvas = portrait.convert("RGBA")

        ov_rgba = (phase_rgba or {}).get(phase_key) if phase_key is not None else None
        if ov_rgba is not None:
            if artifact.stage_mode == "full_canvas_vo":
                # 100% full-canvas editorial takeover (0% speaker camera on screen; speech acts as VO narration)
                canvas = Image.new("RGBA", (STAGE_W, STAGE_H), (*bg_rgb, 255))
                ov_full = (
                    ov_rgba
                    if ov_rgba.size == (STAGE_W, STAGE_H)
                    else ov_rgba.resize((STAGE_W, STAGE_H), Image.Resampling.LANCZOS)
                )
                canvas = Image.alpha_composite(canvas, ov_full)
            elif artifact.stage_mode == "canvas_corner_pip":
                # 100% full-canvas editorial animation + shrunk live corner speaker anchor
                canvas = Image.new("RGBA", (STAGE_W, STAGE_H), (*bg_rgb, 255))
                ov_full = (
                    ov_rgba
                    if ov_rgba.size == (STAGE_W, STAGE_H)
                    else ov_rgba.resize((STAGE_W, STAGE_H), Image.Resampling.LANCZOS)
                )
                canvas = Image.alpha_composite(canvas, ov_full)
                pip_corner = getattr(artifact, "pip_corner", "none") or "none"
                pip_rect = getattr(artifact, "pip_reserved_rect_1080x1920", None) or (
                    DEFAULT_PIP_RECT_BL if pip_corner == "bottom_left" else DEFAULT_PIP_RECT_BR
                )
                px, py, pw, ph = (
                    max(0, int(pip_rect[0])),
                    max(0, int(pip_rect[1])),
                    max(48, int(pip_rect[2])),
                    max(48, int(pip_rect[3])),
                )
                pip_sp = _extract_video_frame_rgb(
                    video_path, ts, target_w=pw, target_h=ph, fallback_rgb=(44, 39, 35)
                ).convert("RGBA")
                pip_mask = Image.new("L", (pw, ph), 0)
                ImageDraw.Draw(pip_mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=16, fill=255)
                border_rgb = _hex_to_rgb_tuple(
                    art_direction.ink_primary_hex if art_direction is not None else "#F4EFE6"
                )
                pip_framed = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
                pip_framed.paste(pip_sp, (0, 0), pip_mask)
                ImageDraw.Draw(pip_framed).rounded_rectangle(
                    [1, 1, pw - 2, ph - 2], radius=16, outline=(*border_rgb, 180), width=3
                )
                canvas.alpha_composite(pip_framed, (min(STAGE_W - pw, px), min(STAGE_H - ph, py)))
            elif artifact.stage_mode == "split_stage":
                # Dimmed ambient backdrop + top 1008x970 bespoke canvas + lower 1008x568 native 16:9 speaker window
                dimmed = Image.blend(portrait, Image.new("RGB", (STAGE_W, STAGE_H), bg_rgb), 0.72)
                canvas = dimmed.convert("RGBA")
                tx, ty, tw, th = SPLIT_TOP_RECT
                if ov_rgba.size == (STAGE_W, STAGE_H):
                    canvas = Image.alpha_composite(canvas, ov_rgba)
                else:
                    top_card = ov_rgba.resize((tw, th), Image.Resampling.LANCZOS)
                    canvas.alpha_composite(top_card, (tx, ty))
                sx, sy, sw, sh = SPLIT_SPEAKER_RECT
                sp_win = _extract_video_frame_rgb(
                    video_path, ts, target_w=sw, target_h=sh, fallback_rgb=(44, 39, 35)
                ).convert("RGBA")
                canvas.alpha_composite(sp_win, (sx, sy))
            else:
                if ov_rgba.size == (STAGE_W, STAGE_H):
                    canvas = Image.alpha_composite(canvas, ov_rgba)
                elif artifact.callout_rect_1080x1920 is not None:
                    rx, ry, rw, rh = artifact.callout_rect_1080x1920
                    scaled = ov_rgba.resize((max(16, rw), max(16, rh)), Image.Resampling.LANCZOS)
                    canvas.alpha_composite(scaled, (max(0, rx), max(0, ry)))
                else:
                    scaled = ov_rgba.resize((min(STAGE_W, ov_rgba.width), min(STAGE_H, ov_rgba.height)))
                    canvas.alpha_composite(scaled, (36, 96))

        # Render live burned 68px/62px short-caption preview at Golden Reading Band (y_bottom = 1500, MarginV = 420)
        cap_txt = ""
        if clean_clip is not None:
            for c in clean_clip.captions:
                if c.start - 0.05 <= ts <= c.end + 0.05:
                    cap_txt = c.text
                    break
        if cap_txt:
            sub_band_luma = float(
                np.asarray(canvas.crop((180, 1385, 900, 1520)).convert("L"), dtype=np.float32).mean()
            )
            use_light_cap = (
                ov_rgba is not None
                and artifact.stage_mode in ("full_canvas_vo", "canvas_corner_pip")
                and sub_band_luma >= 155.0
            )
            has_cjk_cap = bool(_CJK_CHAR_RE.search(cap_txt))
            cap_font = font_stage_cjk if has_cjk_cap else font_stage_en
            disp_cap = cap_txt.strip()[: (14 if has_cjk_cap else 26)]
            cap_overlay = Image.new("RGBA", (STAGE_W, STAGE_H), (0, 0, 0, 0))
            cdraw = ImageDraw.Draw(cap_overlay)
            bbox = cdraw.textbbox((0, 0), disp_cap, font=cap_font, stroke_width=4)
            tw = max(40, min(960, bbox[2] - bbox[0]))
            th = max(44, bbox[3] - bbox[1])
            tx = max(60, (STAGE_W - tw) // 2 - bbox[0])
            ty = GOLDEN_SUBTITLE_Y_BOTTOM - th - bbox[1]
            if use_light_cap:
                txt_fill = (16, 22, 27, 255)
                halo_fill = (244, 239, 230, 255)
            else:
                txt_fill = (255, 255, 255, 255)
                halo_fill = (17, 19, 21, 255)
            # Zero background pill/scrim cloud: clean tight 4px glyph stroke + pure solid fill only
            cdraw.text(
                (tx, ty),
                disp_cap,
                fill=halo_fill,
                font=cap_font,
                stroke_width=4,
                stroke_fill=halo_fill,
            )
            cdraw.text(
                (tx, ty),
                disp_cap,
                fill=txt_fill,
                font=cap_font,
            )
            canvas = Image.alpha_composite(canvas, cap_overlay)

        panel_img = canvas.convert("RGB").resize((panel_w, panel_h), Image.Resampling.LANCZOS)

        x0 = pad + idx * (panel_w + pad)
        draw.text((x0 + 4, 9), f"{label} t={ts:.1f}s", fill=(238, 232, 221), font=font_hdr)
        strip.paste(panel_img, (x0, hdr_h))

    if output_strip_path is None:
        fd, tmp_name = tempfile.mkstemp(prefix=f"ac_v8_strip_{artifact.cue_id}_", suffix=".png")
        import os

        os.close(fd)
        output_strip_path = Path(tmp_name)
    output_strip_path.parent.mkdir(parents=True, exist_ok=True)
    strip.save(output_strip_path, format="PNG")
    return output_strip_path


def _rgb_to_hue_warmth(rgb: tuple[int, int, int]) -> tuple[float, float]:
    """Return `(chroma_approx, warmth_sign)` where warmth_sign > 0 is warm and < 0 is cool blue."""
    r, g, b = float(rgb[0]) / 255.0, float(rgb[1]) / 255.0, float(rgb[2]) / 255.0
    chroma = max(r, g, b) - min(r, g, b)
    warmth = (r * 0.65 + g * 0.35) - b
    return chroma, warmth


def score_viewer_aesthetic_deterministic(
    artifact: RenderedCueArtifact,
    *,
    cue: CognitiveCue | None = None,
    footage_profile: FootageProfile | None = None,
    art_direction: ArtDirectionSpec | None = None,
    tier2_telemetry: dict[str, Any] | None = None,
) -> dict[str, float]:
    """Deterministic geometric + OKLCH aesthetic rubric scorer used when offline / in CI unit tests."""
    src = artifact.html_code or ""
    t2 = tier2_telemetry or {}
    min_contrast = float(t2.get("min_measured_contrast", 7.5))
    peak_texts = int(t2.get("peak_text_count", 4))

    is_poetic_cue = bool(cue is not None and getattr(cue, "archetype", "") in _POETIC_ARCHETYPES)
    # 1. delta_i_clarity (structural visualization richness or pure literary documentary poetry)
    has_svg_diagram = bool(re.search(r"<svg\b", src, re.IGNORECASE))
    has_grid_or_table = bool(re.search(r"(?:display\s*:\s*grid|<line\b|<path\b|<rect\b)", src, re.IGNORECASE))
    has_data_payload = bool(cue and cue.structured_payload)
    delta_i = 8.7
    if has_svg_diagram:
        delta_i += 0.45
    if has_grid_or_table:
        delta_i += 0.25
    if has_data_payload:
        delta_i += 0.20
    if is_poetic_cue and peak_texts >= 1:
        delta_i = max(delta_i, 9.35)
    if artifact.stage_mode == "editorial_strap" and peak_texts >= 1:
        delta_i = max(delta_i, 9.1)

    # 2. footage_art_harmony (color temperature assimilation between surface_bg, ArtDirectionSpec & footage_profile)
    harmony = 9.2
    bg_hex_match = re.search(r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,6})", src)
    eff_bg_hex = (
        bg_hex_match.group(1)
        if bg_hex_match
        else (art_direction.surface_bg_hex if art_direction else "#171513")
    )
    bg_rgb = _hex_to_rgb_tuple(eff_bg_hex)
    chroma, warmth = _rgb_to_hue_warmth(bg_rgb)
    matches_art_spec = False
    if art_direction is not None:
        spec_rgb = _hex_to_rgb_tuple(art_direction.surface_bg_hex)
        rgb_dist = math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(bg_rgb, spec_rgb)))
        matches_art_spec = rgb_dist <= 32.0
    # Reject pure dead #000000 or pure #FFFFFF un-tinted surface
    if bg_rgb in ((0, 0, 0), (255, 255, 255)):
        harmony -= 1.4
    if matches_art_spec:
        harmony += 0.25
    elif footage_profile is not None:
        if footage_profile.color_temperature == "warm_tungsten" and chroma > 0.08 and warmth < -0.06:
            # Cold slate/navy surface clashing against warm tungsten speaker lighting & ArtDirectionSpec!
            harmony = 6.9
        elif footage_profile.color_temperature == "cool_daylight" and chroma > 0.14 and warmth > 0.14:
            harmony = 7.2
        else:
            harmony += 0.25

    # 3. typographic_hierarchy (register-switched dual-voice fonts, or pure Songti voice on literary poetry)
    typo = 8.8
    has_serif_or_display = bool(re.search(r"(?:ACEdSerif|Songti|Georgia|ACNoto)", src, re.IGNORECASE))
    has_data_voice = bool(re.search(r"(?:ACDin|DIN Condensed|SF Mono|JetBrains Mono|monospace|tabular-nums)", src, re.IGNORECASE))
    if (has_serif_or_display and has_data_voice) or (is_poetic_cue and has_serif_or_display):
        typo += 0.65
    elif has_serif_or_display or has_data_voice:
        typo += 0.25
    if min_contrast >= 7.0:
        typo += 0.20

    # 4. anti_slop_craft (unboxed editorial hairlines vs heavy rounded SaaS cards)
    anti_slop = 9.3
    large_radii = [
        float(m)
        for m in re.findall(r"border-radius\s*:\s*(\d+(?:\.\d+)?)px", src, flags=re.IGNORECASE)
        if float(m) >= 16.0 and float(m) < 900.0
    ]
    if len(large_radii) >= 2:
        anti_slop -= 1.2
    if re.search(r"border-left\s*:\s*[3-9]px\s+solid", src, re.IGNORECASE):
        anti_slop -= 0.9
    if re.search(r"1px\s+solid", src, re.IGNORECASE):
        anti_slop += 0.20

    # 5. viewer_stage_comfort (contrast headroom + uncluttered text count)
    comfort = 9.1
    if 1 <= peak_texts <= 22:
        comfort += 0.30
    elif peak_texts > 30:
        comfort -= 0.8
    if min_contrast >= 6.5:
        comfort += 0.20

    return {
        "delta_i_clarity": round(min(9.8, max(0.0, delta_i)), 2),
        "footage_art_harmony": round(min(9.8, max(0.0, harmony)), 2),
        "typographic_hierarchy": round(min(9.8, max(0.0, typo)), 2),
        "anti_slop_craft": round(min(9.8, max(0.0, anti_slop)), 2),
        "viewer_stage_comfort": round(min(9.8, max(0.0, comfort)), 2),
    }


def _invoke_live_vlm_critic(
    strip_png: Path,
    *,
    artifact: RenderedCueArtifact,
    cue: CognitiveCue | None,
    art_direction: ArtDirectionSpec | None,
) -> dict[str, float] | None:
    """Invoke live multimodal VLM critic when explicitly enabled by caller."""
    from backend.services.studio.intelligence import vision_call

    prompt = (
        "You are AutoMotion v8 Chief Visual Journalism Art Critic.\n"
        "Evaluate this 4-frame viewer timeline strip (1: Pre-entry speaker, 2: Entry transition, "
        "3: Peak composite with live speaker & bottom short caption, 4: Post-exit speaker).\n"
        f"Stage mode: {artifact.stage_mode} | Headline: {cue.headline if cue else ''} | "
        f"Design system: {art_direction.design_system_name if art_direction else 'custom'}\n"
        "Score 0.0-10.0 on each of the 5 dimensions (pass requires weighted avg >= 8.5 and every dim >= 7.5):\n"
        "Return strict JSON: {\"delta_i_clarity\": float, \"footage_art_harmony\": float, "
        "\"typographic_hierarchy\": float, \"anti_slop_craft\": float, \"viewer_stage_comfort\": float}"
    )
    b64 = base64.b64encode(strip_png.read_bytes()).decode("ascii")
    payload = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
    ]
    res = vision_call(payload)
    if not isinstance(res, dict):
        return None
    out: dict[str, float] = {}
    for k in RUBRIC_WEIGHTS:
        if k not in res:
            return None
        out[k] = round(max(0.0, min(10.0, float(res[k]))), 2)
    return out


def run_tier3_viewer_vlm_critic(
    artifact: RenderedCueArtifact,
    *,
    cue: CognitiveCue | None = None,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    art_direction: ArtDirectionSpec | None = None,
    tier2_telemetry: dict[str, Any] | None = None,
    strip_output_path: Path | None = None,
    vlm_critic_fn: Callable[[Path, RenderedCueArtifact], dict[str, float]] | None = None,
    enable_live_vlm: bool = False,
) -> tuple[dict[str, float], float, Path]:
    """Tier 3: Build 4-frame viewer composite strip and score all 5 rubric dimensions."""
    phase_rgba = (tier2_telemetry or {}).get("phase_rgba")
    strip_path = build_4frame_viewer_composite_strip(
        artifact,
        clean_clip=clean_clip,
        art_direction=art_direction,
        phase_rgba=phase_rgba,
        output_strip_path=strip_output_path,
    )

    scores: dict[str, float] | None = None
    if vlm_critic_fn is not None:
        scores = vlm_critic_fn(strip_path, artifact)
    elif enable_live_vlm:
        try:
            scores = _invoke_live_vlm_critic(
                strip_path, artifact=artifact, cue=cue, art_direction=art_direction
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Live VLM art critic unavailable (%s); falling back to deterministic scorer", exc)
            scores = None

    if not scores:
        scores = score_viewer_aesthetic_deterministic(
            artifact,
            cue=cue,
            footage_profile=footage_profile,
            art_direction=art_direction,
            tier2_telemetry=tier2_telemetry,
        )

    normalized_scores = {
        dim: round(max(0.0, min(10.0, float(scores.get(dim, 0.0)))), 2)
        for dim in RUBRIC_WEIGHTS
    }
    total_score = compute_weighted_rubric_score(normalized_scores)
    return normalized_scores, total_score, strip_path


# ---------------------------------------------------------------------------
# Unified Stage 5 Gate Entrypoint
# ---------------------------------------------------------------------------
def evaluate_cue_gate(
    artifact: RenderedCueArtifact,
    *,
    cue: CognitiveCue | None = None,
    clean_clip: CleanClipBundle | None = None,
    footage_profile: FootageProfile | None = None,
    art_direction: ArtDirectionSpec | None = None,
    round_index: int = 0,
    language: str | None = None,
    rule_immunizer: RuleImmunizer | None = None,
    max_rounds: int = MAX_REPAIR_ROUNDS,
    stop_on_tier1_failure: bool = True,
    strip_output_path: Path | None = None,
    vlm_critic_fn: Callable[[Path, RenderedCueArtifact], dict[str, float]] | None = None,
    enable_live_vlm: bool = False,
) -> DiagnosticPatchSpec:
    """Run Tier 1 -> Tier 2 -> Tier 3 gates on `RenderedCueArtifact` and compile `DiagnosticPatchSpec`."""
    resolved_lang = language or (clean_clip.language if clean_clip is not None else "zh")

    # Tier 1 (<50ms)
    t1_violations = run_tier1_constitutional_gate(
        artifact.html_code,
        language=resolved_lang,
        rule_immunizer=rule_immunizer,
        cue=cue,
    )
    if t1_violations and stop_on_tier1_failure:
        return compile_diagnostic_patch(
            cue_id=artifact.cue_id,
            round_index=round_index,
            hard_violations=t1_violations,
            dimension_scores={},
            total_score=0.0,
            art_direction=art_direction,
            cue=cue,
            max_rounds=max_rounds,
        )

    # Tier 2 (<300ms)
    t2_violations, t2_telemetry = run_tier2_dom_geometry_gate(
        artifact,
        cue=cue,
        clean_clip=clean_clip,
        footage_profile=footage_profile,
        art_direction=art_direction,
        rule_immunizer=rule_immunizer,
    )
    combined_hard = t1_violations + t2_violations
    if combined_hard:
        return compile_diagnostic_patch(
            cue_id=artifact.cue_id,
            round_index=round_index,
            hard_violations=combined_hard,
            dimension_scores={},
            total_score=0.0,
            art_direction=art_direction,
            cue=cue,
            max_rounds=max_rounds,
        )

    # Tier 3 (4-Frame Whole-Timeline Viewer-Perspective Art Critic)
    dim_scores, total_score, _ = run_tier3_viewer_vlm_critic(
        artifact,
        cue=cue,
        clean_clip=clean_clip,
        footage_profile=footage_profile,
        art_direction=art_direction,
        tier2_telemetry=t2_telemetry,
        strip_output_path=strip_output_path,
        vlm_critic_fn=vlm_critic_fn,
        enable_live_vlm=enable_live_vlm,
    )
    return compile_diagnostic_patch(
        cue_id=artifact.cue_id,
        round_index=round_index,
        hard_violations=[],
        dimension_scores=dim_scores,
        total_score=total_score,
        art_direction=art_direction,
        cue=cue,
        max_rounds=max_rounds,
    )


run_stage5_gate = evaluate_cue_gate


__all__ = [
    "CAPTION_SAFE_CEILING_Y",
    "STAGE_H",
    "STAGE_W",
    "TIER2_SEEK_PHASES",
    "StageMode",
    "build_4frame_viewer_composite_strip",
    "compute_cjk_ratio",
    "evaluate_cue_gate",
    "map_face_sample_to_1080x1920",
    "rect_iou",
    "run_stage5_gate",
    "run_tier1_constitutional_gate",
    "run_tier2_dom_geometry_gate",
    "run_tier3_viewer_vlm_critic",
    "score_viewer_aesthetic_deterministic",
    "wcag_contrast_ratio",
]
