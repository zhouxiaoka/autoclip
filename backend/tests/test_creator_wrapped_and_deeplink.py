"""Tests for v1.8.0 deep-link template ensure, Creator Wrapped aggregation, and SVG QR APIs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import zoneinfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.v1 import studio as studio_api
from backend.core.database import get_db
from backend.models.base import Base
from backend.models.clip import Clip, ClipStatus
from backend.models.project import Project, ProjectStatus
from backend.services.studio.creator_wrapped import (
    build_creator_wrapped,
    decode_wrapped_payload,
    milestone_for_clips,
)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session):
    app = FastAPI()
    app.include_router(studio_api.router, prefix="/api/v1/studio")

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_ensure_template_builtin_ready(client):
    res = client.post("/api/v1/studio/templates/editorial/ensure")
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "editorial"
    assert body["status"] == "ready"
    assert body["auto_installed"] is False
    assert isinstance(body["name"]["zh"], str) and body["name"]["zh"]
    assert isinstance(body["name"]["en"], str) and body["name"]["en"]


def test_ensure_template_auto_installs_remote(client, monkeypatch):
    from backend.services.studio.templates import catalog, registry

    monkeypatch.setattr(registry, "get_loaded", lambda slug: None)
    fake_entry = SimpleNamespace(id="depth_billboard")
    monkeypatch.setattr(catalog, "get_remote_entry", lambda slug: fake_entry if slug == "depth_billboard" else None)
    fake_loaded = SimpleNamespace(
        spec=SimpleNamespace(
            id="depth_billboard",
            name=SimpleNamespace(zh="穿影巨幕", en="Depth Billboard"),
        )
    )
    monkeypatch.setattr(catalog, "install_remote_template", lambda slug: fake_loaded)

    res = client.post("/api/v1/studio/templates/depth_billboard/ensure")
    assert res.status_code == 200
    assert res.json() == {
        "id": "depth_billboard",
        "status": "installed",
        "auto_installed": True,
        "name": {"zh": "穿影巨幕", "en": "Depth Billboard"},
    }


def test_ensure_template_rejects_invalid_slug_and_unknown(client, monkeypatch):
    from backend.services.studio.templates import catalog, registry

    bad = client.post("/api/v1/studio/templates/BAD%20SLUG/ensure")
    assert bad.status_code == 422

    monkeypatch.setattr(registry, "get_loaded", lambda slug: None)
    monkeypatch.setattr(catalog, "get_remote_entry", lambda slug: None)
    monkeypatch.setattr(catalog, "sync_catalog", lambda force=False: None)
    missing = client.post("/api/v1/studio/templates/nonexistent_tpl_xyz/ensure")
    assert missing.status_code == 404


def test_creator_wrapped_empty_database(client):
    res = client.get("/api/v1/studio/creator-wrapped?period=year")
    assert res.status_code == 200
    data = res.json()
    assert data["period"] == "year"
    assert data["total_clips"] == 0
    assert data["source_projects"] == 0
    assert data["source_hours_processed"] == 0.0
    assert data["estimated_hours_saved"] == 0.0
    assert data["longest_streak_days"] == 0
    assert data["active_days_90d"] == 0
    assert data["milestone_code"] == "none"
    assert data["top_styles"] == []
    assert len(data["daily_counts_90d"]) == 90
    assert all(c == 0 for c in data["daily_counts_90d"])
    assert data["share_hash_payload"].startswith("v1.")
    assert data["share_fallback_url"] == f"https://autoclip.tv/wrapped/#{data['share_hash_payload']}"

    decoded = decode_wrapped_payload(data["share_hash_payload"])
    assert decoded["v"] == 1
    assert decoded["c"] == 0
    assert decoded["m"] == "none"
    assert len(decoded["d"]) == 90


def test_creator_wrapped_aggregation_streaks_styles_and_zero_pii(db_session):
    now = datetime(2026, 12, 18, 22, 15, tzinfo=timezone.utc)

    p1 = Project(
        id="proj-secret-1",
        name="Private Secret Interview Name",
        status=ProjectStatus.COMPLETED,
        video_path="/Users/alice/private_video.mp4",
        video_duration=3600,
        processing_config={"html_template": "editorial"},
        created_at=now - timedelta(days=10),
        completed_at=now - timedelta(days=10),
    )
    p2 = Project(
        id="proj-secret-2",
        name="Another Private Recording",
        status=ProjectStatus.COMPLETED,
        video_path="/Users/alice/second_secret.mp4",
        video_duration=1800,
        processing_config={"creative": {"html_template": "street"}},
        created_at=now - timedelta(days=2),
        completed_at=now - timedelta(days=2),
    )
    db_session.add_all([p1, p2])

    # Create a 5-day streak (days -4..0) + an older 2-day streak (days -10..-9), 10 completed clips total
    clip_days = [10, 9, 4, 3, 2, 2, 1, 1, 0, 0]
    for idx, days_ago in enumerate(clip_days):
        clip = Clip(
            id=f"clip-{idx}",
            project_id=p1.id if idx < 6 else p2.id,
            title=f"Secret Clip Title {idx}",
            status=ClipStatus.COMPLETED,
            start_time=0,
            end_time=45,
            duration=45,
            video_path=f"/Users/alice/out_{idx}.mp4",
            created_at=now - timedelta(days=days_ago),
        )
        db_session.add(clip)

    # Also add 1 failed clip that must NOT be counted
    db_session.add(
        Clip(
            id="clip-failed",
            project_id=p1.id,
            title="Failed Clip",
            status=ClipStatus.FAILED,
            start_time=0,
            end_time=30,
            duration=30,
            created_at=now,
        )
    )
    db_session.commit()

    wrapped = build_creator_wrapped(db_session, period="year", now=now)
    assert wrapped["total_clips"] == 10
    assert wrapped["source_projects"] == 2
    assert wrapped["source_hours_processed"] == 1.5
    assert wrapped["estimated_hours_saved"] == 5.8
    assert wrapped["longest_streak_days"] == 5
    assert wrapped["active_days_90d"] == 7
    assert wrapped["peak_hour"] == 22
    assert wrapped["milestone_code"] == "clips_10"
    assert [s["id"] for s in wrapped["top_styles"]] == ["editorial", "street"]
    assert wrapped["top_styles"][0]["count"] == 6
    assert wrapped["top_styles"][1]["count"] == 4
    assert len(wrapped["daily_counts_90d"]) == 90
    assert wrapped["daily_counts_90d"][-1] == 2  # today

    # Round-trip decode verification
    decoded = decode_wrapped_payload(wrapped["share_hash_payload"])
    assert decoded == {
        "v": 1,
        "y": 2026,
        "c": 10,
        "p": 2,
        "h": 5.8,
        "s": 5,
        "a": 7,
        "pk": 22,
        "m": "clips_10",
        "t": ["editorial", "street"],
        "d": wrapped["daily_counts_90d"],
        "n": "",
    }

    # Strict zero-PII & zero-file-path assertion
    serialized = json.dumps(wrapped) + json.dumps(decoded)
    assert "/Users/alice" not in serialized
    assert "Private Secret" not in serialized
    assert "Secret Clip Title" not in serialized
    assert "Top 5%" not in serialized


def _add_clips(db_session, zone_name, local_times):
    """Store completed clips the way the app does (UTC), given the maker's wall clock."""
    zone = zoneinfo.ZoneInfo(zone_name)
    db_session.add(Project(id="proj-zone", name="Zone", status=ProjectStatus.COMPLETED, video_duration=60))
    for idx, text in enumerate(local_times):
        made_at = datetime.fromisoformat(text).replace(tzinfo=zone).astimezone(timezone.utc)
        db_session.add(Clip(
            id=f"zone-clip-{idx}",
            project_id="proj-zone",
            title="t",
            status=ClipStatus.COMPLETED,
            start_time=0,
            end_time=45,
            duration=45,
            created_at=made_at,
        ))
    db_session.commit()


@pytest.fixture()
def no_system_zone_database():
    """Windows has no system zone files and Debian moved the old names to an optional package."""
    zoneinfo.reset_tzpath(to=[])
    zoneinfo.ZoneInfo.clear_cache()
    yield
    zoneinfo.reset_tzpath()
    zoneinfo.ZoneInfo.clear_cache()


def test_creator_wrapped_route_uses_the_browser_time_zone(client, db_session):
    # 06:30 on the 27th in Hanoi is still the 26th in UTC, so counting UTC days also breaks the streak.
    _add_clips(db_session, "Asia/Ho_Chi_Minh", [
        "2026-12-25T21:05", "2026-12-26T21:20", "2026-12-27T06:30", "2026-12-28T21:15",
    ])

    local = client.get("/api/v1/studio/creator-wrapped", params={"period": "all", "timezone": "Asia/Ho_Chi_Minh"}).json()
    assert local["peak_hour"] == 21
    assert local["longest_streak_days"] == 4
    shared = decode_wrapped_payload(local["share_hash_payload"])
    assert (shared["pk"], shared["s"]) == (21, 4)
    assert "Ho_Chi_Minh" not in json.dumps(local) + json.dumps(shared)

    without_zone = client.get("/api/v1/studio/creator-wrapped", params={"period": "all"}).json()
    assert without_zone["peak_hour"] == 14
    assert without_zone["longest_streak_days"] == 2


def test_creator_wrapped_map_year_and_month_follow_the_viewer_clock(db_session):
    _add_clips(db_session, "Asia/Ho_Chi_Minh", ["2026-12-31T23:30", "2027-01-01T00:30", "2027-01-01T00:40"])
    now = datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc)  # 01:00 on 1 January in Hanoi

    for period in ("year", "month"):
        local = build_creator_wrapped(db_session, period=period, now=now, timezone_name="Asia/Ho_Chi_Minh")
        assert (local["year"], local["total_clips"], local["peak_hour"]) == (2027, 2, 0)
        assert local["last_day_90d"] == "2027-01-01"
        assert local["daily_counts_90d"][-2:] == [1, 2]
        assert local["active_days_90d"] == 2

    utc = build_creator_wrapped(db_session, period="year", now=now)
    assert (utc["year"], utc["total_clips"], utc["last_day_90d"]) == (2026, 3, "2026-12-31")
    assert utc["daily_counts_90d"][-2:] == [0, 3]


@pytest.mark.parametrize(("zone_name", "local_times"), [
    ("America/New_York", ["2026-07-10T21:00", "2026-12-10T21:00"]),  # summer and winter time
    ("Asia/Kolkata", ["2026-12-10T21:15", "2026-12-11T21:45"]),  # half-hour offset
])
def test_creator_wrapped_hour_uses_the_offset_of_each_clip(db_session, zone_name, local_times):
    _add_clips(db_session, zone_name, local_times)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    assert build_creator_wrapped(db_session, now=now, timezone_name=zone_name)["peak_hour"] == 21


@pytest.mark.parametrize("zone_name", ["Asia/Saigon", "Asia/Calcutta", "Europe/Kiev", "America/New_York"])
def test_browser_zone_names_resolve_without_system_zone_files(db_session, no_system_zone_database, zone_name):
    """Chrome still reports the old names, e.g. Asia/Saigon for Hanoi."""
    _add_clips(db_session, zone_name, ["2026-12-10T21:15"])
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    assert build_creator_wrapped(db_session, now=now, timezone_name=zone_name)["peak_hour"] == 21


@pytest.mark.parametrize("zone_name", ["", "Mars/Base", "Asia", "../../etc/passwd", "/etc/passwd", "a\0b", "x" * 5000])
def test_creator_wrapped_unknown_zone_counts_in_utc(client, db_session, zone_name):
    _add_clips(db_session, "Asia/Ho_Chi_Minh", ["2026-12-28T21:15"])
    params = {"period": "all"}
    expected = client.get("/api/v1/studio/creator-wrapped", params=params)
    res = client.get("/api/v1/studio/creator-wrapped", params={**params, "timezone": zone_name})
    assert res.status_code == 200
    assert res.json() == expected.json()
    assert res.json()["peak_hour"] == 14


def test_creator_wrapped_invalid_period(client):
    res = client.get("/api/v1/studio/creator-wrapped?period=decade")
    assert res.status_code == 422


def test_milestone_thresholds():
    assert milestone_for_clips(0) == "none"
    assert milestone_for_clips(1) == "first_clip"
    assert milestone_for_clips(5) == "clips_5"
    assert milestone_for_clips(10) == "clips_10"
    assert milestone_for_clips(20) == "clips_20"
    assert milestone_for_clips(40) == "clips_40"
    assert milestone_for_clips(100) == "clips_100"


def test_share_qr_svg_local_monochrome_and_validation(client):
    res = client.get("/api/v1/studio/share/qr?template_id=depth_billboard&ref=clip_card")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("image/svg+xml")
    svg = res.text
    assert "<svg" in svg
    assert "#141413" in svg
    assert "<rect" not in svg  # transparent background, no white fill rect

    classic_res = client.get("/api/v1/studio/share/qr?template_id=classic&ref=clip_card")
    assert classic_res.status_code == 200
    assert classic_res.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in classic_res.text

    bad_tpl = client.get("/api/v1/studio/share/qr?template_id=../evil&ref=clip_card")
    assert bad_tpl.status_code == 422

    bad_ref = client.get("/api/v1/studio/share/qr?template_id=editorial&ref=bad%20ref!")
    assert bad_ref.status_code == 422


def test_ensure_template_handles_registry_error_and_auto_installs(client, monkeypatch):
    """Regression: registry.get_loaded raises TemplateRegistryError when missing locally (must NOT 500)."""
    from types import SimpleNamespace
    from backend.services.studio.templates import catalog, registry

    def _raise_missing(slug):
        raise registry.TemplateRegistryError(f"未找到模板: {slug}")

    fake_installed = SimpleNamespace(
        spec=SimpleNamespace(
            id="depth_billboard",
            name=SimpleNamespace(zh="景深海报", en="Depth Billboard"),
        )
    )
    monkeypatch.setattr(registry, "get_loaded", _raise_missing)
    monkeypatch.setattr(catalog, "get_remote_entry", lambda slug: SimpleNamespace(id=slug) if slug == "depth_billboard" else None)
    monkeypatch.setattr(catalog, "install_remote_template", lambda slug: fake_installed)

    res = client.post("/api/v1/studio/templates/depth_billboard/ensure")
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "depth_billboard"
    assert body["status"] == "installed"
    assert body["auto_installed"] is True
    assert body["name"]["zh"] == "景深海报"
