"""Regression test for PYTHON-FASTAPI-BA: ConfirmPlan extra fields crashing Preferences.model_validate."""
from __future__ import annotations

from unittest import mock

from backend.services.studio import jobs as _studio_jobs  # noqa: F401 - initializes jobs_parts facade
from backend.services.studio.jobs_parts import pipeline
from backend.services.studio.models import ConfirmPlan, Preferences


class _DummyStore:
    INSTANCE = "test-inst"

    class ConflictError(RuntimeError):
        pass

    class LockTimeout(RuntimeError):
        pass

    def __init__(self, state: dict):
        import threading

        self.lock = threading.RLock()
        self.state = state

    def recover(self, project_id: str) -> dict:
        return self.state

    def read(self, project_id: str) -> dict:
        return self.state

    def write(self, project_id: str, state: dict) -> None:
        self.state = state

    def change(self, project_id: str, fn) -> None:
        fn(self.state)

    def now(self) -> str:
        return "2026-12-10T10:00:00Z"


def test_confirm_project_excludes_target_languages_and_ui_locale_from_preferences() -> None:
    """ConfirmPlan with target_languages & ui_locale must not poison Preferences (PYTHON-FASTAPI-BA)."""
    state = {
        "analysis": {"status": "awaiting_confirmation"},
        "plan": {
            "id": "plan-ba-1",
            "recommended_analysis": "subtitle",
            "aspect": "original",
            "preferences": {
                "goal": "content",
                "language": "source",
                "subtitle_mode": "single",
                "aspect": "original",
                "duration": 60,
            },
            "overrides": {},
        },
    }
    store = _DummyStore(state)
    dispatched: dict = {}

    fake_facade = mock.MagicMock()
    fake_facade.store = store
    fake_facade._check_production_route = mock.MagicMock()

    def _fake_dispatch(project_id, st, prev):
        dispatched["plan"] = st["plan"]
        return {"ok": True}

    fake_facade._dispatch_confirmed_plan.side_effect = _fake_dispatch

    body = ConfirmPlan(
        plan_id="plan-ba-1",
        goals=["content"],
        language="zh",
        target_languages=["zh", "en"],
        ui_locale="zh-CN",
    )

    with (
        mock.patch.object(pipeline, "jobs_facade", return_value=fake_facade),
        mock.patch("backend.services.studio.readiness.ensure_analysis_usable"),
    ):
        pipeline.confirm_project("proj-ba", body)

    plan = dispatched["plan"]
    # Downstream Preferences.model_validate must succeed without ValidationError
    prefs = Preferences.model_validate(plan["goal_preferences"]["content"])
    assert prefs.goal == "content"
    assert prefs.language == "zh"
    assert "target_languages" not in plan["confirmed_preferences"]
    assert "ui_locale" not in plan["confirmed_preferences"]
    # Overrides must retain non-empty target_languages and ui_locale for downstream packaging
    assert plan["overrides"]["target_languages"] == ["zh", "en"]
    assert plan["overrides"]["ui_locale"] == "zh-CN"


def test_produce_selected_sanitizes_legacy_v172_dirty_preferences() -> None:
    """Retrying a legacy v1.7.2 plan with extra keys in confirmed_preferences must not raise ValidationError."""
    dirty_goal_prefs = {
        "goal": "content",
        "language": "zh",
        "subtitle_mode": "single",
        "aspect": "original",
        "duration": 60,
        "target_languages": ["zh", "en"],
        "ui_locale": "zh-CN",
    }
    plan = {
        "id": "plan-legacy-172",
        "selected_goals": ["content"],
        "confirmed_analysis": "subtitle",
        "confirmed_preferences": dict(dirty_goal_prefs),
        "goal_preferences": {"content": dict(dirty_goal_prefs)},
        "overrides": {},
        "source_duration": 30.0,
    }

    sanitized = pipeline._validate_goal_preferences(plan, "content")
    assert isinstance(sanitized, Preferences)
    assert sanitized.goal == "content"
    assert sanitized.language == "zh"
