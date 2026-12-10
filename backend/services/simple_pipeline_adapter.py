"""
简化的流水线适配器 - 集成新的进度系统
"""

import logging
import os
import time
from typing import Dict, Any, Optional, Callable
from pathlib import Path

from backend.services.simple_progress import emit_progress, clear_progress
from backend.core.job_budget import JobDurationExceeded
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
from backend.utils.text_processor import TextProcessor
from backend.pipeline.failures import (
    PipelineFailure, HINT_LOWER_THRESHOLD, HINT_CHECK_FFMPEG, http_status_of,
    llm_key_failure, failure_from_speech_error, missing_subtitle_failure,
    cloud_transcription_failure,
    empty_timeline_failure,
)
from backend.pipeline.step1_outline import run_step1_outline
from backend.pipeline.step2_timeline import run_step2_timeline
from backend.pipeline.step3_scoring import run_step3_scoring
from backend.pipeline.step4_title import run_step4_title
from backend.core import llm_usage
from backend.pipeline.step5_clustering import run_step5_clustering
from backend.pipeline.step6_video import run_step6_video
from backend.services.studio import pipeline_resume

logger = logging.getLogger(__name__)



STUDIO_TRANSCRIBING_MESSAGE = '正在生成字幕'
STUDIO_PRODUCTION_MESSAGE = '正在制作可发布成片'

# Transcription is the slow part of SUBTITLE (minutes for a long talk), so it gets almost the whole
# stage band: sub-steps 5 → 95 of SUBTITLE, i.e. the project bar moves from 10% to 24% with the audio.
# #301 used sub-steps 25 → 40, which compute_percent turns into only 13% → 16% of the project bar
# (SUBTITLE is the 10–25% band), so the home card sat at 14–16% for the whole run (RC156 #22).
TRANSCRIBE_START_SUBPERCENT = 5
TRANSCRIBE_DONE_SUBPERCENT = 100

def _plan_source_window(project_id: str):
    """Absolute (start, end) seconds from plan.overrides.source_window, or None (T2)."""
    try:
        from backend.services.studio import store
        plan = (store.read(project_id) or {}).get('plan') or {}
        window = (plan.get('overrides') or {}).get('source_window')
        if not isinstance(window, dict):
            return None
        start = float(window.get('start', 0) or 0)
        end = float(window['end'])
        if end <= start or start < 0:
            return None
        return start, end
    except Exception:  # noqa: BLE001 — never block transcription on a missing plan
        logger.debug('source_window lookup failed', exc_info=True)
        return None


def _cut_audio_window(video: Path, start: float, end: float, out_wav: Path) -> Path:
    """ffmpeg -ss/-t extract of [start, end) as 16 kHz mono PCM for ASR (T2)."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path
    import subprocess
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.1, end - start)
    cmd = [
        get_ffmpeg_path(), '-y',
        '-ss', f'{start:.3f}',
        '-t', f'{duration:.3f}',
        '-i', str(video),
        '-vn', '-acodec', 'pcm_s16le', '-ar', '16000', '-ac', '1',
        str(out_wav),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', timeout=600)
    if result.returncode != 0 or not out_wav.is_file():
        raise PipelineFailure('SUBTITLE', f'按时间窗口提取音频失败: {(result.stderr or "")[-400:]}', code='frame_extract_failed')
    return out_wav


_EMPTY_ASR_STREAK: dict[str, int] = {}


def _probe_audio_mean_volume_db(video_path: Path) -> float | None:
    """Fast FFmpeg volumedetect probe to distinguish silent tracks from ASR empty outputs."""
    try:
        import re as _re
        import subprocess as _sp
        from backend.utils.ffmpeg_utils import get_ffmpeg_path

        ffmpeg_bin = get_ffmpeg_path()
        if not ffmpeg_bin or not video_path.is_file():
            return None
        proc = _sp.run(
            [ffmpeg_bin, '-hide_banner', '-t', '30', '-i', str(video_path), '-af', 'volumedetect', '-f', 'null', '-'],
            stdout=_sp.DEVNULL,
            stderr=_sp.PIPE,
            text=True,
            timeout=10,
            check=False,
        )
        match = _re.search(r'mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB', proc.stderr or '')
        return float(match.group(1)) if match else None
    except Exception:  # noqa: BLE001
        return None


def _transcription_empty_failure(video_path: Path) -> PipelineFailure:
    """Build a clear, actionable transcription_empty failure distinguishing silent tracks vs ASR miss."""
    try:
        sig = f'{video_path.resolve()}::{video_path.stat().st_size}'
    except OSError:
        sig = str(video_path)
    streak = _EMPTY_ASR_STREAK.get(sig, 0) + 1
    _EMPTY_ASR_STREAK[sig] = streak
    mean_db = _probe_audio_mean_volume_db(video_path)
    if mean_db is not None and mean_db < -55.0:
        msg = (
            '视频音轨几乎没有可识别人声（静音或纯画面）。'
            '可勾选「无语音 / 游戏纯画面？跳过转写」改用画面分析，或手动上传 SRT 字幕。'
        )
    elif streak >= 2:
        msg = (
            '该视频连续多次本地转写均未识别出文字，请勿重复重试。'
            '建议在设置中切换「云端转写」、手动上传 SRT 字幕，或选择「跳过转写（不含字幕）」改用画面分析。'
        )
    else:
        msg = (
            '视频包含声音但本地转写未能识别出清晰人声（可能为纯音乐、方言或背景噪音偏大）。'
            '建议切换「云端转写」重试，或上传 SRT 字幕 / 选择「跳过转写」改用画面分析。'
        )
    return PipelineFailure('SUBTITLE', msg, code='transcription_empty')


def _apply_source_window_to_srt(srt_path: Path, start: float, end: float, *, shift: float = 0.0, dest: Path | None = None) -> Path:
    """Keep cues overlapping [start, end] on the original timeline; optional shift from a cut (T2).

    Clip timestamps stay absolute on the original source. ``shift`` maps ASR times from a
    temp cut (relative to cut start) back onto the original timeline before filtering.
    """
    import pysrt
    subs = pysrt.open(str(srt_path))
    kept = pysrt.SubRipFile()
    for sub in subs:
        if shift:
            sub.shift(seconds=shift)
        cue_start = sub.start.ordinal / 1000.0
        cue_end = sub.end.ordinal / 1000.0
        if cue_end <= start or cue_start >= end:
            continue
        # Clamp to the window without shifting the rest of the timeline.
        if cue_start < start:
            sub.start.ordinal = int(round(start * 1000))
        if cue_end > end:
            sub.end.ordinal = int(round(end * 1000))
        if sub.end.ordinal <= sub.start.ordinal:
            continue
        sub.index = len(kept) + 1
        kept.append(sub)
    out = dest or srt_path
    kept.save(str(out), encoding='utf-8')
    return out



def transcription_subpercent(fraction: float) -> float:
    """SUBTITLE sub-step for `fraction` of the audio transcribed."""
    return TRANSCRIBE_START_SUBPERCENT + 90 * max(0.0, min(1.0, fraction))


class TranscriptionProgress:
    """Show transcription progress as the share of audio already processed (RC156 Win QA #14).

    - Project progress bar (home card, project page): SUBTITLE follows the audio across most of
      its band (10% → 24% of the whole bar) instead of sitting on fixed checkpoints.
    - Studio (managed import): analysis shows 「正在生成字幕 · N%」 with N = processed / total audio.
    Writes are throttled to whole-percent steps at most every `interval` seconds.
    """

    def __init__(self, project_id: str, interval: float = 2.0):
        self.project_id = project_id
        self.interval = interval
        self.last_percent = -1
        self.last_at = None

    def __call__(self, fraction: float) -> None:
        import time
        from backend.core.project_cancellation import checkpoint
        checkpoint(self.project_id)  # deleted mid-transcription: stop Whisper (RC156 #12)
        percent = int(fraction * 100)
        now = time.monotonic()
        if percent <= self.last_percent or (percent < 100 and self.last_at is not None and now - self.last_at < self.interval):
            return
        self.last_percent, self.last_at = percent, now
        emit_progress(self.project_id, "SUBTITLE", "正在使用AI生成字幕...", subpercent=transcription_subpercent(fraction))
        self._studio(lambda analysis: analysis.update(message=STUDIO_TRANSCRIBING_MESSAGE, percent=percent))

    def _studio(self, update) -> None:
        self.studio_update(self.project_id, update)

    @staticmethod
    def studio_update(project_id: str, update) -> None:
        from backend.services.studio import store
        try:
            if not (store.directory(project_id) / 'metadata' / 'studio.json').is_file():
                return  # legacy project: never create Studio state
            def mutate(data):
                analysis = data.get('analysis')
                if isinstance(analysis, dict) and analysis.get('status') == 'running' and analysis.get('phase') == 'production':
                    update(analysis)
            store.change(project_id, mutate)
        except FileNotFoundError:
            raise
        except Exception as error:  # noqa: BLE001 - progress display never fails the pipeline
            logger.debug('Studio transcription progress skipped: %s', type(error).__name__)

    @classmethod
    def finish_studio(cls, project_id: str) -> None:
        """Leave the production message, and keep a project-scale percent.

        The audio share (0–100) must not stay on screen as 100% while the rest
        of the run continues, and it must not disappear. The number is the
        SUBTITLE band (simple_progress), or whatever the project bar already
        reached if that is further along.
        """
        from backend.services.simple_progress import compute_percent

        def restore(analysis):
            if analysis.get('message') != STUDIO_TRANSCRIBING_MESSAGE:
                return
            analysis['message'] = STUDIO_PRODUCTION_MESSAGE
            percent = compute_percent('SUBTITLE', TRANSCRIBE_DONE_SUBPERCENT)
            previous = analysis.get('progress_percent')
            if isinstance(previous, (int, float)):
                percent = max(percent, int(previous))
            analysis['percent'] = percent
            analysis['progress_percent'] = percent
            analysis['progress_stage'] = analysis.get('progress_stage') or 'SUBTITLE'
            analysis['progress_approximate'] = False
        try:
            cls.studio_update(project_id, restore)
        except FileNotFoundError:
            pass


def mirror_studio_progress(project_id: str, stage: str, percent: int, message: str, *, approximate: bool) -> None:
    """Mirror one simple_progress snapshot into a running Studio production.

    Download and transcription keep their own measured `percent` (bytes / audio).
    The project bar lives in `progress_percent`. After transcription, `percent`
    follows the project bar so the results page never goes blank.
    DONE is not mirrored: the content pipeline finishes before Studio renders,
    and 100% is reserved for a run that has actually finished.
    """
    if not project_id or stage == 'DONE':
        return
    shown = max(0, min(99, int(percent)))

    def update(analysis):
        previous = analysis.get('progress_percent')
        if isinstance(previous, (int, float)) and shown < int(previous):
            kept = int(previous)
        else:
            kept = shown
        if (
            analysis.get('progress_percent') == kept
            and analysis.get('progress_stage') == stage
            and analysis.get('progress_message') == message
            and analysis.get('progress_approximate') is approximate
            and (analysis.get('message') == STUDIO_TRANSCRIBING_MESSAGE or analysis.get('percent') == kept)
        ):
            return
        if analysis.get('progress_stage') != stage or not isinstance(analysis.get('progress_since'), int):
            analysis['progress_since'] = int(time.time())
        analysis['progress_percent'] = kept
        analysis['progress_stage'] = stage
        analysis['progress_message'] = message
        analysis['progress_approximate'] = approximate
        if analysis.get('message') != STUDIO_TRANSCRIBING_MESSAGE:
            analysis['percent'] = kept

    TranscriptionProgress.studio_update(project_id, update)


def mark_transcription_skipped(project_id: str, metadata_dir: Path) -> None:
    """Persist the explicit existing-subtitle route before analysis starts."""
    from backend.services.studio import pipeline_resume, source_resolver, store

    stamp_origin = (pipeline_resume.read_stamp(metadata_dir) or {}).get('srt_origin')
    try:
        source_link_origin = (source_resolver.read_source_link(project_id) or {}).get('subtitle_origin')
    except (OSError, ValueError, source_resolver.SourceReferenceError):
        source_link_origin = None
    origin = str(stamp_origin or source_link_origin or 'attached')
    message = '已跳过语音转字幕（使用已有 .srt）'
    emit_progress(project_id, 'SUBTITLE', message, subpercent=100)

    def update(data):
        analysis = data.get('analysis')
        if not isinstance(analysis, dict):
            return
        analysis['transcription'] = {
            'state': 'skipped',
            'origin': origin,
            'source': 'existing_srt',
        }
        analysis['progress_stage'] = 'SUBTITLE'
        analysis['progress_message'] = message
        analysis['progress_approximate'] = False

    try:
        store.change(project_id, update)
    except FileNotFoundError:
        # Legacy adapters can run without a Studio workspace; the progress snapshot
        # still records the visible skip while Studio projects persist the detail.
        logger.debug('Studio skip state unavailable for %s', project_id)

class SimplePipelineAdapter:
    """简化的流水线适配器，使用固定阶段进度系统"""
    
    def __init__(self, project_id: str, task_id: str):
        self.project_id = project_id
        self.task_id = task_id

    def _prompt_files(self, project_dir: Path):
        """按项目类型选 prompt/<category>/，桌面端以前从没传过，类别目录形同虚设。"""
        from backend.core.shared_config import get_prompt_files
        import json

        category = "default"
        meta_path = project_dir / "project.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                category = meta.get("video_category") or "default"
            except Exception:  # noqa: BLE001
                pass
        if category == "default":
            try:
                from backend.core.database import SessionLocal
                from backend.models.project import Project
                db = SessionLocal()
                try:
                    row = db.query(Project).filter(Project.id == self.project_id).first()
                    if row is not None and row.project_type is not None:
                        category = row.project_type.value if hasattr(row.project_type, "value") else str(row.project_type)
                finally:
                    db.close()
            except Exception:  # noqa: BLE001
                pass
        logger.info(f"使用类别提示词: {category}")
        return get_prompt_files(category)
        
    async def _generate_subtitle_automatically(self, video_path: str, metadata_dir: Path) -> Path:
        """
        自动生成字幕文件
        
        Args:
            video_path: 视频文件路径
            metadata_dir: 元数据目录
            
        Returns:
            生成的SRT文件路径，如果失败返回None
        """
        from backend.utils.speech_recognizer import (
            SpeechRecognitionError,
            generate_subtitle_for_video,
        )
        from backend.services.cloud_transcription import CloudTranscriptionError
        from backend.core.failure_codes import sentence
        try:
            logger.info(f"开始为视频 {video_path} 自动生成字幕")
            
            # 更新进度
            from backend.services.simple_progress import emit_progress
            emit_progress(self.project_id, "SUBTITLE", "正在使用AI生成字幕...", subpercent=TRANSCRIBE_START_SUBPERCENT)
            
            # 使用当前所选转写服务生成字幕
            try:
                from pathlib import Path
                
                video_file_path = Path(video_path)
                if not video_file_path.exists():
                    logger.error(f"视频文件不存在: {video_path}")
                    return None
                
                logger.info("尝试使用所选转写服务生成字幕")
                output_path = metadata_dir / f"{video_file_path.stem}.srt"
                from backend.utils.transcription_progress import reporting
                window = _plan_source_window(self.project_id)
                asr_input = video_file_path
                temp_audio = None
                shift = 0.0
                if window:
                    start, end = window
                    temp_audio = metadata_dir / f"source_window_{int(start)}_{int(end)}.wav"
                    logger.info('T2: cutting ASR audio window [%.1f, %.1f) from %s', start, end, video_file_path)
                    _cut_audio_window(video_file_path, start, end, temp_audio)
                    asr_input = temp_audio
                    shift = start
                try:
                    with reporting(TranscriptionProgress(self.project_id)):
                        srt_path = generate_subtitle_for_video(
                            asr_input,
                            output_path=output_path,
                            method="auto",
                            language="auto"
                        )
                finally:
                    TranscriptionProgress.finish_studio(self.project_id)
                    if temp_audio is not None:
                        try:
                            temp_audio.unlink(missing_ok=True)
                        except OSError:
                            logger.debug("跳过清理临时切分音频: %s", temp_audio)

                if srt_path and srt_path.exists():
                    if window:
                        start, end = window
                        _apply_source_window_to_srt(Path(srt_path), start, end, shift=shift)
                    if not TextProcessor.has_usable_srt(Path(srt_path)):
                        raise _transcription_empty_failure(Path(video_path))
                    from backend.services.cloud_transcription import last_asr_info
                    asr_info = last_asr_info()
                    logger.info(
                        "转写生成字幕成功: %s (provider=%s model=%s route=%s)",
                        srt_path,
                        asr_info.get('asr_provider', ''),
                        asr_info.get('asr_model', ''),
                        asr_info.get('asr_route', ''),
                    )
                    emit_progress(self.project_id, "SUBTITLE", "AI字幕生成完成", subpercent=TRANSCRIBE_DONE_SUBPERCENT)
                    return srt_path
                logger.warning("转写生成字幕失败")
                    
            except (SpeechRecognitionError, CloudTranscriptionError, PipelineFailure,
                    ProjectDeleted, JobStopped, ServiceRestarted, JobDurationExceeded):
                raise
            except Exception as e:
                raise PipelineFailure('SUBTITLE', sentence('subtitle_setup'), code='subtitle_setup') from e
            
            logger.error("字幕生成失败")
            return None
            
        except (SpeechRecognitionError, CloudTranscriptionError, PipelineFailure,
                ProjectDeleted, JobStopped, ServiceRestarted, JobDurationExceeded):
            raise
        except Exception as e:
            raise PipelineFailure('SUBTITLE', sentence('subtitle_setup'), code='subtitle_setup') from e
        
    @staticmethod
    def _preflight_llm() -> None:
        """跑任何 LLM 步骤之前先确认提供商可用；否则 step1 会把每个块都报错然后交一个空大纲出去。
        AUTOCLIP_LLM_CACHE_DIR 回放模式下不需要真实提供商（backend/eval）。"""
        if os.getenv("AUTOCLIP_LLM_CACHE_DIR"):
            return
        from backend.core.llm_manager import get_llm_manager
        try:
            info = get_llm_manager().get_current_provider_info()
        except ValueError as exc:
            raise llm_key_failure(
                "ANALYZE",
                str(exc) or "分析模型配置需要修复，请到「设置 → 服务商与模型」修复并保存后再生成。",
            ) from None
        if info.get("available"):
            return
        name = info.get("display_name") or info.get("provider") or "未选择"
        model = info.get("model") or "-"
        raise llm_key_failure(
            "ANALYZE",
            f"没有可用的 LLM 提供商（当前选择：{name} · {model}），缺少 API Key 或本地服务地址。",
        )

    def _run_local_fallback_slicer(
        self,
        srt_path: Path,
        video_path: Path,
        metadata_dir: Path,
        platform_min_sec: float | None = None,
    ) -> list[dict[str, Any]]:
        """Last-resort deterministic slicer when LLM output is repeatedly invalid/empty."""
        from backend.pipeline.local_fallback_slicer import slice_locally
        from backend.utils.text_processor import TextProcessor

        entries = TextProcessor.parse_srt(Path(srt_path))
        if not entries:
            return []
        return slice_locally(
            entries,
            video_path=video_path if Path(video_path).is_file() else None,
            platform_min_sec=platform_min_sec,
            metadata_dir=metadata_dir,
        )

    @staticmethod
    def _is_local_fallback_eligible(error: BaseException) -> bool:
        """True only for LLM format/empty-selection failures; never auth, quota, transport, budget, or cancel."""
        from backend.core.failure_attribution import ModelResponseInvalid
        from backend.pipeline.clip_finder import ClipFinderError

        if isinstance(error, (ProjectDeleted, JobStopped, ServiceRestarted, JobDurationExceeded)):
            return False
        if isinstance(error, (ModelResponseInvalid, ClipFinderError)):
            return True
        if isinstance(error, PipelineFailure):
            if getattr(error, 'http_status', None) is not None or getattr(error, 'upstream_error_type', None):
                return False
            stage = (error.stage or '').upper()
            code = (error.code or '').strip().lower()
            if stage not in ('OUTLINE', 'ANALYZE'):
                return False
            if code in ('invalid_response', 'outline_empty', 'timeline_empty', 'score_empty'):
                return True
            if not code and getattr(error, 'hint', '') == HINT_LOWER_THRESHOLD:
                return True
            return False
        return False

    def _find_clips_in_one_pass(
        self,
        srt_path: Path,
        metadata_dir: Path,
        platform_min_sec=None,
        platform_min_label='',
        video_path=None,
    ):
        """Titled clips from Editorial Clip Engine v2 (with v1 flag/fallback) over the whole transcript, or None to use legacy steps."""
        from backend.pipeline import clip_finder
        from backend.pipeline.clip_finder import ClipFinderError
        from backend.pipeline.step3_scoring import resolve_min_score_threshold
        from backend.services.studio.intelligence import text_json
        from backend.utils.text_processor import TextProcessor
        llm_usage.set_stage("clip_finder")
        emit_progress(self.project_id, "ANALYZE", "正在通读全文挑选片段")
        try:
            entries = TextProcessor.parse_srt(Path(srt_path))
            with llm_usage.timed("clip_finder"):
                clips, engine_meta = clip_finder.find_clips_with_fallback(
                    entries,
                    text_json,
                    threshold=resolve_min_score_threshold(),
                    video_path=video_path,
                    metadata_dir=metadata_dir,
                    window=clip_finder.window_size(),
                    platform_min_sec=platform_min_sec,
                    platform_min_label=platform_min_label,
                )
            self._last_clip_engine_meta = dict(engine_meta)
            return clips
        except ClipFinderError as error:
            # Only unusable model output may try a different analysis strategy.
            # Request, cancellation and budget errors must keep their original cause.
            logger.warning("一次挑片不可用，改用分步分析: %s", error)
            return None

    async def process_project_sync(self, input_video_path: str, input_srt_path: str, clips_only: bool = False,
                                   platform_min_sec: float | None = None, platform_min_label: str = '',
                                   *, resume: bool = True, fresh: bool = False) -> Dict[str, Any]:
        """
        同步处理项目 - 使用简化的进度系统
        
        Args:
            input_video_path: 输入视频路径
            input_srt_path: 输入SRT路径
            clips_only: 快速出片只需要带标题的片段时间：跳过主题聚类（一次模型调用）与逐片段
                重新编码（Studio 直接从原片渲染），省下模型费用和大量 CPU。
            
        Returns:
            处理结果
        """
        logger.info(f"开始处理项目: {self.project_id}")
        
        try:
            # 清除之前的进度数据
            clear_progress(self.project_id)
            
            # 创建必要的目录结构 - 使用正确的路径
            from backend.core.path_utils import get_project_directory
            project_dir = get_project_directory(self.project_id)
            metadata_dir = project_dir / "metadata"
            output_dir = project_dir / "output"
            metadata_dir.mkdir(parents=True, exist_ok=True)
            output_dir.mkdir(parents=True, exist_ok=True)
            # 项目内专属输出子目录
            clips_output_dir = output_dir / "clips"
            collections_output_dir = output_dir / "collections"
            clips_output_dir.mkdir(parents=True, exist_ok=True)
            collections_output_dir.mkdir(parents=True, exist_ok=True)
            prompt_files = self._prompt_files(project_dir)
            
            # 阶段1: 素材准备。先确认 LLM 可用，否则后面每一步都是白跑
            from backend.core.project_cancellation import checkpoint
            checkpoint(self.project_id)
            emit_progress(self.project_id, "INGEST", "素材准备完成")
            # 源视频比最短片段还短、或没有音轨又没带字幕：字幕路线注定失败，先拦下，不调用任何模型（RC156 #10/#11）
            # The one preflight (#418 rewrite), before any paid call, SRT attached or not: the source is decided
            # first (unreadable / under 1 s / too short / no audio without SRT), then transcription.
            from backend.services.studio import preflight
            from backend.services.studio import source_resolver
            video_path = Path(input_video_path)
            if fresh:
                project_raw = project_dir / 'raw'
                project_raw.mkdir(parents=True, exist_ok=True)
                pipeline_resume.clear_pipeline_cache(metadata_dir, raw_dir=project_raw)
                attached_srt = project_raw / 'input.srt'
                input_srt_path = str(attached_srt) if TextProcessor.has_usable_srt(attached_srt) else None
            srt_candidate = (
                Path(input_srt_path)
                if input_srt_path
                else source_resolver.resolve_subtitle(self.project_id, video_path)
            )
            checked = preflight.preflight(preflight.ResolvedInputs(
                video_path, srt_candidate, entry='content'))
            if checked.source_failure is not None:
                raise checked.source_failure
            if not checked.ok:
                from backend.services.studio import readiness
                readiness.require_transcription(stage="SUBTITLE", srt_available=False)
                raise checked.asr_failure or PipelineFailure("SUBTITLE", "转写不可用", code="subtitle_setup")
            from backend.pipeline.concurrency import reset_limiter
            reset_limiter()
            self._preflight_llm()
            checkpoint(self.project_id)

            # Clear or decide resume before transcription / model steps
            video_path = Path(input_video_path)
            srt_candidate = (
                Path(input_srt_path)
                if input_srt_path
                else source_resolver.resolve_subtitle(self.project_id, video_path)
            )
            decision = pipeline_resume.decide_resume(
                video=video_path,
                srt=srt_candidate if srt_candidate is not None and srt_candidate.is_file() else None,
                metadata_dir=metadata_dir,
                prompt_files=prompt_files,
                fresh=fresh,
                clips_only=clips_only,
                invalidate=True,
            ) if resume else {
                'resumed_from': 'none',
                'skip_transcription': TextProcessor.has_usable_srt(srt_candidate),
                'start_step': 'step1',
                'reuse_steps': frozenset(),
                'stamp_ok': False,
            }
            resumed_from = decision['resumed_from']
            reuse_steps = decision['reuse_steps']
            start_step = decision['start_step']
            logger.info(
                'R3 resume project=%s resumed_from=%s skip_transcription=%s start_step=%s fresh=%s',
                self.project_id, resumed_from, decision['skip_transcription'], start_step, fresh,
            )

            # 阶段2: 字幕处理
            emit_progress(self.project_id, "SUBTITLE", "开始字幕处理")
            
            reused_srt = Path(decision['srt_path']) if decision.get('srt_path') else srt_candidate
            if decision['skip_transcription'] and TextProcessor.has_usable_srt(reused_srt):
                logger.info(f"R3: 复用现有SRT文件: {reused_srt}")
                srt_path = reused_srt
                mark_transcription_skipped(self.project_id, metadata_dir)
            elif input_srt_path and TextProcessor.has_usable_srt(Path(input_srt_path)) and not fresh:
                logger.info(f"使用现有SRT文件: {input_srt_path}")
                srt_path = Path(input_srt_path)
            else:
                from backend.utils.speech_recognizer import SpeechRecognitionError
                from backend.services.cloud_transcription import CloudTranscriptionError
                logger.warning("没有SRT文件，尝试自动生成字幕")
                try:
                    with llm_usage.timed("transcribe"):
                        srt_path = await self._generate_subtitle_automatically(input_video_path, metadata_dir)
                except CloudTranscriptionError as e:
                    raise cloud_transcription_failure(e) from e
                except SpeechRecognitionError as e:
                    raise failure_from_speech_error(str(e)) from e
                if not (srt_path and srt_path.exists()):
                    # 以前这里写一个空大纲然后一路「成功」到底，用户看到的是 Completed · 0 切片
                    raise missing_subtitle_failure()
                if not TextProcessor.has_usable_srt(Path(srt_path)):
                    raise _transcription_empty_failure(Path(input_video_path))
                logger.info(f"自动生成字幕成功: {srt_path}")
                # Stamp source fingerprint as soon as transcription is accepted.
                # P1 #6: mark ASR origin so 「从头重做」 can safely delete only Whisper/cloud SRT.
                from backend.services.cloud_transcription import last_asr_info
                asr_extra = {k: v for k, v in last_asr_info().items() if v}
                pipeline_resume.write_stamp(
                    metadata_dir, video=video_path, prompt_files=prompt_files,
                    extra={'srt_origin': 'asr', **asr_extra},
                )

            # T2: existing / platform SRT still needs the source_window filter (ASR path already applied it).
            window = _plan_source_window(self.project_id)
            if window and srt_path and Path(srt_path).is_file():
                start, end = window
                filtered = metadata_dir / 'source_window.srt'
                # Skip re-filter when ASR already wrote absolute cues into the generated file.
                already = Path(srt_path).resolve() == filtered.resolve()
                if not already:
                    logger.info('T2: filtering SRT to source_window [%.1f, %.1f)', start, end)
                    srt_path = _apply_source_window_to_srt(Path(srt_path), start, end, shift=0.0, dest=filtered)

            # 快速出片：一次挑片（整段字幕一次给模型）；不可用时回退旧的四步
            checkpoint(self.project_id)
            titled_clips = None
            # When stamp matches and step4 exists, reuse titled clips (skip one-pass + steps).
            if clips_only and start_step == 'done' and 'step4' in reuse_steps:
                try:
                    titled_clips = pipeline_resume.load_json(metadata_dir / 'step4_titles.json')
                    if titled_clips:
                        logger.info('R3: 复用 step4_titles.json（%d clips）', len(titled_clips))
                        outlines, timeline_data, scored_clips = [], [], titled_clips
                        emit_progress(self.project_id, "HIGHLIGHT", "片段挑选完成", subpercent=40)
                except Exception as error:  # noqa: BLE001
                    logger.warning('R3: failed to reuse step4: %s', error)
                    titled_clips = None
            if titled_clips is None and clips_only and start_step in ('step1', 'done', None):
                # Model changed or no reusable steps: re-run one-pass (still skip transcription).
                if start_step != 'done' or not reuse_steps:
                    try:
                        titled_clips = self._find_clips_in_one_pass(
                            srt_path, metadata_dir, platform_min_sec, platform_min_label, video_path)
                    except (ProjectDeleted, JobStopped, ServiceRestarted, JobDurationExceeded, PipelineFailure):
                        raise
                    except Exception as error:
                        converted = _one_pass_pipeline_failure(error)
                        if converted is not None:
                            raise converted from None
                        raise
            if titled_clips is not None and start_step == 'done':
                pass  # already set outlines/timeline/scored above when reused
            elif titled_clips is not None:
                outlines, timeline_data, scored_clips = [], [], titled_clips
                emit_progress(self.project_id, "HIGHLIGHT", "片段挑选完成", subpercent=40)
                # one-pass wrote step4; refresh stamp so next retry can skip
                pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
            else:
                try:
                    # Step 1: 大纲提取（字幕为空 / 模型全部失败 / 无法解析时由 step1 自己抛 PipelineFailure）
                    if 'step1' in reuse_steps:
                        logger.info('R3: 复用 Step 1 outline')
                        outlines = pipeline_resume.load_json(metadata_dir / 'step1_outline.json')
                    else:
                        logger.info("执行Step 1: 大纲提取")
                        llm_usage.set_stage("outline")
                        outlines = run_step1_outline(srt_path, metadata_dir=metadata_dir, prompt_files=prompt_files)
                        pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
                    emit_progress(self.project_id, "SUBTITLE", "字幕处理完成", subpercent=100)  # never behind the transcription band

                    # 阶段3: 内容分析
                    emit_progress(self.project_id, "ANALYZE", "开始内容分析")

                    # Step 2: 时间线提取
                    if 'step2' in reuse_steps:
                        logger.info('R3: 复用 Step 2 timeline')
                        timeline_data = pipeline_resume.load_json(metadata_dir / 'step2_timeline.json')
                    else:
                        logger.info("执行Step 2: 时间线提取")
                        llm_usage.set_stage("timeline")
                        timeline_data = run_step2_timeline(
                            metadata_dir / "step1_outline.json",
                            metadata_dir=metadata_dir,
                            prompt_files=prompt_files,
                        )
                        pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
                    if not timeline_data:
                        # Step 2 normally raises its observed failure. Keep the legacy
                        # fallback for callers returning [] without diagnostic data.
                        raise empty_timeline_failure(len(outlines))
                    emit_progress(self.project_id, "ANALYZE", "时间线提取完成", subpercent=50)

                    # Step 3: 内容评分
                    if 'step3' in reuse_steps:
                        logger.info('R3: 复用 Step 3 scores')
                        scored_clips = pipeline_resume.load_json(metadata_dir / 'step3_high_score_clips.json')
                    else:
                        logger.info("执行Step 3: 内容评分")
                        llm_usage.set_stage("scoring")
                        scored_clips = run_step3_scoring(
                            metadata_dir / "step2_timeline.json",
                            metadata_dir=metadata_dir,
                            prompt_files=prompt_files,
                        )
                        pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
                    if not scored_clips:
                        from backend.pipeline.step3_scoring import resolve_min_score_threshold
                        raise PipelineFailure(
                            "ANALYZE",
                            f"没有片段通过评分筛选（{len(timeline_data)} 个候选，阈值 {resolve_min_score_threshold()}）。",
                            HINT_LOWER_THRESHOLD,
                            code="timeline_empty",
                        )
                    emit_progress(self.project_id, "ANALYZE", "内容分析完成", subpercent=100)

                    # 阶段4: 片段定位
                    emit_progress(self.project_id, "HIGHLIGHT", "开始片段定位")

                    # Step 4: 标题生成
                    if 'step4' in reuse_steps:
                        logger.info('R3: 复用 Step 4 titles')
                        titled_clips = pipeline_resume.load_json(metadata_dir / 'step4_titles.json')
                    else:
                        logger.info("执行Step 4: 标题生成")
                        llm_usage.set_stage("titles")
                        titled_clips = run_step4_title(
                            metadata_dir / "step3_high_score_clips.json",
                            metadata_dir=str(metadata_dir),
                            prompt_files=prompt_files,
                        )
                        pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
                    emit_progress(self.project_id, "HIGHLIGHT", "标题生成完成", subpercent=40)
                except Exception as llm_error:
                    if not (clips_only and self._is_local_fallback_eligible(llm_error) and Path(srt_path).is_file()):
                        raise
                    fallback_clips = self._run_local_fallback_slicer(
                        Path(srt_path),
                        Path(video_path),
                        metadata_dir,
                        platform_min_sec=platform_min_sec,
                    )
                    if not fallback_clips:
                        raise
                    logger.warning(
                        'LLM analysis failed on %s (%s); rescued with %d local quick-cut fallback clips',
                        self.project_id,
                        type(llm_error).__name__,
                        len(fallback_clips),
                    )
                    outlines, timeline_data, scored_clips, titled_clips = [], [], fallback_clips, fallback_clips
                    pipeline_resume.write_stamp(metadata_dir, video=video_path, prompt_files=prompt_files)
                    emit_progress(self.project_id, "HIGHLIGHT", "AI 返回异常，已自动启用快速保底切片", subpercent=40)
            
            if clips_only:
                collections, video_result = [], {}
                emit_progress(self.project_id, "HIGHLIGHT", "片段定位完成", subpercent=100)
            else:
                # Step 5: 主题聚类
                logger.info("执行Step 5: 主题聚类")
                llm_usage.set_stage("clustering")
                collections = run_step5_clustering(
                    metadata_dir / "step4_titles.json",
                    metadata_dir=str(metadata_dir),
                    prompt_files=prompt_files,
                )
                emit_progress(self.project_id, "HIGHLIGHT", "片段定位完成", subpercent=100)
            
                # 阶段5: 视频导出
                emit_progress(self.project_id, "EXPORT", "开始视频导出")
            
                # Step 6: 视频切割
                logger.info("执行Step 6: 视频切割")
                video_result = run_step6_video(
                    metadata_dir / "step4_titles.json",
                    metadata_dir / "step5_collections.json",
                    input_video_path,
                    output_dir=output_dir,
                    clips_dir=str(clips_output_dir),
                    collections_dir=str(collections_output_dir),
                    metadata_dir=str(metadata_dir)
                )
                if titled_clips and not video_result.get("clips_generated"):
                    raise PipelineFailure(
                        "EXPORT",
                        f"视频切割没有产出任何文件（{len(titled_clips)} 个片段待切）。",
                        HINT_CHECK_FFMPEG,
                    )
                emit_progress(self.project_id, "EXPORT", "视频导出完成", subpercent=100)
            
            # 阶段6: 处理完成
            emit_progress(self.project_id, "DONE", "处理完成")
            
            # 自动同步数据到数据库
            try:
                from backend.services.data_sync_service import DataSyncService
                from backend.core.database import SessionLocal
                
                db = SessionLocal()
                try:
                    sync_service = DataSyncService(db)
                    sync_result = sync_service.sync_project_from_filesystem(self.project_id, project_dir)
                    if sync_result.get("success"):
                        logger.info(f"项目 {self.project_id} 数据同步成功: {sync_result}")
                    else:
                        logger.error(f"项目 {self.project_id} 数据同步失败: {sync_result}")
                finally:
                    db.close()
            except Exception as e:
                logger.error(f"数据同步失败: {e}")
            
            logger.info(f"项目处理完成: {self.project_id}")
            # Final stamp so the next retry can skip matching steps.
            try:
                pipeline_resume.write_stamp(metadata_dir, video=Path(input_video_path), prompt_files=prompt_files)
            except Exception as error:  # noqa: BLE001
                logger.debug('R3 stamp write skipped: %s', type(error).__name__)
            clip_engine_meta = getattr(self, '_last_clip_engine_meta', None) or {}
            clip_engine = clip_engine_meta.get('clip_engine')
            if clip_engine not in ('v2', 'v1') and isinstance(titled_clips, list) and titled_clips:
                first_clip = titled_clips[0] if isinstance(titled_clips[0], dict) else {}
                clip_engine = 'v2' if isinstance(first_clip.get('editorial_v2'), dict) else 'v1'
            fallback_to_v1 = bool(clip_engine_meta.get('fallback_to_v1', False))
            return {
                "status": "succeeded",
                "project_id": self.project_id,
                "task_id": self.task_id,
                "resumed_from": resumed_from,
                **({"clip_engine": clip_engine, "fallback_to_v1": fallback_to_v1} if clip_engine in ('v2', 'v1') else {}),
                "result": {
                    "outlines": outlines,
                    "timeline": timeline_data,
                    "scored_clips": scored_clips,
                    "titled_clips": titled_clips,
                    "collections": collections,
                    "video_result": video_result,
                    "resumed_from": resumed_from,
                    **({"clip_engine": clip_engine, "fallback_to_v1": fallback_to_v1} if clip_engine in ('v2', 'v1') else {}),
                }
            }
            
        except (ProjectDeleted, JobStopped, ServiceRestarted):
            raise  # The enclosing Studio job owns the stopped/deleted outcome.
        except JobDurationExceeded as error:
            # The wall-clock cap is a timeout the user can retry. The sentence is ours.
            message = str(error)
            failed = {
                "status": "failed",
                "project_id": self.project_id,
                "task_id": self.task_id,
                "stage": "ANALYZE",
                "error": message,
                "message": message,
                "error_code": "job_budget",
            }
            _carry_attribution(failed, error)
            return failed
        except PipelineFailure as e:
            # 明确失败：带阶段和下一步提示，前端失败态 / 应用内反馈直接展示
            error_msg = e.user_message()
            logger.error(f"流水线在 {e.stage} 阶段失败: {error_msg}")
            emit_progress(self.project_id, e.stage, f"处理失败：{error_msg}")
            failed = {
                "status": "failed",
                "project_id": self.project_id,
                "task_id": self.task_id,
                "stage": e.stage,
                "error": error_msg,
                "message": error_msg,
            }
            if 'resumed_from' in locals():
                failed['resumed_from'] = resumed_from
            if e.code:
                failed["error_code"] = e.code
            # 结果是普通 dict（Studio 经 process_video_pipeline.apply().get() 拿到），异常链到这里就断了：
            # 把上游 HTTP 状态码写进去，jobs.run_content 再带回 PipelineFailure（RC156 Win QA #1）。
            status = http_status_of(e)
            if status is not None:
                failed["http_status"] = status
            # the chain still exists HERE; the one snapshot is built now and travels in the dict
            # whole (run_content restores it, the store writes it as is; nothing downstream re-judges).
            _carry_attribution(failed, e)
            upstream = getattr(e, "upstream_error_type", "") or (failed.get("attribution") or {}).get("upstream_error_type")
            if upstream:
                failed["upstream_error_type"] = upstream
            # Axe 5: 401/402/429 failures write a pause checkpoint so SRT & step artifacts survive key/provider swap.
            pause_reason = (e.code or upstream or '').strip().lower()
            if not pause_reason and status in (401, 402, 429):
                pause_reason = {401: 'invalid_key', 402: 'insufficient_quota', 429: 'rate_limited'}[status]
            if 'metadata_dir' in locals() and pause_reason in pipeline_resume.PAUSE_ERROR_CODES:
                try:
                    pipeline_resume.write_pause_checkpoint(metadata_dir, pause_reason)
                    failed['resumable_pause'] = True
                except Exception:  # noqa: BLE001
                    pass
            return failed
        except Exception as e:
            error_msg = f"流水线处理失败: {str(e)}"
            logger.exception(error_msg)
            
            # 发送失败状态
            emit_progress(self.project_id, "DONE", f"处理失败: {error_msg}")

            failed = {
                "status": "failed",
                "project_id": self.project_id,
                "task_id": self.task_id,
                "error": error_msg,
                "message": error_msg,
            }
            status = http_status_of(e)
            if status is not None:
                failed["http_status"] = status
            # the chain still exists HERE; the one snapshot is built now and travels in the dict
            # whole (run_content restores it, the store writes it as is; nothing downstream re-judges).
            _carry_attribution(failed, e)
            return failed


def _one_pass_pipeline_failure(error: Exception) -> PipelineFailure | None:
    """Wrap a one-pass clip_finder provider failure into a coded ANALYZE PipelineFailure.

    `_find_clips_in_one_pass` keeps raising the raw request error for boundary/retry callers.
    Converting it here prevents `process_project_sync`'s catch-all `logger.exception` from
    leaking expected upstream `_LogSafeLLMError`s into Sentry via LoggingIntegration
    (PYTHON-FASTAPI-67) and keeps stage/error_code/user message intact.
    """
    from backend.core.failure_attribution import (
        FailureKind,
        attributed,
        classify_failure,
        frozen_error_code,
    )
    from backend.core.llm_emit import attribution_snapshot
    from backend.core.llm_retry import studio_code_for
    from backend.core.llm_telemetry import _LogSafeLLMError
    from backend.core.upstream_errors import (
        UpstreamErrorType,
        classify_exception,
        http_error_parts,
    )
    from backend.pipeline.failures import AttributedPipelineFailure, MODEL_CALL_MESSAGES

    if not (isinstance(error, _LogSafeLLMError) or classify_failure(error).kind is FailureKind.MODEL):
        return None
    info = classify_exception(error)
    status = http_status_of(error) or http_error_parts(error)[0]
    snap = getattr(error, "attribution", None) or attribution_snapshot(error)
    kind = (
        info.error_type.value
        if info.error_type is not UpstreamErrorType.UNKNOWN
        else (getattr(snap, "upstream_error_type", "") or "")
    )
    code = frozen_error_code(error) or studio_code_for(info.error_type, status)
    if info.error_type is UpstreamErrorType.INVALID_KEY:
        message = MODEL_CALL_MESSAGES["llm_auth_invalid"]
    elif info.error_type is not UpstreamErrorType.UNKNOWN:
        message = info.hint_key
    else:
        message = MODEL_CALL_MESSAGES.get(code) or info.hint_key
    failure = AttributedPipelineFailure(
        "ANALYZE",
        message,
        "",
        code=code,
        http_status=status,
        upstream_error_type=kind,
    )
    return attributed(failure, snap, http_status=status, error_code=code)


def _carry_attribution(failed: dict, error: BaseException) -> None:
    from backend.core.llm_emit import attribution_snapshot
    snap = attribution_snapshot(error)
    if snap is not None:
        failed["attribution"] = snap.to_fields()


def create_simple_pipeline_adapter(project_id: str, task_id: str) -> SimplePipelineAdapter:
    """创建简化的流水线适配器实例"""
    return SimplePipelineAdapter(project_id, task_id)
