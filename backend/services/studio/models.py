from backend.core.failure_codes import UserFacingError
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.studio.caption_appearance import (
    CaptionAppearance,
    CaptionColorPreset,
    CaptionFontPreset,
    CaptionPositionPreset,
    CaptionSizePreset,
)
from backend.services.studio.languages import (
    SUPPORTED_LANGUAGES,
    normalize_language,
    normalize_target_languages,
)
from backend.services.studio.templates import registry as template_registry
from backend.services.studio.templates.spec import HTML_TEMPLATE_IDS


def _without_removed_caption_keys(value, keys: frozenset[str]):
    """Drop caption-correction fields saved while #598 was on this RC.

    The merge is reverted. These keys are not interpreted and are not written
    back. Any other unknown key still fails validation.
    """
    if isinstance(value, dict) and not keys.isdisjoint(value):
        return {key: item for key, item in value.items() if key not in keys}
    return value


def _coerce_language(value, *, allow_source: bool = False):
    if value is None or not isinstance(value, str):
        return value
    norm = normalize_language(value, allow_source=allow_source)
    return norm if norm is not None else value


Goal = Literal['content', 'highlight', 'promo']
AudienceLanguage = Literal[
    'zh', 'zh-Hant', 'en', 'ru', 'ja', 'ko',
    'es', 'pt', 'fr', 'de', 'ar', 'fa',
    'hi', 'th', 'uk', 'vi', 'id', 'tr', 'it', 'nl', 'pl',
]
SourceLanguage = Literal[
    'zh', 'zh-Hant', 'en', 'ru', 'ja', 'ko',
    'es', 'pt', 'fr', 'de', 'ar', 'fa',
    'hi', 'th', 'uk', 'vi', 'id', 'tr', 'it', 'nl', 'pl',
    'other',
]
Language = Literal[
    'source',
    'zh', 'zh-Hant', 'en', 'ru', 'ja', 'ko',
    'es', 'pt', 'fr', 'de', 'ar', 'fa',
    'hi', 'th', 'uk', 'vi', 'id', 'tr', 'it', 'nl', 'pl',
]
SubtitleMode = Literal['single', 'bilingual']

class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    goal: Goal = 'content'
    language: Language = 'source'
    subtitle_mode: SubtitleMode = Field(default='single', exclude_if=lambda value: value == 'single')
    aspect: Literal['original', 'portrait', 'landscape'] = 'original'
    duration: int = Field(30, ge=10, le=120)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_lang(cls, value):
        return _coerce_language(value, allow_source=True)

class CropPoint(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    # Seconds from the start of the scene; the framing holds until the next point.
    start: float = Field(ge=0)
    crop_x: float = Field(ge=0, le=1)
    # 'crop' follows crop_x; 'fit' shows the whole frame on a blurred backdrop (text cards, slides, no faces).
    mode: Literal['crop', 'fit'] = 'crop'
    # Seconds spent easing from the previous crop_x. 0 is a hard cut (a shot change, or the first point).
    ease: float = Field(default=0, ge=0, le=2)
    face_band: tuple[float, float] | None = None

    clear_y: tuple[float, float] | None = None

    @field_validator("face_band", "clear_y")
    @classmethod
    def validate_face_band(cls, value):
        if value is not None and not 0 <= value[0] < value[1] <= 1:
            raise ValueError("Invalid face band")
        return value


class Scene(BaseModel):
    framing_source: Literal["auto", "manual"] | None = None
    framing_adjusted: bool = False
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', min_length=1, max_length=100)
    label: str = Field(default='片段', max_length=120)
    role: Literal['main', 'hook'] | None = None
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    evidence: str = Field(default='', max_length=1000)
    # Per-scene horizontal framing for the crop layout (0 = left, 1 = right); None follows the draft.
    crop_x: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Speaker-following framing: piecewise-constant crop_x over the scene. Empty/None = static crop_x.
    crop_track: list[CropPoint] | None = Field(default=None, max_length=400)
    # Shared per-shot framing state metadata emitted by ShotFramingSolver (v1.8.2).
    shot_states: list[dict[str, Any]] | None = Field(default=None, max_length=400)

    @model_validator(mode='before')
    @classmethod
    def drop_removed_caption_anchor(cls, value):
        return _without_removed_caption_keys(value, frozenset({'caption_end'}))

    @model_validator(mode='after')
    def interval(self):
        if self.end - self.start < .1:
            raise UserFacingError('片段至少需要 0.1 秒')
        return self

class PackagingCue(BaseModel):
    """One caption line in source seconds: text in the audience language, plus the original.

    `emphasis` is one short phrase already inside `text`. `speaker` is who is talking.
    Both default to empty so a version 1 payload saved before these fields still loads.
    """
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=600)
    original: str = Field(default='', max_length=900)
    source_text: str | None = Field(default=None, max_length=900, exclude_if=lambda value: value is None)
    source_page_id: str | None = Field(default=None, max_length=64, exclude_if=lambda value: value is None)
    emphasis: str = Field(default='', max_length=30)
    speaker: str = Field(default='', max_length=40)
    emoji_topic: str | None = Field(default=None, max_length=24, exclude_if=lambda value: value is None)
    emoji: str | None = Field(default=None, max_length=16, exclude_if=lambda value: value is None)
    paired_screens: list[dict[str, Any]] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='before')
    @classmethod
    def drop_removed_caption_identity(cls, value):
        return _without_removed_caption_keys(value, frozenset({'source_id', 'manually_edited'}))

    @field_validator('paired_screens')
    @classmethod
    def validate_paired_screen_timestamps(cls, value):
        if value is None:
            return value
        import math
        for idx, item in enumerate(value):
            if not isinstance(item, dict):
                raise ValueError(f'paired_screens[{idx}] must be a dict')
            for key in ('t0', 't1'):
                if key in item and item[key] is not None:
                    raw = item[key]
                    try:
                        finite = not isinstance(raw, bool) and isinstance(raw, (int, float)) and math.isfinite(float(raw))
                    except OverflowError:
                        finite = False
                    if not finite:
                        raise ValueError(f'paired_screens[{idx}].{key} must be a finite number')
        return value


class PackagingSpeaker(BaseModel):
    """Lower-third nameplate shown when this person first appears (source seconds)."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    at: float = Field(ge=0)
    name: str = Field(min_length=1, max_length=40)
    role: str = Field(default='', max_length=60)


class PackagingMark(BaseModel):
    """A commentary tag or a highlighted word anchored at a source time."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    at: float = Field(ge=0)
    text: str = Field(min_length=1, max_length=30)


class PackagingNumber(BaseModel):
    """A figure the speaker actually said. The overlay may count up to `value`."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    at: float = Field(ge=0)
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(default='', max_length=12)
    text: str = Field(default='', max_length=40)


class PackagingGloss(BaseModel):
    """A numbered footnote card. Title and body stay inside the template's length caps."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    at: float = Field(ge=0)
    title: str = Field(min_length=1, max_length=24)
    body: str = Field(default='', max_length=80)


_CLASSIC_TEMPLATES = {'interview_zh', 'podcast_en'}
_HTML_TEMPLATES = set(HTML_TEMPLATE_IDS)
_CLASSIC_STYLES = {
    'interview_zh': ('classic', 'boxed', 'spotlight'),
    'podcast_en': ('pop', 'boxed', 'cinematic'),
}


class Packaging(BaseModel):
    """Automatic template packaging, generated once per content and audience language.

    Version 1 is the classic ASS family (`interview_zh`, `podcast_en`) and stays readable.
    Version 2 adds the HTML templates and the optional editorial/street lists (kicker, the
    emphasis list, numbers, gloss). A version 1 payload that carries those lists is rejected.
    Per-cue emphasis, the cue's speaker and `deck` are optional on version 1: old projects omit
    them and still load, and classic ASS does not paint them.
    """
    model_config = ConfigDict(extra='forbid')

    @model_validator(mode='before')
    @classmethod
    def drop_removed_caption_coverage(cls, value):
        return _without_removed_caption_keys(
            value, frozenset({'untranslated_cues', 'translation_status', 'translated_rows', 'translation_total_rows'}))

    version: Literal[1, 2] = 1
    template: str
    audience_language: AudienceLanguage
    source_language: SourceLanguage = 'other'
    title_lines: list[str] = Field(default_factory=list, max_length=2)
    title_accent_line: int = Field(default=1, ge=0, le=1)
    cues: list[PackagingCue] = Field(default_factory=list, max_length=600)
    # When set, cues are text edits over source pages composed at this fixed width.
    source_cue_line_limit: int | None = Field(default=None, ge=1, le=24, exclude_if=lambda value: value is None)
    speakers: list[PackagingSpeaker] = Field(default_factory=list, max_length=8)
    tags: list[PackagingMark] = Field(default_factory=list, max_length=8)
    tags_enabled: bool = True
    # #367: users can switch the template captions off; titles/nameplates stay.
    captions_enabled: bool = True
    # Interview clips do not burn 「主持人：」 onto the Chinese line. The nameplate is separate.
    speaker_prefix: bool = False
    highlights: list[PackagingMark] = Field(default_factory=list, max_length=40)
    burned_captions: bool = False
    fallback: bool = False
    fallback_captions: Literal['source', 'translated'] | None = None
    # Visual style inside the classic templates; None = the golden default (classic / pop).
    style: Literal['classic', 'boxed', 'spotlight', 'pop', 'cinematic'] | None = None
    # Content mood chosen by the model; it picks the palette and style (packaging.choose_look).
    mood: Literal['calm', 'serious', 'bold', 'warm', 'playful'] | None = None
    palette: Literal['azure', 'amber', 'coral', 'mint', 'lemon', 'rose', 'lilac'] | None = None
    kicker: str = Field(default='', max_length=16)
    # English italic line above a magazine headline. Classic ASS ignores it.
    deck: str = Field(default='', max_length=80)
    # Magazine folio, for example "DWARKESH PODCAST · 2026.04.15". Empty keeps 原片 only.
    issue: str = Field(default='', max_length=80)
    # #722: allow hiding the original channel/source folio on editorial-style templates.
    issue_enabled: bool = True
    # #742: allow hiding burned opening/cover title cards on templates such as podcast_dark.
    title_enabled: bool = True
    emphasis: list[PackagingMark] = Field(default_factory=list, max_length=12)
    numbers: list[PackagingNumber] = Field(default_factory=list, max_length=6)
    gloss: list[PackagingGloss] = Field(default_factory=list, max_length=6)
    auto_emoji: bool = False
    narrative_beats: dict | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def short_title_lines(self):
        self.title_lines = [line.strip() for line in self.title_lines if line.strip()]
        if any(len(line) > 40 for line in self.title_lines):
            raise UserFacingError('标题每行最多 40 个字符')
        classic = self.template in _CLASSIC_TEMPLATES
        html = template_registry.is_html_template(self.template)
        if not classic and not html:
            raise UserFacingError('未知包装模板')
        if html and self.version != 2:
            raise UserFacingError('HTML 模板需要 packaging version 2')
        if html:
            template_registry.get(self.template)
        extended = bool(self.kicker or self.emphasis or self.numbers or self.gloss)
        if self.version == 1 and extended:
            raise UserFacingError('version 1 不包含扩展包装字段')
        if classic:
            allowed = _CLASSIC_STYLES[self.template]
            if self.style is not None and self.style not in allowed:
                raise UserFacingError('这个模板不支持所选样式')
        elif self.style is not None:
            raise UserFacingError('这个模板不支持所选样式')
        return self


class AudioTrack(BaseModel):
    """Optional auxiliary audio stem (future Seed Audio 1.5 dubbing / SFX / BGM tracks)."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', min_length=1, max_length=64)
    kind: Literal['dubbing', 'sfx', 'bgm', 'ambience']
    language: str = Field(default='', max_length=16)
    file_rel: str = Field(min_length=1, max_length=240)
    clip_start: float = Field(default=0.0, ge=0)
    gain_db: float = Field(default=0.0, ge=-30.0, le=12.0)
    muted: bool = False
    provider: str = Field(default='', max_length=32)


class Draft(BaseModel):
    model_config = ConfigDict(extra='forbid')

    @model_validator(mode='before')
    @classmethod
    def drop_removed_ending_review(cls, value):
        return _without_removed_caption_keys(value, frozenset({'ending_review_required'}))

    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', max_length=100)
    title: str = Field(min_length=1, max_length=200)
    hook: str = Field(default='', max_length=120)
    scenes: list[Scene] = Field(min_length=1, max_length=30)
    # Optional budget for the encoded quote remix, before a separately added brand outro.
    remix_limit_seconds: Literal[15, 30, 60] | None = Field(default=None, exclude_if=lambda value: value is None)
    language: Language = 'source'
    aspect: Literal['original', 'portrait', 'landscape'] = 'original'
    layout: Literal['fit', 'crop', 'blur', 'window'] = 'fit'
    preserve_full_frame: bool = Field(default=False, exclude_if=lambda value: not value)
    crop_x: float = Field(default=.5, ge=0, le=1, allow_inf_nan=False)
    title_style: Literal['plain', 'impact', 'card', 'comic', 'neon', 'arena', 'editorial', 'pixel', 'frosted'] = 'plain'
    title_template_version: Literal[1, 2, 3, 4, 5, 6] = 1
    title_motion: bool = True
    title_scale: float = Field(default=1, ge=.75, le=1.2, allow_inf_nan=False)
    title_y: float = Field(default=.12, ge=.06, le=.70, allow_inf_nan=False)
    title_accent: str | None = Field(default=None, pattern=r'^#[0-9a-fA-F]{6}$')
    subtitles: bool = True
    subtitle_mode: SubtitleMode = Field(default='single', exclude_if=lambda value: value == 'single')
    strip_caption_punctuation: bool = False
    subtitle_style: Literal['clean', 'bold', 'box', 'accent'] = 'clean'
    caption_appearance: CaptionAppearance | None = Field(
        default=None,
        exclude_if=lambda value: value is None or value.is_default(),
    )
    original_audio: bool = True
    revision: int = Field(default=1, ge=1)
    updated_at: str = ''
    origin: str = 'manual'
    fallback_origin: Literal['local_quick_cut'] | None = None
    parent_draft_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]+$', max_length=100)
    parent_revision: int | None = Field(default=None, ge=1)
    # Frozen import choice for standalone drafts. Platform versions own their render settings.
    html_template: str | None = None
    creator_pack: dict | None = None
    packaging: Packaging | None = None
    # (top, bottom) of burned captions as fractions of the frame height, blurred out before layout:
    # an English version of a source with Chinese captions in the picture.
    caption_mask: tuple[float, float] | None = None
    # Reserved multi-track audio stems (e.g. Seed Audio 1.5 translated dubbing / SFX / BGM).
    audio_tracks: list[AudioTrack] | None = Field(default=None, max_length=12)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_draft_language(cls, value):
        return _coerce_language(value, allow_source=True)

    @field_validator('html_template')
    @classmethod
    def valid_draft_template(cls, value: str | None) -> str | None:
        from backend.services.studio.templates import catalog
        from backend.services.studio.templates.spec import is_valid_template_slug

        if value is not None and not template_registry.is_valid_style(value):
            if not (is_valid_template_slug(value) and catalog.get_remote_entry(value) is not None):
                raise ValueError(f'不支持的剪辑风格: {value}')
        return value

    @model_validator(mode='after')
    def title_version(self):
        if self.title_template_version == 6 and self.title_style in ('plain', 'impact', 'card'):
            raise UserFacingError('文字模板版本 6 仅支持六款设计预设')
        if self.title_template_version in (4, 5) and self.title_style != 'comic':
            raise UserFacingError('文字模板版本 4/5 仅支持漫画冲击')
        if self.title_style == 'editorial' and self.title_template_version < 2:
            raise UserFacingError('极简大字需要文字模板版本 2 或更新')
        if self.title_style in ('pixel', 'frosted') and self.title_template_version not in (3, 6):
            raise UserFacingError('像素与磨砂模板需要文字模板版本 3 或 6')
        return self


def sanitize_draft_dict(value: dict) -> dict:
    """Strip non-Draft metadata extras (e.g. rescreen score/reason) and clamp overlong text fields.

    Used at persisted/editor draft validation boundaries so strict ``extra='forbid'``
    never rejects benign metadata keys or minor LLM length drift (Sentry PYTHON-FASTAPI-F6/FB,
    studio_draft_save_request_failed 7ms 422s).
    """
    if not isinstance(value, dict):
        return value
    allowed_fields = set(Draft.model_fields)
    cleaned = {k: v for k, v in value.items() if k in allowed_fields}
    raw_title = cleaned.get('title')
    if not isinstance(raw_title, str) or not raw_title.strip():
        cleaned['title'] = '内容片段'
    else:
        cleaned['title'] = raw_title.strip()[:200]
    raw_hook = cleaned.get('hook')
    if raw_hook is None:
        cleaned['hook'] = ''
    elif isinstance(raw_hook, str) and len(raw_hook) > 120:
        cleaned['hook'] = raw_hook[:120]
    if isinstance(cleaned.get('scenes'), list):
        scene_fields = set(Scene.model_fields)
        crop_point_fields = set(CropPoint.model_fields)
        clean_scenes = []
        for sc in cleaned['scenes']:
            if isinstance(sc, dict):
                sc_copy = {k: v for k, v in sc.items() if k in scene_fields}
                if isinstance(sc_copy.get('label'), str) and len(sc_copy['label']) > 120:
                    sc_copy['label'] = sc_copy['label'][:120]
                if isinstance(sc_copy.get('evidence'), str) and len(sc_copy['evidence']) > 1000:
                    sc_copy['evidence'] = sc_copy['evidence'][:1000]
                if isinstance(sc_copy.get('crop_track'), list):
                    sc_copy['crop_track'] = [
                        {k: v for k, v in pt.items() if k in crop_point_fields}
                        if isinstance(pt, dict) else pt
                        for pt in sc_copy['crop_track']
                    ]
                clean_scenes.append(sc_copy)
            else:
                clean_scenes.append(sc)
        cleaned['scenes'] = clean_scenes
    if isinstance(cleaned.get('packaging'), dict):
        pkg_fields = set(Packaging.model_fields)
        cue_fields = set(PackagingCue.model_fields)
        pkg = {k: v for k, v in cleaned['packaging'].items() if k in pkg_fields}
        if isinstance(pkg.get('title_lines'), list):
            pkg['title_lines'] = [
                line.strip()[:40]
                for line in pkg['title_lines']
                if isinstance(line, str) and line.strip()
            ][:2]
        if isinstance(pkg.get('kicker'), str) and len(pkg['kicker']) > 16:
            pkg['kicker'] = pkg['kicker'][:16]
        if isinstance(pkg.get('deck'), str) and len(pkg['deck']) > 80:
            pkg['deck'] = pkg['deck'][:80]
        if isinstance(pkg.get('issue'), str) and len(pkg['issue']) > 80:
            pkg['issue'] = pkg['issue'][:80]
        if isinstance(pkg.get('cues'), list):
            clean_cues = []
            for cue in pkg['cues']:
                if isinstance(cue, dict):
                    c = {k: v for k, v in cue.items() if k in cue_fields}
                    if isinstance(c.get('text'), str) and len(c['text']) > 600:
                        c['text'] = c['text'][:600]
                    if isinstance(c.get('original'), str) and len(c['original']) > 900:
                        c['original'] = c['original'][:900]
                    if isinstance(c.get('source_text'), str) and len(c['source_text']) > 900:
                        c['source_text'] = c['source_text'][:900]
                    if isinstance(c.get('emphasis'), str) and len(c['emphasis']) > 30:
                        c['emphasis'] = c['emphasis'][:30]
                    if isinstance(c.get('speaker'), str) and len(c['speaker']) > 40:
                        c['speaker'] = c['speaker'][:40]
                    clean_cues.append(c)
                else:
                    clean_cues.append(cue)
            pkg['cues'] = clean_cues
        cleaned['packaging'] = pkg
    return cleaned

class CreateDraft(BaseModel):
    reuse_existing: bool = False
    clip_ids: list[str] = Field(min_length=1, max_length=30)
    title: str = Field(min_length=1, max_length=200)

class RewriteRequest(BaseModel):
    draft: Draft
    instruction: str = Field(min_length=1, max_length=2000)

class DuplicateDraft(BaseModel):
    model_config = ConfigDict(extra='forbid')
    draft: Draft
    title: str = Field(min_length=1, max_length=200)
    language: Language
    copy_session: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')

    @field_validator('language', mode='before')
    @classmethod
    def _norm_dup_language(cls, value):
        return _coerce_language(value, allow_source=True)

    @model_validator(mode='after')
    def valid_title(self):
        self.title = self.title.strip()
        if not self.title:
            raise UserFacingError('请填写新版本名称')
        return self


class ExportDraftRequest(BaseModel):
    revision: int = Field(ge=1)
    variant_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]+$', max_length=100)
    clean_source: bool = False


class ApplyCaptionStyleRequest(BaseModel):
    """Apply caption appearance and/or subtitle toggles across other drafts in a project."""
    model_config = ConfigDict(extra='forbid')
    source_draft_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]+$', max_length=100)
    caption_appearance: CaptionAppearance | None = None
    subtitle_mode: SubtitleMode | None = None
    subtitles: bool | None = None
    strip_caption_punctuation: bool | None = None
    draft_ids: list[str] | None = Field(default=None, max_length=200)


class BrandingOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outro_enabled: bool = True
    outro_version: str = 'v1'


class PostCopy(BaseModel):
    """Ready-to-publish copy for one platform (post_copy enforces the platform's limits)."""
    model_config = ConfigDict(extra='forbid')
    title: str = Field(default='', max_length=100)
    description: str = Field(default='', max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=12)
    language: AudienceLanguage | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_post_language(cls, value):
        return _coerce_language(value, allow_source=False)


class RegeneratePostCopyRequest(BaseModel):
    """Regenerate publish copy in a chosen language without re-rendering video."""
    model_config = ConfigDict(extra='forbid')
    language: AudienceLanguage | None = None
    target_languages: list[AudienceLanguage] | None = Field(default=None, max_length=21)
    ui_locale: str | None = Field(default=None, max_length=32)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_regen_lang(cls, value):
        return _coerce_language(value, allow_source=False)

    @field_validator('target_languages', mode='before')
    @classmethod
    def _norm_regen_langs(cls, value):
        if isinstance(value, list):
            return [_coerce_language(item, allow_source=False) for item in value]
        return value

    def resolved_target_languages(self) -> list[str]:
        return normalize_target_languages(self.language, self.target_languages)


class CoverJob(BaseModel):
    job_id: str
    status: Literal['queued', 'running', 'completed', 'failed']
    error: str | None = None
    instance: str | None = None


class QaCheck(BaseModel):
    """One shadow checker. Buckets only: no paths, captions, or measurements."""
    model_config = ConfigDict(extra='forbid')
    checker: Literal['avsync', 'face', 'loudness', 'jitter', 'ending']
    outcome: Literal['pass', 'fail', 'skip']
    bucket: str = Field(pattern=r'^[a-z0-9_]{1,32}$')
    duration_ms: int = Field(ge=0, le=60_000)


class QaReport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    mode: Literal['shadow'] = 'shadow'
    duration_ms: int = Field(ge=0, le=60_000)
    checks: list[QaCheck] = Field(max_length=8)


class OutputVariant(BaseModel):
    """One immutable rendered delivery version derived from a draft revision."""
    model_config = ConfigDict(extra='forbid')
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', min_length=1, max_length=100)
    draft_id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', min_length=1, max_length=100)
    draft_revision: int = Field(ge=1)
    strategy_id: str = Field(min_length=1, max_length=64)
    strategy_version: int = Field(default=1, ge=1)
    branding: BrandingOptions = Field(default_factory=BrandingOptions)
    # on_demand: ranked below the automatic limit; framed, packaged and rendered when the user asks.
    # preparing: being framed and packaged for that request; it is queued for rendering only once ready.
    status: Literal['queued', 'running', 'completed', 'failed', 'cancelled', 'on_demand', 'preparing'] = 'queued'
    render_job_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]+$', max_length=100)
    created_at: str = ''
    error: str | None = Field(default=None, max_length=700)
    error_code: str | None = Field(default=None, max_length=64)
    # Set only when a hard platform limit (e.g. YouTube Shorts 180 s) shortened the moment.
    trimmed_to_sec: int | None = Field(default=None, ge=1)
    # How a vertical version was framed: speaker-following crop, or the full frame on a backdrop.
    framing: Literal['speaker', 'full_frame', 'full_frame_pending', 'full_frame_captions'] | None = None
    # Publish kit: copy written during production, cover designed after the render.
    post: PostCopy | None = None
    # Expansion seam #3: explicit resolved language + multi-language post copy map (keyed by platform:lang).
    language: AudienceLanguage | None = Field(default=None, exclude_if=lambda value: value is None)
    posts_by_language: dict[str, PostCopy] | None = Field(default=None, exclude_if=lambda value: value is None)
    cover: Literal['design', 'ai'] | None = None
    cover_job: CoverJob | None = None
    # A backup whose preparation failed or was interrupted: retrying prepares it again instead of
    # rendering the unpackaged draft. `instance` marks which server run is preparing it.
    needs_prepare: bool = False
    instance: str | None = None
    # Runtime ownership, retry & render dispatch markers persisted in studio.json.
    produced_by_attempt: str | None = None
    produced_by_plan: str | None = None
    redone_by_attempt: str | None = None
    preparation_run_id: str | None = None
    render_attempt_id: str | None = None
    render_dispatch_claimed: bool = False
    render_dispatch_instance: str | None = None
    # Shadow quality report. Absent when the gate is off. Never changes the file.
    qa: QaReport | None = None
    # Set on the top three scored portrait clips when the import chose an HTML template.
    html_template: str | None = None
    # The other automatic portrait clips record why they stayed on classic.
    html_fallback: Literal['rank', 'aspect_mismatch'] | None = None
    # The import choice, kept when this clip renders classic because it was not in the top three.
    requested_template: str | None = None

    @field_validator('language', mode='before')
    @classmethod
    def _norm_variant_language(cls, value):
        return _coerce_language(value, allow_source=False)

    @field_validator('html_template', 'requested_template')
    @classmethod
    def valid_variant_template(cls, value: str | None) -> str | None:
        if value is not None and not template_registry.is_html_template(value):
            raise ValueError(f'不支持的 HTML 模板: {value}')
        return value


class SourceWindow(BaseModel):
    """Optional absolute range on the original source (seconds). T2 first-30-min window."""
    model_config = ConfigDict(extra='forbid')
    start: float = Field(default=0, ge=0)
    end: float = Field(gt=0)

    @model_validator(mode='after')
    def ordered(self):
        if self.end <= self.start:
            raise ValueError('source_window.end must be greater than start')
        return self


class ImportOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    goal: Literal['auto', 'content', 'highlight', 'promo'] = 'auto'
    replay_source: Literal['obs', 'twitch_archive', 'youtube_file', 'twitch_file', 'kick_file', 'discord_file', 'other_file'] | None = None
    language: Language = 'source'
    subtitle_mode: SubtitleMode = Field(default='single', exclude_if=lambda value: value == 'single')
    # Expansion seam #1: array-compatible target languages (normalized alongside `language`).
    target_languages: list[Language] | None = Field(default=None, max_length=21)
    # Active frontend UI locale used as no-speech/unknown-source fallback.
    ui_locale: str | None = Field(default=None, max_length=32)
    aspect: Literal['original', 'portrait', 'landscape'] | None = None
    duration: int | None = Field(default=None, ge=10, le=120)
    instruction: str = Field(default='', max_length=1000)
    platforms: list[str] = Field(default_factory=lambda: ['douyin'], min_length=1, max_length=16)
    auto_start: bool = False
    portrait_style: Literal['auto', 'interview', 'podcast'] = 'auto'
    portrait_layout: Literal['auto', 'crop', 'blur'] = 'auto'
    max_clips: int | None = Field(default=None, ge=1, le=20)
    html_template: str | None = None
    landscape_template: str | None = None
    recommended_template: str | None = None
    workflow_mode: Literal['clip', 'auto_edit'] = 'clip'
    motion_skin: Literal['kinetic_frameless', 'warm_paper_collage', 'swiss_editorial'] = 'kinetic_frameless'
    branding: BrandingOptions = Field(default_factory=BrandingOptions)
    source_window: SourceWindow | None = None
    skip_transcription: bool = False
    auto_motion_mode: Literal['top1', 'all', 'off'] | None = None

    @field_validator('auto_motion_mode', mode='before')
    @classmethod
    def _norm_auto_motion_mode(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        from backend.services.automotion_settings import normalize_auto_motion_mode
        return normalize_auto_motion_mode(value)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_import_language(cls, value):
        return _coerce_language(value, allow_source=True)

    @field_validator('target_languages', mode='before')
    @classmethod
    def _norm_import_target_languages(cls, value):
        if isinstance(value, list):
            return [_coerce_language(item, allow_source=True) for item in value]
        return value

    @field_validator('html_template', 'landscape_template')
    @classmethod
    def valid_import_template(cls, value: str | None) -> str | None:
        from backend.services.studio.templates import catalog
        from backend.services.studio.templates.spec import is_valid_template_slug

        if value is not None and not template_registry.is_valid_style(value):
            if not (is_valid_template_slug(value) and catalog.get_remote_entry(value) is not None):
                raise ValueError(f'不支持的剪辑风格: {value}')
        return value

    @field_validator('recommended_template')
    @classmethod
    def valid_recommended_template(cls, value: str | None) -> str | None:
        from backend.services.studio.templates.spec import is_valid_template_slug

        if value is not None and value != 'classic' and not is_valid_template_slug(value):
            raise ValueError(f'不支持的推荐风格: {value}')
        return value

    @model_validator(mode='after')
    def unique_platforms(self):
        from backend.services.platform_strategy import normalize_platform_ids
        self.platforms = normalize_platform_ids(self.platforms)
        if self.target_languages:
            normalized = normalize_target_languages(self.language, self.target_languages)
            self.target_languages = normalized  # type: ignore[assignment]
            if self.language == 'source' and normalized:
                self.language = normalized[0]  # type: ignore[assignment]
        return self

    def resolved_target_languages(self) -> list[str]:
        return normalize_target_languages(self.language, self.target_languages)


class AppendPlatformsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    platforms: list[str] = Field(min_length=1, max_length=16)
    branding: BrandingOptions = Field(default_factory=BrandingOptions)

    @model_validator(mode='after')
    def unique_platforms(self):
        from backend.services.platform_strategy import normalize_platform_ids
        self.platforms = normalize_platform_ids(self.platforms)
        return self


class ConfirmPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    analysis_mode: Literal['subtitle', 'visual'] | None = None
    plan_id: str = Field(min_length=1, max_length=100)
    goals: list[Goal] = Field(min_length=1, max_length=3)
    language: Language | None = None
    subtitle_mode: SubtitleMode | None = None
    target_languages: list[Language] | None = Field(default=None, max_length=21)
    ui_locale: str | None = Field(default=None, max_length=32)
    aspect: Literal['original', 'portrait', 'landscape'] | None = None
    duration: int | None = Field(default=None, ge=10, le=120)

    @field_validator('language', mode='before')
    @classmethod
    def _norm_confirm_language(cls, value):
        return _coerce_language(value, allow_source=True)

    @field_validator('target_languages', mode='before')
    @classmethod
    def _norm_confirm_target_languages(cls, value):
        if isinstance(value, list):
            return [_coerce_language(item, allow_source=True) for item in value]
        return value

    @model_validator(mode='after')
    def unique_goals(self):
        if len(set(self.goals)) != len(self.goals):
            raise UserFacingError('制作类型不能重复')
        if self.target_languages:
            normalized = normalize_target_languages(self.language, self.target_languages)
            self.target_languages = normalized  # type: ignore[assignment]
            if self.language is None and normalized:
                self.language = normalized[0]  # type: ignore[assignment]
        return self

def import_project_data(name, options, *, url=None, browser=None):
    from backend.schemas.project import ProjectCreate, ProjectType
    return ProjectCreate(name=name, project_type=ProjectType.DEFAULT, source_url=url, settings={
        'creative': {'goal': options.goal}, 'smart_import': options.model_dump(),
        'import_staging': not options.auto_start, 'creative_browser': browser,
        'platforms': options.platforms, 'brand_outro_enabled': options.branding.outro_enabled,
        **({'output_captions_enabled': False} if getattr(options, 'skip_transcription', False) else {}),
    })
