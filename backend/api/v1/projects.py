"""
项目API路由
"""

import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from sqlalchemy.orm import Session
from backend.core.database import get_db
from backend.services.project_service import ProjectService
from backend.schemas.project import (
    ProjectCreate, ProjectUpdate, ProjectResponse, ProjectListResponse, ProjectFilter,
    ProjectType, ProjectStatus
)
from backend.schemas.base import PaginationParams
from pathlib import Path

logger = logging.getLogger(__name__)
router = APIRouter()


def get_project_service(db: Session = Depends(get_db)) -> ProjectService:
    """Dependency to get project service."""
    return ProjectService(db)


async def _transcription_gate(video_path, srt_path) -> None:
    from backend.api.v1 import transcription_gate
    await transcription_gate.for_paths(video_path, srt_path)  # off the event loop


def _linked_project_inputs(project):
    """Resolve the exact linked (video, subtitle) pair, or ``None`` for legacy projects."""
    from backend.services.studio import source_resolver

    if ProjectService.project_source_kind(project) != "linked":
        return None
    project_id = str(project.id)
    try:
        return source_resolver.project_inputs(project_id)
    except (FileNotFoundError, OSError, ValueError, source_resolver.SourceReferenceError) as error:
        raise HTTPException(status_code=400, detail="linked video is missing or changed") from error


def _refreshed_project(project_service: ProjectService, project_id: str):
    project = project_service.get(project_id)
    database = getattr(project_service, "db", None)
    if project is not None and database is not None:
        database.refresh(project)
    return project


def _project_dispatch_paths(project) -> tuple[str, str | None, str]:
    """Resolve one dispatch pair and its in-memory source/subtitle fingerprint."""
    from backend.services.studio import source_resolver

    linked_inputs = _linked_project_inputs(project)
    if linked_inputs is not None:
        linked_video, linked_subtitle = linked_inputs
        video_path = str(linked_video)
        srt_path = str(linked_subtitle) if linked_subtitle is not None else None
        return video_path, srt_path, source_resolver.input_snapshot_token(
            str(project.id), linked_video, linked_subtitle,
        )

    # Legacy/managed projects keep their original path and URL behavior.
    video_path = project.video_path
    srt_path = None
    if project.processing_config and "subtitle_path" in project.processing_config:
        srt_path = project.processing_config["subtitle_path"]
    if not video_path or not Path(video_path).exists():
        raise HTTPException(status_code=400, detail="Video file not found")
    if not srt_path:
        srt_file = Path(video_path).parent / "input.srt"
        srt_path = str(srt_file) if srt_file.exists() else None
    elif not Path(srt_path).exists():
        srt_file = Path(video_path).parent / "input.srt"
        srt_path = str(srt_file) if srt_file.exists() else None
    return str(video_path), srt_path, source_resolver.input_snapshot_token(
        str(project.id), video_path, srt_path,
    )


async def _stage_for_gate(video_file: UploadFile, *, srt_file: Optional[UploadFile] = None):
    """Run the import gate and return both the staged video and canonical subtitle bytes."""
    from backend.services.studio.subtitle_codec import SubtitleValidationError, normalize_subtitle_bytes

    subtitle_bytes = await srt_file.read() if srt_file is not None else None
    if subtitle_bytes is not None:
        try:
            subtitle_bytes = normalize_subtitle_bytes(subtitle_bytes)
        except SubtitleValidationError:
            # Preserve the existing import contract: an unusable attached SRT is
            # treated as absent by the gate, which then applies ASR readiness.
            pass
    if srt_file is not None:
        await srt_file.seek(0)
    staged = await stage_for_gate(
        video_file,
        b'',
        Path(video_file.filename or '').suffix.lower() or '.mp4',
        subtitle_bytes=subtitle_bytes,
        route='content',
    )
    return staged, subtitle_bytes


from .studio import stage_upload, _stage_for_gate as stage_for_gate  # noqa: E402


@router.post("/upload", response_model=ProjectResponse)
async def upload_files(
    video_file: UploadFile = File(...),
    srt_file: Optional[UploadFile] = File(None),
    project_name: str = Form(...),
    video_category: Optional[str] = Form(None),
    project_service: ProjectService = Depends(get_project_service)
):
    """Upload video file and optional subtitle file to create a new project. If no subtitle is provided, Whisper will automatically generate one."""
    try:
        # 验证视频文件类型
        if not video_file.filename.lower().endswith(('.mp4', '.avi', '.mov', '.mkv', '.webm')):
            raise HTTPException(status_code=400, detail="Invalid video file format")
        
        # 验证字幕文件类型（如果提供）
        if srt_file and not srt_file.filename.lower().endswith('.srt'):
            raise HTTPException(status_code=400, detail="Invalid subtitle file format")
        
        # 创建项目数据
        subtitle_info = srt_file.filename if srt_file else "Whisper自动生成"
        project_data = ProjectCreate(
            name=project_name,
            description=f"Video: {video_file.filename}, Subtitle: {subtitle_info}",
            project_type=ProjectType.KNOWLEDGE,  # 默认类型
            status=ProjectStatus.PENDING,
            source_url=None,
            source_file=video_file.filename,
            settings={
                "video_category": video_category or "knowledge",
                "video_file": video_file.filename,
                "srt_file": subtitle_info
            }
        )
        
        # 1.5.7: local Whisper selected but missing/installing and no subtitle -> refuse before creating a project.
        staged, accepted_subtitle = await _stage_for_gate(video_file, srt_file=srt_file)

        # 创建项目 + 落盘。从暂存成功到 move 结束都在同一个 try 里：任何一步失败都删暂存文件（ ）。
        try:
            project = project_service.create_project(project_data)

            # 保存文件到项目目录
            project_id = str(project.id)
            from ...core.path_utils import get_project_raw_directory
            raw_dir = get_project_raw_directory(project_id)

            # 保存视频文件
            video_path = raw_dir / "input.mp4"
            if staged is not None:
                import shutil
                shutil.move(str(staged), str(video_path))
            else:
                with open(video_path, "wb") as f:
                    content = await video_file.read()
                    f.write(content)
        except BaseException:
            if staged is not None:
                staged.unlink(missing_ok=True)
            raise
        
        # 更新项目的视频路径
        project.video_path = str(video_path)
        project_service.db.commit()
        
        # 立即生成缩略图（同步处理）
        try:
            from ...utils.thumbnail_generator import generate_project_thumbnail
            logger.info(f"开始为项目 {project_id} 生成缩略图...")
            thumbnail_data = generate_project_thumbnail(project_id, video_path)
            if thumbnail_data:
                project.thumbnail = thumbnail_data
                project_service.db.commit()
                logger.info(f"项目 {project_id} 缩略图生成并保存成功")
            else:
                logger.warning(f"项目 {project_id} 缩略图生成失败")
        except Exception as e:
            logger.error(f"生成项目缩略图时发生错误: {e}")
            # 缩略图生成失败不影响主流程，会在异步任务中重试
        
        # 处理字幕文件（如果用户提供了）
        srt_path = None
        if srt_file:
            # 用户提供了字幕文件
            srt_path = raw_dir / "input.srt"
            from backend.services.studio.source_resolver import atomic_write_bytes

            atomic_write_bytes(srt_path, accepted_subtitle or b"")
            logger.info(f"用户提供的字幕文件已保存: {srt_path}")
        
        # 启动单内核异步导入任务
        try:
            from backend.pipeline.runner import submit_import_task
            from ...models.task import Task, TaskStatus

            existing_task = project_service.db.query(Task).filter(
                Task.project_id == project_id,
                Task.status == TaskStatus.RUNNING,
                Task.name.like('%导入%')
            ).first()

            if existing_task:
                logger.warning(f"项目 {project_id} 已有处理任务在运行，跳过重复启动")
            else:
                queued_task_id = submit_import_task(
                    project_id=project_id,
                    video_path=str(video_path),
                    srt_file_path=str(srt_path) if srt_path else None,
                )
                logger.info(f"项目 {project_id} 异步处理任务已启动，任务ID: {queued_task_id}")
            
        except Exception as e:
            logger.error(f"启动项目 {project_id} 异步处理失败: {str(e)}")
            # 即使异步任务启动失败，也要返回项目创建成功
            # 用户可以通过重试按钮重新启动处理
        
        # 返回项目响应
        response_data = {
            "id": str(project.id),
            "name": str(project.name),
            "description": str(project.description) if project.description else None,
            "project_type": ProjectType(project.project_type.value),
            "status": ProjectStatus(project.status.value),
            "source_url": project.project_metadata.get("source_url") if project.project_metadata else None,
            "source_file": ProjectService.public_video_reference(project),
            "video_path": ProjectService.public_video_reference(project),  # 添加video_path字段
            "settings": {
                "video_category": video_category or "knowledge",
                "video_file": video_file.filename,
                "srt_file": subtitle_info
            },  # 只包含可序列化的数据
            "created_at": project.created_at,
            "updated_at": project.updated_at,
            "completed_at": project.completed_at,
            "total_clips": 0,
            "total_collections": 0,
            "total_tasks": 0
        }
        
        # 缩略图将在异步任务中生成
        response_data["thumbnail"] = None
        
        return ProjectResponse(**response_data)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("上传文件创建项目失败")
        raise HTTPException(status_code=500, detail="创建项目失败，请稍后重试")


@router.post("/", response_model=ProjectResponse)
async def create_project(
    project_data: ProjectCreate,
    project_service: ProjectService = Depends(get_project_service)
):
    """Create a new project."""
    try:
        project = project_service.create_project(project_data)
        # Convert to response (simplified for now)
        return ProjectResponse(
            id=str(project.id),  # Use actual project ID
            name=str(project.name),
            description=str(project.description) if project.description else None,
            project_type=ProjectType(project.project_type.value),
            status=ProjectStatus(project.status.value),
            source_url=project.project_metadata.get("source_url") if project.project_metadata else None,
            source_file=ProjectService.public_video_reference(project),
            settings=project.processing_config or {},
            created_at=project.created_at,
            updated_at=project.updated_at,
            completed_at=project.completed_at,
            total_clips=0,
            total_collections=0,
            total_tasks=0
        )
    except Exception as e:
        logger.exception("创建项目失败")
        raise HTTPException(status_code=500, detail="创建项目失败，请稍后重试")


@router.get("/", response_model=ProjectListResponse)
def get_projects(
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Page size"),
    status: Optional[str] = Query(None, description="Filter by status"),
    project_type: Optional[str] = Query(None, description="Filter by project type"),
    search: Optional[str] = Query(None, description="Search in name and description"),
    project_service: ProjectService = Depends(get_project_service)
):
    """Get paginated projects with optional filtering."""
    try:
        pagination = PaginationParams(page=page, size=size)
        
        filters = None
        if status or project_type or search:
            # 转换字符串为枚举值
            status_enum = None
            if status:
                try:
                    status_enum = ProjectStatus(status)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
            
            project_type_enum = None
            if project_type:
                try:
                    project_type_enum = ProjectType(project_type)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid project_type: {project_type}")
            
            filters = ProjectFilter(
                status=status_enum,
                project_type=project_type_enum,
                search=search
            )
        
        return project_service.get_projects_paginated(pagination, filters)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取项目列表失败")
        raise HTTPException(status_code=500, detail="获取项目列表失败，请稍后重试")


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    include_clips: bool = Query(False, description="是否包含切片数据"),
    include_collections: bool = Query(False, description="是否包含合集数据"),
    project_service: ProjectService = Depends(get_project_service)
):
    """Get a project by ID."""
    try:
        project = project_service.get_project_with_stats(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 如果需要包含clips和collections数据，则加载它们
        clips_data = None
        collections_data = None
        
        if include_clips or include_collections:
            from ...models.clip import Clip
            from ...models.collection import Collection

            # 复用本次请求的会话。单独取生成器会丢掉 finally，连接不归还（#175）。
            db = project_service.db

            if include_clips:
                clips = db.query(Clip).filter(Clip.project_id == project_id).all()
                clips_data = [clip.to_dict() if hasattr(clip, 'to_dict') else clip.__dict__ for clip in clips]
            
            if include_collections:
                collections = db.query(Collection).filter(Collection.project_id == project_id).all()
                collections_data = [collection.to_dict() if hasattr(collection, 'to_dict') else collection.__dict__ for collection in collections]
        
        # 创建包含clips和collections的响应数据
        response_data = project.model_dump() if hasattr(project, 'model_dump') else project.__dict__
        if clips_data is not None:
            response_data['clips'] = clips_data
        if collections_data is not None:
            response_data['collections'] = collections_data
        
        # 返回更新后的响应
        return ProjectResponse(**response_data)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取项目详情失败: %s", project_id)
        raise HTTPException(status_code=500, detail="获取项目详情失败，请稍后重试")


@router.put("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    project_data: ProjectUpdate,
    project_service: ProjectService = Depends(get_project_service)
):
    """Update a project."""
    try:
        project = project_service.update_project(project_id, project_data)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        updated = project_service.get_project_with_stats(project_id)
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found")
        return updated
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("更新项目失败: %s", project_id)
        raise HTTPException(status_code=500, detail="更新项目失败，请稍后重试")


@router.delete("/{project_id}")
def delete_project(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service)
):
    """Delete a project and all its related files."""
    try:
        success = project_service.delete_project_with_files(project_id)
        if not success:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"message": "Project and all related files deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("删除项目失败: %s", project_id)
        raise HTTPException(status_code=500, detail="删除项目失败，请稍后重试")


@router.post("/{project_id}/process")
async def start_processing(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service),
):
    """Start processing a project using Celery task queue."""
    try:
        from backend.services.studio import store

        with store.project_lock(project_id):
            project = _refreshed_project(project_service, project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            if project.status.value not in ["pending", "failed"]:
                raise HTTPException(status_code=400, detail="Project is not in pending or failed status")
            video_path, srt_path, input_token = _project_dispatch_paths(project)

        await _transcription_gate(video_path, srt_path)

        from backend.pipeline.runner import submit_video_pipeline_task

        with store.project_lock(project_id):
            project = _refreshed_project(project_service, project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            if project.status.value not in ["pending", "failed"]:
                raise HTTPException(status_code=400, detail="Project is not in pending or failed status")
            current_video, current_srt, current_token = _project_dispatch_paths(project)
            if current_token != input_token:
                raise HTTPException(status_code=409, detail="source changed during preflight")
            dispatched = submit_video_pipeline_task(
                project_id=project_id,
                input_video_path=str(current_video),
                input_srt_path=str(current_srt) if current_srt else None,
                mark_project_processing=True,
            )
        if not dispatched.get("success"):
            code = 409 if dispatched.get("skipped") else 429 if dispatched.get("busy") else 500
            raise HTTPException(status_code=code, detail=dispatched.get("error") or "队列提交失败")

        return {
            "message": "Processing started successfully",
            "project_id": project_id,
            "task_id": dispatched["task_id"],
            "celery_task_id": dispatched["celery_task_id"],
            "status": "processing",
        }
        
    except HTTPException:
        raise
    except Exception:
        logger.exception("启动项目处理失败: %s", project_id)
        raise HTTPException(status_code=500, detail="启动处理失败，请稍后重试")


@router.post("/{project_id}/retry")
async def retry_processing(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service),
):
    """Retry processing a project from the beginning."""
    try:
        from backend.services.studio import store

        with store.project_lock(project_id):
            project = _refreshed_project(project_service, project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            if project.status.value not in ["failed", "completed", "processing", "pending"]:
                raise HTTPException(status_code=400, detail="Project is not in failed, completed, processing, or pending status")
            linked_inputs = _linked_project_inputs(project)
            linked_token = None
            if linked_inputs is not None:
                from backend.services.studio import source_resolver

                linked_video, linked_subtitle = linked_inputs
                linked_token = source_resolver.input_snapshot_token(project_id, linked_video, linked_subtitle)
        from backend.api.v1 import transcription_gate
        await transcription_gate.for_project(project_id)  # gate before touching project status, off the loop

        if linked_inputs is not None:
            linked_subtitle_path = str(linked_subtitle) if linked_subtitle is not None else None
            await _transcription_gate(linked_video, linked_subtitle_path)
            from backend.pipeline.runner import submit_video_pipeline_task

            with store.project_lock(project_id):
                current_project = _refreshed_project(project_service, project_id)
                if not current_project:
                    raise HTTPException(status_code=404, detail="Project not found")
                current_inputs = _linked_project_inputs(current_project)
                if current_inputs is None:
                    raise HTTPException(status_code=409, detail="source changed during preflight")
                from backend.services.studio import source_resolver

                current_video, current_subtitle = current_inputs
                current_token = source_resolver.input_snapshot_token(
                    project_id, current_video, current_subtitle,
                )
                if current_token != linked_token:
                    raise HTTPException(status_code=409, detail="source changed during preflight")
                dispatched = submit_video_pipeline_task(
                    project_id=project_id,
                    input_video_path=str(current_video),
                    input_srt_path=str(current_subtitle) if current_subtitle is not None else None,
                    mark_project_processing=True,
                )
            if not dispatched.get("success"):
                code = 409 if dispatched.get("skipped") else 429 if dispatched.get("busy") else 500
                raise HTTPException(status_code=code, detail=dispatched.get("error") or "队列提交失败")
            return {
                "message": "Processing retry started successfully",
                "project_id": project_id,
                "task_id": dispatched["task_id"],
                "celery_task_id": dispatched["celery_task_id"],
                "status": "processing",
            }

        with store.project_lock(project_id):
            current_project = _refreshed_project(project_service, project_id)
            if current_project is None:
                raise HTTPException(status_code=404, detail="Project not found")
            if _linked_project_inputs(current_project) is not None:
                raise HTTPException(status_code=409, detail="source changed during preflight")
            project = current_project

        # 获取文件路径并重新提交任务
        from ...core.path_utils import get_project_raw_directory
        raw_dir = get_project_raw_directory(project_id)
        video_path = raw_dir / "input.mp4"  # 使用标准的input.mp4文件名
        srt_path = raw_dir / "input.srt"    # 使用标准的input.srt文件名
        
        # 检查视频文件是否存在，如果不存在则尝试重新下载
        if not video_path.exists():
            logger.warning(f"视频文件不存在: {video_path}，尝试重新下载")
            
            # 检查项目元数据中是否有源URL
            if hasattr(project, 'project_metadata') and project.project_metadata:
                source_url = project.project_metadata.get('source_url')
                if source_url:
                    logger.info(f"发现源URL: {source_url}，开始重新下载")
                    
                    # 根据URL类型选择下载方式
                    if 'bilibili.com' in source_url:
                        # B站视频重新下载
                        from .bilibili import process_download_task, BilibiliDownloadRequest, BilibiliDownloadTask, download_tasks
                        import uuid
                        
                        # 创建下载请求
                        download_request = BilibiliDownloadRequest(
                            url=source_url,
                            project_name=project.name,
                            video_category=project.project_metadata.get('category', 'general')
                        )
                        
                        # 生成新的任务ID
                        download_task_id = str(uuid.uuid4())
                        
                        # 创建任务记录
                        task = BilibiliDownloadTask(
                            id=download_task_id,
                            url=source_url,
                            project_name=project.name,
                            video_category=project.project_metadata.get('category', 'general'),
                            status="pending",
                            progress=0.0,
                            project_id=project_id,
                            created_at=str(uuid.uuid1().time),
                            updated_at=str(uuid.uuid1().time)
                        )
                        
                        # 存储任务
                        download_tasks[download_task_id] = task
                        
                        # 异步启动下载任务
                        from .async_task_manager import task_manager
                        await task_manager.create_safe_task(
                            f"bilibili_redownload_{download_task_id}",
                            process_download_task,
                            download_task_id,
                            download_request,
                            project_id
                        )
                        
                        return {
                            "message": "视频文件不存在，已开始重新下载B站视频",
                            "project_id": project_id,
                            "download_task_id": download_task_id,
                            "source_url": source_url
                        }
                    elif 'youtube.com' in source_url or 'youtu.be' in source_url:
                        # YouTube视频重新下载
                        from .youtube import process_youtube_download_task, YouTubeDownloadRequest
                        import uuid
                        
                        # 创建下载请求
                        download_request = YouTubeDownloadRequest(
                            url=source_url,
                            project_name=project.name,
                            video_category=project.project_metadata.get('category', 'general')
                        )
                        
                        # 生成新的任务ID
                        download_task_id = str(uuid.uuid4())
                        
                        # 异步启动下载任务
                        from .async_task_manager import task_manager
                        await task_manager.create_safe_task(
                            f"youtube_redownload_{download_task_id}",
                            process_youtube_download_task,
                            download_task_id,
                            download_request,
                            project_id
                        )
                        
                        return {
                            "message": "视频文件不存在，已开始重新下载YouTube视频",
                            "project_id": project_id,
                            "download_task_id": download_task_id,
                            "source_url": source_url
                        }
                    else:
                        raise HTTPException(status_code=400, detail=f"不支持的视频源: {source_url}")
                else:
                    raise HTTPException(status_code=400, detail="视频文件不存在且没有可重新下载的源")
            else:
                raise HTTPException(status_code=400, detail="视频文件不存在且没有可重新下载的源")
        
        # 字幕文件是可选的
        srt_path_str = str(srt_path) if srt_path.exists() else None
        await _transcription_gate(video_path, srt_path_str)
        
        from backend.pipeline.runner import submit_video_pipeline_task

        dispatched = submit_video_pipeline_task(
            project_id=project_id,
            input_video_path=str(video_path),
            input_srt_path=srt_path_str,
            mark_project_processing=True,
        )
        if not dispatched.get("success"):
            code = 409 if dispatched.get("skipped") else 429 if dispatched.get("busy") else 500
            raise HTTPException(status_code=code, detail=dispatched.get("error") or "队列提交失败")

        return {
            "message": "Processing retry started successfully",
            "project_id": project_id,
            "task_id": dispatched["task_id"],
            "celery_task_id": dispatched["celery_task_id"],
            "status": "processing"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        # 发送错误通知 - 已禁用WebSocket通知
        # try:
        #     await websocket_service.send_processing_error(
        #         project_id=int(project_id),
        #         error=str(e),
        #         step="retry_initialization"
        #     )
        # except:
        #     pass
        logger.exception("重试项目处理失败: %s", project_id)
        raise HTTPException(status_code=500, detail="重试处理失败，请稍后重试")


@router.get("/{project_id}/status")
async def get_processing_status(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service),
):
    """Get processing status of a project."""
    try:
        # 获取项目信息
        project = project_service.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 获取最新的任务
        tasks = project.tasks if hasattr(project, 'tasks') else []
        latest_task = None
        if tasks:
            latest_task = max(tasks, key=lambda t: t.created_at) if hasattr(tasks[0], 'created_at') else tasks[0]
        
        if not latest_task:
            return {
                "status": "pending",
                "current_step": 0,
                "total_steps": 6,
                "step_name": "等待开始",
                "progress": 0,
                "error_message": None
            }
        
        raw_status = getattr(latest_task, "status", "pending")
        status_val = raw_status.value if hasattr(raw_status, "value") else str(raw_status or "pending")
        raw_step = getattr(latest_task, "current_step", None)
        explicit_step_name = getattr(latest_task, "step_name", None)
        if isinstance(raw_step, int) and not isinstance(raw_step, bool):
            current_step = raw_step
            step_name = str(explicit_step_name or status_val)
        elif isinstance(raw_step, str) and raw_step.strip().isdigit():
            current_step = int(raw_step.strip())
            step_name = str(explicit_step_name or raw_step.strip())
        else:
            current_step = 0
            step_name = str(explicit_step_name or raw_step or status_val)
        return {
            "status": status_val,
            "current_step": current_step,
            "total_steps": int(getattr(latest_task, "total_steps", 6) or 6),
            "step_name": step_name,
            "progress": float(getattr(latest_task, "progress", 0) or 0),
            "error_message": getattr(latest_task, "error_message", None),
        }
    except HTTPException:
        # 404 等预期响应原样返回。记成 exception 会被 Sentry 当成故障，
        # 外层再包一层 500 会让处理页把「项目不存在」当成服务器错误一直重试。
        raise
    except Exception:
        logger.exception("获取处理状态失败: %s", project_id)
        raise HTTPException(status_code=500, detail="获取处理状态失败，请稍后重试")


@router.get("/{project_id}/logs")
async def get_project_logs(
    project_id: str,
    lines: int = Query(50, ge=1, le=1000, description="Number of log lines to return"),
    project_service: ProjectService = Depends(get_project_service)
):
    """Allowlisted log lines for this project. Raw log files are not returned."""
    try:
        from backend.core.path_utils import get_log_file_path
        from backend.services.diagnostics.redact import sanitized_log_file
        project = project_service.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        logs = sanitized_log_file(get_log_file_path(), project_id=project_id, limit=lines)
        return {"logs": logs, "returned_lines": len(logs)}
    except HTTPException:
        raise
    except Exception:
        logger.exception("获取项目日志失败: %s", project_id)
        raise HTTPException(status_code=500, detail="获取项目日志失败，请稍后重试")


@router.get("/{project_id}/import-status")
async def get_import_status(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service)
):
    """获取项目导入状态"""
    try:
        # 获取项目信息
        project = project_service.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        return {
            "project_id": project_id,
            "status": project.status.value,
            "message": "导入状态正常"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取导入状态失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取导入状态失败: {str(e)}")


@router.post("/{project_id}/generate-thumbnail")
async def generate_project_thumbnail(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service)
):
    """为项目生成缩略图"""
    try:
        # 获取项目信息
        project = project_service.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 检查是否有视频文件
        if not project.video_path:
            raise HTTPException(status_code=400, detail="Project has no video file")
        
        # 检查视频文件是否存在
        video_path = Path(project.video_path)
        if not video_path.exists():
            raise HTTPException(status_code=400, detail="Video file not found")
        
        # 生成缩略图
        from ...utils.thumbnail_generator import generate_project_thumbnail
        thumbnail_data = generate_project_thumbnail(project_id, video_path)
        
        if thumbnail_data:
            # 保存缩略图到数据库
            project.thumbnail = thumbnail_data
            project_service.db.commit()
            
            return {
                "success": True,
                "thumbnail": thumbnail_data,
                "message": "缩略图生成并保存成功"
            }
        else:
            raise HTTPException(status_code=500, detail="缩略图生成失败")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"生成项目缩略图失败: {e}")
        raise HTTPException(status_code=500, detail=f"生成缩略图失败: {str(e)}")


def _private_project_file_name(name: str) -> bool:
    from backend.services.studio.source_resolver import (
        SOURCE_LINK_NAME,
        SOURCE_TRANSITION_DIR,
        SOURCE_TRANSITION_NAME,
    )

    private_names = {
        SOURCE_LINK_NAME.casefold(),
        SOURCE_TRANSITION_NAME.casefold(),
    }
    transition_prefix = SOURCE_TRANSITION_DIR.casefold()
    for part in name.replace("\\", "/").split("/"):
        folded = part.casefold()
        if folded in private_names or folded.startswith(transition_prefix):
            return True
    return False


def _validated_project_file_name(filename: str) -> str:
    from pathlib import Path

    if (
        not filename
        or "\x00" in filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or (len(filename) >= 2 and filename[1] == ":" and filename[0].isalpha())
        or Path(filename).name != filename
        or Path(filename).is_absolute()
        or _private_project_file_name(filename)
    ):
        raise HTTPException(status_code=404, detail="File not found")
    return filename


@router.get("/{project_id}/files/{filename}")
async def get_project_file(
    project_id: str,
    filename: str,
    project_service: ProjectService = Depends(get_project_service)
):
    """Get a project file by filename."""
    try:
        from pathlib import Path
        import json
        from fastapi.responses import FileResponse
        filename = _validated_project_file_name(filename)
        
        # 构建文件路径 - 使用正确的项目目录路径
        from ...core.path_utils import get_project_directory
        project_root = Path(get_project_directory(project_id)).resolve(strict=False)
        
        # 尝试多个可能的路径
        possible_directories = [
            project_root / "raw",
            project_root / "metadata",
            project_root,
        ]
        
        file_path = None
        for directory in possible_directories:
            boundary = directory.resolve(strict=False)
            try:
                relative_boundary = boundary.relative_to(project_root)
            except ValueError:
                continue
            if _private_project_file_name(str(relative_boundary)):
                continue
            path = (boundary / filename).resolve(strict=False)
            try:
                relative = path.relative_to(boundary)
            except ValueError:
                continue
            if _private_project_file_name(str(relative)) or _private_project_file_name(path.name):
                continue
            if path.is_file():
                file_path = path
                break
        
        if not file_path:
            raise HTTPException(status_code=404, detail="File not found")
        
        # 根据文件类型返回不同响应
        if filename.endswith('.json'):
            # JSON文件返回数据
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data
        else:
            # 其他文件（如视频）返回文件流
            media_type = "video/mp4" if filename.endswith('.mp4') else "application/octet-stream"
            return FileResponse(
                path=str(file_path),
                filename=filename,
                media_type=media_type,
                headers={
                    "Accept-Ranges": "bytes",  # 支持范围请求，便于视频播放
                    "Cache-Control": "public, max-age=3600"  # 缓存1小时
                }
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取项目文件失败: %s/%s", project_id, filename)
        raise HTTPException(status_code=500, detail="获取项目文件失败，请稍后重试")


@router.get("/{project_id}/clips/{clip_id}")
async def get_project_clip(
    project_id: str,
    clip_id: str,
    project_service: ProjectService = Depends(get_project_service)
):
    """Get a specific clip video file for a project."""
    try:
        from pathlib import Path
        import os
        
        # 构建视频文件路径 - 使用正确的项目目录路径
        from ...core.path_utils import get_project_directory
        project_dir = get_project_directory(project_id)
        clips_dir = project_dir / "output" / "clips"
        
        # 确保路径存在
        if not clips_dir.exists():
            raise HTTPException(status_code=404, detail=f"Clips directory not found: {clips_dir}")
        
        # 查找对应的视频文件
        # 首先尝试通过clip_id查找
        video_files = list(clips_dir.glob(f"{clip_id}_*.mp4"))
        
        # 如果没找到，尝试查找所有mp4文件，然后通过数据库匹配
        if not video_files:
            from ...models.clip import Clip
            clip = project_service.db.query(Clip).filter(Clip.id == clip_id).first()
            if clip and clip.video_path:
                video_file_path = Path(clip.video_path)
                if video_file_path.exists():
                    video_file = video_file_path
                else:
                    raise HTTPException(status_code=404, detail=f"Clip video file not found for clip_id: {clip_id}")
            else:
                raise HTTPException(status_code=404, detail=f"Clip not found in database: {clip_id}")
        else:
            video_file = video_files[0]
        
        # 检查文件是否存在
        if not video_file.exists():
            raise HTTPException(status_code=404, detail="Clip video file not found")
        
        # 内联播放。默认 attachment 时，macOS WKWebView 的 <video> 不会播放。
        # 不把磁盘上的原始文件名交给 FileResponse：响应头按 latin-1 编码，
        # 中文等非 ASCII 文件名会 UnicodeEncodeError，预览直接 500。
        # 与下载接口一致，只用 RFC 5987 filename*。
        from fastapi.responses import FileResponse
        from ...utils.content_disposition import content_disposition_header
        return FileResponse(
            path=str(video_file),
            media_type="video/mp4",
            content_disposition_type="inline",
            headers={
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-cache",
                "Content-Disposition": content_disposition_header(video_file.name, "inline"),
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取项目切片失败: %s/%s", project_id, clip_id)
        raise HTTPException(status_code=500, detail="获取切片文件失败，请稍后重试")


@router.get("/{project_id}/download")
async def download_project_file(
    project_id: str,
    clip_id: Optional[str] = Query(None, description="下载指定切片"),
    collection_id: Optional[str] = Query(None, description="下载指定合集"),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service)
):
    """下载项目文件（切片或合集）"""
    try:
        from fastapi.responses import FileResponse
        from pathlib import Path
        
        # 验证项目是否存在
        project = project_service.get(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        
        if collection_id:
            # 下载合集视频
            from ...models.collection import Collection
            collection = db.query(Collection).filter(Collection.id == collection_id).first()
            if not collection:
                raise HTTPException(status_code=404, detail="合集不存在")
            
            if not collection.export_path:
                raise HTTPException(status_code=404, detail="合集视频文件不存在")
            
            file_path = Path(collection.export_path)
            if not file_path.exists():
                raise HTTPException(status_code=404, detail="合集视频文件不存在")
            
            # 生成下载文件名
            collection_name = collection.name or f"collection_{collection_id}"
            from ...utils.video_processor import VideoProcessor
            from ...utils.content_disposition import content_disposition_header
            safe_name = VideoProcessor.sanitize_filename(collection_name)
            filename = f"{safe_name}.mp4"

            return FileResponse(
                path=str(file_path),
                media_type="video/mp4",
                headers={
                    "Content-Disposition": content_disposition_header(filename, "attachment")
                }
            )
        
        elif clip_id:
            # 下载切片视频
            from ...models.clip import Clip
            clip = db.query(Clip).filter(Clip.id == clip_id).first()
            if not clip:
                raise HTTPException(status_code=404, detail="切片不存在")
            
            if not clip.video_path:
                raise HTTPException(status_code=404, detail="切片视频文件不存在")
            
            file_path = Path(clip.video_path)
            if not file_path.exists():
                raise HTTPException(status_code=404, detail="切片视频文件不存在")
            
            # 生成下载文件名
            clip_title = clip.title or f"clip_{clip_id}"
            from ...utils.video_processor import VideoProcessor
            from ...utils.content_disposition import content_disposition_header
            safe_name = VideoProcessor.sanitize_filename(clip_title)
            filename = f"{safe_name}.mp4"

            return FileResponse(
                path=str(file_path),
                media_type="video/mp4",
                headers={
                    "Content-Disposition": content_disposition_header(filename, "attachment")
                }
            )
        
        else:
            raise HTTPException(status_code=400, detail="必须指定clip_id或collection_id")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"下载文件失败: {e}")
        raise HTTPException(status_code=500, detail=f"下载文件失败: {str(e)}")


# ---------------------------------------------------------------- 发布导出 ---
from pydantic import BaseModel, Field


class ClipExportRequest(BaseModel):
    preset: str = Field("douyin", description="douyin / xiaohongshu / shorts / bilibili / original / 1080p60")
    subtitles: bool = True
    title_card: bool = True
    layout: Optional[str] = Field(None, description="覆盖预设画幅：blur / crop / fit / none")


@router.get("/{project_id}/export-presets")
async def list_export_presets(project_id: str):
    from backend.services.publish_export import list_presets
    return {"presets": list_presets()}


@router.post("/{project_id}/clips/{clip_id}/export")
async def start_clip_export(project_id: str, clip_id: str, body: ClipExportRequest = ClipExportRequest()):
    from backend.services.publish_export import ExportRequest, start_export, load_clip_meta
    try:
        load_clip_meta(project_id, clip_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return start_export(ExportRequest(
        project_id=project_id, clip_id=clip_id, preset=body.preset,
        subtitles=body.subtitles, title_card=body.title_card, layout=body.layout,
    ))


@router.get("/{project_id}/exports/{job_id}")
async def get_clip_export_job(project_id: str, job_id: str):
    from backend.services.publish_export import get_export_job
    job = get_export_job(job_id)
    if not job or job.get("project_id") != project_id:
        raise HTTPException(status_code=404, detail="没有这个导出任务")
    return job


@router.get("/{project_id}/exports/{job_id}/download")
async def download_clip_export(project_id: str, job_id: str):
    from fastapi.responses import FileResponse
    from backend.services.publish_export import get_export_job
    job = get_export_job(job_id)
    if not job or job.get("project_id") != project_id:
        raise HTTPException(status_code=404, detail="没有这个导出任务")
    if job.get("status") != "completed" or not (job.get("result") or {}).get("path"):
        raise HTTPException(status_code=409, detail="导出尚未完成")
    path = Path(job["result"]["path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="导出文件不存在")
    return FileResponse(path=str(path), media_type="video/mp4", filename=path.name)
