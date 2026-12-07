"""Regression tests for P0-1 cancelled attribution and P0-2 DownloadError classification."""
from __future__ import annotations

from backend.core import event_catalog, sentry_setup
from backend.core.project_cancellation import JobStopped
from backend.services.studio import attempts, store


def test_store_preserves_cancelled_error_code_and_terminal_event_passes_catalog():
    data = {
        "analysis": {"status": "failed", "error_code": "cancelled", "failure_stage": "production"},
        "generation": {
            "attempt_id": "att-cancel-1",
            "status": "failed",
            "error_code": "cancelled",
            "failure_stage": "production",
            "cancelled": True,
        },
        "attempts": [
            {
                "attempt_id": "att-cancel-1",
                "flow_id": "flow-cancel-1",
                "kind": "generation",
                "state": "open",
                "sequence": 1,
                "trigger": "initial",
                "opened_at": "2026-12-07T00:00:00Z",
            }
        ],
    }
    previous = {"attempts": [{"attempt_id": "att-cancel-1", "state": "open"}]}

    store._ensure_failure_identity(data)
    assert data["analysis"]["error_code"] == "cancelled"
    assert data["generation"]["error_code"] == "cancelled"

    attempts.reconcile(data, "2026-12-07T00:00:05Z")
    events = attempts.note_settled_terminals(data, previous)
    assert len(events) == 1
    ev = events[0]
    assert ev["event"] == "studio_generation_finished"
    assert ev["properties"]["error_code"] == "cancelled"
    assert ev["properties"]["outcome"] == "error"

    envelope = {
        "app_version": "1.7.0",
        "app_mode": "desktop",
        "os": "macos",
        "arch": "aarch64",
        "runtime": "packaged",
        "schema_version": 2,
        "app_locale": "zh",
        "analytics_environment": "production",
    }
    errors = event_catalog.validate_event(ev["event"], {**ev["properties"], **envelope}, envelope=True)
    assert errors == []


def test_studio_error_code_maps_job_stopped_and_ytdlp_download_errors():
    assert sentry_setup.studio_error_code(JobStopped("p1")) == "cancelled"

    class DownloadError(Exception):
        pass

    class ExtractorError(Exception):
        pass

    assert sentry_setup.studio_error_code(DownloadError("ERROR: HTTP Error 403: Forbidden")) == "source_blocked"
    assert sentry_setup.studio_error_code(DownloadError("ERROR: Sign in to confirm you're not a bot")) == "source_blocked"
    assert sentry_setup.studio_error_code(DownloadError("ERROR: Video unavailable")) == "source_not_found"
    assert sentry_setup.studio_error_code(DownloadError("ERROR: Unable to download webpage: timed out")) == "connection"
    assert sentry_setup.studio_error_code(DownloadError("ERROR: Unsupported URL: https://example.com")) == "source_unsupported"
    assert sentry_setup.studio_error_code(DownloadError("ERROR: Failed to parse page message")) == "source_unreadable"
    assert sentry_setup.studio_error_code(ExtractorError("ERROR: Unable to extract video data")) == "source_unreadable"
