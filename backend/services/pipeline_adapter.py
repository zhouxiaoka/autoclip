"""Pipeline adapter for legacy 6-step orchestration."""

from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..core.shared_config import config_manager, get_prompt_files
from ..models.project import Project
from ..models.task import Task
from ..pipeline.step1_outline import run_step1_outline
from ..pipeline.step2_timeline import run_step2_timeline
from ..pipeline.step3_scoring import run_step3_scoring
from ..pipeline.step4_title import run_step4_title
from ..pipeline.step5_clustering import run_step5_clustering
from ..pipeline.step6_video import run_step6_video

logger = logging.getLogger(__name__)

_STEP_OUTPUTS = {
    "step1_outline": "step1_outline.json",
    "step2_timeline": "step2_timeline.json",
    "step3_scoring": "step3_high_score_clips.json",
    "step4_title": "step4_titles.json",
    "step5_clustering": "step5_collections.json",
    "step6_video": "step6_video_output.json",
}


class PipelinePathManager:
    """Project directory helper used by legacy pipeline tests and callers."""

    def __init__(self, project_dir: Path):
        self.project_dir = Path(project_dir)
        self.raw_dir = self.project_dir / "raw"
        self.metadata_dir = self.project_dir / "metadata"
        self.output_dir = self.project_dir / "output"
        self.clips_dir = self.output_dir / "clips"
        self.collections_dir = self.output_dir / "collections"

    def ensure_directories(self) -> None:
        for d in (
            self.raw_dir,
            self.metadata_dir,
            self.output_dir,
            self.clips_dir,
            self.collections_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def get_srt_path(self) -> Path:
        input_srt = self.raw_dir / "input.srt"
        if input_srt.exists():
            return input_srt
        srt_files = sorted(self.raw_dir.glob("*.srt"))
        return srt_files[0] if srt_files else input_srt

    def get_video_path(self) -> Path:
        return self.raw_dir / "input.mp4"

    def get_step_output_path(self, step_name: str) -> Path:
        return self.metadata_dir / _STEP_OUTPUTS.get(step_name, f"{step_name}.json")


class PipelineAdapter:
    """Legacy 6-step pipeline adapter."""

    def __init__(
        self,
        project_id: str,
        task_id: Optional[str] = None,
        db: Optional[Session] = None,
        progress_callback: Optional[Callable] = None,
    ):
        self.project_id = project_id
        self.task_id = task_id or "compat_task"
        self._owns_db = db is None
        self.db = db if db is not None else SessionLocal()
        self.progress_callback = progress_callback
        self.compat_mode = task_id is None or db is None
        self.config = config_manager.get_processing_config()
        self.path_config = config_manager.get_path_config()
        self.data_dir = getattr(self.path_config, "data_dir", Path("data"))
        if self.compat_mode and Path(project_id).exists():
            self.path_manager = PipelinePathManager(Path(project_id))
            self.project_paths = {
                "project_base": self.path_manager.project_dir,
                "input_dir": self.path_manager.raw_dir,
                "metadata_dir": self.path_manager.metadata_dir,
                "output_dir": self.path_manager.output_dir,
                "clips_dir": self.path_manager.clips_dir,
                "collections_dir": self.path_manager.collections_dir,
            }
        else:
            self.project_paths = config_manager.get_project_paths(project_id)
            self.path_manager = PipelinePathManager(self.project_paths["project_base"])
            config_manager.ensure_project_directories(project_id)
        self.path_manager.ensure_directories()
        self.step_results: Dict[str, Any] = {}

    def close(self) -> None:
        if not self._owns_db:
            return
        db, self._owns_db = self.db, False
        if db is not None:
            try:
                db.close()
            except Exception:
                logger.warning("Failed closing pipeline DB session", exc_info=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _video_category(self) -> str:
        category = "default"
        try:
            project = (
                self.db.query(Project).filter(Project.id == self.project_id).first()
            )
            if project and project.project_metadata:
                category = (
                    project.project_metadata.get("video_category", "default")
                    or "default"
                )
        except Exception:
            logger.warning(
                "Failed reading project category: %s", self.project_id, exc_info=True
            )
        if self._owns_db and self.db is not None:
            try:
                self.db.rollback()
            except Exception:
                pass
        return category

    def validate_pipeline_prerequisites(self) -> List[str]:
        errors: List[str] = []
        if not config_manager.get_api_config().api_key and not os.getenv(
            "DASHSCOPE_API_KEY"
        ):
            errors.append("缺少API密钥配置")
        if not self.project_paths["project_base"].exists():
            errors.append(f"项目目录不存在: {self.project_paths['project_base']}")
        input_video = self.project_paths["input_dir"] / "input.mp4"
        input_srt = (
            self.path_manager.get_srt_path()
            if self.compat_mode
            else self.project_paths["input_dir"] / "input.srt"
        )
        if not self.compat_mode and not input_video.exists():
            errors.append(f"视频文件不存在: {input_video}")
        if not input_srt.exists():
            errors.append(f"SRT文件不存在: {input_srt}")
        if not self.compat_mode:
            for path in get_prompt_files().values():
                if not path.exists():
                    errors.append(f"提示词文件不存在: {path}")
        return errors

    def get_step_output_path(self, step_name: str) -> Path:
        return self.path_manager.get_step_output_path(step_name)

    def prepare_step_environment(self, step_name: str) -> Path:
        self.path_manager.ensure_directories()
        return self.get_step_output_path(step_name)

    def cleanup_intermediate_files(self, step_name: str) -> None:
        self.get_step_output_path(step_name).unlink(missing_ok=True)

    def get_step_result(self, step_name: str) -> Any:
        output_path = self.get_step_output_path(step_name)
        return (
            json.loads(output_path.read_text(encoding="utf-8"))
            if output_path.exists()
            else None
        )

    def adapt_step1_outline(
        self, srt_path: Optional[Path] = None, **kwargs
    ) -> Dict[str, Any]:
        srt_path = Path(srt_path or self.path_manager.get_srt_path())
        if not srt_path.exists():
            raise FileNotFoundError(f"SRT文件不存在: {srt_path}")
        return {
            "srt_path": srt_path,
            "metadata_dir": self.path_manager.metadata_dir,
            "output_path": self.get_step_output_path("step1_outline"),
        }

    def adapt_step2_timeline(self, **kwargs) -> Dict[str, Any]:
        return {
            "outline_path": self.get_step_output_path("step1_outline"),
            "metadata_dir": self.path_manager.metadata_dir,
            "output_path": self.get_step_output_path("step2_timeline"),
        }

    def adapt_step3_scoring(self, **kwargs) -> Dict[str, Any]:
        return {
            "timeline_path": self.get_step_output_path("step2_timeline"),
            "metadata_dir": self.path_manager.metadata_dir,
            "output_path": self.get_step_output_path("step3_scoring"),
        }

    def adapt_step4_title(self, **kwargs) -> Dict[str, Any]:
        return {
            "high_score_clips_path": self.get_step_output_path("step3_scoring"),
            "metadata_dir": self.path_manager.metadata_dir,
            "output_path": self.get_step_output_path("step4_title"),
        }

    def adapt_step5_clustering(self, **kwargs) -> Dict[str, Any]:
        return {
            "clips_with_titles_path": self.get_step_output_path("step4_title"),
            "metadata_dir": self.path_manager.metadata_dir,
            "output_path": self.get_step_output_path("step5_clustering"),
        }

    def adapt_step6_video(self, **kwargs) -> Dict[str, Any]:
        return {
            "clips_with_titles_path": self.get_step_output_path("step4_title"),
            "collections_path": self.get_step_output_path("step5_clustering"),
            "input_video": self.path_manager.get_video_path(),
            "output_dir": self.path_manager.output_dir,
            "clips_dir": str(self.path_manager.clips_dir),
            "collections_dir": str(self.path_manager.collections_dir),
            "metadata_dir": str(self.path_manager.metadata_dir),
        }

    def adapt_step(self, step_name: str, **kwargs) -> Dict[str, Any]:
        fn = getattr(self, f"adapt_{step_name}", None)
        if fn is None or step_name not in _STEP_OUTPUTS:
            raise ValueError(f"未知步骤: {step_name}")
        return fn(**kwargs)

    def execute_step(self, step_name: str, **kwargs) -> Dict[str, Any]:
        return {"status": "completed", "params": self.adapt_step(step_name, **kwargs)}

    async def _run_single_step(
        self,
        step_name: str,
        runner: Callable,
        params: Dict[str, Any],
        required: List[tuple[Path, str]],
    ) -> Dict[str, Any]:
        for path, label in required:
            if not path.exists():
                return {"status": "failed", "message": f"{label}文件不存在"}
        try:
            result = runner(**params)
            out = {"status": "success", "result": result}
            if "output_path" in params:
                out["output_path"] = str(params["output_path"])
            return out
        except Exception as exc:
            logger.error("%s failed: %s", step_name, exc)
            return {"status": "failed", "message": str(exc)}

    async def process_project(
        self, input_video_path: str, input_srt_path: str
    ) -> Dict[str, Any]:
        del input_video_path, input_srt_path
        try:
            errors = self.validate_pipeline_prerequisites()
            if errors:
                return {"status": "failed", "message": "; ".join(errors)}
            meta = self.project_paths["metadata_dir"]
            prompts = get_prompt_files(self._video_category())
            p1, p2, p3, p4, p5 = (
                meta / "step1_outlines.json",
                meta / "step2_timeline.json",
                meta / "step3_scoring.json",
                meta / "step4_titles.json",
                meta / "step5_collections.json",
            )
            vid = self.project_paths["input_dir"] / "input.mp4"
            steps = [
                (
                    "step1_outline",
                    "大纲提取",
                    run_step1_outline,
                    {
                        "srt_path": self.project_paths["input_dir"] / "input.srt",
                        "metadata_dir": meta,
                        "output_path": p1,
                        "prompt_files": prompts,
                    },
                    [],
                ),
                (
                    "step2_timeline",
                    "时间线提取",
                    run_step2_timeline,
                    {
                        "outline_path": p1,
                        "metadata_dir": meta,
                        "output_path": p2,
                        "prompt_files": prompts,
                    },
                    [(p1, "步骤1结果")],
                ),
                (
                    "step3_scoring",
                    "内容评分",
                    run_step3_scoring,
                    {
                        "timeline_path": p2,
                        "metadata_dir": meta,
                        "output_path": p3,
                        "prompt_files": prompts,
                    },
                    [(p2, "步骤2结果")],
                ),
                (
                    "step4_title",
                    "标题生成",
                    run_step4_title,
                    {
                        "high_score_clips_path": p3,
                        "metadata_dir": meta,
                        "output_path": p4,
                        "prompt_files": prompts,
                    },
                    [(p3, "步骤3结果")],
                ),
                (
                    "step5_clustering",
                    "主题聚类",
                    run_step5_clustering,
                    {
                        "clips_with_titles_path": p4,
                        "output_path": p5,
                        "metadata_dir": meta,
                        "prompt_files": prompts,
                    },
                    [(p4, "步骤4结果")],
                ),
                (
                    "step6_video",
                    "视频生成",
                    run_step6_video,
                    {
                        "clips_with_titles_path": p4,
                        "collections_path": p5,
                        "input_video": vid,
                        "output_dir": self.project_paths["output_dir"],
                        "clips_dir": str(self.project_paths["clips_dir"]),
                        "collections_dir": str(self.project_paths["collections_dir"]),
                        "metadata_dir": meta,
                    },
                    [(p4, "步骤4结果"), (p5, "步骤5结果"), (vid, "输入视频")],
                ),
            ]
            for i, (step_name, desc, fn, params, reqs) in enumerate(steps):
                await self._update_progress(
                    int((i / len(steps)) * 100), f"开始执行: {desc}"
                )
                res = await self._run_single_step(step_name, fn, params, reqs)
                if res.get("status") == "failed":
                    return {
                        "status": "failed",
                        "message": f"{desc}失败: {res.get('message', '步骤执行失败')}",
                    }
                self.step_results[step_name] = res
                await self._update_progress(
                    int(((i + 1) / len(steps)) * 100), f"完成: {desc}"
                )
            await self._update_progress(100, "处理完成")
            await self._save_results_to_database()
            return {
                "status": "success",
                "message": "项目处理完成",
                "project_id": self.project_id,
                "results": self.step_results,
            }
        except Exception as exc:
            logger.error("项目处理失败: %s", exc)
            return {"status": "failed", "message": f"项目处理失败: {exc}"}
        finally:
            self.close()

    def process_project_sync(
        self,
        input_video_path: str,
        input_srt_path: str,
        platform_min_sec: Optional[float] = None,
        platform_min_label: str = "",
    ) -> Dict[str, Any]:
        del platform_min_sec, platform_min_label
        try:
            loop = asyncio.get_event_loop()
            if loop.is_closed():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            self.process_project(input_video_path, input_srt_path)
        )

    async def _update_progress(self, progress: int, message: str) -> None:
        try:
            task = self.db.query(Task).filter(Task.id == self.task_id).first()
            if task:
                task.progress, task.current_step, task.updated_at = (
                    progress,
                    message,
                    datetime.utcnow(),
                )
                self.db.commit()
            if self.progress_callback:
                if inspect.iscoroutinefunction(self.progress_callback):
                    await self.progress_callback(self.project_id, progress, message)
                else:
                    self.progress_callback(self.project_id, progress, message)
        except Exception as exc:
            logger.error("更新进度失败: %s", exc)

    async def _save_results_to_database(self) -> None:
        try:
            from .data_sync_service import DataSyncService

            sync_result = DataSyncService(self.db).sync_project_from_filesystem(
                self.project_id,
                self.project_paths["project_base"],
                metadata_dir=self.project_paths.get("metadata_dir"),
            )
            if not sync_result.get("success"):
                logger.error(
                    "同步结果到数据库失败: %s", sync_result.get("error", "unknown")
                )
                return
            project = (
                self.db.query(Project).filter(Project.id == self.project_id).first()
            )
            if project:
                project.status = "completed"
                self.db.commit()
        except Exception as exc:
            logger.error("保存结果到数据库失败: %s", exc)
