"""V3 Automated Template Render Verification Gate (`verify-render`, A1-A6).

Built-in 6 golden stress scenarios abstracted from Customer #0's 27 badcases and
6 hard pass/fail assertions (`A1`..`A6`). Designed to block bad `1.0.1`/`1.0.2`
template packages before they ever reach manual QA or Grok blind testing.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

# A6 static purity patterns: forbid client-side secondary splitters and hardcoded test-sample tables.
_FORBIDDEN_JS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('client_paired_pages', re.compile(r'\bfunction\s+pairedPages\b|\bpairedPages\s*\(', re.I)),
    ('client_sentence_splitter', re.compile(r'\b(?:splitBilingual|splitSentence|rechunkCues|paginateMoments)\s*\(', re.I)),
    ('hardcoded_sample_vocab', re.compile(r'\bawkward\s*=\s*/|底层\|integrated|\b(?:Cursor|YC\s+Podcast)\b')),
    ('hardcoded_template_id_hack', re.compile(r'\bif\s*\(\s*(?:tplId|templateId|id)\s*===\s*\d+\s*\)')),
)

_TRAILING_PUNCT_RE = re.compile(r'[，。！？；：、,.;:!?]+$')
_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af]')


@dataclass(frozen=True)
class GoldenScenario:
    id: str
    description: str
    aspect: str  # "portrait" | "landscape"
    canvas: tuple[int, int]
    bilingual: bool
    packaging: dict[str, Any]
    scenes: list[dict[str, Any]]
    duration: float = 6.0


def golden_stress_scenarios() -> list[GoldenScenario]:
    """Return the 6 canonical V3 golden stress scenarios covering all 27 Customer #0 badcases."""
    return [
        GoldenScenario(
            id='s1_en_zh_roundtable_4p',
            description='English-primary + Chinese-secondary 4-person roundtable with faces & name_strap (#25, #27)',
            aspect='portrait',
            canvas=(1080, 1920),
            bilingual=True,
            packaging={
                'audience_language': 'en',
                'source_language': 'zh',
                'title_lines': ['Why AI Agents Fail', 'In Production'],
                'cues': [
                    {
                        'start': 0.4,
                        'end': 3.5,
                        'text': 'When you ship an agent to real users, reliability beats cleverness.',
                        'original': '当你把智能体交付给真实用户时，稳定性永远比炫技更重要。',
                    }
                ],
            },
            scenes=[
                {
                    'start': 0.0,
                    'end': 6.0,
                    'shot_states': [
                        {
                            'shot_start': 0.0,
                            'shot_end': 6.0,
                            'faces': [
                                {'x': 0.08, 'y': 0.16, 'w': 0.18, 'h': 0.14},
                                {'x': 0.30, 'y': 0.16, 'w': 0.18, 'h': 0.14},
                                {'x': 0.52, 'y': 0.16, 'w': 0.18, 'h': 0.14},
                                {'x': 0.74, 'y': 0.16, 'w': 0.18, 'h': 0.14},
                            ],
                            'protected_regions': [
                                {'kind': 'nameplate_lower_third', 'x': 0.06, 'y': 0.76, 'w': 0.44, 'h': 0.08},
                            ],
                        }
                    ],
                }
            ],
        ),
        GoldenScenario(
            id='s2_zh_en_long_bilingual',
            description='Chinese-primary + English-secondary long bilingual sentence (#22, #26)',
            aspect='portrait',
            canvas=(1080, 1920),
            bilingual=True,
            packaging={
                'audience_language': 'zh',
                'source_language': 'en',
                'title_lines': ['三层解耦架构'],
                'cues': [
                    {
                        'start': 0.2,
                        'end': 5.6,
                        'text': '我们把字幕分页引擎彻底拆分成独立层，修改一处就能让所有模板受益。',
                        'original': 'We decoupled the subtitle pager into its own layer, so fixing one place upgrades every template.',
                    }
                ],
            },
            scenes=[{'start': 0.0, 'end': 6.0, 'shot_states': []}],
        ),
        GoldenScenario(
            id='s3_pip_speaker_dev_screen',
            description='Bottom-right circular PiP speaker + dev screen + unpunctuated sentence (#16, #26, #27)',
            aspect='landscape',
            canvas=(1920, 1080),
            bilingual=True,
            packaging={
                'audience_language': 'zh',
                'source_language': 'en',
                'title_lines': ['AI Coding Demo'],
                'cues': [
                    {
                        'start': 0.5,
                        'end': 4.5,
                        'text': '这套工具是目前开发体验最丝滑的编辑器',
                        'original': 'This tool is the smoothest AI code editor right now',
                    }
                ],
            },
            scenes=[
                {
                    'start': 0.0,
                    'end': 6.0,
                    'shot_states': [
                        {
                            'shot_start': 0.0,
                            'shot_end': 6.0,
                            'faces': [{'x': 0.78, 'y': 0.70, 'w': 0.16, 'h': 0.22}],
                            'protected_regions': [
                                {'kind': 'slide_or_demo', 'x': 0.04, 'y': 0.08, 'w': 0.72, 'h': 0.72},
                            ],
                        }
                    ],
                }
            ],
        ),
        GoldenScenario(
            id='s4_burned_caption_16x9_podcast',
            description='16:9 Chinese podcast with existing burned-in captions (#20)',
            aspect='landscape',
            canvas=(1920, 1080),
            bilingual=False,
            packaging={
                'audience_language': 'zh',
                'source_language': 'zh',
                'title_lines': ['深度访谈精选'],
                'cues': [
                    {
                        'start': 0.4,
                        'end': 4.8,
                        'text': '真正决定产品天花板的，往往不是功能数量，而是默认体验有多克制。',
                    }
                ],
            },
            scenes=[
                {
                    'start': 0.0,
                    'end': 6.0,
                    'shot_states': [
                        {
                            'shot_start': 0.0,
                            'shot_end': 6.0,
                            'faces': [{'x': 0.36, 'y': 0.14, 'w': 0.26, 'h': 0.32}],
                            'protected_regions': [
                                {'kind': 'burned_caption', 'x': 0.18, 'y': 0.84, 'w': 0.64, 'h': 0.10},
                            ],
                        }
                    ],
                }
            ],
        ),
        GoldenScenario(
            id='s5_en_interview_phrases',
            description='English-only interview phrasing without awkward half-fragments (#19)',
            aspect='portrait',
            canvas=(1080, 1920),
            bilingual=False,
            packaging={
                'audience_language': 'en',
                'source_language': 'en',
                'title_lines': ['Founder Lessons'],
                'cues': [
                    {
                        'start': 0.3,
                        'end': 3.6,
                        'text': 'What really matters is shipping something people actually love.',
                    }
                ],
            },
            scenes=[{'start': 0.0, 'end': 4.5, 'shot_states': []}],
        ),
        GoldenScenario(
            id='s6_multilingual_cyrillic_fr_es',
            description='Overseas multilingual Cyrillic Russian + French/Spanish glyph & width budget',
            aspect='portrait',
            canvas=(1080, 1920),
            bilingual=True,
            packaging={
                'audience_language': 'ru',
                'source_language': 'en',
                'title_lines': ['Главный принцип роста'],
                'cues': [
                    {
                        'start': 0.2,
                        'end': 4.6,
                        'text': 'Скорость итераций важнее идеального плана на старте.',
                        'original': 'Iteration speed beats a perfect initial plan.',
                    }
                ],
            },
            scenes=[{'start': 0.0, 'end': 5.0, 'shot_states': []}],
        ),
    ]


@dataclass
class AssertionViolation:
    code: str  # A1..A6
    scenario_id: str
    message: str


@dataclass
class VerifyRenderReport:
    template_id: str
    folder: str
    passed: bool
    violations: list[AssertionViolation] = field(default_factory=list)
    checked_scenarios: list[str] = field(default_factory=list)
    triage: str = 'keep'  # keep | migrate_v3 | retire

    def to_dict(self) -> dict[str, Any]:
        return {
            'template_id': self.template_id,
            'folder': self.folder,
            'passed': self.passed,
            'triage': self.triage,
            'checked_scenarios': list(self.checked_scenarios),
            'violations': [
                {'code': v.code, 'scenario_id': v.scenario_id, 'message': v.message}
                for v in self.violations
            ],
        }


_INLINE_SCRIPT_RE = re.compile(r'<script\b[^>]*>(.*?)</script>', re.I | re.S)
_CANONICAL_SDK_NAMES = frozenset({
    'ac-template-sdk.js',
    'ac-layout-solver.js',
    'ac-composition.js',
    'ac-caption-layout.js',
    'ac-svg-kit.js',
    'ac-motion-kit.js',
})


@lru_cache(maxsize=1)
def _canonical_sdk_hashes() -> frozenset[str]:
    """Return SHA-256 digests of verified platform-owned SDK files in backend/assets/templates/_shared."""
    shared_dir = Path(__file__).resolve().parents[1] / 'backend' / 'assets' / 'templates' / '_shared'
    hashes: set[str] = set()
    if shared_dir.is_dir():
        for sdk_path in shared_dir.glob('ac-*.js'):
            if sdk_path.is_file():
                hashes.add(hashlib.sha256(sdk_path.read_bytes()).hexdigest())
    return frozenset(hashes)


def _scan_js_source(source: str, source_label: str) -> list[AssertionViolation]:
    violations: list[AssertionViolation] = []
    for label, pattern in _FORBIDDEN_JS_PATTERNS:
        if pattern.search(source):
            violations.append(
                AssertionViolation(
                    code='A6',
                    scenario_id='static',
                    message=f'{source_label}: forbidden pattern `{label}` detected',
                )
            )
    return violations


def check_a6_code_purity(folder: Path) -> list[AssertionViolation]:
    """A6: Static regex scan forbidding client-side splitters & hardcoded sample vocabularies.

    Scans both `.js` files and inline `<script>` blocks inside `.html` files.
    Platform SDK files are exempted only when their content digest matches
    `backend/assets/templates/_shared/ac-*.js`.
    """
    violations: list[AssertionViolation] = []
    trusted_hashes = _canonical_sdk_hashes()

    for js_file in sorted(folder.rglob('*.js')):
        raw_bytes = js_file.read_bytes()
        if js_file.name in _CANONICAL_SDK_NAMES and hashlib.sha256(raw_bytes).hexdigest() in trusted_hashes:
            continue
        text = raw_bytes.decode('utf-8', errors='ignore')
        violations.extend(_scan_js_source(text, js_file.name))

    for html_file in sorted(folder.rglob('*.html')):
        html_text = html_file.read_text(encoding='utf-8', errors='ignore')
        for idx, match in enumerate(_INLINE_SCRIPT_RE.finditer(html_text), start=1):
            script_body = match.group(1) or ''
            if script_body.strip():
                violations.extend(_scan_js_source(script_body, f'{html_file.name}#script{idx}'))

    return violations


def _is_fragment(text: str) -> bool:
    s = (text or '').strip()
    if not s:
        return True
    if _TRAILING_PUNCT_RE.search(s):
        return False
    cjk_count = len(_CJK_RE.findall(s))
    if cjk_count >= 2:
        return cjk_count <= 4 and len(s) <= 8
    words = [w for w in s.split() if w]
    return len(words) <= 2 and len(s) <= 12


def _rects_overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return (
        a['x'] < b['x'] + b['w']
        and b['x'] < a['x'] + a['w']
        and a['y'] < b['y'] + b['h']
        and b['y'] < a['y'] + a['h']
    )


def evaluate_dom_snapshot(
    *,
    scenario: GoldenScenario,
    primary_text: str,
    secondary_text: str,
    rendered_lines: int,
    font_px: float,
    min_font_px: float,
    max_total_lines: int,
    element_boxes_px: list[dict[str, float]],
    protected_boxes_norm: list[dict[str, float]],
    safe_margin_px: float = 20.0,
) -> list[AssertionViolation]:
    """Evaluate A1..A5 on one measured render snapshot."""
    violations: list[AssertionViolation] = []
    cw, ch = scenario.canvas

    # A1: Zero missing translation on bilingual screens
    if scenario.bilingual and (not (primary_text or '').strip() or not (secondary_text or '').strip()):
        violations.append(
            AssertionViolation('A1', scenario.id, 'bilingual screen missing primary or secondary text')
        )

    # A2: Zero 4+ line stacking and readable font floor
    if rendered_lines > max_total_lines:
        violations.append(
            AssertionViolation('A2', scenario.id, f'rendered {rendered_lines} lines > max_total_lines={max_total_lines}')
        )
    if font_px > 0 and font_px < min_font_px:
        violations.append(
            AssertionViolation('A2', scenario.id, f'computed font_px={font_px:.1f} < min_font_px={min_font_px:.1f}')
        )

    # A3: Zero unreadable punctuation-free fragments
    if _is_fragment(primary_text):
        violations.append(
            AssertionViolation('A3', scenario.id, f'unreadable primary fragment: {primary_text!r}')
        )

    # A4 & A5: Occlusion and edge-clipping checks
    for box in element_boxes_px:
        bx, by, bw, bh = float(box['x']), float(box['y']), float(box['w']), float(box['h'])
        if bw <= 0 or bh <= 0:
            continue
        if (
            bx < safe_margin_px - 1e-3
            or by < safe_margin_px - 1e-3
            or bx + bw > cw - safe_margin_px + 1e-3
            or by + bh > ch - safe_margin_px + 1e-3
        ):
            violations.append(
                AssertionViolation('A5', scenario.id, f'element clips safe margin ({bx:.0f},{by:.0f},{bw:.0f},{bh:.0f})')
            )
        norm_box = {'x': bx / cw, 'y': by / ch, 'w': bw / cw, 'h': bh / ch}
        for prot in protected_boxes_norm:
            if _rects_overlap(norm_box, prot):
                violations.append(
                    AssertionViolation(
                        'A4',
                        scenario.id,
                        f'element overlaps protected region `{prot.get("kind", "face")}`',
                    )
                )
                break
    return violations


def _extract_fill_subtitle_rows(fill: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract (primary_text, secondary_text) rows from either V3 `fill.screens` or legacy `fill.moments`."""
    screens = fill.get('screens')
    if isinstance(screens, list) and screens:
        rows: list[tuple[str, str]] = []
        for scr in screens:
            if not isinstance(scr, dict):
                continue
            p_raw = scr.get('primary')
            s_raw = scr.get('secondary')
            p_txt = str((p_raw.get('text') if isinstance(p_raw, dict) else p_raw) or '')
            s_txt = str((s_raw.get('text') if isinstance(s_raw, dict) else s_raw) or '')
            rows.append((p_txt, s_txt))
        return rows

    moments = fill.get('moments')
    if isinstance(moments, list) and moments:
        rows = []
        for moment in moments:
            if not isinstance(moment, dict):
                continue
            zh_items = moment.get('zh') or []
            en_items = moment.get('en') or []
            p_parts = [str(seg.get('s') or seg.get('w') or '').strip() for seg in zh_items if isinstance(seg, dict)]
            s_parts = [str(seg.get('w') or seg.get('s') or '').strip() for seg in en_items if isinstance(seg, dict)]
            p_txt = ' '.join(p for p in p_parts if p).strip()
            s_txt = ' '.join(s for s in s_parts if s).strip()
            if p_txt or s_txt:
                rows.append((p_txt, s_txt))
        return rows
    return []


def _scenario_protected_boxes(scenario: GoldenScenario) -> list[dict[str, float]]:
    boxes: list[dict[str, float]] = []
    for scene in scenario.scenes:
        for state in (scene.get('shot_states') or []):
            for face in (state.get('faces') or []):
                boxes.append({
                    'kind': 'face',
                    'x': float(face.get('x', 0.0)),
                    'y': float(face.get('y', 0.0)),
                    'w': float(face.get('w', 0.0)),
                    'h': float(face.get('h', 0.0)),
                })
            for prot in (state.get('protected_regions') or []):
                boxes.append({
                    'kind': str(prot.get('kind', 'protected')),
                    'x': float(prot.get('x', 0.0)),
                    'y': float(prot.get('y', 0.0)),
                    'w': float(prot.get('w', 0.0)),
                    'h': float(prot.get('h', 0.0)),
                })
    return boxes


def _capture_dom_snapshots_playwright(
    folder: Path,
    spec: Any,
    scenario: GoldenScenario,
    fill: dict[str, Any],
) -> list[dict[str, Any]]:
    """Render template in headless Chromium via Playwright and collect DOM metrics for A1-A5."""
    from playwright.sync_api import sync_playwright

    entry = getattr(getattr(spec, 'overlay', None), 'entry', 'index.html') or 'index.html'
    entry_path = (folder / entry).resolve()
    if not entry_path.is_file():
        raise FileNotFoundError(f'template overlay entry not found: {entry_path}')

    cw, ch = scenario.canvas
    cues = scenario.packaging.get('cues') or []
    sample_times = [
        round((float(c.get('start', 0.0)) + float(c.get('end', 1.0))) / 2.0, 3)
        for c in cues
        if isinstance(c, dict)
    ] or [1.0]

    snapshots: list[dict[str, Any]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={'width': int(cw), 'height': int(ch)})
            page.goto(entry_path.as_uri(), wait_until='load', timeout=15000)
            page.evaluate(
                '(payload) => { if (typeof window.setData === "function") window.setData(payload); }',
                fill,
            )
            for t_sec in sample_times:
                page.evaluate(
                    '(t) => { if (typeof window.renderFrame === "function") window.renderFrame(t); }',
                    t_sec,
                )
                snap = page.evaluate(
                    """() => {
                        const boxes = [];
                        let texts = [];
                        let minFont = 0;
                        let totalLines = 0;
                        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                        let node;
                        while ((node = walker.nextNode())) {
                            const txt = (node.nodeValue || '').trim();
                            if (!txt) continue;
                            const el = node.parentElement;
                            if (!el) continue;
                            const style = window.getComputedStyle(el);
                            if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') <= 0.01) continue;
                            const rect = el.getBoundingClientRect();
                            if (rect.width <= 0 || rect.height <= 0) continue;
                            const fontPx = parseFloat(style.fontSize || '0') || 0;
                            if (fontPx > 0 && (minFont === 0 || fontPx < minFont)) minFont = fontPx;
                            const lineH = parseFloat(style.lineHeight || '0') || (fontPx * 1.2) || 1;
                            totalLines += Math.max(1, Math.round(rect.height / lineH));
                            texts.push(txt);
                            boxes.push({x: rect.x, y: rect.y, w: rect.width, h: rect.height});
                        }
                        return {
                            primary_text: texts[0] || '',
                            secondary_text: texts.length > 1 ? texts[1] : '',
                            rendered_lines: totalLines,
                            font_px: minFont,
                            element_boxes_px: boxes,
                        };
                    }"""
                )
                if isinstance(snap, dict):
                    snapshots.append(snap)
        finally:
            browser.close()
    return snapshots


def verify_template_render(
    folder: Path,
    *,
    static_only: bool = False,
    snapshot_provider: Callable[[Path, Any, GoldenScenario, dict[str, Any]], list[dict[str, Any]]] | None = None,
) -> VerifyRenderReport:
    """Run V3 `verify-render` (A1-A6) against a template folder.

    - `static_only=True`: runs A6 static purity + fill-level A1/A3 contract checks.
    - `static_only=False`: additionally executes browser/DOM snapshot checks (A1-A5)
      via `snapshot_provider` or headless Playwright; fails explicitly if rendering
      cannot run or yields no visible subtitle snapshots.
    """
    from backend.services.studio.templates.registry import load_folder

    resolved = Path(folder).resolve()
    spec = load_folder(resolved)
    tid = spec.id
    violations: list[AssertionViolation] = []

    # A6: Static purity check (always runs)
    violations.extend(check_a6_code_purity(resolved))

    aspects = set(spec.canvas.aspects)
    matching_scenarios = [sc for sc in golden_stress_scenarios() if sc.aspect in aspects]
    checked_ids = [sc.id for sc in matching_scenarios]

    # Fill-level A1/A3 checks across matching golden scenarios (fast, deterministic)
    from backend.services.studio import overlay_fill

    caption_spec = getattr(getattr(spec, 'overlay', None), 'caption_layout', None)
    min_font_px = float(getattr(caption_spec, 'min_font_px', 32.0) or 32.0)
    max_total_lines = int(getattr(caption_spec, 'max_total_lines', 3) or 3)

    for sc in matching_scenarios:
        fill = overlay_fill.build_fill(
            sc.packaging,
            sc.duration,
            scenes=None,
            template=None,
        )
        rows = _extract_fill_subtitle_rows(fill)
        has_cues = bool(sc.packaging.get('cues'))
        if has_cues and not rows:
            violations.append(
                AssertionViolation('A1', sc.id, 'fill produced no screens or moments for scenario cues (incomplete verification)')
            )
        else:
            for p_txt, s_txt in rows:
                if sc.bilingual and (not p_txt.strip() or not s_txt.strip()):
                    violations.append(AssertionViolation('A1', sc.id, 'fill subtitle row missing primary or secondary'))
                if _is_fragment(p_txt):
                    violations.append(AssertionViolation('A3', sc.id, f'fill subtitle fragment: {p_txt!r}'))

        if not static_only:
            provider = snapshot_provider or _capture_dom_snapshots_playwright
            try:
                snapshots = provider(resolved, spec, sc, fill)
            except Exception as exc:  # noqa: BLE001
                violations.append(
                    AssertionViolation('RENDER', sc.id, f'render verification incomplete: {type(exc).__name__}: {exc}')
                )
                continue
            if has_cues and not snapshots:
                violations.append(
                    AssertionViolation('A1', sc.id, 'template rendered no visible subtitle snapshot')
                )
                continue
            protected_norm = _scenario_protected_boxes(sc)
            for snap in snapshots:
                violations.extend(
                    evaluate_dom_snapshot(
                        scenario=sc,
                        primary_text=str(snap.get('primary_text') or ''),
                        secondary_text=str(snap.get('secondary_text') or ''),
                        rendered_lines=int(snap.get('rendered_lines') or 0),
                        font_px=float(snap.get('font_px') or 0.0),
                        min_font_px=min_font_px,
                        max_total_lines=max_total_lines,
                        element_boxes_px=list(snap.get('element_boxes_px') or []),
                        protected_boxes_norm=protected_norm,
                    )
                )

    passed = len(violations) == 0
    triage = 'keep' if passed else 'migrate_v3'

    return VerifyRenderReport(
        template_id=tid,
        folder=str(resolved),
        passed=passed,
        violations=violations,
        checked_scenarios=checked_ids,
        triage=triage,
    )
