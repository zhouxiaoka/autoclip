"""Single-kernel import error classification, subtitle preflight, and import runner."""

from __future__ import annotations

from copy import deepcopy
import logging
from pathlib import Path
from typing import Any, NoReturn, Optional

from backend.core.database import session_scope
from backend.services.cloud_transcription import CloudTranscriptionError
from backend.services.project_service import ProjectService
from backend.utils.thumbnail_generator import generate_project_thumbnail

logger = logging.getLogger(__name__)


class ImportProcessingError(Exception):
    """Unexpected import failure."""

    kind = "unexpected"


class ImportSubtitleUnavailable(ImportProcessingError):
    """Expected subtitle/transcription setup issue."""

    kind = "missing-subtitle"


class ImportMissingCredential(ImportProcessingError):
    """Expected API key or provider configuration issue."""

    kind = "missing-key"


class ImportSourceUnusable(ImportProcessingError):
    """Source video cannot use subtitle route (too short or silent without SRT); not reported to Sentry."""

    kind = "source-input"


_WHISPER_STATE_CODES = frozenset(
    {
        "whisper_not_installed",
        "whisper_install_failed",
        "transcription_empty",
    }
)
_SUBTITLE_FAILURE_CODES = _WHISPER_STATE_CODES | {"subtitle_setup"}

_MISSING_KEY_NEEDLES = (
    "没有可用的 llm",
    "缺少 api key",
    "缺少api key",
    "未配置llm",
    "未配置 api",
    "api key为空",
    "api key 为空",
    "invalid api key",
    "incorrect api key",
    "missing api key",
    "no api key",
    "api连接测试失败",
    "连接测试失败",
    "openai_api_key",
    "azure_speech_key",
    "google_speech_api_key",
    "google_application_credentials",
    "custom_api_key",
    "请配置api key",
    "请配置 api key",
    "配置api密钥",
    "配置 api 密钥",
    "api密钥",
    "api key",
    "api_key",
)


def classify_import_failure(
    error: str, error_code: Optional[str] = None
) -> type[ImportProcessingError]:
    """Select exception class for Sentry/logging without changing user-facing copy."""
    from backend.pipeline.failures import CODE_LLM_NOT_CONFIGURED
    from backend.pipeline.media_precheck import SOURCE_INPUT_CODES

    code = (error_code or "").strip()
    if code in SOURCE_INPUT_CODES:
        return ImportSourceUnusable
    if code == CODE_LLM_NOT_CONFIGURED or _message_is_missing_credential(error, code):
        return ImportMissingCredential
    if code in _SUBTITLE_FAILURE_CODES:
        return ImportSubtitleUnavailable
    return ImportProcessingError


def _message_is_missing_credential(error: str, error_code: str) -> bool:
    if error_code in _WHISPER_STATE_CODES:
        return False
    text = (error or "").lower()
    return any(needle in text for needle in _MISSING_KEY_NEEDLES)


def import_failure_kind_for_type(type_name: str) -> Optional[str]:
    for cls in (
        ImportSubtitleUnavailable,
        ImportMissingCredential,
        ImportSourceUnusable,
        ImportProcessingError,
    ):
        if cls.__name__ == type_name:
            return cls.kind
    return None


def kind_of_exception(exc: BaseException) -> Optional[str]:
    if isinstance(exc, ImportProcessingError):
        return exc.kind
    return None


def fingerprint_for_import_kind(kind: str) -> Optional[list[str]]:
    if kind in {"missing-subtitle", "missing-key"}:
        return ["import-processing", kind]
    return None


def _record_import_failure(
    project_service: Any,
    project_id: str,
    error: str,
    error_code: Optional[str] = None,
    submit_reason: Optional[str] = None,
) -> None:
    message = (error or "导入失败")[:2000]
    project_service.update_project_status(project_id, "failed")
    try:
        project = project_service.get(project_id)
        if project is None:
            return
        meta = dict(getattr(project, "project_metadata", None) or {})
        meta["last_error"] = message
        if error_code:
            meta["last_error_code"] = error_code
        if submit_reason:
            meta["last_submit_reason"] = submit_reason
        project_service.update(project_id, project_metadata=meta)
    except Exception:
        logger.warning("写入导入失败原因失败: %s", project_id, exc_info=True)


_IMPORT_SUBMIT_REASON_CODES = {
    "queue_shutting_down": "import_queue_shutting_down",
    "pipeline_already_active": "import_duplicate_active",
    "queue_full": "import_queue_full",
    "task_persist_failed": "import_task_persist_failed",
}


def _import_submit_reason(task_result: dict[str, Any]) -> str:
    raw = str(task_result.get("reason_code") or "").strip()
    if raw in _IMPORT_SUBMIT_REASON_CODES:
        return _IMPORT_SUBMIT_REASON_CODES[raw]
    if task_result.get("busy"):
        return "import_queue_full"
    return "import_queue_submit_failed"


def _fail_import(
    project_service: Any,
    project_id: str,
    error: str,
    error_code: Optional[str] = None,
    *,
    submit_reason: Optional[str] = None,
    cause: Optional[BaseException] = None,
) -> NoReturn:
    _record_import_failure(
        project_service,
        project_id,
        error,
        error_code=error_code,
        submit_reason=submit_reason,
    )
    exc_cls = classify_import_failure(error, error_code)
    logger.error(
        "导入失败分类: kind=%s exc=%s code=%s reason=%s project=%s",
        exc_cls.kind,
        exc_cls.__name__,
        error_code or "-",
        submit_reason or "-",
        project_id,
    )
    exc = exc_cls(error)
    if submit_reason:
        setattr(exc, "submit_reason", submit_reason)
    if cause is not None:
        raise exc from cause
    raise exc


def import_subtitle_failure(
    speech_error: Optional[str | CloudTranscriptionError] = None,
):
    from backend.pipeline.failures import (
        HINT_SUBTITLE,
        PipelineFailure,
        cloud_transcription_failure,
        failure_from_speech_error,
        missing_subtitle_failure,
    )

    try:
        if isinstance(speech_error, CloudTranscriptionError):
            return cloud_transcription_failure(speech_error)
        if speech_error:
            return failure_from_speech_error(speech_error)
        return missing_subtitle_failure()
    except Exception:
        logger.warning("构造字幕失败说明失败", exc_info=True)
        return PipelineFailure(
            "SUBTITLE",
            "没有字幕可分析：视频不带字幕，这次也没有生成可用字幕。",
            HINT_SUBTITLE,
            code="subtitle_setup",
        )


def _generate_import_subtitle(task: Any, project_id: str, video_path: str):
    """Transcribe subtitles without holding a DB session. Returns (srt_path, speech_error)."""
    logger.info("开始为项目 %s 生成字幕...", project_id)
    if task is not None and hasattr(task, "update_state"):
        task.update_state(
            state="PROGRESS", meta={"progress": 40, "message": "生成字幕..."}
        )
    speech_error = None
    speech_config = None
    srt_path = None
    try:
        from backend.core.desktop_config import get_desktop_config
        from backend.services.ai_model_settings import load as load_model_settings
        from backend.utils.speech_recognizer import (
            configured_whisper_model,
            generate_subtitle_for_video,
        )

        config = get_desktop_config()
        speech_config = config.speech_recognition
        models = load_model_settings()
        if models and models.transcription:
            speech_config = deepcopy(speech_config)
            speech_config.method = (
                "whisper_local"
                if models.transcription.provider == "whisper_local"
                else "auto"
            )
            if models.transcription.provider == "whisper_local":
                speech_config.whisper_config.model_name = models.transcription.model
            speech_config.enable_fallback = False

        if (
            models
            and models.transcription
            and models.transcription.provider in {"cloud", "sensevoice_local"}
        ):
            generated_subtitle = generate_subtitle_for_video(
                Path(video_path),
                method="auto",
                language=speech_config.whisper_config.language,
                timeout=speech_config.whisper_config.timeout,
            )
        elif speech_config.method == "whisper_local":
            wcfg = speech_config.whisper_config
            generated_subtitle = generate_subtitle_for_video(
                Path(video_path),
                language=wcfg.language,
                model=configured_whisper_model(wcfg.model_name),
                method=speech_config.method,
                enable_timestamps=wcfg.enable_timestamps,
                enable_punctuation=wcfg.enable_punctuation,
                enable_speaker_diarization=wcfg.enable_speaker_diarization,
                timeout=wcfg.timeout,
            )
        else:
            api_configs = {
                "openai_api": "openai_config",
                "azure_speech": "azure_config",
                "google_speech": "google_config",
                "aliyun_speech": "aliyun_config",
                "custom_api": "custom_api_config",
            }
            attr = api_configs.get(speech_config.method)
            if not attr:
                raise ValueError(f"不支持的语音识别方法: {speech_config.method}")
            api_config = getattr(speech_config, attr)
            generated_subtitle = generate_subtitle_for_video(
                Path(video_path),
                method=speech_config.method,
                language=api_config.language,
                api_key=api_config.api_key,
                enable_timestamps=api_config.enable_timestamps,
                enable_punctuation=api_config.enable_punctuation,
            )

        srt_path = str(generated_subtitle)
    except CloudTranscriptionError as error:
        logger.warning("云端转写失败: %s", error)
        return None, error
    except Exception as exc:
        logger.error("语音转写失败: %s", exc)
        speech_error = str(exc)
        if (
            speech_config is not None
            and speech_config.enable_fallback
            and speech_config.fallback_method != speech_config.method
        ):
            try:
                from backend.utils.speech_recognizer import (
                    configured_whisper_model,
                    generate_subtitle_for_video,
                )

                if speech_config.fallback_method == "whisper_local":
                    fb_cfg = speech_config.whisper_config
                    generated_subtitle = generate_subtitle_for_video(
                        Path(video_path),
                        language=fb_cfg.language,
                        model=configured_whisper_model(fb_cfg.model_name),
                        method=speech_config.fallback_method,
                    )
                else:
                    generated_subtitle = generate_subtitle_for_video(
                        Path(video_path),
                        method=speech_config.fallback_method,
                    )
                srt_path = str(generated_subtitle)
                speech_error = None
            except Exception as fallback_error:
                logger.error("回退方法也失败: %s", fallback_error)
                speech_error = str(fallback_error)
                srt_path = None
        else:
            srt_path = None
    return srt_path, speech_error


def submit_video_pipeline_task(
    project_id: str,
    input_video_path: str,
    input_srt_path: Optional[str] = None,
    *,
    from_import: bool = True,
    mark_project_processing: bool = True,
) -> dict[str, Any]:
    from backend.pipeline.runner import submit_video_pipeline_task as _submit

    return _submit(
        project_id=project_id,
        input_video_path=input_video_path,
        input_srt_path=input_srt_path,
        from_import=from_import,
        mark_project_processing=mark_project_processing,
    )


def process_import_task(
    project_id: str,
    video_path: str,
    srt_file_path: Optional[str] = None,
    *,
    task_id: Optional[str] = None,
) -> dict[str, Any]:
    """Run local import preflight, thumbnail generation, subtitle extraction, and pipeline dispatch."""
    try:
        with session_scope() as db:
            project_service = ProjectService(db)
            from backend.models.task import Task, TaskStatus

            existing_task = (
                db.query(Task)
                .filter(
                    Task.project_id == project_id,
                    Task.status == TaskStatus.RUNNING,
                    Task.name.like("%导入%"),
                )
                .first()
            )
            if existing_task and existing_task.celery_task_id != task_id:
                return {
                    "success": False,
                    "error": "项目正在处理中，避免重复处理",
                    "existing_task_id": existing_task.celery_task_id,
                }

            project = project_service.get(project_id)
            if project and not project.thumbnail:
                try:
                    thumbnail_data = generate_project_thumbnail(
                        project_id, Path(video_path)
                    )
                    if thumbnail_data:
                        project.thumbnail = thumbnail_data
                        db.commit()
                except Exception as exc:
                    logger.error("生成项目缩略图时发生错误: %s", exc)

        speech_error = None
        srt_path = srt_file_path
        from backend.services.studio import preflight

        blocked = preflight.preflight(
            preflight.ResolvedInputs(
                Path(video_path),
                Path(srt_path) if srt_path else None,
                entry="content",
            )
        ).source_failure
        if blocked:
            with session_scope() as db:
                _fail_import(
                    ProjectService(db),
                    project_id,
                    blocked.user_message(),
                    error_code=blocked.code,
                )
        if not srt_path:
            srt_path, speech_error = _generate_import_subtitle(
                None, project_id, video_path
            )

        with session_scope() as db:
            project_service = ProjectService(db)
            project_service.update_project_status(project_id, "processing")

        if srt_path and Path(srt_path).exists():
            try:
                task_result = submit_video_pipeline_task(
                    project_id=project_id,
                    input_video_path=video_path,
                    input_srt_path=srt_path,
                    from_import=True,
                    mark_project_processing=True,
                )
            except Exception as exc:
                with session_scope() as db:
                    _fail_import(
                        ProjectService(db),
                        project_id,
                        str(exc),
                        error_code="unexpected",
                        submit_reason="import_queue_submit_exception",
                        cause=exc,
                    )
            else:
                if not task_result.get("success"):
                    if task_result.get("skipped"):
                        logger.info(
                            "导入交接幂等跳过: 项目 %s 已有流水线在运行或排队中",
                            project_id,
                        )
                    else:
                        with session_scope() as db:
                            _fail_import(
                                ProjectService(db),
                                project_id,
                                str(task_result.get("error") or "队列提交失败"),
                                error_code="unexpected",
                                submit_reason=_import_submit_reason(task_result),
                            )
        else:
            failure = import_subtitle_failure(speech_error)
            with session_scope() as db:
                _fail_import(
                    ProjectService(db),
                    project_id,
                    failure.user_message(),
                    error_code=failure.code,
                )

        return {
            "status": "completed",
            "project_id": project_id,
            "message": "导入处理完成",
        }
    except ImportProcessingError:
        raise
    except Exception as exc:
        logger.error("导入任务失败: %s, 错误: %s", project_id, exc)
        try:
            with session_scope() as failure_db:
                _record_import_failure(ProjectService(failure_db), project_id, str(exc))
        except Exception:
            logger.warning(
                "导入任务失败后更新项目状态失败: %s", project_id, exc_info=True
            )
        raise
