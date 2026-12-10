"""
项目服务
提供项目相关的业务逻辑操作
"""

from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
import shutil
import logging
from pathlib import Path

from ..services.base import BaseService
from ..repositories.project_repository import ProjectRepository
from ..models.project import Project
from ..models.task import Task
from ..models.clip import Clip
from ..models.collection import Collection
from ..schemas.project import ProjectCreate, ProjectUpdate, ProjectResponse, ProjectListResponse, ProjectFilter
from ..schemas.base import PaginationParams, PaginationResponse
from ..schemas.project import ProjectType, ProjectStatus
from ..schemas.task import TaskStatus

logger = logging.getLogger(__name__)


def _input_metadata(source_url):
    """Record link versus local file without changing how the video is imported."""
    if isinstance(source_url, str) and source_url.strip():
        return {"source_url": source_url.strip(), "input_origin": "link"}
    return {"source_url": None, "input_origin": "file"}


def _remember_input_origin(project) -> None:
    meta = getattr(project, "project_metadata", None) or {}
    origin = meta.get("input_origin")
    if origin not in {"link", "file"}:
        return
    try:
        from backend.services.diagnostics.source import record_input_origin
        record_input_origin(str(project.id), origin, source_url=meta.get("source_url"))
    except Exception:  # noqa: BLE001 - a diagnostics note must not block project creation
        logger.warning("input origin was not recorded", exc_info=True)


def _project_source_kind(project) -> str | None:
    """Resolve import custody from server-owned markers before mutable settings."""
    project_id = str(getattr(project, "id", ""))
    try:
        from backend.services.studio import source_resolver

        if project_id and source_resolver.source_link_path(project_id).is_file():
            return "linked"
    except (OSError, ValueError):
        return "linked"
    metadata = getattr(project, "project_metadata", None) or {}
    kind = metadata.get("source_kind")
    if kind in {"linked", "managed"}:
        return kind
    config = getattr(project, "processing_config", None) or {}
    if isinstance(config.get("batch_import_queue"), dict):
        video_path = getattr(project, "video_path", None)
        if video_path:
            try:
                from backend.core.path_utils import get_data_directory

                managed_raw = (get_data_directory() / "projects" / project_id / "raw").resolve(strict=False)
                Path(video_path).resolve(strict=False).relative_to(managed_raw)
            except ValueError:
                return "linked"
            except (OSError, TypeError):
                return "linked"
    kind = config.get("source_kind")
    if kind in {"linked", "managed"}:
        return kind
    return None


def _public_video_reference(project) -> Optional[str]:
    """Keep managed-project paths, but never expose a linked source's host path.

    The database/API compatibility field ``video_path`` still stores the absolute
    path used by managed project flows. Linked desktop imports need that value
    internally, but their public response is only a basename so the frontend's
    existing truthiness checks keep working without revealing the host directory.
    """
    raw = getattr(project, 'video_path', None)
    if raw is None:
        return None
    value = str(raw)
    name = Path(value).name
    safe_name = name if name not in {'', '.', '..'} else 'linked-source'
    source_kind = _project_source_kind(project)
    if source_kind == 'linked':
        return safe_name
    if source_kind == 'managed':
        return value
    try:
        video = Path(value)
        if video.is_absolute():
            from backend.core.path_utils import get_data_directory

            managed_raw = (get_data_directory() / 'projects' / str(getattr(project, 'id', '')) / 'raw').resolve(strict=False)
            video.resolve(strict=False).relative_to(managed_raw)
    except ValueError:
        # Queue-created linked projects from the first PR build predate
        # ``source_kind``; their ownership marker still distinguishes them from
        # legacy ``POST /projects`` source_file paths, which must stay unchanged.
        return value
    except (OSError, TypeError):
        return safe_name
    return value


class ProjectService(BaseService[Project, ProjectCreate, ProjectUpdate, ProjectResponse]):
    """Project service with business logic."""
    
    def __init__(self, db: Session):
        repository = ProjectRepository(db)
        super().__init__(repository)
        self.db = db

    @staticmethod
    def public_video_reference(project) -> Optional[str]:
        return _public_video_reference(project)

    @staticmethod
    def project_source_kind(project) -> str | None:
        return _project_source_kind(project)
    
    def create_project(self, project_data: ProjectCreate, *, project_id: Optional[str] = None) -> Project:
        """Create a project; a keyed import may bind its existing unique primary key."""
        fields = self.project_fields(project_data)
        if project_id is not None:
            fields['id'] = project_id
        project = self.create(**fields)
        _remember_input_origin(project)
        return project

    @staticmethod
    def project_fields(project_data: ProjectCreate) -> dict:
        # Convert Pydantic schema to dict for repository
        project_dict = project_data.model_dump()
        
        # Map Pydantic fields to ORM fields
        orm_data = {
            "name": project_dict["name"],
            "description": project_dict.get("description"),
            "project_type": project_dict.get("project_type", "default").value if hasattr(project_dict.get("project_type", "default"), 'value') else project_dict.get("project_type", "default"),  # Map project_type to project_type
            "status": "pending",  # 默认状态为 pending
            "video_path": project_dict.get("source_file"),  # Map source_file to video_path
            "processing_config": project_dict.get("settings", {}),  # Map settings to processing_config
            "project_metadata": _input_metadata(project_dict.get("source_url"))
        }
        
        return orm_data
    
    def update_project(self, project_id: str, project_data: ProjectUpdate) -> Optional[Project]:
        """Update a project with business logic."""
        project = self.get(project_id)
        if project is None:
            return None
        # Filter out None values
        update_data = {k: v for k, v in project_data.model_dump().items() if v is not None}
        if not update_data:
            return self.get(project_id)
        
        # Map schema fields to ORM fields
        orm_data = {}
        for key, value in update_data.items():
            if key == "settings":
                incoming = dict(value or {})
                incoming.pop("source_kind", None)
                current = dict(project.processing_config or {})
                if "source_kind" in current:
                    incoming["source_kind"] = current["source_kind"]
                if "batch_import_queue" in current:
                    incoming["batch_import_queue"] = current["batch_import_queue"]
                orm_data["processing_config"] = incoming
            elif key == "processing_config":
                incoming = dict(value or {})
                incoming.pop("source_kind", None)
                current = dict(project.processing_config or {})
                if "source_kind" in current:
                    incoming["source_kind"] = current["source_kind"]
                if "batch_import_queue" in current:
                    incoming["batch_import_queue"] = current["batch_import_queue"]
                orm_data["processing_config"] = incoming
            else:
                orm_data[key] = value
        
        return self.update(project_id, **orm_data)
    
    def latest_failure(self, project, status=None):
        """失败文本和稳定错误码。文本来自最近一条任务，其次 project_metadata.last_error（CLI 路径）。
        错误码来自任务 result_data.error_code，其次 metadata.last_error_code。
        Project 表没有 error_message 列。"""
        status = status if status is not None else getattr(project, 'status', None)
        status_value = getattr(status, "value", status)
        if str(status_value).lower() != "failed":
            return None, None
        config = getattr(project, 'processing_config', None) or {}
        if config.get('studio_generation_status') in ('failed', 'partial'):
            # Studio-managed runs mirror their own reason; a Task row may be from an older run
            # or carry nothing when the render (not the pipeline) failed (RC156 #13).
            message = config.get('studio_generation_error')
            if isinstance(message, str) and message:
                code = config.get('studio_generation_error_code')
                return message, code if isinstance(code, str) and code else None
        from ..models.task import Task
        project_id = str(getattr(project, 'id', ''))
        task = (
            self.db.query(Task)
            .filter(Task.project_id == project_id, Task.error_message.isnot(None))
            .order_by(Task.created_at.desc())
            .first()
        )
        if task and task.error_message:
            data = getattr(task, "result_data", None)
            code = data.get("error_code") if isinstance(data, dict) else None
            return task.error_message, code or None
        meta = getattr(project, 'project_metadata', None) or {}
        return meta.get("last_error") or None, meta.get("last_error_code") or None

    def latest_error_message(self, project, status=None) -> Optional[str]:
        """项目失败时的错误文本。Project 表没有 error_message 列。"""
        message, _code = self.latest_failure(project, status)
        return message

    def latest_error_code(self, project, status=None) -> Optional[str]:
        _message, code = self.latest_failure(project, status)
        return code

    def get_project_with_stats(self, project_id: str) -> Optional[ProjectResponse]:
        """Get project with statistics."""
        project = self.get(project_id)
        if not project:
            return None
        
        from backend.services.studio.project_completion import sync_project_completion
        sync_project_completion(project_id, self.db)

        # Get actual statistics from database
        from ..models.clip import Clip
        from ..models.collection import Collection
        from ..models.task import Task
        
        total_clips = self.db.query(Clip).filter(Clip.project_id == project_id).count()
        completed_variants = (project.processing_config or {}).get('studio_completed_variant_count', 0)
        if isinstance(completed_variants, int):
            total_clips = max(total_clips, completed_variants)
        total_collections = self.db.query(Collection).filter(Collection.project_id == project_id).count()
        total_tasks = self.db.query(Task).filter(Task.project_id == project_id).count()
        
        # Convert to response schema
        error_message, error_code = self.latest_failure(project)
        public_video = _public_video_reference(project)
        return ProjectResponse(
            error_message=error_message,
            error_code=error_code,
            id=str(getattr(project, 'id', '')),
            name=str(getattr(project, 'name', '')),
            description=str(getattr(project, 'description', '')) if getattr(project, 'description', None) is not None else None,
            project_type=ProjectType(getattr(project, 'project_type').value) if hasattr(project, 'project_type') and getattr(project, 'project_type', None) is not None else ProjectType.DEFAULT,
            status=getattr(project, 'status', ProjectStatus.PENDING),
            source_url=project.project_metadata.get("source_url") if getattr(project, 'project_metadata', None) else None,
            source_file=public_video,
            video_path=public_video,  # 添加video_path字段供前端使用
            thumbnail=getattr(project, 'thumbnail', None),  # 从数据库获取缩略图
            settings=getattr(project, 'processing_config', {}) or {},
            created_at=self._convert_utc_to_local(getattr(project, 'created_at', None)),
            updated_at=self._convert_utc_to_local(getattr(project, 'updated_at', None)),
            completed_at=self._convert_utc_to_local(getattr(project, 'completed_at', None)),
            total_clips=total_clips,
            total_collections=total_collections,
            total_tasks=total_tasks
        )
    
    def get_projects_paginated(
        self, 
        pagination: PaginationParams,
        filters: Optional[ProjectFilter] = None
    ) -> ProjectListResponse:
        """Get paginated projects with filtering."""
        # Recover completed visual imports from older releases before filtering.
        from backend.services.studio.project_completion import sync_project_completion
        for active in self.repository.get_processing_projects():
            if (active.processing_config or {}).get('smart_import'):
                sync_project_completion(str(active.id), self.db)

        # Convert filters to dict
        filter_dict = {}
        if filters:
            filter_data = filters.model_dump()
            filter_dict = {k: v for k, v in filter_data.items() if v is not None}

        skip = (pagination.page - 1) * pagination.size
        items, total = self.repository.list_paginated(
            skip=skip,
            limit=pagination.size,
            filters=filter_dict or None,
        )
        pages = (total + pagination.size - 1) // pagination.size if pagination.size else 0
        pagination_response = PaginationResponse(
            page=pagination.page,
            size=pagination.size,
            total=total,
            pages=pages,
            has_next=pagination.page < pages,
            has_prev=pagination.page > 1,
        )
        
        # Recover failed manual smart_import projects on this page first so their
        # mirrored studio_completed_variant_count / error fields are up to date.
        for project in items:
            project_id = str(project.id)
            config = project.processing_config or {}
            if (project.status == ProjectStatus.FAILED and not (config.get('smart_import') or {}).get('auto_start')
                    and ('smart_import' in config or (config.get('creative') or {}).get('goal') in ('highlight', 'promo'))):
                sync_project_completion(project_id, self.db)

        # Batch-aggregate Clip, Collection, Task counts and latest failed Tasks
        # in O(1) SQL queries instead of 4*N per-row queries.
        from sqlalchemy import func
        from ..models.clip import Clip
        from ..models.collection import Collection
        from ..models.task import Task

        project_ids = [str(project.id) for project in items]
        clip_counts: Dict[str, int] = {}
        collection_counts: Dict[str, int] = {}
        task_counts: Dict[str, int] = {}
        latest_failed_tasks: Dict[str, Task] = {}

        if project_ids:
            clip_counts = {
                str(pid): int(cnt)
                for pid, cnt in self.db.query(Clip.project_id, func.count(Clip.id))
                .filter(Clip.project_id.in_(project_ids))
                .group_by(Clip.project_id)
                .all()
            }
            collection_counts = {
                str(pid): int(cnt)
                for pid, cnt in self.db.query(Collection.project_id, func.count(Collection.id))
                .filter(Collection.project_id.in_(project_ids))
                .group_by(Collection.project_id)
                .all()
            }
            task_counts = {
                str(pid): int(cnt)
                for pid, cnt in self.db.query(Task.project_id, func.count(Task.id))
                .filter(Task.project_id.in_(project_ids))
                .group_by(Task.project_id)
                .all()
            }
            failed_task_pids = [
                str(project.id)
                for project in items
                if str(getattr(getattr(project, 'status', None), 'value', getattr(project, 'status', None))).lower() == 'failed'
                and not (
                    (project.processing_config or {}).get('studio_generation_status') in ('failed', 'partial')
                    and isinstance((project.processing_config or {}).get('studio_generation_error'), str)
                    and (project.processing_config or {}).get('studio_generation_error')
                )
            ]
            if failed_task_pids:
                failed_task_rows = (
                    self.db.query(Task)
                    .filter(Task.project_id.in_(failed_task_pids), Task.error_message.isnot(None))
                    .order_by(Task.created_at.desc())
                    .all()
                )
                for task_row in failed_task_rows:
                    t_pid = str(task_row.project_id)
                    if t_pid not in latest_failed_tasks:
                        latest_failed_tasks[t_pid] = task_row

        # Convert to response schemas
        project_responses = []
        for project in items:
            project_id = str(project.id)
            config = project.processing_config or {}
            total_clips = clip_counts.get(project_id, 0)
            completed_variants = config.get('studio_completed_variant_count', 0)
            if isinstance(completed_variants, int):
                total_clips = max(total_clips, completed_variants)
            total_collections = collection_counts.get(project_id, 0)
            total_tasks = task_counts.get(project_id, 0)

            status_val = getattr(project, 'status', None)
            if str(getattr(status_val, 'value', status_val)).lower() != 'failed':
                error_message, error_code = None, None
            elif (
                config.get('studio_generation_status') in ('failed', 'partial')
                and isinstance(config.get('studio_generation_error'), str)
                and config.get('studio_generation_error')
            ):
                code = config.get('studio_generation_error_code')
                error_message = config.get('studio_generation_error')
                error_code = code if isinstance(code, str) and code else None
            elif project_id in latest_failed_tasks and latest_failed_tasks[project_id].error_message:
                task_row = latest_failed_tasks[project_id]
                data = getattr(task_row, 'result_data', None)
                code = data.get('error_code') if isinstance(data, dict) else None
                error_message, error_code = task_row.error_message, code or None
            else:
                meta = getattr(project, 'project_metadata', None) or {}
                error_message = meta.get('last_error') or None
                error_code = meta.get('last_error_code') or None

            public_video = _public_video_reference(project)
            project_responses.append(ProjectResponse(
                error_message=error_message,
                error_code=error_code,
                id=str(getattr(project, 'id', '')),
                name=str(getattr(project, 'name', '')),
                description=str(getattr(project, 'description', '')) if getattr(project, 'description', None) is not None else None,
                project_type=ProjectType(getattr(project, 'project_type').value) if hasattr(project, 'project_type') and hasattr(getattr(project, 'project_type'), 'value') else ProjectType.DEFAULT,
                status=ProjectStatus(getattr(project, 'status').value) if hasattr(project, 'status') and hasattr(getattr(project, 'status'), 'value') else ProjectStatus.PENDING,
                source_url=project.project_metadata.get("source_url") if getattr(project, 'project_metadata', None) else None,
                source_file=public_video,
                video_path=public_video,  # 添加video_path字段供前端使用
                thumbnail=getattr(project, 'thumbnail', None),  # 从数据库获取缩略图
                settings=getattr(project, 'processing_config', {}) or {},
                created_at=self._convert_utc_to_local(getattr(project, 'created_at', None)),
                updated_at=self._convert_utc_to_local(getattr(project, 'updated_at', None)),
                completed_at=self._convert_utc_to_local(getattr(project, 'completed_at', None)),
                total_clips=total_clips,
                total_collections=total_collections,
                total_tasks=total_tasks
            ))
        
        return ProjectListResponse(
            items=project_responses,
            pagination=pagination_response
        )
    
    def start_project_processing(self, project_id: str) -> bool:
        """Start processing a project."""
        project = self.get(project_id)
        if not project or project.status != "pending":
            return False
        
        # Update status to processing
        self.update(project_id, status="processing")
        return True
    
    def complete_project(self, project_id: str) -> bool:
        """Mark project as completed."""
        project = self.get(project_id)
        if not project:
            return False
        
        # Update status and completion time
        from datetime import datetime
        self.update(project_id, status="completed", completed_at=datetime.utcnow())
        return True
    
    def fail_project(self, project_id: str, error_message: str = None) -> bool:
        """Mark project as failed."""
        project = self.get(project_id)
        if not project:
            return False
        
        # Update status and add error message to settings
        settings = project.settings or {}
        if error_message:
            settings["error_message"] = error_message
        
        self.update(project_id, status="failed", settings=settings)
        return True
    
    def update_project_status(self, project_id: str, status: str) -> bool:
        """Update project status."""
        project = self.get(project_id)
        if not project:
            return False
        
        # Update status
        self.update(project_id, status=status)
        return True
    
    def _convert_utc_to_local(self, dt):
        """将UTC时间转换为本地时间（SQLite存储时丢失了时区信息）"""
        if dt is None:
            return None

        from datetime import timedelta, timezone

        # Asia/Shanghai has been a fixed UTC+8 offset since 1991; avoid pytz
        # zoneinfo file lookups that can raise UnknownTimeZoneError on Windows
        # portable builds (PYTHON-FASTAPI-8A / 8B).
        local_tz = timezone(timedelta(hours=8))
        utc_time = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        return utc_time.astimezone(local_tz)
    
    def delete_project_with_files(self, project_id: str) -> bool:
        """
        删除项目及其所有相关数据
        
        Args:
            project_id: 项目ID
            
        Returns:
            是否删除成功
        """
        try:
            # 获取项目信息
            project = self.get(project_id)
            if not project:
                logger.warning(f"项目 {project_id} 不存在")
                return False
            
            logger.info(f"开始删除项目 {project_id}: {project.name}")
            # Studio 没有取消接口：删除是界面上唯一的中止。先取消再删库，否则渲染还会把文件写回（RC156 #12）。
            from backend.core.project_cancellation import cancel as cancel_project
            cancel_project(project_id)

            # 检查是否有正在运行的任务（只对非完成状态的项目进行检查）
            if project.status not in ["completed", "failed"]:
                running_tasks = self.db.query(Task).filter(
                    Task.project_id == project_id,
                    Task.status == TaskStatus.RUNNING
                ).count()
                
                if running_tasks > 0:
                    from backend.core.project_cancellation import restore as restore_project
                    restore_project(project_id)
                    logger.warning(f"项目 {project_id} 有 {running_tasks} 个正在运行的任务，无法删除")
                    return False
            else:
                # 对于已完成或失败的项目，记录任务状态但不阻止删除
                running_tasks = self.db.query(Task).filter(
                    Task.project_id == project_id,
                    Task.status == TaskStatus.RUNNING
                ).count()
                
                if running_tasks > 0:
                    logger.info(f"项目 {project_id} 已完成，但仍有 {running_tasks} 个标记为运行中的任务，将一并删除")
            
            # 开始事务（如果还没有开始的话）
            if not self.db.in_transaction():
                self.db.begin()
            
            try:
                # 先获取 Studio 项目锁再执行数据库 DELETE，避免等锁期间长时间持有 SQLite 写锁
                from backend.services.studio import store
                with store.project_lock(project_id):
                    # 1. 删除相关任务
                    task_count = self.db.query(Task).filter(Task.project_id == project_id).count()
                    if task_count > 0:
                        self.db.query(Task).filter(Task.project_id == project_id).delete()
                        logger.info(f"删除项目 {project_id} 的 {task_count} 个任务")

                    # 2. 删除相关切片
                    clip_count = self.db.query(Clip).filter(Clip.project_id == project_id).count()
                    if clip_count > 0:
                        self.db.query(Clip).filter(Clip.project_id == project_id).delete()
                        logger.info(f"删除项目 {project_id} 的 {clip_count} 个切片")

                    # 3. 删除相关合集
                    collection_count = self.db.query(Collection).filter(Collection.project_id == project_id).count()
                    if collection_count > 0:
                        self.db.query(Collection).filter(Collection.project_id == project_id).delete()
                        logger.info(f"删除项目 {project_id} 的 {collection_count} 个合集")

                    # Erase cached transcripts/model replies together with the project.
                    from backend.services.obs.billing import is_obs
                    if is_obs(project_id) or (project.processing_config or {}).get('import_source') == 'obs':
                        from backend.services.obs.models import ObsCall, ObsCapture, ObsReplayFile
                        capture_ids = self.db.query(ObsCapture.id).filter_by(project_id=project_id)
                        self.db.query(ObsReplayFile).filter(ObsReplayFile.capture_id.in_(capture_ids)).delete(synchronize_session=False)
                        self.db.query(ObsCall).filter_by(project_id=project_id).delete()
                        self.db.query(ObsCapture).filter_by(project_id=project_id).update({'path': '', 'status': 'deleted'})

                    # 4. 删除项目记录
                    self.db.query(Project).filter(Project.id == project_id).delete()
                    logger.info(f"删除项目 {project_id} 记录")

                    # 5. 提交事务
                    self.db.commit()

                    # 6. 删除项目文件（持有项目锁）
                    self._delete_project_files(project_id, lock_held=True)

                # 7. 清理进度数据
                self._cleanup_project_progress(project_id)

                logger.info(f"项目 {project_id} 删除成功")
                return True

            except Exception as e:
                self.db.rollback()
                from backend.core.project_cancellation import restore as restore_project
                restore_project(project_id)
                logger.error(f"删除项目 {project_id} 数据库操作失败: {str(e)}")
                return False

        except Exception as e:
            from backend.core.project_cancellation import restore as restore_project
            restore_project(project_id)
            logger.error(f"删除项目 {project_id} 时发生错误: {str(e)}")
            return False

    def _delete_project_files(self, project_id: str, *, lock_held: bool = False):
        """
        删除项目相关的文件

        Args:
            project_id: 项目ID
            lock_held: 调用方是否已持有 store.project_lock(project_id)
        """
        try:
            # get_project_directory() would recreate the folder; remove_files never creates it.
            from backend.core.project_cancellation import remove_files
            if lock_held:
                removed = remove_files(project_id)
            else:
                from backend.services.studio import store
                with store.project_lock(project_id):
                    removed = remove_files(project_id)
            if removed:
                logger.info(f"删除项目目录: {project_id}")
            else:
                logger.info(f"项目目录不存在或暂时无法清空: {project_id}")
            
            # 删除全局输出目录中的相关文件（如果存在）
            # 注意：现在主要使用项目内目录，但保留对全局目录的清理以防遗留文件
            from ..core.path_utils import get_data_directory
            data_dir = get_data_directory()
            global_clips_dir = data_dir / "output" / "clips"
            global_collections_dir = data_dir / "output" / "collections"
            
            # 删除全局输出目录中属于该项目的切片文件
            if global_clips_dir.exists():
                for clip_file in global_clips_dir.glob(f"*_{project_id}*"):
                    try:
                        clip_file.unlink()
                        logger.info(f"删除全局切片文件: {clip_file}")
                    except Exception as e:
                        logger.warning(f"删除全局切片文件失败 {clip_file}: {e}")
            
            # 删除全局输出目录中属于该项目的合集文件
            if global_collections_dir.exists():
                for collection_file in global_collections_dir.glob(f"*_{project_id}*"):
                    try:
                        collection_file.unlink()
                        logger.info(f"删除全局合集文件: {collection_file}")
                    except Exception as e:
                        logger.warning(f"删除全局合集文件失败 {collection_file}: {e}")
            
        except Exception as e:
            logger.error(f"删除项目文件时发生错误: {str(e)}")
            # 不抛出异常，让数据库删除继续进行
    
    def _cleanup_project_progress(self, project_id: str):
        """
        清理项目相关的进度数据
        
        Args:
            project_id: 项目ID
        """
        try:
            try:
                from ..services.simple_progress import clear_progress
                clear_progress(project_id)
                logger.info(f"清理项目 {project_id} 的Redis进度数据")
            except Exception as e:
                logger.warning(f"清理Redis进度数据失败: {e}")
            
        except Exception as e:
            logger.error(f"清理项目进度数据失败: {str(e)}")

