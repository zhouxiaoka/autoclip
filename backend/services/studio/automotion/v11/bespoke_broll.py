"""Zero-Template Bespoke Code2Motion Auto B-Roll Engine for AutoMotion v12.

Replaces fixed 3D cutaway templates with a story-driven, zero-template pipeline:
1. Story Moment Planner: reads word-level subtitle cues and selects 0-2 truly worthy
   3.5-4.5s visual-metaphor moments (turning point, concrete data, core mechanism).
   Returns 0 moments when no beat merits a cutaway ("better none than generic").
2. Pluggable Bespoke Scene Generator: writes a 100% standalone, offline `scene.html`
   (`1920x1080` or `1080x1920`, deterministic `window.__setTime(t)`, local OFL 1.1
   editorial fonts, zero CDN, explicit anti-template rules) across `codex_cli`,
   `openai`, `gemini`, or `anthropic` backends.
3. Render -> 3-Frame Visual Self-Critique -> Polish Loop:
   - Offline Playwright Chromium sandbox (blocks external network requests)
   - Captures 3 preview frames (`t=0.8s, 2.0s, 3.4s`), checks non-black / non-flat
     luminance variance & zero JS `pageerror`
   - Optional 1-round multimodal visual critique & auto-polish
   - Deterministic 30fps frame-by-frame FFmpeg render with semantic SHA-256 caching
   - Safe degradation: any missing runtime/key/error degrades cleanly to A-Roll.

Strict portable-Python contract: stdlib-only at import time; Playwright is lazy-imported.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Literal
from urllib import error as url_error
from urllib import request as url_request

from backend.utils.ffmpeg_utils import get_ffmpeg_path
from backend.services.studio.automotion.v11.editorial_fonts import build_editorial_font_face_css
from backend.services.studio.automotion.v11.editorial_recipes import snap_beat_to_trigger_word
from backend.services.studio.automotion.v11.html_overlay import SubtitleCue

logger = logging.getLogger(__name__)

BespokeBackend = Literal["auto", "codex_cli", "openai", "gemini", "anthropic"]
BespokeTone = Literal["dark", "light"]

DEFAULT_PREVIEW_OFFSETS: tuple[float, float, float] = (0.8, 2.0, 3.4)
MIN_CLIP_DURATION_FOR_BROLL_SEC = 12.0
MIN_MOMENT_DURATION_SEC = 3.5
MAX_MOMENT_DURATION_SEC = 4.5
MIN_MOMENT_GAP_SEC = 10.0
MAX_BESPOKE_MOMENTS = 2

_EXTERNAL_URL_RE = re.compile(
    r"""(?:https?://|(?<![:/\w])//(?!/))(?!(?:localhost|127\.0\.0\.1)\b)[^\s"'`<>)]+""",
    re.IGNORECASE,
)
_SET_TIME_RE = re.compile(
    r"""(?:window\.__setTime\s*=|function\s+__setTime\s*\(|(?:const|let|var)\s+__setTime\s*=)""",
)
_HTML_FENCE_RE = re.compile(r"```(?:html)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

_STRONG_SIGNAL_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|x|倍|亿|万|千|million|billion|thousand|years?|年|美元|元|\$))"
    r"|\b(?:instead|actually|turns?\s+out|secret|compound(?:ing|ed)?|exponential|paradox|collapse|shift|mechanism|system|versus|vs\.?)\b"
    r"|(?:其实|但是|本质|关键|核心|转折|复利|指数|背后|机制|对比|反而|真相|结构)",
    re.IGNORECASE,
)

ANTI_TEMPLATE_FORBIDDEN_RULES = (
    "FORBIDDEN: Generic floating orange spheres, generic orbital rings, generic 3-layer glass squares/plates, "
    "generic bar charts, generic PPT slides/cards, or ClipArt icons. "
    "REQUIRED: Invent a one-of-a-kind, story-specific cinematic 3D/2D visual metaphor that could ONLY belong "
    "to this exact spoken beat."
)


@dataclass(frozen=True)
class BespokeMoment:
    """One planned 3.5-4.5s bespoke visual-metaphor B-Roll window."""

    beat_id: str
    start: float
    end: float
    spoken_text: str
    visual_concept: str
    kicker: str = ""
    headline: str = ""
    tone: BespokeTone = "dark"
    trigger_word: str = ""
    cache_key: str = ""

    @property
    def duration(self) -> float:
        return round(max(0.0, self.end - self.start), 3)


@dataclass(frozen=True)
class ContractCheckResult:
    """Result of validating a generated standalone `scene.html`."""

    ok: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class FrameSanityReport:
    """Lightweight luma/variance sanity check for a rendered preview frame."""

    t_sec: float
    ok: bool
    mean_luma: float
    std_luma: float
    reason: str = ""


@dataclass(frozen=True)
class BespokeRenderResult:
    """Output of rendering (or cache-hitting / safely degrading) a BespokeMoment."""

    moment: BespokeMoment
    mp4_path: Path | None
    scene_html_path: Path | None = None
    preview_paths: tuple[Path, ...] = ()
    tone: BespokeTone = "dark"
    backend: str = ""
    critique_rounds: int = 0
    from_cache: bool = False
    error: str | None = None


def compute_moment_cache_key(
    *,
    spoken_text: str,
    visual_concept: str,
    aspect: Literal["16:9", "9:16"],
    duration: float,
    tone: BespokeTone,
) -> str:
    """Deterministic SHA-256 semantic cache key for reusing verified bespoke B-Roll renders."""
    payload = json.dumps(
        {
            "v": 1,
            "spoken": re.sub(r"\s+", " ", spoken_text.strip()),
            "concept": re.sub(r"\s+", " ", visual_concept.strip()),
            "aspect": aspect,
            "duration": round(duration, 2),
            "tone": tone,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def resolve_bespoke_backend(
    preferred: BespokeBackend = "auto",
    *,
    openai_key: str = "",
    gemini_key: str = "",
    anthropic_key: str = "",
    codex_bin: str | None = None,
) -> str | None:
    """Resolve the active bespoke scene generation backend, or None if unavailable."""
    resolved_codex = codex_bin if codex_bin is not None else shutil.which("codex")
    available: dict[str, bool] = {
        "codex_cli": bool(resolved_codex),
        "openai": bool(openai_key.strip()),
        "gemini": bool(gemini_key.strip()),
        "anthropic": bool(anthropic_key.strip()),
    }
    if preferred != "auto":
        return preferred if available.get(preferred) else None
    for candidate in ("codex_cli", "openai", "gemini", "anthropic"):
        if available[candidate]:
            return candidate
    return None


def validate_scene_html_contract(html: str) -> ContractCheckResult:
    """Verify standalone offline determinism contract for a generated `scene.html`."""
    errors: list[str] = []
    warnings: list[str] = []
    text = (html or "").strip()
    if not text:
        return ContractCheckResult(ok=False, errors=("empty_html",))

    lower = text.lower()
    if not any(tag in lower for tag in ("<!doctype html", "<html", "<canvas", "<svg")):
        errors.append("missing_html_root")

    if not _SET_TIME_RE.search(text):
        errors.append("missing_set_time_clock")

    ext_urls = _EXTERNAL_URL_RE.findall(text)
    if ext_urls:
        errors.append(f"external_network_url_forbidden:{ext_urls[0][:80]}")

    if any(token in lower for token in ("fetch(", "xmlhttprequest", "websocket(")):
        errors.append("network_api_forbidden")

    if "requestanimationframe" in lower and "window.__settime" not in lower:
        warnings.append("raf_without_explicit_window_settime")

    return ContractCheckResult(ok=not errors, errors=tuple(errors), warnings=tuple(warnings))


def extract_html_document(raw: str) -> str:
    """Extract clean HTML source from raw LLM/CLI output (handles markdown code fences)."""
    text = (raw or "").strip()
    m = _HTML_FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()
    idx_doc = text.lower().find("<!doctype html")
    if idx_doc >= 0:
        return text[idx_doc:].strip()
    idx_html = text.lower().find("<html")
    if idx_html >= 0:
        return text[idx_html:].strip()
    return text


def build_bespoke_scene_prompt(
    moment: BespokeMoment,
    *,
    aspect: Literal["16:9", "9:16"],
    font_css_href: str = "",
) -> str:
    """Build the unified anti-template Bespoke Code2Motion prompt."""
    width, height = (1080, 1920) if aspect == "9:16" else (1920, 1080)
    bg_hint = (
        "Warm dark editorial cinema space (#0B0D12 - #141822) with crisp high-contrast lighting"
        if moment.tone == "dark"
        else "Warm editorial paper/alabaster space (#F5F1E8 - #EBE5D8) with deep charcoal ink (#14161B)"
    )
    font_line = (
        f'Include `<link rel="stylesheet" href="{font_css_href}">` for offline Instrument Serif / Inter / JetBrains Mono.'
        if font_css_href
        else "Use inline `@font-face` / system serif + sans + monospace fonts; ZERO external CDN or Google Fonts URLs."
    )
    return (
        "You are an Academy-Award-caliber Motion Director & Creative Technologist "
        "(New York Times Visual Investigations + Ordinary Folk + Apple Films level).\n"
        f"Create ONE 100% standalone, offline `scene.html` for a {moment.duration:.2f}-second "
        f"{width}x{height} bespoke visual storytelling B-Roll cutaway.\n\n"
        f"Spoken beat ({moment.start:.2f}s..{moment.end:.2f}s): {moment.spoken_text!r}\n"
        f"Visual metaphor concept: {moment.visual_concept}\n"
        f"Optional restrained label: kicker={moment.kicker!r}, headline={moment.headline!r}\n"
        f"Palette & tone ({moment.tone}): {bg_hint}\n\n"
        "STRICT ANTI-TEMPLATE RULE:\n"
        f"- {ANTI_TEMPLATE_FORBIDDEN_RULES}\n"
        "- Reserve bottom 18% of canvas clean for frameless subtitles.\n\n"
        "TECHNICAL CONTRACT (MANDATORY):\n"
        f"1. Canvas/viewport size strictly {width}x{height}, zero scrollbars (`margin:0;overflow:hidden`).\n"
        f"2. 100% OFFLINE: zero `http://` or `https://` URLs, zero CDN scripts, zero fetch/XHR. {font_line}\n"
        f"3. Deterministic clock: define `window.__setTime = function(t) {{ ... }}` for `t` in `[0.0, {moment.duration:.2f}]` "
        "that synchronously renders the exact frame at timestamp `t` (no uncontrolled wall-clock drift).\n"
        "4. Prefer pure Canvas2D 3D projection or crisp SVG/CSS with tactile lighting, depth, and restrained typography.\n"
        "Return ONLY the complete `scene.html` source."
    )


def _extract_trigger_word(text: str) -> str:
    """Pick a concrete noun/number token from spoken text for millisecond trigger snapping."""
    m_num = re.search(r"\d+(?:\.\d+)?(?:%|x|倍|亿|万)?", text)
    if m_num:
        return m_num.group(0)
    words = [w for w in re.findall(r"[A-Za-z]{4,}|[\u4e00-\u9fff]{2,4}", text) if w.lower() not in {"this", "that", "with", "from", "have", "were", "they", "what", "when", "then"}]
    return words[0] if words else ""


def _score_cue_for_metaphor(cue: SubtitleCue, duration_sec: float) -> float:
    """Score a cue's visual-metaphor worthiness (0..10). Selective by design."""
    if cue.start < 2.5 or cue.start > duration_sec - 4.8:
        return 0.0
    text = (cue.text or "").strip()
    if len(text) < 8:
        return 0.0
    matches = _STRONG_SIGNAL_RE.findall(text)
    if not matches:
        return 0.0
    score = 3.0 + min(4.0, len(matches) * 2.0)
    if re.search(r"\d", text):
        score += 1.5
    if len(text) >= 18:
        score += 1.0
    return score


def plan_bespoke_story_moments(
    cues: list[SubtitleCue],
    *,
    duration_sec: float,
    title: str = "",
    genre: str = "",
    aspect: Literal["16:9", "9:16"] = "16:9",
    cluttered: bool = False,
    blocked_windows: tuple[tuple[float, float], ...] = (),
    max_moments: int = MAX_BESPOKE_MOMENTS,
    llm_planner: Callable[..., list[dict[str, Any]] | None] | None = None,
) -> tuple[BespokeMoment, ...]:
    """Select 0-2 truly worthy 3.5-4.5s visual-metaphor moments from word-level subtitles.

    Strict selectivity ("宁缺毋滥"):
    - Clips under 12s, cluttered/slide-heavy clips, or clips without clear narrative/data/
      mechanism highlights return `()` (0 B-Roll).
    - Every selected moment is clamped to `[3.5s, 4.5s]`, spaced >= 10s apart, avoids
      `blocked_windows`, and snaps to word-level `trigger_word` timestamps when available.
    """
    if not cues or duration_sec < MIN_CLIP_DURATION_FOR_BROLL_SEC or cluttered or max_moments <= 0:
        return ()

    cap = min(max_moments, MAX_BESPOKE_MOMENTS)
    candidates: list[dict[str, Any]] = []

    if llm_planner is not None:
        try:
            raw = llm_planner(cues=cues, duration_sec=duration_sec, title=title, genre=genre, aspect=aspect, max_moments=cap)
            if isinstance(raw, list):
                candidates = [item for item in raw if isinstance(item, dict)]
        except Exception as exc:  # noqa: BLE001
            logger.debug("Bespoke LLM moment planner fell back (%s)", type(exc).__name__)

    if not candidates:
        scored: list[tuple[float, SubtitleCue]] = []
        for cue in cues:
            sc = _score_cue_for_metaphor(cue, duration_sec)
            if sc >= 5.0:
                scored.append((sc, cue))
        scored.sort(key=lambda pair: (-pair[0], pair[1].start))
        for _, cue in scored:
            window_cues = [c.text.strip() for c in cues if c.end > cue.start and c.start < cue.start + 4.0]
            spoken = " ".join(t for t in window_cues if t)[:240]
            trig = _extract_trigger_word(cue.text)
            candidates.append(
                {
                    "start": cue.start,
                    "end": min(duration_sec - 0.6, cue.start + 4.0),
                    "spoken_text": spoken or cue.text.strip(),
                    "visual_concept": f"Bespoke editorial visual metaphor illustrating: {(spoken or cue.text).strip()[:120]}",
                    "kicker": (genre or "STORY BEAT").upper()[:24],
                    "headline": (title or cue.text.strip())[:32],
                    "tone": "dark",
                    "trigger_word": trig,
                }
            )

    approved: list[BespokeMoment] = []
    for idx, item in enumerate(candidates):
        if len(approved) >= cap:
            break
        raw_start = float(item.get("start", 0.0))
        raw_end = float(item.get("end", raw_start + 4.0))
        dur = max(MIN_MOMENT_DURATION_SEC, min(MAX_MOMENT_DURATION_SEC, raw_end - raw_start))

        trig = str(item.get("trigger_word") or "").strip()
        if trig:
            snapped = snap_beat_to_trigger_word(trig, raw_start, cues, pre_roll_sec=0.08)
            if snapped is not None:
                raw_start = snapped

        start = round(max(1.5, min(duration_sec - dur - 0.5, raw_start)), 2)
        end = round(start + dur, 2)
        if end > duration_sec - 0.4 or end - start < MIN_MOMENT_DURATION_SEC - 0.05:
            continue
        if any(start < b_end and b_start < end for b_start, b_end in blocked_windows):
            continue
        if any(abs(start - prev.start) < MIN_MOMENT_GAP_SEC or (start < prev.end + 1.0 and prev.start < end + 1.0) for prev in approved):
            continue

        spoken_text = str(item.get("spoken_text") or "").strip()
        if not spoken_text:
            spoken_text = " ".join(c.text.strip() for c in cues if c.end > start and c.start < end)[:240]
        concept = str(item.get("visual_concept") or "").strip() or f"Bespoke visual metaphor for: {spoken_text[:120]}"
        tone: BespokeTone = "light" if str(item.get("tone") or "dark").strip().lower() == "light" else "dark"
        cache_key = compute_moment_cache_key(
            spoken_text=spoken_text,
            visual_concept=concept,
            aspect=aspect,
            duration=end - start,
            tone=tone,
        )
        approved.append(
            BespokeMoment(
                beat_id=f"bespoke_{idx}",
                start=start,
                end=end,
                spoken_text=spoken_text,
                visual_concept=concept,
                kicker=str(item.get("kicker") or "")[:28],
                headline=str(item.get("headline") or "")[:36],
                tone=tone,
                trigger_word=trig,
                cache_key=cache_key,
            )
        )

    return tuple(sorted(approved, key=lambda m: m.start))


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], *, timeout: int = 90) -> dict[str, Any]:
    req = url_request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with url_request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call_codex_cli(
    prompt: str,
    *,
    work_dir: Path,
    model: str = "gpt-6.3-astra",
    image_paths: tuple[Path, ...] = (),
    timeout: int = 180,
) -> str:
    codex_bin = shutil.which("codex")
    if not codex_bin:
        raise RuntimeError("codex_cli_not_found")
    out_file = work_dir / "codex_last_msg.txt"
    cmd = [
        codex_bin,
        "exec",
        "--skip-git-repo-check",
        "-m",
        model,
        "-o",
        str(out_file),
    ]
    for img in image_paths:
        if img.is_file():
            cmd.extend(["-i", str(img)])
    cmd.append(prompt)
    proc = subprocess.run(cmd, cwd=str(work_dir), capture_output=True, text=True, timeout=timeout, check=False)
    if out_file.is_file():
        return out_file.read_text(encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"codex_cli_failed:{proc.returncode}")
    return proc.stdout


def _call_openai_backend(
    prompt: str,
    *,
    api_key: str,
    api_base: str = "https://api.openai.com/v1",
    model: str = "gpt-4.1",
    image_paths: tuple[Path, ...] = (),
) -> str:
    content: Any = prompt
    if image_paths:
        parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for img in image_paths:
            if img.is_file():
                b64 = base64.b64encode(img.read_bytes()).decode("ascii")
                parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        content = parts
    base = api_base.rstrip("/")
    data = _post_json(
        f"{base}/chat/completions",
        {
            "model": model,
            "temperature": 0.4,
            "messages": [{"role": "user", "content": content}],
        },
        {"Authorization": f"Bearer {api_key}"},
    )
    return str(data["choices"][0]["message"]["content"] or "")


def _call_gemini_backend(
    prompt: str,
    *,
    api_key: str,
    model: str = "gemini-2.5-pro",
    image_paths: tuple[Path, ...] = (),
) -> str:
    parts: list[dict[str, Any]] = [{"text": prompt}]
    for img in image_paths:
        if img.is_file():
            parts.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.b64encode(img.read_bytes()).decode("ascii"),
                    }
                }
            )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    data = _post_json(url, {"contents": [{"parts": parts}]}, {})
    cand = data["candidates"][0]["content"]["parts"]
    return "".join(str(p.get("text") or "") for p in cand)


def _call_anthropic_backend(
    prompt: str,
    *,
    api_key: str,
    model: str = "claude-sonnet-4-20250514",
    image_paths: tuple[Path, ...] = (),
) -> str:
    content: list[dict[str, Any]] = []
    for img in image_paths:
        if img.is_file():
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(img.read_bytes()).decode("ascii"),
                    },
                }
            )
    content.append({"type": "text", "text": prompt})
    data = _post_json(
        "https://api.anthropic.com/v1/messages",
        {
            "model": model,
            "max_tokens": 8192,
            "messages": [{"role": "user", "content": content}],
        },
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
    )
    return "".join(str(b.get("text") or "") for b in data.get("content", []) if b.get("type") == "text")


def _inject_offline_editorial_fonts(html: str, work_dir: Path) -> str:
    """Ensure local OFL 1.1 editorial fonts are available offline via local `fonts.css`."""
    font_css = build_editorial_font_face_css()
    if not font_css:
        return html
    fonts_file = work_dir / "fonts.css"
    fonts_file.write_text(font_css, encoding="utf-8")
    link_tag = f'<link rel="stylesheet" href="{fonts_file.resolve().as_uri()}">'
    if fonts_file.name in html:
        return html
    if "</head>" in html.lower():
        return re.sub(r"</head>", f"{link_tag}\n</head>", html, count=1, flags=re.IGNORECASE)
    return f"{link_tag}\n{html}"


def generate_bespoke_scene_html(
    moment: BespokeMoment,
    *,
    aspect: Literal["16:9", "9:16"],
    work_dir: Path,
    backend: BespokeBackend = "auto",
    openai_key: str = "",
    openai_base: str = "https://api.openai.com/v1",
    gemini_key: str = "",
    anthropic_key: str = "",
    codex_model: str = "gpt-6.3-astra",
    custom_generator: Callable[[str, str], str] | None = None,
) -> tuple[str | None, str, str | None]:
    """Generate standalone offline `scene.html` via pluggable backend.

    Returns `(html_or_none, resolved_backend_name, error_or_none)`.
    """
    resolved = resolve_bespoke_backend(
        backend,
        openai_key=openai_key,
        gemini_key=gemini_key,
        anthropic_key=anthropic_key,
    )
    if resolved is None and custom_generator is None:
        return None, "", "no_bespoke_backend_available"

    active_backend = resolved or str(backend)
    fonts_file = work_dir / "fonts.css"
    font_css = build_editorial_font_face_css()
    if font_css:
        fonts_file.write_text(font_css, encoding="utf-8")
    prompt = build_bespoke_scene_prompt(
        moment,
        aspect=aspect,
        font_css_href=fonts_file.resolve().as_uri() if font_css else "",
    )
    try:
        if custom_generator is not None:
            raw = custom_generator(prompt, active_backend)
        elif active_backend == "codex_cli":
            raw = _call_codex_cli(prompt, work_dir=work_dir, model=codex_model)
        elif active_backend == "openai":
            raw = _call_openai_backend(prompt, api_key=openai_key, api_base=openai_base)
        elif active_backend == "gemini":
            raw = _call_gemini_backend(prompt, api_key=gemini_key)
        elif active_backend == "anthropic":
            raw = _call_anthropic_backend(prompt, api_key=anthropic_key)
        else:
            return None, active_backend, f"unsupported_backend:{active_backend}"
    except (RuntimeError, OSError, url_error.URLError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        logger.debug("Bespoke scene generation failed (%s: %s)", active_backend, type(exc).__name__)
        return None, active_backend, f"generation_failed:{type(exc).__name__}"

    html = _inject_offline_editorial_fonts(extract_html_document(raw), work_dir)
    check = validate_scene_html_contract(html)
    if not check.ok:
        return None, active_backend, f"contract_failed:{','.join(check.errors)}"
    return html, active_backend, None


def _compute_preview_timestamps(duration: float) -> tuple[float, float, float]:
    """Map canonical (0.8s, 2.0s, 3.4s) preview points to any 3.5-4.5s duration."""
    if abs(duration - 4.0) <= 0.15:
        return DEFAULT_PREVIEW_OFFSETS
    return (
        round(max(0.2, duration * 0.20), 2),
        round(max(0.5, duration * 0.50), 2),
        round(max(0.8, min(duration - 0.2, duration * 0.85)), 2),
    )


def _capture_preview_frames_and_sanity(
    scene_html_path: Path,
    *,
    width: int,
    height: int,
    timestamps: tuple[float, float, float],
    out_dir: Path,
) -> tuple[tuple[Path, ...], tuple[FrameSanityReport, ...], list[str]]:
    """Render 3 preview PNGs in an offline Playwright Chromium sandbox and inspect frame luma/errors."""
    from playwright.sync_api import sync_playwright

    page_errors: list[str] = []
    preview_paths: list[Path] = []
    reports: list[FrameSanityReport] = []

    from backend.services.studio.automotion.v11.html_overlay import _chromium_launch_kwargs

    launch_kwargs = _chromium_launch_kwargs()
    launch_args = list(launch_kwargs.get("args") or [])
    if "--allow-file-access-from-files" not in launch_args:
        launch_args.append("--allow-file-access-from-files")
    launch_kwargs["args"] = launch_args

    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        try:
            page = browser.new_page(viewport={"width": width, "height": height})

            def _offline_guard(route: Any) -> None:
                url = str(route.request.url or "")
                if url.startswith(("file://", "data:", "blob:", "about:")):
                    route.continue_()
                else:
                    page_errors.append(f"blocked_external_request:{url[:80]}")
                    route.abort()

            page.route("**/*", _offline_guard)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(scene_html_path.resolve().as_uri(), wait_until="load")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")

            for idx, t_sec in enumerate(timestamps):
                png_path = out_dir / f"preview_{idx}_{int(round(t_sec * 10)):02d}.png"
                stats = page.evaluate(
                    """(t) => {
                        if (typeof window.__setTime !== 'function') {
                            throw new Error('window.__setTime is not a function');
                        }
                        window.__setTime(t);
                        const canvas = document.querySelector('canvas');
                        if (!canvas) {
                            return { hasCanvas: false, mean: 128, std: 32, dataUrl: '' };
                        }
                        const probe = document.createElement('canvas');
                        probe.width = 24;
                        probe.height = 14;
                        const ctx = probe.getContext('2d');
                        ctx.drawImage(canvas, 0, 0, 24, 14);
                        const data = ctx.getImageData(0, 0, 24, 14).data;
                        let sum = 0, sumSq = 0, n = data.length / 4;
                        for (let i = 0; i < data.length; i += 4) {
                            const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
                            sum += lum;
                            sumSq += lum * lum;
                        }
                        const mean = sum / n;
                        const std = Math.sqrt(Math.max(0, sumSq / n - mean * mean));
                        return { hasCanvas: true, mean, std, dataUrl: canvas.toDataURL('image/png') };
                    }""",
                    t_sec,
                )
                if stats.get("hasCanvas") and stats.get("dataUrl"):
                    raw_b64 = str(stats["dataUrl"]).split(",", 1)[1]
                    png_path.write_bytes(base64.b64decode(raw_b64))
                else:
                    page.screenshot(path=str(png_path), type="png")
                mean_luma = float(stats.get("mean", 0.0))
                std_luma = float(stats.get("std", 0.0))
                ok = True
                reason = ""
                if mean_luma < 3.0 and std_luma < 2.0:
                    ok = False
                    reason = "black_frame"
                elif std_luma < 1.5:
                    ok = False
                    reason = "flat_uniform_frame"
                preview_paths.append(png_path)
                reports.append(FrameSanityReport(t_sec=t_sec, ok=ok, mean_luma=round(mean_luma, 2), std_luma=round(std_luma, 2), reason=reason))
        finally:
            browser.close()

    return tuple(preview_paths), tuple(reports), page_errors


def _critique_and_polish_once(
    moment: BespokeMoment,
    scene_html: str,
    preview_paths: tuple[Path, ...],
    *,
    backend: str,
    work_dir: Path,
    openai_key: str = "",
    openai_base: str = "https://api.openai.com/v1",
    gemini_key: str = "",
    anthropic_key: str = "",
    codex_model: str = "gpt-6.3-astra",
    custom_critic: Callable[[str, tuple[Path, ...], str], str | None] | None = None,
) -> str | None:
    """Run 1 multimodal visual self-critique round on the 3 preview frames.

    Returns patched `scene.html` if improvements are needed and valid, else `None` (keep current).
    """
    critique_prompt = (
        "Inspect these 3 preview frames (t=0.8s, 2.0s, 3.4s) of your bespoke B-Roll `scene.html`.\n"
        f"Story beat: {moment.spoken_text!r}\n"
        f"Visual metaphor: {moment.visual_concept}\n"
        "Check: (1) zero clipping/overlap with bottom 18% subtitle band, (2) crisp legibility & contrast, "
        "(3) rich depth & zero generic template look, (4) smooth progression across the 3 frames.\n"
        "If the frames already look cinema-grade, reply with ONLY `PASS`.\n"
        "Otherwise, return ONLY the complete improved offline `scene.html`.\n\n"
        f"Current scene.html:\n```html\n{scene_html[:14000]}\n```"
    )
    try:
        if custom_critic is not None:
            raw = custom_critic(critique_prompt, preview_paths, backend)
        elif backend == "codex_cli":
            raw = _call_codex_cli(critique_prompt, work_dir=work_dir, model=codex_model, image_paths=preview_paths)
        elif backend == "openai" and openai_key:
            raw = _call_openai_backend(critique_prompt, api_key=openai_key, api_base=openai_base, image_paths=preview_paths)
        elif backend == "gemini" and gemini_key:
            raw = _call_gemini_backend(critique_prompt, api_key=gemini_key, image_paths=preview_paths)
        elif backend == "anthropic" and anthropic_key:
            raw = _call_anthropic_backend(critique_prompt, api_key=anthropic_key, image_paths=preview_paths)
        else:
            return None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Bespoke visual self-critique skipped (%s)", type(exc).__name__)
        return None

    if not raw or raw.strip().upper().startswith("PASS"):
        return None
    patched = _inject_offline_editorial_fonts(extract_html_document(raw), work_dir)
    if not validate_scene_html_contract(patched).ok:
        return None
    return patched


def _render_scene_html_to_mp4(
    scene_html_path: Path,
    output_mp4: Path,
    *,
    width: int,
    height: int,
    duration: float,
    fps: float = 30.0,
) -> Path:
    """Deterministically render `scene.html` via Playwright Chromium -> FFmpeg MP4."""
    from playwright.sync_api import sync_playwright

    total_frames = max(1, int(round(duration * fps)))
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            get_ffmpeg_path(),
            "-loglevel",
            "error",
            "-y",
            "-f",
            "image2pipe",
            "-framerate",
            f"{fps:.3f}",
            "-vcodec",
            "png",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--allow-file-access-from-files"])
            try:
                page = browser.new_page(viewport={"width": width, "height": height})
                page.route(
                    "**/*",
                    lambda route: route.continue_()
                    if str(route.request.url or "").startswith(("file://", "data:", "blob:", "about:"))
                    else route.abort(),
                )
                page.goto(scene_html_path.resolve().as_uri(), wait_until="load")
                page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
                has_canvas = bool(page.evaluate("() => Boolean(document.querySelector('canvas'))"))
                for frame_idx in range(total_frames):
                    t_sec = frame_idx / fps
                    if has_canvas:
                        data_url = page.evaluate(
                            "t => { window.__setTime(t); return document.querySelector('canvas').toDataURL('image/png'); }",
                            t_sec,
                        )
                        png_bytes = base64.b64decode(str(data_url).split(",", 1)[1])
                    else:
                        page.evaluate("t => window.__setTime(t)", t_sec)
                        png_bytes = page.screenshot(type="png")
                    proc.stdin.write(png_bytes)
            finally:
                browser.close()
    finally:
        proc.stdin.close()
    if proc.wait(timeout=180) != 0 or not output_mp4.is_file():
        raise RuntimeError("bespoke_ffmpeg_encode_failed")
    return output_mp4


def default_bespoke_cache_dir() -> Path:
    """Isolated cache directory for semantic bespoke B-Roll MP4 reuse."""
    env_dir = os.environ.get("AUTOCLIP_BESPOKE_BROLL_CACHE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(tempfile.gettempdir()) / "autoclip_bespoke_broll_cache"


def render_and_critique_bespoke_broll(
    moment: BespokeMoment,
    *,
    aspect: Literal["16:9", "9:16"],
    work_dir: Path,
    fps: float = 30.0,
    backend: BespokeBackend = "auto",
    openai_key: str = "",
    openai_base: str = "https://api.openai.com/v1",
    gemini_key: str = "",
    anthropic_key: str = "",
    codex_model: str = "gpt-6.3-astra",
    enable_visual_critique: bool = True,
    cache_dir: Path | str | None = None,
    custom_generator: Callable[[str, str], str] | None = None,
    custom_critic: Callable[[str, tuple[Path, ...], str], str | None] | None = None,
    preview_renderer: Callable[..., tuple[tuple[Path, ...], tuple[FrameSanityReport, ...], list[str]]] | None = None,
    video_renderer: Callable[..., Path] | None = None,
) -> BespokeRenderResult:
    """End-to-end Generate -> 3-Frame Preview & Critique -> Deterministic Render with semantic cache.

    Never raises on runtime/network/LLM failures: returns `BespokeRenderResult(mp4_path=None, error=...)`
    so the host A-Roll pipeline degrades cleanly.
    """
    cache_root = Path(cache_dir) if cache_dir is not None else default_bespoke_cache_dir()
    cache_key = moment.cache_key or compute_moment_cache_key(
        spoken_text=moment.spoken_text,
        visual_concept=moment.visual_concept,
        aspect=aspect,
        duration=moment.duration,
        tone=moment.tone,
    )
    cached_mp4 = cache_root / f"bespoke_{cache_key}.mp4"
    if cached_mp4.is_file() and cached_mp4.stat().st_size > 0:
        return BespokeRenderResult(
            moment=moment,
            mp4_path=cached_mp4,
            tone=moment.tone,
            backend="cache",
            from_cache=True,
        )

    scene_dir = work_dir / f"bespoke_{moment.beat_id}"
    scene_dir.mkdir(parents=True, exist_ok=True)
    width, height = (1080, 1920) if aspect == "9:16" else (1920, 1080)

    html, active_backend, gen_err = generate_bespoke_scene_html(
        moment,
        aspect=aspect,
        work_dir=scene_dir,
        backend=backend,
        openai_key=openai_key,
        openai_base=openai_base,
        gemini_key=gemini_key,
        anthropic_key=anthropic_key,
        codex_model=codex_model,
        custom_generator=custom_generator,
    )
    if html is None:
        return BespokeRenderResult(moment=moment, mp4_path=None, tone=moment.tone, backend=active_backend, error=gen_err)

    scene_html_path = scene_dir / "scene.html"
    scene_html_path.write_text(html, encoding="utf-8")

    timestamps = _compute_preview_timestamps(moment.duration)
    run_preview = preview_renderer or _capture_preview_frames_and_sanity
    run_video = video_renderer or _render_scene_html_to_mp4

    try:
        preview_paths, reports, page_errors = run_preview(
            scene_html_path,
            width=width,
            height=height,
            timestamps=timestamps,
            out_dir=scene_dir,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Bespoke preview render failed (%s)", type(exc).__name__)
        return BespokeRenderResult(
            moment=moment,
            mp4_path=None,
            scene_html_path=scene_html_path,
            tone=moment.tone,
            backend=active_backend,
            error=f"preview_render_failed:{type(exc).__name__}",
        )

    critique_rounds = 0
    if enable_visual_critique and preview_paths:
        patched = _critique_and_polish_once(
            moment,
            html,
            preview_paths,
            backend=active_backend,
            work_dir=scene_dir,
            openai_key=openai_key,
            openai_base=openai_base,
            gemini_key=gemini_key,
            anthropic_key=anthropic_key,
            codex_model=codex_model,
            custom_critic=custom_critic,
        )
        if patched is not None:
            critique_rounds = 1
            scene_html_path.write_text(patched, encoding="utf-8")
            try:
                preview_paths, reports, page_errors = run_preview(
                    scene_html_path,
                    width=width,
                    height=height,
                    timestamps=timestamps,
                    out_dir=scene_dir,
                )
            except Exception as exc:  # noqa: BLE001
                return BespokeRenderResult(
                    moment=moment,
                    mp4_path=None,
                    scene_html_path=scene_html_path,
                    preview_paths=preview_paths,
                    tone=moment.tone,
                    backend=active_backend,
                    critique_rounds=critique_rounds,
                    error=f"polished_preview_failed:{type(exc).__name__}",
                )

    if page_errors:
        return BespokeRenderResult(
            moment=moment,
            mp4_path=None,
            scene_html_path=scene_html_path,
            preview_paths=preview_paths,
            tone=moment.tone,
            backend=active_backend,
            critique_rounds=critique_rounds,
            error=f"page_errors:{page_errors[0][:100]}",
        )
    bad_frames = [r for r in reports if not r.ok]
    if bad_frames:
        return BespokeRenderResult(
            moment=moment,
            mp4_path=None,
            scene_html_path=scene_html_path,
            preview_paths=preview_paths,
            tone=moment.tone,
            backend=active_backend,
            critique_rounds=critique_rounds,
            error=f"frame_sanity_failed:{bad_frames[0].reason}@{bad_frames[0].t_sec}s",
        )

    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        tmp_mp4 = scene_dir / f"bespoke_{cache_key}.mp4"
        rendered_mp4 = run_video(
            scene_html_path,
            tmp_mp4,
            width=width,
            height=height,
            duration=moment.duration,
            fps=fps,
        )
        if rendered_mp4.resolve() != cached_mp4.resolve():
            shutil.copy2(rendered_mp4, cached_mp4)
        return BespokeRenderResult(
            moment=moment,
            mp4_path=cached_mp4,
            scene_html_path=scene_html_path,
            preview_paths=preview_paths,
            tone=moment.tone,
            backend=active_backend,
            critique_rounds=critique_rounds,
            from_cache=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Bespoke full video render failed (%s)", type(exc).__name__)
        return BespokeRenderResult(
            moment=moment,
            mp4_path=None,
            scene_html_path=scene_html_path,
            preview_paths=preview_paths,
            tone=moment.tone,
            backend=active_backend,
            critique_rounds=critique_rounds,
            error=f"video_render_failed:{type(exc).__name__}",
        )
