"""Bilibili parse and download API routes."""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Form, HTTPException

from ...core.config import get_data_directory
from ...utils.bilibili_downloader import (
    BilibiliDownloader,
    download_bilibili_video,
    get_bilibili_video_info,
)
from .async_task_manager import (
    LinkDownloadRequest as BilibiliDownloadRequest,
    LinkDownloadTask as BilibiliDownloadTask,
    create_download_project,
    finalize_downloaded_project,
    save_project_download_progress,
)

logger = logging.getLogger(__name__)
router = APIRouter()
download_tasks: dict = {}
_WHISPER_FALLBACK_ERR = "本地 Whisper 生成字幕失败。请到「设置 → 默认模型 → 语音转字幕」确认模型已下载，并检查视频有可播放的音轨。"


@router.post("/parse")
async def parse_bilibili_video(
    url: str = Form(...), browser: Optional[str] = Form(None)
):
    try:
        downloader = BilibiliDownloader(browser=browser)
        if not downloader.validate_bilibili_url(url):
            raise HTTPException(status_code=400, detail="无效的B站视频链接")
        info = await downloader.get_video_info(url)
        return {
            "success": True,
            "video_info": {
                "title": info.title,
                "description": info.description,
                "duration": info.duration,
                "uploader": info.uploader,
                "upload_date": info.upload_date,
                "view_count": info.view_count,
                "like_count": 0,
                "thumbnail": info.thumbnail_url,
            },
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("解析B站视频失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"解析失败: {exc}")


@router.post("/download")
async def create_bilibili_download_task(request: BilibiliDownloadRequest):
    try:
        downloader = BilibiliDownloader(browser=request.browser)
        if not downloader.validate_bilibili_url(request.url):
            raise HTTPException(status_code=400, detail="无效的B站视频链接")
        info = await downloader.get_video_info(request.url)
        return await create_download_project(
            request,
            source_label="B站",
            info_key="bilibili_info",
            info_payload={
                "url": request.url,
                "browser": request.browser,
                "title": info.title,
                "uploader": info.uploader,
                "duration": info.duration,
                "view_count": info.view_count,
                "thumbnail_url": info.thumbnail_url,
            },
            thumbnail_url=info.thumbnail_url,
            task_cls=BilibiliDownloadTask,
            tasks_store=download_tasks,
            task_prefix="bilibili_download",
            worker_coro=process_download_task,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("创建下载任务失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"创建任务失败: {exc}")


@router.get("/tasks/{task_id}")
async def get_bilibili_task_status(task_id: str):
    if task_id not in download_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")
    return download_tasks[task_id]


@router.get("/tasks")
async def get_all_bilibili_tasks():
    return list(download_tasks.values())


async def update_project_download_progress(
    project_id: str, progress: float, message: str
):
    save_project_download_progress(project_id, progress, message)


async def process_download_task(
    task_id: str, request: BilibiliDownloadRequest, project_id: str
):
    try:
        download_tasks[task_id].status, download_tasks[task_id].progress = (
            "processing",
            10.0,
        )
        await update_project_download_progress(project_id, 10.0, "正在获取视频信息...")
        video_info = await get_bilibili_video_info(request.url, request.browser)
        download_tasks[task_id].progress = 30.0
        await update_project_download_progress(project_id, 30.0, "正在下载视频...")
        download_dir = get_data_directory() / "temp"
        download_dir.mkdir(exist_ok=True)
        dl = await download_bilibili_video(request.url, download_dir, request.browser)
        video_path = dl.get("video_path", "")
        subtitle_path: Optional[str] = dl.get("subtitle_path", "")
        subtitle_error: Optional[str] = None
        await update_project_download_progress(
            project_id, 60.0, "视频下载完成，正在处理字幕..."
        )
        if not subtitle_path and video_path:
            await update_project_download_progress(
                project_id, 70.0, "正在使用Whisper生成字幕..."
            )
            try:
                from ...utils.speech_recognizer import (
                    SpeechRecognitionError,
                    configured_whisper_model,
                    generate_subtitle_for_video,
                )

                hint = "base"
                title_low = (video_info.title or "").lower()
                if any(k in title_low for k in ("教程", "教学", "知识", "科普")):
                    hint = "small"
                elif any(k in title_low for k in ("演讲", "讲座", "分享")):
                    hint = "medium"
                subtitle_path = str(
                    await asyncio.to_thread(
                        generate_subtitle_for_video,
                        Path(video_path),
                        language="auto",
                        model=configured_whisper_model(hint),
                    )
                )
                await update_project_download_progress(
                    project_id, 90.0, "字幕生成完成，正在准备处理..."
                )
            except SpeechRecognitionError as exc:
                subtitle_path, subtitle_error = None, str(exc)
            except Exception:
                subtitle_path, subtitle_error = None, _WHISPER_FALLBACK_ERR
        download_tasks[task_id].progress = 80.0
        await finalize_downloaded_project(
            project_id=project_id,
            task_id=task_id,
            tasks_store=download_tasks,
            source_label="B站",
            title_label=video_info.title,
            info_key="bilibili_info",
            info_payload={
                "title": video_info.title,
                "uploader": video_info.uploader,
                "duration": video_info.duration,
                "view_count": video_info.view_count,
            },
            video_path=video_path,
            subtitle_path=subtitle_path,
            subtitle_error=subtitle_error,
            progress_cb=update_project_download_progress,
        )
    except Exception as exc:
        logger.error("处理下载任务失败: %s", exc)
        task = download_tasks[task_id]
        task.status, task.error_message, task.progress = "failed", str(exc), 0.0
        try:
            from ...core.database import SessionLocal
            from ...schemas.project import ProjectStatus
            from ...services.download_progress import save_processing_config
            from ...services.project_service import ProjectService

            db = SessionLocal()
            try:
                proj = ProjectService(db).get(project_id)
                if proj and proj.status == ProjectStatus.PENDING:
                    proj.status = ProjectStatus.FAILED
                    save_processing_config(proj, {"error_message": f"下载失败: {exc}"})
                    db.commit()
            finally:
                db.close()
        except Exception as inner:
            logger.error("标记项目 %s 失败状态时出错: %s", project_id, inner)
