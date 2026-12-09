"""SenseVoice and Whisper runtime/model management API."""
import logging
import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.core import sentry_setup
from backend.services.whisper_model_manager import ModelStatus, get_model_manager

logger = logging.getLogger(__name__)
router = APIRouter()

QA_FAIL_MODEL_DOWNLOAD_ENV = "AUTOCLIP_QA_FAIL_MODEL_DOWNLOAD"
QA_MOCK_DOWNLOAD_DETAIL = "qa_mock_model_download_500"


class DownloadModelRequest(BaseModel):
    model: str


class WhisperModelSourceRequest(BaseModel):
    source: str


def qa_fail_model_download() -> bool:
    return os.environ.get(QA_FAIL_MODEL_DOWNLOAD_ENV) == "1"


def qa_simulated_download_failure(model: str) -> JSONResponse:
    """Simulated 500 for on-device QA without reporting to Sentry or success-rate telemetry."""
    logger.warning(
        "QA 模拟 (QA simulated failure): %s=1, model download request for %s answered 500; "
        "not reported to Sentry, no success-rate telemetry",
        QA_FAIL_MODEL_DOWNLOAD_ENV,
        model,
    )
    return JSONResponse(status_code=500, content={"detail": QA_MOCK_DOWNLOAD_DETAIL})


@router.get("/sensevoice/status")
async def sensevoice_status():
    from backend.services import sensevoice_runtime
    return sensevoice_runtime.status()


@router.post("/sensevoice/prepare")
async def sensevoice_prepare():
    from backend.services import sensevoice_runtime
    try:
        return sensevoice_runtime.start_prepare()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/sensevoice")
async def sensevoice_uninstall():
    from backend.services import sensevoice_runtime
    try:
        return sensevoice_runtime.uninstall()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/whisper/runtime-status")
async def whisper_runtime_status():
    from backend.services import whisper_runtime
    return whisper_runtime.get_status()


@router.post("/whisper/install")
async def whisper_install():
    from backend.services import whisper_runtime
    return whisper_runtime.start_install()


@router.post("/whisper/cancel-install")
async def whisper_cancel_install():
    from backend.services import whisper_runtime
    cancelled = whisper_runtime.cancel_install()
    return {"cancelled": cancelled, "message": "已取消安装" if cancelled else "当前没有正在进行的安装"}


@router.post("/whisper/uninstall")
async def whisper_uninstall():
    from backend.services import whisper_runtime
    return whisper_runtime.uninstall()


@router.get("/whisper/model-source")
async def get_whisper_model_source():
    from backend.services import whisper_model_manager as wmm
    return {"source": wmm.saved_model_source(), "effective": wmm.model_source(), "options": list(wmm.MODEL_SOURCES)}


@router.put("/whisper/model-source")
async def put_whisper_model_source(request: WhisperModelSourceRequest):
    from backend.services import whisper_model_manager as wmm
    try:
        return {"source": wmm.save_model_source(request.source)}
    except ValueError:
        raise HTTPException(status_code=422, detail="不支持的模型下载源")


@router.get("/asr-catalog")
async def get_asr_catalog():
    """Return the active unified ASR catalog (bundled + verified remote) and hardware recommendation."""
    try:
        from backend.core import asr_catalog

        catalog = asr_catalog.get_active_catalog(trigger_refresh=True)
        local_whisper = {
            item["model_id"]: item
            for item in catalog.get("local_models", [])
            if item.get("engine") == "faster-whisper"
        }
        return {
            "source": catalog.get("source", "bundled"),
            "sequence": catalog.get("sequence", 1),
            "recommended_whisper_model": asr_catalog.recommend_local_whisper_model(available_models=local_whisper),
            "local_models": catalog.get("local_models", []),
            "cloud_providers": catalog.get("cloud_providers", {}),
        }
    except Exception as exc:
        logger.error("获取统一 ASR 目录失败: %s", exc)
        raise HTTPException(status_code=500, detail="获取统一 ASR 目录失败")


@router.get("/whisper-models")
async def get_whisper_models():
    try:
        return [
            {
                "name": info.name,
                "size": info.size,
                "sizeBytes": info.size_bytes,
                "description": info.description,
                "accuracy": info.accuracy,
                "speed": info.speed,
                "status": info.status.value,
                "downloadProgress": info.download_progress,
                "localPath": info.local_path,
                "errorMessage": info.error_message,
                "errorCode": info.error_code,
                "source": info.source,
                "engine": info.engine,
                "minRamGb": info.min_ram_gb,
                "languages": list(info.languages),
                "supportsWordTimestamps": info.supports_word_timestamps,
                "tier": info.tier,
                "recommended": info.recommended,
            }
            for info in get_model_manager().get_all_models_info()
        ]
    except Exception as exc:
        logger.error("获取Whisper模型信息失败: %s", exc)
        raise HTTPException(status_code=500, detail="获取Whisper模型信息失败")


@router.post("/whisper-models/download")
async def download_whisper_model(request: DownloadModelRequest):
    """开始下载 Whisper 模型（后台）。"""
    if qa_fail_model_download():
        return qa_simulated_download_failure(request.model)
    try:
        state = await get_model_manager().download_model(request.model)
    except RuntimeError as e:
        if "请先安装 Whisper 运行时" in str(e):
            raise HTTPException(status_code=409, detail={"code": "whisper_not_installed", "message": str(e)})
        logger.error("下载Whisper模型失败: %s", e)
        sentry_setup.capture_studio_exception(e, phase="model_download", http_status=500)
        raise HTTPException(status_code=500, detail=f"下载Whisper模型失败: {e}")
    except Exception as e:
        logger.error("下载Whisper模型失败: %s", e)
        sentry_setup.capture_studio_exception(e, phase="model_download", http_status=500)
        raise HTTPException(status_code=500, detail=f"下载Whisper模型失败: {e}")
    if state == "installed":
        return {"status": "installed", "model": request.model, "message": f"模型 {request.model} 已存在", "success": True}
    return JSONResponse(
        status_code=202,
        content={"status": "downloading", "model": request.model, "message": f"已开始下载模型 {request.model}", "success": True},
    )


@router.delete("/whisper-models/{model_name}")
async def delete_whisper_model(model_name: str):
    try:
        manager = get_model_manager()
        info = manager.get_model_info(model_name)
        if not info or info.status != ModelStatus.DOWNLOADED:
            raise HTTPException(status_code=404, detail=f"模型 {model_name} 不存在")
        if not manager.delete_model(model_name):
            raise HTTPException(status_code=500, detail=f"删除模型 {model_name} 失败")
        return {"message": f"模型 {model_name} 已删除", "success": True}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("删除Whisper模型失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"删除Whisper模型失败: {exc}")


@router.get("/whisper-models/{model_name}/status")
async def get_model_status(model_name: str):
    try:
        info = get_model_manager().get_model_info(model_name)
        if not info:
            raise HTTPException(status_code=404, detail=f"模型 {model_name} 不存在")
        return {
            "name": info.name,
            "status": info.status.value,
            "downloadProgress": info.download_progress,
            "localPath": info.local_path,
            "errorMessage": info.error_message,
            "errorCode": info.error_code,
            "source": info.source,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("获取模型状态失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"获取模型状态失败: {exc}")


@router.post("/whisper-models/{model_name}/cancel-download")
async def cancel_model_download(model_name: str):
    try:
        ok = get_model_manager().cancel_download(model_name)
        msg = f"已取消模型 {model_name} 的下载" if ok else f"模型 {model_name} 没有正在下载"
        return {"message": msg, "success": ok}
    except Exception as exc:
        logger.error("取消模型下载失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"取消模型下载失败: {exc}")
