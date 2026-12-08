"""Per-project YAML configuration manager."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import logging
import os
from pathlib import Path
from typing import Any, Dict
import yaml

from ..core.path_utils import get_projects_directory

logger = logging.getLogger(__name__)


class ProcessingStep(str, Enum):
    STEP1_OUTLINE = "step1_outline"
    STEP2_TIMELINE = "step2_timeline"
    STEP3_SCORING = "step3_scoring"
    STEP4_TITLE = "step4_title"
    STEP5_CLUSTERING = "step5_clustering"
    STEP6_VIDEO = "step6_video"


@dataclass
class LLMConfig:
    api_key: str
    model_name: str = "qwen-plus"
    max_retries: int = 3
    timeout_seconds: int = 30


@dataclass
class ProcessingParams:
    chunk_size: int = 5000
    min_score_threshold: float = 0.7
    max_clips_per_collection: int = 5
    min_topic_duration_minutes: int = 2
    max_topic_duration_minutes: int = 12
    target_topic_duration_minutes: int = 5
    min_topics_per_chunk: int = 3
    max_topics_per_chunk: int = 8


def resolve_project_directory(project_id: str) -> Path:
    candidate = Path(project_id)
    project_dir = (
        candidate
        if candidate.is_absolute()
        else (get_projects_directory() / project_id)
    )
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


class ProjectConfigManager:
    """Manage per-project config.yaml, prompt bindings, and validation."""

    def __init__(self, project_id: str):
        self.project_id = project_id
        self.project_dir = resolve_project_directory(project_id)
        self.config_path = self.project_dir / "config.yaml"
        self.prompt_dir = Path(__file__).parent.parent / "prompt"
        self.config = self._load_config()

    def _load_config(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            return {}
        try:
            loaded = yaml.safe_load(self.config_path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError) as exc:
            logger.error("Failed loading project config %s: %s", self.config_path, exc)
            return {}
        if loaded is None:
            return {}
        if not isinstance(loaded, dict):
            raise ValueError(
                f"Invalid YAML structure in {self.config_path}: expected mapping"
            )
        return loaded

    def _save_config(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            yaml.dump(self.config, default_flow_style=False, allow_unicode=True),
            encoding="utf-8",
        )

    def get_prompt_files(
        self, project_type: str = "default", language: str = "zh"
    ) -> Dict[str, Path]:
        prompts = {
            "outline": self.prompt_dir / "大纲.txt",
            "timeline": self.prompt_dir / "时间点.txt",
            "recommendation": self.prompt_dir / "推荐理由.txt",
            "title": self.prompt_dir / "标题生成.txt",
            "clustering": self.prompt_dir / "主题聚类.txt",
        }
        for key, custom_path in (
            (self.config.get("prompts", {}) or {}).get("custom_paths", {}).items()
        ):
            if key in prompts and Path(custom_path).exists():
                prompts[key] = Path(custom_path)
        for sub_dir in [self.prompt_dir / project_type] + (
            [self.prompt_dir / "languages" / language] if language != "zh" else []
        ):
            if sub_dir.exists():
                for key in prompts:
                    cand = sub_dir / f"{key}.txt"
                    if cand.exists():
                        prompts[key] = cand
        return prompts

    def get_llm_config(self) -> LLMConfig:
        llm = self.config.get("llm", {}) or {}
        api_key = llm.get("api_key") or os.getenv("DASHSCOPE_API_KEY", "")
        if not api_key:
            raise ValueError("DASHSCOPE_API_KEY 未在项目配置或环境变量中设置")
        return LLMConfig(
            api_key=api_key,
            model_name=llm.get("model_name", "qwen-plus"),
            max_retries=llm.get("max_retries", 3),
            timeout_seconds=llm.get("timeout_seconds", 30),
        )

    def get_processing_params(self) -> ProcessingParams:
        raw = self.config.get("processing_params", {}) or {}
        valid = {
            k: v for k, v in raw.items() if k in ProcessingParams.__dataclass_fields__
        }
        return ProcessingParams(**valid)

    def update_processing_params(self, **kwargs) -> None:
        self.config.setdefault("processing_params", {}).update(kwargs)
        self._save_config()

    def update_llm_config(self, **kwargs) -> None:
        self.config.setdefault("llm", {}).update(kwargs)
        self._save_config()

    def update_step_config(self, step_name: str, **kwargs) -> None:
        self.config.setdefault("steps", {}).setdefault(step_name, {}).update(kwargs)
        self._save_config()

    def get_project_paths(self) -> Dict[str, Path]:
        return {
            "project_dir": self.project_dir,
            "metadata_dir": self.project_dir / "metadata",
            "raw_dir": self.project_dir / "raw",
            "outputs_dir": self.project_dir / "outputs",
            "logs_dir": self.project_dir / "logs",
        }

    def ensure_project_directories(self) -> None:
        for path in self.get_project_paths().values():
            path.mkdir(parents=True, exist_ok=True)

    def export_config(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "llm_config": asdict(self.get_llm_config()),
            "processing_params": asdict(self.get_processing_params()),
            "project_paths": self.get_project_paths(),
            "prompt_files": self.get_prompt_files(),
        }

    def get_project_config(self) -> Dict[str, Any]:
        try:
            from ..core.database import SessionLocal
            from ..models.project import Project

            db = SessionLocal()
            try:
                project = (
                    db.query(Project).filter(Project.id == self.project_id).first()
                )
                if project and project.processing_config:
                    return project.processing_config
            finally:
                db.close()
        except Exception:
            pass
        return self.config

    def validate_config(self) -> Dict[str, Any]:
        res: Dict[str, Any] = {
            "valid": True,
            "errors": [],
            "warnings": [],
            "missing_files": [],
        }
        try:
            self.get_llm_config()
        except ValueError as exc:
            res["errors"].append(f"LLM配置错误: {exc}")
        for key, path in self.get_prompt_files().items():
            if not path.exists():
                res["warnings"].append(f"Prompt文件不存在: {key} -> {path}")
                res["missing_files"].append(str(path))
        for key, path in self.get_project_paths().items():
            if not path.exists():
                res["warnings"].append(f"项目目录不存在: {key} -> {path}")
        try:
            params = self.get_processing_params()
            if params.chunk_size <= 0:
                res["errors"].append("chunk_size必须大于0")
            if not (0 <= params.min_score_threshold <= 1):
                res["errors"].append("min_score_threshold必须在0-1之间")
        except Exception as exc:
            res["errors"].append(f"处理参数错误: {exc}")
        res["valid"] = not res["errors"]
        return res
