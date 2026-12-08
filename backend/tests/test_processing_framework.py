"""Consolidated processing framework and error scenario tests."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend.services.concurrency_manager import concurrency_manager
from backend.services.config_manager import ProcessingStep, ProjectConfigManager
from backend.services.exceptions import (
    ConfigurationError,
    FileOperationError,
    ProcessingError,
    ServiceError,
)
from backend.services.pipeline_adapter import PipelineAdapter
from backend.services.processing_context import ProcessingContext
from backend.services.processing_orchestrator import ProcessingOrchestrator
from backend.services.processing_service import ProcessingService

SAMPLE_SRT = (
    "1\n00:00:01,000 --> 00:00:05,000\n这是第一段字幕\n\n"
    "2\n00:00:05,000 --> 00:00:10,000\n这是第二段字幕\n"
)


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    path = tmp_path / "test_project"
    path.mkdir()
    return path


@pytest.fixture
def srt_file(tmp_path: Path) -> Path:
    path = tmp_path / "test.srt"
    path.write_text(SAMPLE_SRT, encoding="utf-8")
    return path


class TestProjectConfigManager:
    def test_lifecycle_updates_and_export(
        self, project_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DASHSCOPE_API_KEY", "test_api_key")
        mgr = ProjectConfigManager(str(project_dir))
        assert mgr.project_id is not None
        assert mgr.config_path.parent.exists()
        assert isinstance(mgr.config, dict)

        params = {"max_clips": 50, "min_duration": 10.0, "max_duration": 300.0}
        mgr.update_processing_params(**params)
        for key, value in params.items():
            assert mgr.config["processing_params"][key] == value

        mgr.update_llm_config(
            api_key="test_key", model_name="gpt-4", max_retries=3, timeout_seconds=30
        )
        assert "llm" in mgr.config
        assert isinstance(mgr.export_config(), dict)
        assert isinstance(mgr.validate_config(), dict)

    def test_missing_api_key_raises(
        self, project_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
        mgr = ProjectConfigManager(str(project_dir))
        with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
            mgr.get_llm_config()

    def test_invalid_params_missing_prompts_and_corrupted_yaml(
        self, project_dir: Path
    ) -> None:
        (project_dir / "config.yaml").write_text(
            "invalid: yaml: content: [", encoding="utf-8"
        )
        mgr = ProjectConfigManager(str(project_dir))
        assert isinstance(mgr.config, dict)

        mgr.update_processing_params(chunk_size=-1)
        result = mgr.validate_config()
        assert result["valid"] is False
        assert any("chunk_size" in err for err in result["errors"])

        with patch("pathlib.Path.exists", return_value=False):
            assert isinstance(mgr.get_prompt_files(), dict)


class TestPipelineAdapter:
    @pytest.mark.parametrize(
        ("write_srt", "srt_text", "expect_ok"),
        [
            (True, SAMPLE_SRT, True),
            (True, "这不是有效的SRT格式", True),
            (False, "", False),
        ],
    )
    def test_validate_prerequisites(
        self,
        project_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        write_srt: bool,
        srt_text: str,
        expect_ok: bool,
    ) -> None:
        monkeypatch.setenv("DASHSCOPE_API_KEY", "test_api_key")
        adapter = PipelineAdapter(str(project_dir))
        assert adapter.project_id is not None
        adapter.path_manager.ensure_directories()
        if write_srt:
            target = adapter.path_manager.get_srt_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(srt_text, encoding="utf-8")

        errors = adapter.validate_pipeline_prerequisites()
        if expect_ok:
            assert errors == []
        else:
            assert any("SRT文件" in err for err in errors)

    def test_adapt_step_valid_invalid_and_missing_file(
        self, project_dir: Path, srt_file: Path
    ) -> None:
        adapter = PipelineAdapter(str(project_dir))
        adapted = adapter.adapt_step("step1_outline", srt_path=srt_file)
        assert isinstance(adapted, dict) and (
            "srt_path" in adapted or "input_srt" in adapted
        )

        with pytest.raises(ValueError):
            adapter.adapt_step("invalid_step", srt_path=srt_file)
        with pytest.raises(FileNotFoundError):
            adapter.adapt_step("step1_outline", srt_path=Path("nonexistent.srt"))


class TestOrchestratorAndService:
    def test_orchestrator_status_and_step_execution(
        self, project_dir: Path, srt_file: Path
    ) -> None:
        orch = ProcessingOrchestrator(str(project_dir), "test_task", Mock())
        assert orch.project_id is not None and orch.task_id == "test_task"
        status = orch.get_pipeline_status()
        assert {"project_id", "task_id", "pipeline_status"} <= set(status)

        with patch(
            "backend.services.processing_orchestrator.PipelineAdapter"
        ) as mock_cls:
            mock_cls.return_value.execute_step.return_value = {"status": "completed"}
            assert (
                orch.execute_step(ProcessingStep.STEP1_OUTLINE, srt_path=srt_file)[
                    "status"
                ]
                == "completed"
            )

        with patch.object(orch, "step_functions") as mock_steps:
            mock_steps.__getitem__.return_value = Mock(
                side_effect=RuntimeError("执行失败")
            )
            with pytest.raises(RuntimeError, match="执行失败"):
                orch.execute_step(ProcessingStep.STEP1_OUTLINE, srt_path=srt_file)

    def test_processing_service_operations(self, srt_file: Path) -> None:
        service = ProcessingService(Mock())
        repo = Mock()
        repo.create.return_value = Mock(id="test_task_001")
        service.task_repo = repo
        assert service.db is not None and service.task_repo is not None

        with patch(
            "backend.services.processing_service.ProcessingOrchestrator"
        ) as mock_cls:
            inst = mock_cls.return_value
            inst.execute_pipeline.return_value = {"success": True}
            res = service.start_processing("test_project", srt_file)
            assert res["success"] is True and "task_id" in res

            inst.execute_step.return_value = {"success": True}
            step_res = service.execute_single_step(
                "test_project", ProcessingStep.STEP1_OUTLINE, srt_file
            )
            assert step_res["success"] is True and "step" in step_res

            inst.get_pipeline_status.return_value = {
                "pipeline_status": {"step1_outline": {"completed": True}}
            }
            assert "pipeline_status" in service.get_processing_status(
                "test_project", "test_task"
            )

            inst.execute_pipeline.side_effect = ServiceError("处理失败")
            with pytest.raises(ServiceError):
                service.start_processing("test_project", srt_file)


class TestContextLocksAndExceptions:
    @pytest.mark.parametrize(
        ("proj_id", "task_id", "match"),
        [
            ("", "test_task", "project_id不能为空"),
            ("test_project", "", "task_id不能为空"),
        ],
    )
    def test_context_rejects_empty_identifiers(
        self, proj_id: str, task_id: str, match: str
    ) -> None:
        with pytest.raises(ValueError, match=match):
            ProcessingContext(proj_id, task_id, Mock())

    def test_context_lifecycle_srt_summary_and_clone(self, srt_file: Path) -> None:
        ctx = ProcessingContext("test_project", "test_task", Mock())
        assert (
            not ctx.is_initialized
            and not ctx.is_completed
            and not ctx.is_valid_for_execution()
        )

        with pytest.raises(FileNotFoundError):
            ctx.set_srt_path(Path("nonexistent.srt"))
        ctx.set_srt_path(srt_file)
        ctx.set_debug_mode(True)
        ctx.mark_initialized()
        assert ctx.is_valid_for_execution() is True

        summary = ctx.get_context_summary()
        assert {"project_id", "task_id", "debug_mode", "is_initialized"} <= set(summary)

        cloned = ctx.clone()
        assert (
            cloned.project_id,
            cloned.task_id,
            cloned.srt_path,
            cloned.debug_mode,
            cloned.is_initialized,
        ) == (
            ctx.project_id,
            ctx.task_id,
            ctx.srt_path,
            ctx.debug_mode,
            ctx.is_initialized,
        )

        ctx.set_error("测试错误")
        assert ctx.error_message == "测试错误" and not ctx.is_valid_for_execution()
        ctx.mark_completed()
        assert ctx.is_completed and not ctx.is_valid_for_execution()

    def test_concurrency_lock_contention_and_release(self) -> None:
        res_id = "test_resource_framework"
        assert concurrency_manager.release_lock(res_id, "missing_task") is False
        assert (
            concurrency_manager.acquire_lock(res_id, "task_001", timeout_seconds=1)
            is True
        )
        assert concurrency_manager.is_locked(res_id) is True
        assert concurrency_manager.acquire_lock(res_id, "task_002") is False
        assert concurrency_manager.release_lock(res_id, "task_001") is True

    def test_readonly_file_permission_error(self, tmp_path: Path) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return
        ro = tmp_path / "readonly.srt"
        ro.write_text("测试内容", encoding="utf-8")
        ro.chmod(0o444)
        try:
            with pytest.raises(PermissionError):
                ro.write_text("新内容", encoding="utf-8")
        finally:
            ro.chmod(0o666)

    @pytest.mark.parametrize(
        ("err", "expected_code", "detail_key", "detail_val"),
        [
            (
                ConfigurationError("配置无效", details={"field": "api_key"}),
                "CONFIG_INVALID",
                "field",
                "api_key",
            ),
            (
                FileOperationError("文件不存在", file_path="/invalid/path"),
                "FILE_NOT_FOUND",
                "file_path",
                "/invalid/path",
            ),
            (
                ProcessingError("步骤执行失败", step_name="step1_outline"),
                "PROCESSING_FAILED",
                "step_name",
                "step1_outline",
            ),
        ],
    )
    def test_domain_exceptions_and_serialization(
        self,
        err: ServiceError,
        expected_code: str,
        detail_key: str,
        detail_val: str,
    ) -> None:
        assert err.error_code.value == expected_code
        assert err.details[detail_key] == detail_val
        with pytest.raises(type(err)):
            raise err

        cause = ValueError("原始错误")
        wrapped = ServiceError(
            "服务错误", details={"key": "value", "number": 123}, cause=cause
        )
        assert wrapped.cause is cause and wrapped.cause.args[0] == "原始错误"
        payload = wrapped.to_dict()
        assert {"error_code", "message", "details"} <= set(payload)
        assert payload["details"] == {"key": "value", "number": 123}


def test_integration_basic_flow(
    project_dir: Path, srt_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test_api_key")
    assert isinstance(ProjectConfigManager(str(project_dir)).config, dict)
    raw_dir = project_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(srt_file, raw_dir / "transcript.srt")
    assert PipelineAdapter(str(project_dir)).validate_pipeline_prerequisites() == []
