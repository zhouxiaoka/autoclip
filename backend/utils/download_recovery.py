"""Bounded media retries shared by legacy imports and Studio."""
import urllib.request
import logging
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)
import yt_dlp
from yt_dlp.cookies import CookieLoadError
try:
    from yt_dlp.networking.exceptions import RequestError as _YtDlpRequestError
except ImportError:  # pragma: no cover - older yt-dlp fallback
    _YtDlpRequestError = None

_REQUEST_ENCODING_ERRORS: tuple[type[BaseException], ...] = (
    (_YtDlpRequestError, UnicodeEncodeError) if _YtDlpRequestError is not None else (UnicodeEncodeError,)
)


def _is_header_encoding_failure(err: BaseException) -> bool:
    cur: BaseException | None = err
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, UnicodeEncodeError):
            return True
        next_cause = getattr(cur, 'cause', None) or cur.__cause__ or cur.__context__
        cur = next_cause if isinstance(next_cause, BaseException) else None
    msg = str(err).lower()
    return 'unicodeencodeerror' in msg or 'latin-1' in msg


def _is_latin1(value: object) -> bool:
    if not isinstance(value, str):
        return True
    try:
        value.encode('latin-1')
        return True
    except UnicodeEncodeError:
        return False


def _has_non_latin1_headers(opts: dict) -> bool:
    headers = opts.get('http_headers')
    if not isinstance(headers, dict):
        return False
    return any(not _is_latin1(k) or not _is_latin1(v) for k, v in headers.items())


def _strip_non_latin1_headers(opts: dict) -> None:
    headers = opts.get('http_headers')
    if not isinstance(headers, dict):
        return
    cleaned = {k: v for k, v in headers.items() if _is_latin1(k) and _is_latin1(v)}
    if cleaned:
        opts['http_headers'] = cleaned
    else:
        opts.pop('http_headers', None)

from backend.pipeline.failures import PipelineFailure
from backend.utils.download_failure_observe import (
    FILE_LOCKED_CODE,
    SOURCE_BLOCKED_CODE,
    SOURCE_NOT_FOUND_CODE,
    SOURCE_UNSUPPORTED_CODE,
    _ACCESS_BLOCKED,
    _BLOCKED_HTTP_ERROR,
    _CONNECTION,
    _FRAME,
    _LOGIN_REQUIRED,
    _NOT_FOUND,
    _NOT_FOUND_PHRASES,
    _TIMEOUT,
    _UNSUPPORTED,
    _rename_locked,
)

# yt-dlp 默认 file_access_retries=3，且不设 file_access 的 retry sleep，
# 两次尝试之间只在 warn 里睡约 10ms。Windows 杀毒/索引锁住
# .part → 成片 的 rename 时是 WinError 32（errno EACCES），30ms 内经常放不掉，
# 于是报 “Giving up after 3 retries”（#410）。把这一次下载里的 rename 拉长到
# 最多 8 次、合计约 9 秒；调用方显式传入的次数或 sleep 不覆盖。
FILE_ACCESS_RETRIES = 8
DEFAULT_RETRIES = 8
DEFAULT_FRAGMENT_RETRIES = 8


COOKIE_ACCESS_HINT = '无法读取浏览器登录信息。请完全退出该浏览器后再重试，或换一个已登录的浏览器。公开视频也可以不选浏览器。原素材已保留。'
# 也是前端 i18n 的 key（8 个 locale），改动时同步 frontend/src/i18n/locales/*.json 与 browserCookieRecovery.ts。
SOURCE_BLOCKED_HINT = '视频网站拒绝了这次下载（HTTP 403/412/429），常见于当前网络被网站风控或请求过于频繁。请稍后换个网络（如手机热点）重试，或在导入时选择已登录的浏览器读取 Cookie。'
# 找不到片源。也是前端 i18n 的 key，改动时同步 locales。不要带 URL、状态码或 yt-dlp 原文。
SOURCE_NOT_FOUND_HINT = '找不到这个视频，它可能已被删除或链接不正确。请核对链接，或换一个视频后重试。'
SOURCE_UNSUPPORTED_HINT = None  # resolved via failure_messages.sentence
# Download timeouts keep error_code connection, but the user sentence is
# INGEST_CONNECTION_MESSAGE. sentence('connection') stays the model-service line.
# 私密、地区/年龄限制、版权或人机验证。仍用 source_blocked，但不用 403/412/429 那句（这里没有那些状态码）。
SOURCE_ACCESS_HINT = '这个视频当前无法访问，可能是私密、地区或年龄限制，或网站要求登录确认。请换一个公开视频，或在导入时选择已登录的浏览器读取 Cookie。'
# 这一次下载里的 rename 已经用完 file_access 预算。用户句只来自 failure_messages.json。
# Codes and matchers live in download_failure_observe so contract checks need no yt_dlp.


_COOKIE_LOCK_OR_DPAPI_TOKENS = (
    'dpapi', 'v20', 'app-bound', 'app_bound', 'decrypt',
    'could not copy', 'permission denied', 'winerror 32', 'database is locked',
)

_PROXY_ERROR_TOKENS = (
    'proxyerror', 'unable to connect to proxy', 'cannot connect to proxy',
    'failed to connect to proxy', 'tunnel connection failed', 'proxy refused',
    'proxy connection', 'socks',
)

_YT_CLIENT_FALLBACK_TOKENS = (
    'sabr', 'n challenge', 'js challenge', 'po token',
    'failed to extract any player response', 'unable to extract player',
    'signature extraction failed', 'nsig extraction failed',
)

_YT_FALLBACK_PLAYER_CLIENTS = ['tv', 'web_safari']
_YT_CLIENT_ESCAPE_LADDER: tuple[list[str], ...] = (
    ['tv', 'web_safari'],
    ['tv_embedded'],
    ['ios'],
    ['android'],
    ['web_creator'],
)

_YT_720P_FALLBACK_FORMAT = (
    'bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/'
    'best[height<=720][ext=mp4]/best[height<=720]/best'
)
_NON_YT_720P_FALLBACK_FORMAT = 'best[height<=720]/best'
_REMUX_SINGLE_STREAM_FORMAT = 'best[height<=1080][ext=mp4]/best[ext=mp4]/best[height<=1080]/best'
_REMUX_FAILURE_TOKENS = (*_FRAME, 'ffprobe', 'remux', 'postprocessor')

_720P_DOWNGRADE_TOKENS = (
    'requested format is not available',
    'the downloaded file is empty',
    'fragment',
    'hls',
    'm3u8',
    'unable to download video data',
    'did not get any data blocks',
    'throttl',
    'http error 500',
    'http error 502',
    'http error 503',
)


class _AttemptWarningLogger:
    """Record yt-dlp warnings/errors per attempt while forwarding to any caller logger."""

    def __init__(self, delegate=None):
        self._delegate = delegate
        self.messages: list[str] = []

    def debug(self, msg):
        if self._delegate is not None and hasattr(self._delegate, 'debug'):
            self._delegate.debug(msg)

    def info(self, msg):
        if self._delegate is not None and hasattr(self._delegate, 'info'):
            self._delegate.info(msg)

    def warning(self, msg):
        self.messages.append(str(msg))
        if self._delegate is not None and hasattr(self._delegate, 'warning'):
            self._delegate.warning(msg)

    def error(self, msg):
        self.messages.append(str(msg))
        if self._delegate is not None and hasattr(self._delegate, 'error'):
            self._delegate.error(msg)

    def diagnostic_text(self) -> str:
        return '\n'.join(self.messages).lower()


def _should_retry_direct_without_proxy(text: str, opts: dict) -> bool:
    """Retry once with proxy='' when yt-dlp failed through a configured system proxy."""
    if opts.get('proxy') is not None:
        return False
    if not any(tok in text for tok in _PROXY_ERROR_TOKENS):
        return False
    try:
        return bool(urllib.request.getproxies())
    except Exception:  # noqa: BLE001
        return False


def _has_explicit_yt_client(opts: dict) -> bool:
    yt_args = (opts.get('extractor_args') or {}).get('youtube') or {}
    return bool(yt_args.get('player_client'))


def _apply_youtube_fallback_client(opts: dict, step: int = 0) -> None:
    """Switch YouTube extractor player_client along the escape ladder without mutating caller dicts."""
    existing_args = dict(opts.get('extractor_args') or {})
    yt_args = dict(existing_args.get('youtube') or {})
    idx = max(0, min(int(step), len(_YT_CLIENT_ESCAPE_LADDER) - 1))
    yt_args['player_client'] = list(_YT_CLIENT_ESCAPE_LADDER[idx])
    existing_args['youtube'] = yt_args
    opts['extractor_args'] = existing_args


def _notify_ytdlp_auto_update(reason: str) -> None:
    """Best-effort daily-throttled background yt-dlp hot-update trigger on 403/412/extractor failure."""
    try:
        from backend.services import ytdlp_runtime
        ytdlp_runtime.maybe_auto_update_on_failure(reason, blocking=False)
    except Exception:  # noqa: BLE001
        pass


def _browser_cookie_permission_failure(error):
    """Recognize yt-dlp's typed CookieLoadError from locked DB or Windows DPAPI/v20 encryption."""
    pending, seen = [error], set()
    cookie_failure = permission_or_dpapi = False
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, CookieLoadError):
            cookie_failure = True
        msg = str(current).lower()
        if any(tok in msg for tok in _COOKIE_LOCK_OR_DPAPI_TOKENS):
            permission_or_dpapi = True
        if isinstance(current, PermissionError):
            permission_or_dpapi = True
        pending.extend((current.__cause__, current.__context__))
        info = getattr(current, 'exc_info', None)
        if isinstance(info, tuple) and len(info) > 1:
            pending.append(info[1])
    return cookie_failure and permission_or_dpapi


_COOKIE_MISSING_TOKENS = (
    'could not find',
    'no such file or directory',
    'cannot find the path specified',
    'cannot find the file specified',
    'cookies database',
)


def _wrapped_file_not_found_failure(error: BaseException) -> bool:
    """Detect ``FileNotFoundError`` or missing-cookie-DB ``CookieLoadError`` wrapped in ``DownloadError``."""
    pending: list = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, FileNotFoundError):
            return True
        if isinstance(current, CookieLoadError):
            msg = str(current).lower()
            if any(tok in msg for tok in _COOKIE_MISSING_TOKENS):
                return True
        pending.extend((current.__cause__, current.__context__))
        info = getattr(current, 'exc_info', None)
        if isinstance(info, tuple) and len(info) > 1:
            pending.append(info[1])
    return False


def file_access_backoff(n=0) -> float:
    """Seconds to wait before file-access retry ``n`` (0-based). Eight retries sum to 9s."""
    return min(2.0, 0.25 * (int(n) + 1))


def http_retry_backoff(n=0) -> float:
    """Bounded linear backoff for transient HTTP / HLS fragment retries."""
    return min(4.0, 0.5 * (int(n) + 1))


def recovery_options(options: dict) -> dict:
    """yt-dlp options for one download, including the Windows rename-lock budget.

    Callers may override socket_timeout / retries (inspect_url uses a shorter
    budget so a timed-out probe does not keep a threadpool worker forever).
    """
    opts = dict(options)
    opts.setdefault('socket_timeout', 30)
    opts.setdefault('retries', DEFAULT_RETRIES)
    opts.setdefault('fragment_retries', DEFAULT_FRAGMENT_RETRIES)
    opts.setdefault('extractor_retries', 3)
    opts.setdefault('concurrent_fragment_downloads', 1)
    opts.setdefault('skip_unavailable_fragments', False)
    opts.setdefault('continuedl', True)
    opts.setdefault('file_access_retries', FILE_ACCESS_RETRIES)
    sleeps = dict(opts.get('retry_sleep_functions') or {})
    sleeps.setdefault('file_access', file_access_backoff)
    sleeps.setdefault('http', http_retry_backoff)
    sleeps.setdefault('fragment', http_retry_backoff)
    opts['retry_sleep_functions'] = sleeps
    return opts


def download_with_recovery(url: str, options: dict):
    opts = recovery_options(options)
    youtube = urlparse(url).hostname in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be'}
    public_site = youtube or urlparse(url).hostname in {'bilibili.com', 'www.bilibili.com', 'm.bilibili.com', 'b23.tv'}
    caller_explicit_yt_client = _has_explicit_yt_client(opts)
    caller_requested_format = bool(str(opts.get('format') or '').strip())
    retried_subtitles = retried_format = retried_cookies = retried_non_hls = retried_direct = retried_720p = False
    retried_mkv_merge = retried_single_stream = False
    yt_client_step = 0
    while True:
        attempt_logger = _AttemptWarningLogger(opts.get('logger'))
        attempt_opts = {**opts, 'logger': attempt_logger}
        outtmpl = attempt_opts.get('outtmpl')
        if isinstance(outtmpl, str) and outtmpl.strip() and '%' not in str(Path(outtmpl).parent):
            try:
                Path(outtmpl).parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        try:
            with yt_dlp.YoutubeDL(attempt_opts) as downloader:
                result = downloader.download([url])
            if result:
                raise PipelineFailure(
                    'INGEST',
                    '视频下载未完成，请检查网络后重试；已下载的分片将用于续传。',
                    code='connection',
                )
            return result
        except FileNotFoundError as fnf_err:
            if public_site and (opts.get('cookiesfrombrowser') or opts.get('cookiefile')) and not retried_cookies:
                logger.warning('yt-dlp FileNotFoundError with cookies (%s); retrying without cookies', fnf_err)
                retried_cookies = True
                opts.pop('cookiesfrombrowser', None)
                opts.pop('cookiefile', None)
                continue
            logger.warning('yt-dlp FileNotFoundError during download: %s', fnf_err)
            raise PipelineFailure(
                'INGEST',
                '下载所需的临时文件或运行组件丢失，请重试一次。',
                code='missing_resource',
            ) from fnf_err
        except _REQUEST_ENCODING_ERRORS as req_err:
            if _is_header_encoding_failure(req_err):
                if (opts.get('cookiesfrombrowser') or opts.get('cookiefile') or _has_non_latin1_headers(opts)) and not retried_cookies:
                    logger.warning('yt-dlp header/cookie encoding failure (%s); stripping cookies/non-latin1 headers and retrying', type(req_err).__name__)
                    retried_cookies = True
                    opts.pop('cookiesfrombrowser', None)
                    opts.pop('cookiefile', None)
                    _strip_non_latin1_headers(opts)
                    continue
                logger.warning('yt-dlp RequestError/UnicodeEncodeError during download: %s', type(req_err).__name__)
                raise PipelineFailure(
                    'INGEST',
                    '请求头或登录 Cookie 包含无法编码的字符，已尝试移除后仍无法下载；请清理无效 Cookie 后重试。',
                    code='invalid_input',
                ) from req_err
            logger.warning('yt-dlp RequestError during download: %s', type(req_err).__name__)
            raise PipelineFailure(
                'INGEST',
                '视频下载网络请求失败，请检查网络或代理后重试。',
                code='connection',
            ) from req_err
        except (yt_dlp.utils.DownloadError, CookieLoadError) as error:
            if opts.get('cookiesfrombrowser') and _browser_cookie_permission_failure(error):
                # Browser cookies are optional for public media. Do not touch the
                # browser database, export credentials, or retry its locked file.
                if public_site and not opts.get('cookiefile') and not retried_cookies:
                    retried_cookies = True
                    opts.pop('cookiesfrombrowser')
                    continue
                _raise_cookie_access()
            if _wrapped_file_not_found_failure(error):
                if public_site and (opts.get('cookiesfrombrowser') or opts.get('cookiefile')) and not retried_cookies:
                    logger.warning('yt-dlp wrapped FileNotFoundError/CookieLoadError (%s); retrying without cookies', error)
                    retried_cookies = True
                    opts.pop('cookiesfrombrowser', None)
                    opts.pop('cookiefile', None)
                    continue
                logger.warning('yt-dlp missing file/cookie during download: %s', error)
                raise PipelineFailure(
                    'INGEST',
                    '下载所需的临时文件或运行组件丢失，请重试一次。',
                    code='missing_resource',
                ) from error
            text = str(error).lower()
            diag = f"{text}\n{attempt_logger.diagnostic_text()}" if attempt_logger.messages else text
            if not retried_direct and _should_retry_direct_without_proxy(diag, opts):
                retried_direct = True
                opts['proxy'] = ''
                continue
            if not retried_subtitles and ('subtitle' in text or 'subtitles' in text) and (opts.get('writesubtitles') or opts.get('writeautomaticsub')):
                retried_subtitles = True
                opts.update(writesubtitles=False, writeautomaticsub=False)
                continue
            if (
                youtube
                and not caller_explicit_yt_client
                and yt_client_step < len(_YT_CLIENT_ESCAPE_LADDER)
                and any(tok in diag for tok in _YT_CLIENT_FALLBACK_TOKENS)
            ):
                _apply_youtube_fallback_client(opts, yt_client_step)
                yt_client_step += 1
                continue
            if youtube and not retried_format and any(code in text for code in (
                'http error 403', 'http error 500', 'http error 502', 'http error 503',
                'requested format is not available', 'the downloaded file is empty',
            )):
                retried_format = True
                opts['format'] = 'bestvideo[height<=1080][protocol*=m3u8]+bestaudio[protocol*=m3u8]/best[height<=1080][protocol*=m3u8]/best[ext=mp4]/best'
                continue
            if not youtube and not retried_format and 'requested format is not available' in text:
                retried_format = True
                opts['format'] = 'best[height<=1080]/best'
                continue
            if youtube and not retried_non_hls and any(tok in text for tok in (
                'fragment', 'hls', 'm3u8', 'unable to download video data', 'did not get any data blocks',
            )):
                retried_non_hls = True
                opts['format'] = 'bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[ext=mp4]/best'
                continue
            if (
                youtube
                and not retried_720p
                and (retried_format or retried_non_hls)
                and (
                    any(tok in text for tok in _720P_DOWNGRADE_TOKENS)
                    or (caller_requested_format and 'http error 403' in text)
                )
            ):
                retried_720p = True
                opts['format'] = _YT_720P_FALLBACK_FORMAT
                continue
            if (
                not youtube
                and not retried_720p
                and retried_format
                and any(tok in text for tok in _720P_DOWNGRADE_TOKENS)
            ):
                retried_720p = True
                opts['format'] = _NON_YT_720P_FALLBACK_FORMAT
                continue
            if any(tok in diag for tok in _REMUX_FAILURE_TOKENS):
                if not retried_mkv_merge and str(opts.get('merge_output_format') or '').lower() == 'mp4':
                    retried_mkv_merge = True
                    opts['merge_output_format'] = 'mkv'
                    continue
                if not retried_single_stream:
                    retried_single_stream = True
                    opts['format'] = _REMUX_SINGLE_STREAM_FORMAT
                    opts.pop('merge_output_format', None)
                    opts.pop('postprocessors', None)
                    continue
            if retried_cookies:
                _raise_cookie_access()
            blocked = _BLOCKED_HTTP_ERROR.search(text)
            if blocked:
                status_code = int(blocked[1])
                if status_code in (403, 412):
                    _notify_ytdlp_auto_update(f'http_{status_code}')
                # The site refused this network/client (e.g. Bilibili 412 risk control on
                # datacenter IPs). Expected and actionable: a stable code and a translated
                # hint, never yt-dlp's English text, URL or response.
                raise PipelineFailure('INGEST', SOURCE_BLOCKED_HINT, code=SOURCE_BLOCKED_CODE,
                                      http_status=status_code) from None
            if yt_client_step > 0 or any(tok in diag for tok in _YT_CLIENT_FALLBACK_TOKENS):
                _notify_ytdlp_auto_update('extractor_challenge')
            kind = _link_failure(text)
            if kind:
                code, hint = kind
                raise PipelineFailure('INGEST', hint, code=code) from None
            if _rename_locked(text):
                # yt-dlp already spent file_access_retries. Do not start another
                # download, and do not keep the path or the English WinError text.
                from backend.core.failure_codes import sentence
                raise PipelineFailure('INGEST', sentence(FILE_LOCKED_CODE), code=FILE_LOCKED_CODE) from None
            mapped = classify_download_error_text(text)
            if mapped:
                code, hint = mapped
                raise PipelineFailure('INGEST', hint, code=code) from None
            raise


def extract_info_with_recovery(url: str, options: dict):
    """Info-only extract (skip_download). Same cookie / access recovery as download_with_recovery."""
    opts = recovery_options({**options, 'skip_download': True, 'quiet': True, 'noplaylist': True})
    # Info probes never need rename retries or continuedl fragments.
    opts.pop('continuedl', None)
    youtube = urlparse(url).hostname in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be'}
    public_site = youtube or urlparse(url).hostname in {'bilibili.com', 'www.bilibili.com', 'm.bilibili.com', 'b23.tv'}
    caller_explicit_yt_client = _has_explicit_yt_client(opts)
    retried_cookies = retried_direct = False
    yt_client_step = 0
    while True:
        attempt_logger = _AttemptWarningLogger(opts.get('logger'))
        attempt_opts = {**opts, 'logger': attempt_logger}
        try:
            with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if not isinstance(info, dict):
                raise PipelineFailure(
                    'INGEST',
                    '无法读取视频信息，请检查链接后重试。',
                    code=SOURCE_UNSUPPORTED_CODE,
                )
            return info
        except (yt_dlp.utils.DownloadError, CookieLoadError) as error:
            if opts.get('cookiesfrombrowser') and _browser_cookie_permission_failure(error):
                if public_site and not opts.get('cookiefile') and not retried_cookies:
                    retried_cookies = True
                    opts.pop('cookiesfrombrowser')
                    continue
                _raise_cookie_access()
            text = str(error).lower()
            diag = f"{text}\n{attempt_logger.diagnostic_text()}" if attempt_logger.messages else text
            if not retried_direct and _should_retry_direct_without_proxy(diag, opts):
                retried_direct = True
                opts['proxy'] = ''
                continue
            if (
                youtube
                and not caller_explicit_yt_client
                and yt_client_step < len(_YT_CLIENT_ESCAPE_LADDER)
                and any(tok in diag for tok in _YT_CLIENT_FALLBACK_TOKENS)
            ):
                _apply_youtube_fallback_client(opts, yt_client_step)
                yt_client_step += 1
                continue
            if retried_cookies:
                _raise_cookie_access()
            blocked = _BLOCKED_HTTP_ERROR.search(text)
            if blocked:
                status_code = int(blocked[1])
                if status_code in (403, 412):
                    _notify_ytdlp_auto_update(f'http_{status_code}')
                raise PipelineFailure('INGEST', SOURCE_BLOCKED_HINT, code=SOURCE_BLOCKED_CODE,
                                      http_status=status_code) from None
            if yt_client_step > 0 or any(tok in diag for tok in _YT_CLIENT_FALLBACK_TOKENS):
                _notify_ytdlp_auto_update('extractor_challenge')
            kind = _link_failure(text)
            if kind:
                code, hint = kind
                raise PipelineFailure('INGEST', hint, code=code) from None
            mapped = classify_download_error_text(text)
            if mapped:
                code, hint = mapped
                raise PipelineFailure('INGEST', hint, code=code) from None
            raise


def _raise_cookie_access():
    """The browser cookie database could not be read.

    Same code as a site access block so the studio card opens the existing
    browser picker, and so this expected environment failure stays off Sentry.
    The sentence is the quit-or-switch-browser hint, not the 403/bot copy.
    No browser path, URL, or site status is attached.
    """
    raise PipelineFailure('INGEST', COOKIE_ACCESS_HINT, code=SOURCE_BLOCKED_CODE) from None


def _link_failure(text: str):
    """A missing or gated link that is not HTTP 403/412/429.

    Access rules win over the generic "video unavailable" phrase. Nothing here
    copies the extractor text, the URL, or a site status into the user sentence.
    """
    if _ACCESS_BLOCKED.search(text):
        return SOURCE_BLOCKED_CODE, SOURCE_ACCESS_HINT
    if _NOT_FOUND.search(text):
        return SOURCE_NOT_FOUND_CODE, SOURCE_NOT_FOUND_HINT
    return None


def classify_download_error_text(text: str):
    """Map DownloadError text to (code, hint) or None. Hint never contains the source text/URL."""
    lowered = (text or '').lower()
    # Priority per plan 2B (top → bottom). Access/not-found already covered by _link_failure.
    # N5: FRAME before CONNECTION/TIMEOUT so "ffmpeg … timed out" → frame_extract_failed.
    if any(p in lowered for p in _LOGIN_REQUIRED):
        return SOURCE_BLOCKED_CODE, SOURCE_ACCESS_HINT
    if any(p in lowered for p in _NOT_FOUND_PHRASES):
        return SOURCE_NOT_FOUND_CODE, SOURCE_NOT_FOUND_HINT
    if any(p in lowered for p in _FRAME):
        from backend.core.failure_codes import sentence
        return 'frame_extract_failed', sentence('frame_extract_failed')
    if any(p in lowered for p in _CONNECTION) or any(p in lowered for p in _TIMEOUT):
        from backend.utils.download_failure_observe import INGEST_CONNECTION_MESSAGE
        return 'connection', INGEST_CONNECTION_MESSAGE
    if any(p in lowered for p in _UNSUPPORTED):
        from backend.core.failure_codes import sentence
        return SOURCE_UNSUPPORTED_CODE, sentence(SOURCE_UNSUPPORTED_CODE)
    return None
