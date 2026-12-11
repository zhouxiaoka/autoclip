"""Studio URL inspection, yt-dlp download, resolution retry, platform subtitles, and thumbnails."""

import html
import json
import logging
import re
import shutil
from pathlib import Path

from backend.services.studio.jobs_parts._facade import jobs_facade

logger = logging.getLogger("backend.services.studio.jobs")


# pp_key() 去掉 FFmpeg 前缀后的名字；别名留给直接用类名的钩子。字幕转换不在此列。
_MERGE_POSTPROCESSORS = frozenset({
    'Merger', 'FFmpegMerger',
    'VideoRemuxer', 'FFmpegVideoRemuxer',
    'VideoConvertor', 'FFmpegVideoConvertor',
})


def download_progress_hook(project_id, min_interval=1.0):
    """把 yt-dlp 的下载百分比写进 analysis.percent，合并开始后改成阶段文案。

    以前整段下载只显示「准备素材」，几分钟不动，用户以为卡死。音视频分两个文件下载时
    百分比会回落，只写单调递增的值；最多每秒写一次，并且封顶 99（下完还要合并）。
    合并/封装的 postprocessor 一开始就把文案换成「正在合并音视频」并清掉百分比，
    避免界面停在 99。不写一条假的合并进度。
    """
    _j = jobs_facade()
    state = {'at': 0.0, 'percent': -1, 'merging': False}

    def mark_merging():
        if state['merging']:
            return
        state['merging'] = True
        try:
            def mutate(data):
                analysis = data.get('analysis')
                if not analysis:
                    return
                analysis['message'] = _j.MERGE_MESSAGE
                analysis.pop('percent', None)
            _j.store.change(project_id, mutate)
        except FileNotFoundError:
            pass

    def hook(d):
        postprocessor = d.get('postprocessor')
        if postprocessor:
            if d.get('status') == 'started' and postprocessor in _j._MERGE_POSTPROCESSORS:
                mark_merging()
            return
        if state['merging'] or d.get('status') != 'downloading':
            return
        total = d.get('total_bytes') or d.get('total_bytes_estimate')
        if not total:
            return
        percent = min(99, int((d.get('downloaded_bytes') or 0) * 100 / total))
        now = _j.monotonic()
        if percent <= state['percent'] or now - state['at'] < min_interval:
            return
        state.update(at=now, percent=percent)
        try:
            _j.store.change(project_id, lambda data: data['analysis'].update(percent=percent) if data.get('analysis') else None)
        except FileNotFoundError:
            pass
    return hook


def _classify_landed_source(video, options=None):
    """Classify no-audio / unreadable as soon as the file is on disk.

    ``recommend()`` still chooses the route. A definite source failure here is the
    screening result, instead of a later thumbnail or probe error recorded as unexpected.
    """
    from backend.pipeline import media_precheck
    from backend.services.studio import preflight
    path = Path(video)
    # A sharing lock is file_locked. Swallowing it inside probe() would look like
    # an unreadable file, and the retry would then report the real source code.
    try:
        with path.open('rb') as handle:
            handle.read(1)
    except PermissionError:
        raise
    except OSError as error:
        if getattr(error, 'winerror', None) in (32, 33):
            raise
    probed = media_precheck.probe(path)
    subtitle = path.parent / 'input.srt'
    goal = getattr(options, 'goal', None) or 'auto'
    inputs = preflight.ResolvedInputs(path, subtitle if subtitle.is_file() else None, entry='studio', goal=goal)
    material = preflight.probe_from_info(path, {'duration': probed.get('duration'), 'audio': probed.get('audio')})
    failure = preflight.preflight(inputs, probe=material).source_failure
    if failure is not None:
        raise failure


_NON_SPEECH_SUBTITLE_KEYS = frozenset({'danmaku', 'live_chat'})


_CHINESE_SUBTITLE_SCRIPTS = {
    'hans': 'hans', 'cn': 'hans', 'sg': 'hans',
    'hant': 'hant', 'tw': 'hant', 'hk': 'hant', 'mo': 'hant',
}


def _chinese_subtitle_script(code):
    _j = jobs_facade()
    language, _, suffix = code.partition('-')
    if language == 'zh':
        return _j._CHINESE_SUBTITLE_SCRIPTS.get(suffix.split('-', 1)[0])
    return None


def _chinese_subtitle_code(language, tracks, script, *, auto=False):
    _j = jobs_facade()
    codes = {code.lower(): code for code in tracks}
    exact = codes.get(language) or (codes.get(f'{language}-orig') if auto else None)
    if exact:
        return exact
    for tag, code in codes.items():
        if _j._chinese_subtitle_script(tag) == script:
            return code
    # An automatic track tagged only as Chinese can still be useful when script is absent.
    return (codes.get('zh-orig') or codes.get('zh')) if auto else None


def _platform_subtitle_code(info):
    """Language-matched manual subtitle code from yt-dlp info (not auto-captions or danmaku)."""
    _j = jobs_facade()
    language = str((info or {}).get('language') or '').strip().lower()
    manual = {
        c: tracks
        for c, tracks in ((info or {}).get('subtitles') or {}).items()
        if str(c).lower() not in _j._NON_SPEECH_SUBTITLE_KEYS
    }
    script = _j._chinese_subtitle_script(language)
    if script:
        return _j._chinese_subtitle_code(language, manual, script)
    return next(
        (c for c in manual if language and (c.lower() == language or c.lower().split('-')[0] == language)),
        None,
    )


def _platform_auto_subtitle_code(info):
    """Language-matched automatic caption track from yt-dlp info (2-10 fallback when manual subtitles are absent)."""
    _j = jobs_facade()
    language = str((info or {}).get('language') or '').strip().lower()
    auto = {
        c: tracks
        for c, tracks in ((info or {}).get('automatic_captions') or {}).items()
        if str(c).lower() not in _j._NON_SPEECH_SUBTITLE_KEYS
    }
    if not auto:
        return None
    script = _j._chinese_subtitle_script(language)
    if script:
        return _j._chinese_subtitle_code(language, auto, script, auto=True)
    if language:
        lang_base = language.split('-')[0]
        for pred in (
            lambda c: c.lower() == language,
            lambda c: c.lower() == f'{language}-orig',
            lambda c: c.lower().split('-')[0] == language,
            lambda c: bool(lang_base) and c.lower() == f'{lang_base}-orig',
            lambda c: bool(lang_base) and c.lower().split('-')[0] == lang_base,
        ):
            match = next((c for c in auto if pred(c)), None)
            if match:
                return match
        return None
    # When yt-dlp omits top-level `language`, only accept an explicit spoken-language `*-orig` track.
    return next((c for c in auto if c.lower().endswith('-orig')), None)


_SRT_TIMING_RE = re.compile(
    r'^\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})'
)


_INLINE_CAPTION_TAG_RE = re.compile(r'<[^>]+>|\{\\[^}]+\}')


def _srt_ts_to_seconds(ts: str) -> float:
    norm = ts.replace(',', '.')
    h, m, s = norm.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


def _clean_auto_caption_srt(raw_text: str) -> str:
    """Normalize and deduplicate rolling platform automatic captions into clean SRT cues."""
    _j = jobs_facade()
    text = (raw_text or '').lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    blocks = re.split(r'\n{2,}', text.strip())
    kept: list[list[str]] = []  # [start, end, text, last_line]

    for block in blocks:
        lines = [line.strip() for line in block.split('\n') if line.strip()]
        if not lines:
            continue
        timing_idx = next((i for i, line in enumerate(lines) if _j._SRT_TIMING_RE.match(line)), None)
        if timing_idx is None:
            continue
        match = _j._SRT_TIMING_RE.match(lines[timing_idx])
        if not match:
            continue
        start = match.group(1).replace('.', ',')
        end = match.group(2).replace('.', ',')
        body_lines: list[str] = []
        for raw_line in lines[timing_idx + 1:]:
            cleaned = _j._INLINE_CAPTION_TAG_RE.sub('', html.unescape(raw_line))
            cleaned = re.sub(r'\s+', ' ', cleaned).strip()
            if cleaned and (not body_lines or cleaned.lower() != body_lines[-1].lower()):
                body_lines.append(cleaned)
        if not body_lines:
            continue

        if kept:
            prev_text = kept[-1][2]
            prev_last = kept[-1][3]
            # Strip rolling overlap lines carried over from the previous cue.
            while len(body_lines) > 1 and body_lines[0].lower() in (prev_text.lower(), prev_last.lower()):
                body_lines.pop(0)

        joined = ' '.join(body_lines).strip()
        if not joined:
            continue

        if kept:
            prev_text = kept[-1][2]
            prev_lower = prev_text.lower()
            joined_lower = joined.lower()
            if joined_lower == prev_lower:
                kept[-1][1] = end
                continue
            # Drop ultra-short rolling transition frames whose text is already covered by the previous cue.
            dur = _j._srt_ts_to_seconds(end) - _j._srt_ts_to_seconds(start)
            if dur <= 0.08 and joined_lower in prev_lower:
                continue
            # Single-line cumulative growth: keep only the newly appended suffix.
            if joined_lower.startswith(prev_lower) and len(joined) > len(prev_text):
                suffix = joined[len(prev_text):].lstrip(' ,;:-')
                if suffix:
                    joined = suffix
                    body_lines = [suffix]
                else:
                    kept[-1][1] = end
                    continue

        kept.append([start, end, joined, body_lines[-1]])

    if not kept:
        return ''
    out = []
    for idx, (start, end, cue_text, _last_line) in enumerate(kept, 1):
        out.append(f'{idx}\n{start} --> {end}\n{cue_text}\n')
    return '\n'.join(out) + '\n'


def _info_has_audio(info) -> bool | None:
    """True/False when formats declare audio; None when unknown (treat as present)."""
    formats = (info or {}).get('formats') or []
    root = (info or {}).get('acodec')
    if root not in (None, 'none') and root:
        return True
    if not formats:
        return None
    has_audio = any(f.get('acodec') not in (None, 'none') for f in formats)
    has_video = any(f.get('vcodec') not in (None, 'none') for f in formats)
    if has_audio:
        return True
    if has_video:
        return False
    return None


def _info_max_height(info) -> int:
    formats = (info or {}).get('formats') or []
    return max((f.get('height') or 0 for f in formats if f.get('vcodec') not in (None, 'none')), default=0)


def _info_thumbnail(info) -> str:
    thumb = str((info or {}).get('thumbnail') or '')
    if thumb.startswith('http'):
        return thumb[:500]
    for item in (info or {}).get('thumbnails') or []:
        url = str((item or {}).get('url') or '')
        if url.startswith('http'):
            return url[:500]
    return ''


# Info probe must finish soon after the API's 10s wait_for; download keeps 30s.
INSPECT_SOCKET_TIMEOUT = 8


def _extract_chapters(info, duration=None):
    """Normalize yt-dlp chapter metadata into bounded ``{title, start_sec, end_sec}`` dicts."""
    raw = info.get('chapters') if isinstance(info, dict) else None
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get('start_time'))
            end = float(item.get('end_time'))
        except (TypeError, ValueError):
            continue
        if start < 0 or end <= start:
            continue
        if isinstance(duration, (int, float)) and duration > 0:
            end = min(end, float(duration))
            if end <= start:
                continue
        title = str(item.get('title') or '').strip()[:120]
        if not title:
            continue
        out.append({'title': title, 'start_sec': round(start, 2), 'end_sec': round(end, 2)})
        if len(out) >= 60:
            break
    out.sort(key=lambda ch: ch['start_sec'])
    return out


def inspect_url(url, browser=None):
    """yt-dlp info-only probe before download (F4). Returns metadata for the import preview card."""
    _j = jobs_facade()
    from backend.utils.download_recovery import extract_info_with_recovery
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, ytdlp_js_runtimes
    options = {
        'skip_download': True,
        'quiet': True,
        'noplaylist': True,
        'ffmpeg_location': get_ffmpeg_path(),
        'writesubtitles': False,
        'writeautomaticsub': False,
        **ytdlp_js_runtimes(),
        # Bound the worker so asyncio.wait_for(10) does not leave yt-dlp running for 30s+.
        'socket_timeout': _j.INSPECT_SOCKET_TIMEOUT,
        'retries': 0,
        'extractor_retries': 0,
        'fragment_retries': 0,
    }
    if browser:
        options['cookiesfrombrowser'] = (browser,)
    info = extract_info_with_recovery(url, options)
    code = _j._platform_subtitle_code(info)
    auto_code = None if code else _j._platform_auto_subtitle_code(info)
    duration = info.get('duration')
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    chapters = _extract_chapters(info, duration)
    return {
        'title': str(info.get('title') or '')[:200],
        'duration': duration,
        'duration_sec': duration,
        'chapters': chapters,
        'has_manual_subtitle': bool(code),
        'has_auto_subtitle': bool(auto_code),
        'language': str(info.get('language') or '')[:32] or None,
        'max_height': _j._info_max_height(info) or None,
        'thumbnail': _j._info_thumbnail(info) or None,
        'has_audio': _j._info_has_audio(info),
    }


def download(project_id, url, browser, import_options=None):
    _j = jobs_facade()
    from backend.core.desktop_env_guard import check_heavy_job_disk_space
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, ytdlp_js_runtimes
    folder = _j.store.directory(project_id) / 'raw'
    folder.mkdir(exist_ok=True)
    check_heavy_job_disk_space((folder,))
    progress = _j.download_progress_hook(project_id)
    options = {'format': 'bestvideo[height<=1080]+bestaudio/best[height<=1080]', 'outtmpl': str(folder / 'input.%(ext)s'), 'merge_output_format': 'mp4', 'noplaylist': True, 'quiet': True, 'ffmpeg_location': get_ffmpeg_path(), 'socket_timeout': 30, 'progress_hooks': [progress], 'postprocessor_hooks': [progress], **ytdlp_js_runtimes()}
    if browser:
        options['cookiesfrombrowser'] = (browser,)
    from backend.utils.download_recovery import download_with_recovery
    download_with_recovery(url, {**options, 'writeinfojson': True})
    # Public listing text only: packaging checks nameplate names against it instead of guessing.
    info_path = folder / 'input.info.json'
    try:
        info = json.loads(info_path.read_text(encoding='utf-8')) if info_path.exists() else {}
    except (OSError, ValueError):
        info = {}
    finally:
        info_path.unlink(missing_ok=True)
    meta = {key: str(info.get(field) or '')[:300] for key, field in (('title', 'title'), ('channel', 'channel'))}
    height = _j._ensure_source_resolution(url, options, info, folder)
    if height:
        meta['source_height'] = height
    sub_kind = _j._fetch_platform_subtitles(url, options, info, folder)
    if sub_kind:
        meta['subtitle_source'] = 'platform_auto' if sub_kind == 'auto' else 'platform'
    _j.store.change(project_id, lambda data: data.update(source_meta=meta))
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.utils.thumbnail_generator import generate_project_thumbnail
    video = _j.source(project_id)
    _j._classify_landed_source(video, import_options)
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if not p:
            raise FileNotFoundError('项目已删除')
        # A thumbnail miss must not fail screening. ensure_project_thumbnail is the
        # same rule for local uploads; this call used to be bare.
        try:
            thumbnail = generate_project_thumbnail(project_id, video)
        except Exception:
            logger.warning('Project thumbnail generation failed', exc_info=True)
            thumbnail = None
        p.video_path = str(video)
        p.thumbnail = thumbnail
        db.commit()


MIN_SOURCE_HEIGHT = 720


# Clients tried when YouTube serves only low-resolution formats to the default one
# (its SABR streaming experiment drops the URLs of every format above 360p for some sessions).
RETRY_CLIENTS = (['web_safari'], ['web_embedded'], ['tv'])


def _video_height(path):
    from backend.services.publish_export import _probe
    try:
        return int(_probe(path).get('height') or 0)
    except Exception as exc:  # noqa: BLE001
        logger.debug('video height probe failed (%s)', type(exc).__name__)
        return 0


def _ensure_source_resolution(url, options, info, folder):
    """Re-download with another YouTube client when the file is far below what the video offers.

    A 360p source cropped to 1080×1920 is unusable; the listing usually still offers 1080p.
    Returns the final source height (0 when unknown).
    """
    _j = jobs_facade()
    try:
        current = source_path = next(p for p in folder.glob('input.*') if p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov'))
    except StopIteration:
        return 0
    height = _j._video_height(current)
    offered = max((f.get('height') or 0 for f in info.get('formats') or [] if f.get('vcodec') not in (None, 'none')), default=0)
    want = min(_j.MIN_SOURCE_HEIGHT, offered or _j.MIN_SOURCE_HEIGHT)
    youtube = 'youtube.com' in url or 'youtu.be' in url
    if not youtube or not height or height >= want:
        return height
    from backend.utils.download_recovery import download_with_recovery
    retry = folder / 'retry'
    for client in _j.RETRY_CLIENTS:
        shutil.rmtree(retry, ignore_errors=True)
        retry.mkdir()
        try:
            download_with_recovery(url, {**{k: v for k, v in options.items() if k != 'progress_hooks'},
                                         'outtmpl': str(retry / 'input.%(ext)s'), 'extractor_args': {'youtube': {'player_client': client}}})
            candidate = next(retry.glob('input.*'))
        except Exception as error:  # noqa: BLE001 - keep the file we have
            logger.warning('Re-download with %s failed: %s', client[0], type(error).__name__)
            continue
        better = _j._video_height(candidate)
        if better > height:
            source_path.unlink(missing_ok=True)
            source_path = folder / candidate.name
            candidate.replace(source_path)
            height = better
        if height >= want:
            break
    shutil.rmtree(retry, ignore_errors=True)
    if height < want:
        logger.warning('Source stays at %sp although %sp is offered', height, offered)
    return height


MIN_PLATFORM_CUES = 20


def _fetch_platform_subtitles(url, options, info, folder):
    """Fetch platform subtitles in the video's language instead of local speech recognition.

    Prefers creator-uploaded manual subtitles first. When manual subtitles are unavailable or too
    short, falls back to matching-language platform automatic captions (2-10) after cleaning and
    deduplicating rolling lines. Returns 'manual', 'auto', or False. Any problem keeps ASR.
    """
    _j = jobs_facade()
    target = folder / 'input.srt'
    if target.exists():
        return False

    def _record_origin(origin: str) -> None:
        # P1 #6: platform captions must survive 「从头重做」.
        try:
            from backend.services.studio import pipeline_resume
            video = next((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {
                '.mp4', '.mkv', '.webm', '.mov', '.m4v',
            } and p.name.startswith('input')), None)
            pipeline_resume.record_srt_origin(folder.parent / 'metadata', origin, video=video)
        except Exception:
            logger.debug('record platform srt_origin skipped', exc_info=True)

    base_opts = {key: value for key, value in options.items() if key not in ('format', 'merge_output_format', 'progress_hooks')}

    def _try_fetch(code: str, *, auto: bool) -> bool:
        prefix = 'platform_auto' if auto else 'platform'
        try:
            from backend.utils.download_recovery import download_with_recovery
            download_with_recovery(url, {
                **base_opts,
                'skip_download': True,
                'writesubtitles': not auto,
                'writeautomaticsub': auto,
                'subtitleslangs': [code],
                'subtitlesformat': 'srt/best',
                'postprocessors': [{'key': 'FFmpegSubtitlesConvertor', 'format': 'srt'}],
                'outtmpl': str(folder / f'{prefix}.%(ext)s'),
            })
            fetched = folder / f'{prefix}.{code}.srt'
            if not fetched.exists():
                return False
            raw = fetched.read_text(encoding='utf-8', errors='ignore')
            if auto:
                cleaned = _j._clean_auto_caption_srt(raw)
                if cleaned.count('-->') < _j.MIN_PLATFORM_CUES:
                    return False
                target.write_text(cleaned, encoding='utf-8')
                fetched.unlink(missing_ok=True)
                _record_origin('platform_auto')
                return True
            if raw.count('-->') < _j.MIN_PLATFORM_CUES:
                return False
            fetched.replace(target)
            _record_origin('platform')
            return True
        except Exception as error:  # noqa: BLE001 - speech recognition still works
            logger.warning('Platform %s subtitles unavailable: %s', 'auto' if auto else 'manual', type(error).__name__)
            return False
        finally:
            for leftover in folder.glob(f'{prefix}.*'):
                leftover.unlink(missing_ok=True)

    manual_code = _j._platform_subtitle_code(info)
    if manual_code and _try_fetch(manual_code, auto=False):
        return 'manual'
    auto_code = _j._platform_auto_subtitle_code(info)
    if auto_code and _try_fetch(auto_code, auto=True):
        return 'auto'
    return False


def ensure_project_thumbnail(project_id):
    """Local uploads need the same thumbnail initialization as URL imports."""
    _j = jobs_facade()
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.utils.thumbnail_generator import generate_project_thumbnail
    try:
        with SessionLocal() as db:
            project = db.get(Project, project_id)
            if project is None or project.thumbnail:
                return
        thumbnail = generate_project_thumbnail(project_id, _j.source(project_id))
        if thumbnail:
            with SessionLocal() as db:
                project = db.get(Project, project_id)
                if project is not None and not project.thumbnail:
                    project.thumbnail = thumbnail
                    db.commit()
    except Exception:
        logger.warning('Project thumbnail generation failed', exc_info=True)
