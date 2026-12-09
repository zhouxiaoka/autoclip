"""Single-source-of-truth language registry and resolution policy for AutoClip Studio.

Every language-aware stage in the production pipeline — intake validation, capabilities
catalog, packaging/translation, post copy generation & leakage guard, caption wrapping,
font selection & RTL rendering — reads from this module.

Adding a new production language requires adding one declarative `LanguageSpec` entry here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, Sequence

ScriptKind = Literal['cjk', 'latin', 'cyrillic', 'arabic', 'kana', 'hangul', 'devanagari', 'thai']
WrapMode = Literal['word_space', 'cjk_char', 'thai_cluster']

# Script character matchers shared across detection, leakage guards, and render checks.
CJK_RE = re.compile(r'[\u3400-\u9FFF]')
KANA_RE = re.compile(r'[\u3040-\u30FF]')
HANGUL_RE = re.compile(r'[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]')
CYRILLIC_RE = re.compile(r'[\u0400-\u04FF]')
ARABIC_SCRIPT_RE = re.compile(r'[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]')
DEVANAGARI_RE = re.compile(r'[\u0900-\u097F]')
THAI_RE = re.compile(r'[\u0E00-\u0E7F]')
LATIN_RE = re.compile(r'[A-Za-z]')

NON_LATIN_SCRIPT_RE = re.compile(
    r'[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF\u0400-\u04FF'
    r'\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF'
    r'\u0900-\u097F\u0E00-\u0E7F]'
)

_CJK_FONTS = ('Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', 'Hiragino Sans GB', 'Noto Sans SC')
_TC_FONTS = ('Noto Sans CJK TC', 'PingFang TC', 'Microsoft JhengHei', 'Noto Sans TC', 'Noto Sans CJK SC')
_JA_FONTS = ('Noto Sans CJK JP', 'Hiragino Sans', 'Yu Gothic', 'Meiryo', 'Noto Sans JP')
_KO_FONTS = ('Noto Sans CJK KR', 'Apple SD Gothic Neo', 'Malgun Gothic', 'Noto Sans KR')
_LATIN_FONTS = ('Inter', 'Noto Sans', 'Helvetica Neue', 'Segoe UI', 'Arial')
_CYRILLIC_FONTS = ('Noto Sans', 'DejaVu Sans', 'Segoe UI', 'Arial', 'Helvetica Neue')
_ARABIC_FONTS = ('Noto Sans Arabic', 'Geeza Pro', 'Tahoma', 'Arial', 'DejaVu Sans')
_DEVANAGARI_FONTS = ('Noto Sans Devanagari', 'Kohinoor Devanagari', 'Nirmala UI', 'Mangal')
_THAI_FONTS = ('Noto Sans Thai', 'Thonburi', 'Leelawadee UI', 'Tahoma')


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    native_name: str
    prompt_name: str
    script: ScriptKind
    rtl: bool = False
    wrap_mode: WrapMode = 'word_space'
    title_limit: int = 36
    font_hints: tuple[str, ...] = _LATIN_FONTS
    aliases: tuple[str, ...] = ()
    # Extensible multimodal capability hooks (future multi-language dubbing / STS).
    supports_captions: bool = True
    supports_post_copy: bool = True
    tts_voice_hint: str = ''


LANGUAGE_SPECS: tuple[LanguageSpec, ...] = (
    LanguageSpec(
        code='zh',
        native_name='简体中文',
        prompt_name='Simplified Chinese',
        script='cjk',
        wrap_mode='cjk_char',
        title_limit=12,
        font_hints=_CJK_FONTS,
        aliases=('zh-cn', 'zh-hans', 'zh-sg', 'zh_cn', 'zh_hans', 'cn'),
        tts_voice_hint='zh-CN-XiaoxiaoNeural',
    ),
    LanguageSpec(
        code='zh-Hant',
        native_name='繁體中文',
        prompt_name='Traditional Chinese',
        script='cjk',
        wrap_mode='cjk_char',
        title_limit=12,
        font_hints=_TC_FONTS,
        aliases=('zh-tw', 'zh-hk', 'zh-mo', 'zh-hant', 'zh_tw', 'zh_hk', 'zh_hant'),
        tts_voice_hint='zh-TW-HsiaoChenNeural',
    ),
    LanguageSpec(
        code='en',
        native_name='English',
        prompt_name='English',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('en-us', 'en-gb', 'en-au', 'en_us', 'en_gb'),
        tts_voice_hint='en-US-AvaNeural',
    ),
    LanguageSpec(
        code='ru',
        native_name='Русский',
        prompt_name='Russian',
        script='cyrillic',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_CYRILLIC_FONTS,
        aliases=('ru-ru', 'ru_ru'),
        tts_voice_hint='ru-RU-SvetlanaNeural',
    ),
    LanguageSpec(
        code='ja',
        native_name='日本語',
        prompt_name='Japanese',
        script='kana',
        wrap_mode='cjk_char',
        title_limit=16,
        font_hints=_JA_FONTS,
        aliases=('ja-jp', 'ja_jp', 'jp'),
        tts_voice_hint='ja-JP-NanamiNeural',
    ),
    LanguageSpec(
        code='ko',
        native_name='한국어',
        prompt_name='Korean',
        script='hangul',
        wrap_mode='word_space',
        title_limit=20,
        font_hints=_KO_FONTS,
        aliases=('ko-kr', 'ko_kr', 'kr'),
        tts_voice_hint='ko-KR-SunHiNeural',
    ),
    LanguageSpec(
        code='es',
        native_name='Español',
        prompt_name='Spanish',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('es-es', 'es-mx', 'es-419', 'es_es', 'es_mx'),
        tts_voice_hint='es-ES-ElviraNeural',
    ),
    LanguageSpec(
        code='pt',
        native_name='Português',
        prompt_name='Portuguese',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('pt-br', 'pt-pt', 'pt_br', 'pt_pt'),
        tts_voice_hint='pt-BR-FranciscaNeural',
    ),
    LanguageSpec(
        code='fr',
        native_name='Français',
        prompt_name='French',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('fr-fr', 'fr-ca', 'fr_fr', 'fr_ca'),
        tts_voice_hint='fr-FR-DeniseNeural',
    ),
    LanguageSpec(
        code='de',
        native_name='Deutsch',
        prompt_name='German',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('de-de', 'de-at', 'de-ch', 'de_de'),
        tts_voice_hint='de-DE-KatjaNeural',
    ),
    LanguageSpec(
        code='ar',
        native_name='العربية',
        prompt_name='Arabic',
        script='arabic',
        rtl=True,
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_ARABIC_FONTS,
        aliases=('ar-sa', 'ar-eg', 'ar-ae', 'ar_sa', 'ar_eg'),
        tts_voice_hint='ar-SA-ZariyahNeural',
    ),
    LanguageSpec(
        code='fa',
        native_name='فارسی',
        prompt_name='Persian',
        script='arabic',
        rtl=True,
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_ARABIC_FONTS,
        aliases=('fa-ir', 'fa_ir', 'per', 'pes'),
        tts_voice_hint='fa-IR-DilaraNeural',
    ),
    LanguageSpec(
        code='hi',
        native_name='हिन्दी',
        prompt_name='Hindi',
        script='devanagari',
        wrap_mode='word_space',
        title_limit=32,
        font_hints=_DEVANAGARI_FONTS,
        aliases=('hi-in', 'hi_in'),
        tts_voice_hint='hi-IN-SwaraNeural',
    ),
    LanguageSpec(
        code='th',
        native_name='ไทย',
        prompt_name='Thai',
        script='thai',
        wrap_mode='thai_cluster',
        title_limit=28,
        font_hints=_THAI_FONTS,
        aliases=('th-th', 'th_th'),
        tts_voice_hint='th-TH-PremwadeeNeural',
    ),
    LanguageSpec(
        code='uk',
        native_name='Українська',
        prompt_name='Ukrainian',
        script='cyrillic',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_CYRILLIC_FONTS,
        aliases=('uk-ua', 'uk_ua'),
        tts_voice_hint='uk-UA-PolinaNeural',
    ),
    LanguageSpec(
        code='vi',
        native_name='Tiếng Việt',
        prompt_name='Vietnamese',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('vi-vn', 'vi_vn'),
        tts_voice_hint='vi-VN-HoaiMyNeural',
    ),
    LanguageSpec(
        code='id',
        native_name='Bahasa Indonesia',
        prompt_name='Indonesian',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('id-id', 'id_id', 'in'),
        tts_voice_hint='id-ID-GadisNeural',
    ),
    LanguageSpec(
        code='tr',
        native_name='Türkçe',
        prompt_name='Turkish',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('tr-tr', 'tr_tr'),
        tts_voice_hint='tr-TR-EmelNeural',
    ),
    LanguageSpec(
        code='it',
        native_name='Italiano',
        prompt_name='Italian',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('it-it', 'it_it'),
        tts_voice_hint='it-IT-ElsaNeural',
    ),
    LanguageSpec(
        code='nl',
        native_name='Nederlands',
        prompt_name='Dutch',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('nl-nl', 'nl-be', 'nl_nl'),
        tts_voice_hint='nl-NL-ColetteNeural',
    ),
    LanguageSpec(
        code='pl',
        native_name='Polski',
        prompt_name='Polish',
        script='latin',
        wrap_mode='word_space',
        title_limit=36,
        font_hints=_LATIN_FONTS,
        aliases=('pl-pl', 'pl_pl'),
        tts_voice_hint='pl-PL-ZofiaNeural',
    ),
)

SUPPORTED_LANGUAGES: tuple[str, ...] = tuple(spec.code for spec in LANGUAGE_SPECS)
SUPPORTED_LANGUAGE_SET: frozenset[str] = frozenset(SUPPORTED_LANGUAGES)
_SPECS_BY_CODE: dict[str, LanguageSpec] = {spec.code: spec for spec in LANGUAGE_SPECS}
_ALIAS_MAP: dict[str, str] = {}
for _spec in LANGUAGE_SPECS:
    _ALIAS_MAP[_spec.code.lower()] = _spec.code
    for _alias in _spec.aliases:
        _ALIAS_MAP[_alias.lower()] = _spec.code

TITLE_LIMITS: dict[str, int] = {spec.code: spec.title_limit for spec in LANGUAGE_SPECS}
LANGUAGE_NAMES: dict[str, str] = {spec.code: spec.native_name for spec in LANGUAGE_SPECS}
PROMPT_LANGUAGE_NAMES: dict[str, str] = {spec.code: spec.prompt_name for spec in LANGUAGE_SPECS}


def normalize_language(value: Any, *, allow_source: bool = False) -> str | None:
    """Normalize a BCP-47 tag or alias to a canonical production language code."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    lowered = raw.replace('_', '-').lower()
    if allow_source and lowered == 'source':
        return 'source'
    if lowered in _ALIAS_MAP:
        return _ALIAS_MAP[lowered]
    # Try primary subtag (e.g. 'fr-BE' -> 'fr', 'es-AR' -> 'es').
    primary = lowered.split('-', 1)[0]
    if primary in _ALIAS_MAP:
        return _ALIAS_MAP[primary]
    return None


def normalize_target_languages(
    language: str | None = None,
    target_languages: Sequence[str] | None = None,
) -> list[str]:
    """Normalize single `language` and/or `target_languages` array into an ordered, deduplicated list.

    Expansion seam #1 for future one-click multi-language generation: callers can send
    either `language='ru'` or `target_languages=['en', 'ru', 'ja']`.
    """
    items: list[str] = []
    raw_list: list[str] = []
    if target_languages:
        raw_list.extend(target_languages)
    elif language:
        raw_list.append(language)
    for item in raw_list:
        norm = normalize_language(item, allow_source=True)
        if norm and norm not in items:
            items.append(norm)
    return items or ['source']


def get_language_spec(code: str | None) -> LanguageSpec | None:
    norm = normalize_language(code)
    return _SPECS_BY_CODE.get(norm) if norm else None


def is_rtl(code: str | None) -> bool:
    spec = get_language_spec(code)
    return bool(spec and spec.rtl)


def wrap_mode_for(code: str | None) -> WrapMode:
    spec = get_language_spec(code)
    return spec.wrap_mode if spec else 'word_space'


def font_hints_for(code: str | None) -> tuple[str, ...]:
    spec = get_language_spec(code)
    return spec.font_hints if spec else _LATIN_FONTS


def prompt_language_label(code: str | None) -> str:
    spec = get_language_spec(code)
    if spec is None:
        return str(code or 'English')
    return f'{spec.prompt_name} ({spec.native_name})'


def output_languages_catalog() -> list[dict[str, Any]]:
    """Payload for `GET /api/v1/studio/capabilities` (`output_languages`)."""
    return [
        {
            'code': spec.code,
            'native_name': spec.native_name,
            'prompt_name': spec.prompt_name,
            'script': spec.script,
            'rtl': spec.rtl,
            'wrap_mode': spec.wrap_mode,
            'supports_captions': spec.supports_captions,
            'supports_post_copy': spec.supports_post_copy,
        }
        for spec in LANGUAGE_SPECS
    ]


def resolve_output_language(
    requested_language: str | None = None,
    source_language: str | None = None,
    ui_locale: str | None = None,
    platform_default_language: str | None = 'en',
    burned_language: str | None = None,
    *,
    force_platform_default_zh: bool = True,
) -> str:
    """Canonical language decision policy shared by packaging, hooks, post_copy, and render.

    Priority:
    1. Explicit `requested_language` (not `'source'`) ALWAYS wins across all platforms.
    2. Default `'source'`:
       - On Chinese domestic platforms (`platform_default_language == 'zh'` and
         `force_platform_default_zh=True`), target `'zh'` for Chinese viewers unless the user
         explicitly selected another language.
       - On global/neutral platforms (`youtube_shorts`, `tiktok`, `instagram_reels`,
         `youtube_long`, `x`, `linkedin`, `threads`, `bluesky`, `original`), if the video
         already carries burned English captions (`burned_language == 'en'`), keep `'en'`;
         otherwise strictly preserve detected `source_language` (Russian -> `'ru'`,
         Chinese -> `'zh'`, Japanese -> `'ja'`, never silently hijacked to English).
    3. No-speech / unknown source falls back to user's `ui_locale`, then `burned_language`,
       then `platform_default_language`, then `'en'`.
    """
    req = normalize_language(requested_language, allow_source=True)
    if req and req != 'source':
        return req

    plat = normalize_language(platform_default_language)
    if plat == 'zh' and force_platform_default_zh:
        return 'zh'

    burned = normalize_language(burned_language)
    if burned == 'en':
        return 'en'

    src = normalize_language(source_language)
    if src:
        return src

    ui = normalize_language(ui_locale)
    if ui:
        return ui

    if burned:
        return burned

    return plat or 'en'


def script_char_count(script: ScriptKind, text: str) -> int:
    if not text:
        return 0
    if script == 'cjk':
        return len(CJK_RE.findall(text))
    if script == 'kana':
        return len(KANA_RE.findall(text)) + len(CJK_RE.findall(text))
    if script == 'hangul':
        return len(HANGUL_RE.findall(text))
    if script == 'cyrillic':
        return len(CYRILLIC_RE.findall(text))
    if script == 'arabic':
        return len(ARABIC_SCRIPT_RE.findall(text))
    if script == 'devanagari':
        return len(DEVANAGARI_RE.findall(text))
    if script == 'thai':
        return len(THAI_RE.findall(text))
    return len(LATIN_RE.findall(text))


def is_foreign_script_for(target_language: str | None, text: str) -> bool:
    """Script-aware leakage guard driven by `LanguageSpec.script`.

    - For Latin-script targets (e.g. `en`, `es`, `fr`, `de`): flags any non-Latin script leakage
      (CJK, Kana, Hangul, Cyrillic, Arabic, Devanagari, Thai).
    - For non-Latin targets (e.g. `ru`, `uk`, `zh`, `zh-Hant`, `ja`, `ko`, `ar`, `fa`, `hi`, `th`):
      flags pure-Latin / English fallback leakage when the target script is absent or overwhelmed
      by Latin letters (allowing short Latin proper nouns/acronyms like AI/GPT/YouTube).
    """
    if not text or not text.strip():
        return False
    spec = get_language_spec(target_language)
    if spec is None:
        return False
    if spec.script == 'latin':
        return bool(NON_LATIN_SCRIPT_RE.search(text))

    target_count = script_char_count(spec.script, text)
    latin_count = len(LATIN_RE.findall(text))
    if target_count == 0:
        # Allow short ASCII acronyms/brand names (e.g. "Sora", "AI", "GPT-5"),
        # but flag full English phrases/sentences when a non-Latin script is required.
        return latin_count >= 14
    # Allow mixed brand/tech terms (e.g. "OpenAI GPT-5 в 2026"), but reject mostly-English output
    # with only 1-2 incidental target-script characters.
    if spec.script in ('cjk', 'kana', 'hangul'):
        return target_count < 2 and latin_count >= 16
    return latin_count >= max(20, target_count * 3)


def needs_script_translation(target_language: str | None, text: str) -> bool:
    """Return True when `text` clearly is not yet in `target_language`'s expected script."""
    if not text or not text.strip():
        return False
    spec = get_language_spec(target_language)
    if spec is None:
        return False
    if spec.script == 'latin':
        return bool(NON_LATIN_SCRIPT_RE.search(text))
    target_count = script_char_count(spec.script, text)
    if target_count == 0:
        return True
    latin_count = len(LATIN_RE.findall(text))
    if spec.script in ('cjk', 'kana', 'hangul'):
        return False
    return latin_count >= target_count


def post_copy_key(platform: str, language: str | None = None) -> str:
    """Compound key for multi-language post copy storage (Expansion Seam #3)."""
    norm = normalize_language(language)
    return f'{platform}:{norm}' if norm else platform
