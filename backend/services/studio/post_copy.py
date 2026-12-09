"""Per-platform post copy for one clip: title, description and tags, in one model call.

The output card ships with everything needed to publish, so nobody types a description on the
publish page. Each platform has its own rules (length, tag count, tone); the model writes for all
selected platforms of a clip at once and the rules are enforced here, never trusted. Anything
missing or malformed falls back to the clip title, so a post is never blocked on copy.
"""
from __future__ import annotations

from backend.core.failure_codes import UserFacingError
from backend.core.job_budget import JobDurationExceeded
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
from backend.services.studio.languages import (
    is_foreign_script_for,
    prompt_language_label,
    resolve_output_language,
)
import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PostRules:
    language: str
    title_max: int
    description_max: int
    tags: tuple[int, int]
    style: str


# Product defaults. Hard title limits follow the platforms' upload forms as we know them
# (Xiaohongshu 20, Bilibili 80, YouTube 100); re-check when a platform changes its form.
# Shorter descriptions and tag counts are an editorial choice, not platform limits.
RULES = {
    'douyin': PostRules('zh', 30, 300, (3, 5), '抖音：标题像一句钩子，口语、有冲突或悬念；描述一两句补充看点，结尾可抛问题引导评论'),
    'xiaohongshu': PostRules('zh', 20, 600, (5, 8), '小红书：标题像笔记标题，有获得感；描述分 2–4 小段写要点与个人感受，可少量 emoji'),
    'wechat_channels': PostRules('zh', 30, 300, (3, 5), '微信视频号：标题像朋友圈能转发的一句判断，稳重有信息量；描述一两句交代人物和看点，自然引导点赞转发'),
    'kuaishou': PostRules('zh', 30, 300, (3, 5), '快手：标题接地气、直接抛结论或反差；描述简洁明快，结尾可用口语问句引发讨论'),
    'bilibili': PostRules('zh', 80, 250, (5, 10), 'B站：标题信息完整、可带人物与核心观点；描述交代出处与看点，克制不浮夸'),
    'tiktok': PostRules('en', 100, 300, (3, 5), 'TikTok: punchy hook as the title, one-line caption, casual tone'),
    'instagram_reels': PostRules('en', 100, 400, (5, 10), 'Instagram Reels: hook line plus a short caption with one takeaway'),
    'youtube_shorts': PostRules('en', 100, 300, (3, 5), 'YouTube Shorts: clear searchable title, short description naming the guest and topic'),
    'youtube_long': PostRules('en', 100, 800, (5, 10), 'YouTube: descriptive searchable title; description summarises the segment and credits the source'),
    'x': PostRules('en', 100, 240, (2, 4), 'X: sharp one-line takeaway as the title; concise post body under 240 chars with crisp framing'),
    'linkedin': PostRules('en', 100, 600, (3, 5), 'LinkedIn: clear professional insight as the title; 2-3 short paragraphs distilling the takeaway for peers'),
    'threads': PostRules('en', 100, 350, (3, 5), 'Threads: conversational opening line; short candid caption inviting replies'),
    'bluesky': PostRules('en', 100, 240, (2, 4), 'Bluesky: direct, thoughtful hook; concise caption under 240 chars without clickbait'),
    'original': PostRules('zh', 60, 300, (3, 5), '通用：标题概括核心观点，描述交代出处'),
}
TAG_CHARS = 20
POST_COPY_BUDGET_SEC = 120

PROMPT = (
    '你是短视频运营编辑。根据这段视频的字幕 lines 与参考标题 title_hint，为 platforms 里的每个平台写发布文案。'
    'rules 给出每个平台的语言、标题字数上限、描述字数上限、话题数量与风格。'
    '要求：忠于原文，不编造事实和数据，不夸大；标题与描述用该平台要求的语言；tags 是不带 # 的话题词，具体到人物、领域或观点，'
    '不要「干货」「必看」这类泛词；source 是已知素材出处（节目或频道名）。'
    'source 为空时不写出处、节目名、频道名，不用空括号占位，也不根据人物或话题猜测；'
    '人物身份和经历只用 lines 中明确给出的事实，不根据 title_hint 补充身份。'
    'source 为空时 tags 只使用 lines 中出现的原词，不翻译或猜测人物、公司名称；可以少于建议数量。'
    '只返回 JSON：{"posts":{"平台id":{"title":"...","description":"...","tags":["..."]}}}'
)


def _clean(text: Any) -> str:
    import html
    return re.sub(r'\s+', ' ', re.sub(r'[*_`]+', '', html.unescape(str(text or '')))).strip()


def _fit(text: str, limit: int) -> str:
    """Cut to `limit` characters at a sentence or phrase end when possible."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stops = [cut.rfind(mark) for mark in '。！？!?.；;，, ']
    best = max(stops)
    return (cut[:best + 1] if best >= limit * 0.6 else cut).rstrip('，,;； ')


def _tags(raw: Any, rules: PostRules, *, evidence: str | None = None) -> list[str]:
    tags, seen = [], set()
    evidence = unicodedata.normalize('NFKC', evidence).casefold() if evidence is not None else None
    for item in raw if isinstance(raw, list) else []:
        cleaned_item = re.sub(r'#+', '', _clean(item)).strip()
        tag = re.sub(r'\s+', '', cleaned_item)[:TAG_CHARS]
        if evidence is not None:
            literal = unicodedata.normalize('NFKC', tag).casefold()
            phrase = unicodedata.normalize('NFKC', cleaned_item).casefold()
            # Local uploads have no verified identity metadata. A model-generated
            # reference title cannot justify a person or company hashtag.
            if not literal:
                continue
            if re.search(r'[\u3040-\u30ff\u3400-\u9fff]', literal) is not None:
                if literal not in evidence:
                    continue
            elif not (
                re.search(rf'(?<!\w){re.escape(literal)}(?!\w)', evidence)
                or (phrase != literal and re.search(rf'(?<!\w){re.escape(phrase)}(?!\w)', evidence))
            ):
                continue
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags[:rules.tags[1]]


FOREIGN_FOR_EN = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]')
SOURCE_ATTRIBUTION = re.compile(
    r'出自|出处|摘自|来源\s*[:：]|[《【\[]\s*[》】\]]|'
    r'\bsource\s*:|\b(?:from|on)\s+(?:the\s+)?[^.!?\n]{0,100}\b(?:podcast|show|channel|interview)\b',
    re.IGNORECASE,
)


# A finite check for executive-role claims, not a general fact verifier. Only
# original subtitles can support an identity; generated titles/source listings cannot.
EXECUTIVE_ROLES = {
    'ceo': re.compile(
        r'(?<![a-z])(?:ceo|chief executive officer)(?![a-z])|首席执行官|首席執行官|'
        r'最高経営責任者|최고경영자|\bdirector ejecutivo\b|\bdirectora ejecutiva\b|'
        r'\bdiretor executivo\b|\bdiretora executiva\b|\bгенеральный директор\b|'
        r'\bdirecteur général\b|\bdirectrice générale\b', re.IGNORECASE,
    ),
    'company_leader': re.compile(
        r'(?:公司|企业|企業)\s*(?:的\s*)?(?:负责人|負責人|主管|掌舵人)|'
        r'\b(?:company|business|corporate)(?:[\'’]s)?\s+(?:leader|head|manager)\b|'
        r'\b(?:leader|head|manager)\s+of\s+(?:the\s+)?(?:company|business)\b|'
        r'(?:会社|企業)(?:の)?(?:責任者|代表|経営者)|'
        r'(?:회사|기업)(?:의)?\s*(?:책임자|대표|경영자)|'
        r'\b(?:líder|responsable|director|directora)\s+(?:de\s+)?(?:la\s+)?(?:empresa|compañía)\b|'
        r'\b(?:líder|responsável|diretor|diretora)\s+(?:de|da)\s+(?:empresa|companhia)\b|'
        r'\b(?:руководитель|глава)\s+(?:компании|предприятия)\b|'
        r'\b(?:dirigeant|dirigeante|responsable|chef)\s+(?:d[\'’]|de\s+(?:la\s+|l[\'’])?)'
        r'(?:entreprise|société)\b', re.IGNORECASE,
    ),
    'cto': re.compile(r'(?<![a-z])cto(?![a-z])', re.IGNORECASE),
    'cfo': re.compile(r'(?<![a-z])cfo(?![a-z])', re.IGNORECASE),
    'coo': re.compile(r'(?<![a-z])coo(?![a-z])', re.IGNORECASE),
}
FORMER_ROLE_PREFIX = re.compile(
    r'(?:\b(?:former|ex|previous|ancien|ancienne|antiguo|antigua|anterior|antigo|antiga|'
    r'бывший|бывшая)\s*[-–]?\s*|(?:前任?|元|旧|전|이전)\s*)$', re.IGNORECASE,
)


def _executive_claims(text: str) -> set[tuple[str, bool]]:
    text = unicodedata.normalize('NFKC', text).casefold()
    return {
        (role, bool(FORMER_ROLE_PREFIX.search(text[:match.start()])))
        for role, pattern in EXECUTIVE_ROLES.items() for match in pattern.finditer(text)
    }


def _unsupported_executive_role(description: str, evidence: str) -> bool:
    supported = _executive_claims(evidence)
    # An explicit CEO can be described less specifically as a company leader.
    # Keep current/former evidence separate; a generic leader cannot imply CEO.
    supported |= {('company_leader', former) for role, former in supported if role == 'ceo'}
    return bool(_executive_claims(description) - supported)


def fallback(title: str, platform: str, *, language: str | None = None) -> dict[str, Any]:
    rules = RULES.get(platform, RULES['original'])
    target_language = language or rules.language
    text = _clean(title)
    if target_language == 'en' and (platform != 'original' or language == 'en') and is_foreign_script_for('en', text):
        text = ''  # never leak a non-Latin title onto an English target; the user fills it in
    return {'title': _fit(text, rules.title_max), 'description': '', 'tags': []}


def _extract_posts(result: Any, platforms: list[str]) -> tuple[dict[str, Any] | None, str]:
    """Normalize equivalent valid JSON shapes before rejecting; return a safe closed-set reason on failure."""
    if not isinstance(result, dict):
        return None, 'non_dict_response'
    if 'posts' in result:
        raw = result.get('posts')
        if isinstance(raw, dict):
            return raw, ''
        if isinstance(raw, list):
            mapped: dict[str, Any] = {}
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                key = entry.get('platform') or entry.get('id')
                if isinstance(key, str) and key in platforms:
                    mapped[key] = entry
                elif len(platforms) == 1 and len(raw) == 1 and isinstance(entry.get('title'), str):
                    mapped[platforms[0]] = entry
            if mapped:
                return mapped, ''
        return None, 'posts_wrong_type'
    direct = {p: result[p] for p in platforms if isinstance(result.get(p), dict)}
    if direct:
        return direct, ''
    if len(platforms) == 1 and isinstance(result.get('title'), str):
        return {platforms[0]: result}, ''
    return None, 'posts_missing'


def _rejection_reason(error: BaseException, fallback_reason: str) -> str:
    if fallback_reason:
        return fallback_reason
    name = type(error).__name__
    if name == 'ModelResponseInvalid':
        return 'invalid_json'
    if isinstance(error, UserFacingError):
        return 'mixed_language_title'
    return 'validation_error'


def build_posts(title: str, lines: list[str], platforms: list[str], *, source: str = '',
                burned_language: str | None = None,
                requested_language: str | None = None,
                ui_locale: str | None = None,
                call: Callable[[str, dict], dict] | None = None) -> dict[str, dict[str, Any]]:
    """{platform: {'title','description','tags'}}; never raises for model problems."""
    from backend.services.studio.packaging import source_language as detect_source_language
    platforms = [p for p in dict.fromkeys(platforms) if p in RULES]
    src_lang = detect_source_language(lines)
    platform_languages = {
        p: resolve_output_language(
            requested_language=requested_language,
            source_language=src_lang,
            ui_locale=ui_locale,
            platform_default_language=RULES[p].language,
            burned_language=burned_language,
            force_platform_default_zh=(p != 'original'),
        )
        for p in platforms
    }
    posts = {platform: fallback(title, platform, language=platform_languages[platform]) for platform in platforms}
    source = source.strip()[:120]
    text = ' '.join(lines)[:6000]
    if not platforms or not text.strip():
        return posts
    if call is None:
        from backend.services.studio.intelligence import text_json as call
    payload = {
        'title_hint': title,
        'source': source,
        'lines': text,
        'platforms': platforms,
        'rules': {
            p: {
                'language': platform_languages[p],
                'language_name': prompt_language_label(platform_languages[p]),
                'title_max': r.title_max,
                'description_max': r.description_max,
                'tags': f'{r.tags[0]}-{r.tags[1]}',
                'style': r.style,
            }
            for p in platforms
            for r in [RULES[p]]
        },
    }
    for attempt in range(2):
        reject_reason = ''
        try:
            result = call(PROMPT, payload)
            raw, reject_reason = _extract_posts(result, platforms)
            if not isinstance(raw, dict):
                raise ValueError(reject_reason or 'posts_missing')
            mixed: list[tuple[str, str]] = []
            for platform in platforms:
                item = raw.get(platform) if isinstance(raw.get(platform), dict) else {}
                rules = RULES[platform]
                target_lang = platform_languages[platform]
                post_title = _fit(_clean(item.get('title')), rules.title_max)
                description = _fit(_clean(item.get('description')), rules.description_max)
                if not source and SOURCE_ATTRIBUTION.search(description):
                    # Local uploads have no listing provenance. Keep the useful title,
                    # but never ship a guessed programme or an empty source placeholder.
                    description = ''
                if _unsupported_executive_role(description, text):
                    # Keep valid title/tags and do not retry a model just for optional copy.
                    description = ''
                tags = _tags(item.get('tags'), rules, evidence=text if not source else None)
                # Script-aware leakage guard driven by LanguageSpec.script:
                # - Latin targets (e.g. 'en') reject non-Latin titles/descriptions/tags.
                # - Non-Latin targets (ru/uk/zh/ja/ko/ar/fa/hi/th) reject pure-English titles
                #   when explicitly requested or matching the spoken source language, while
                #   preserving short ASCII brand/person hashtags (e.g. #Sora, #OpenAI).
                spec_is_latin = target_lang == 'en' and (platform != 'original' or requested_language == 'en')
                enforce_non_latin = (
                    target_lang != 'en'
                    and (platform != 'original' or requested_language not in (None, '', 'source'))
                    and (
                        (requested_language not in (None, '', 'source'))
                        or (src_lang == target_lang)
                    )
                )
                if spec_is_latin:
                    if is_foreign_script_for(target_lang, post_title):
                        mixed.append((platform, target_lang))
                        continue
                    description = '' if is_foreign_script_for(target_lang, description) else description
                    tags = [tag for tag in tags if not is_foreign_script_for(target_lang, tag)]
                elif enforce_non_latin:
                    if is_foreign_script_for(target_lang, post_title):
                        mixed.append((platform, target_lang))
                        continue
                    if is_foreign_script_for(target_lang, description):
                        if attempt == 0 and description:
                            mixed.append((platform, target_lang))
                            continue
                        description = ''
                if post_title:
                    posts[platform] = {'title': post_title, 'description': description, 'tags': tags}
            if mixed and attempt == 0:
                reject_reason = 'mixed_language_title'
                details = '；'.join(f'{p} 必须使用 {prompt_language_label(lang)}' for p, lang in mixed)
                raise UserFacingError(f'语言不匹配：{details}')
            return posts
        except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted):
            raise  # a stopped request is not malformed copy to regenerate
        except (ValueError, TypeError, UserFacingError) as error:
            reason = _rejection_reason(error, reject_reason)
            logger.warning(
                'Post copy rejected (attempt %d): error_type=%s reason=%s',
                attempt + 1, type(error).__name__, reason,
            )
            payload = {**payload, 'previous_error': f'上一次返回不合格：{error}。请严格按格式重新返回。'}
        except Exception as error:  # noqa: BLE001 - transport/auth errors are not format repairs
            logger.warning('Post copy fell back: %s', type(error).__name__)
            break
    return posts
