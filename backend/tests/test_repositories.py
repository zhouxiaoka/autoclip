"""Repository pattern CRUD, filtering, statistics, and search tests."""

from __future__ import annotations

import pytest

from backend.core.database import SessionLocal, init_database, reset_database
from backend.models.clip import ClipStatus
from backend.models.collection import CollectionStatus
from backend.models.project import ProjectStatus, ProjectType
from backend.models.task import TaskStatus, TaskType
from backend.repositories.factory import (
    get_clip_repository,
    get_collection_repository,
    get_project_repository,
    get_task_repository,
)


@pytest.fixture
def repos():
    reset_database()
    init_database()
    db = SessionLocal()
    try:
        yield (
            get_project_repository(db),
            get_clip_repository(db),
            get_collection_repository(db),
            get_task_repository(db),
        )
    finally:
        db.close()
        reset_database()


class TestRepositoryPattern:
    def test_project_repository_crud(self, repos) -> None:
        project_repo, _, _, _ = repos
        project = project_repo.create(
            name="测试项目",
            description="这是一个测试项目",
            project_type=ProjectType.KNOWLEDGE,
            status=ProjectStatus.PENDING,
        )
        assert (
            project.id is not None
            and project.name == "测试项目"
            and project.status == ProjectStatus.PENDING
        )

        fetched = project_repo.get_by_id(project.id)
        assert fetched is not None and fetched.name == "测试项目"
        assert (
            project_repo.update(project.id, status=ProjectStatus.PROCESSING).status
            == ProjectStatus.PROCESSING
        )
        assert project_repo.delete(project.id) is True
        assert project_repo.get_by_id(project.id) is None

    def test_clip_collection_and_task_operations(self, repos) -> None:
        project_repo, clip_repo, collection_repo, task_repo = repos
        project = project_repo.create(
            name="测试项目",
            project_type=ProjectType.KNOWLEDGE,
            status=ProjectStatus.PENDING,
        )

        clip = clip_repo.create(
            project_id=project.id,
            title="测试切片",
            description="这是一个测试切片",
            start_time=0,
            end_time=60,
            duration=60,
            score=0.8,
            status=ClipStatus.COMPLETED,
        )
        assert [c.id for c in clip_repo.get_by_project(project.id)] == [clip.id]
        assert [c.id for c in clip_repo.get_by_status(ClipStatus.COMPLETED)] == [
            clip.id
        ]
        assert [
            c.id for c in clip_repo.get_high_score_clips(project.id, min_score=0.7)
        ] == [clip.id]

        col = collection_repo.create(
            project_id=project.id,
            name="测试合集",
            description="这是一个测试合集",
            theme="测试主题",
            clips_count=5,
            total_duration=300,
            status=CollectionStatus.COMPLETED,
        )
        assert [c.id for c in collection_repo.get_by_project(project.id)] == [col.id]
        assert [c.id for c in collection_repo.get_by_theme(project.id, "测试主题")] == [
            col.id
        ]

        task = task_repo.create(
            project_id=project.id,
            name="测试任务",
            description="这是一个测试任务",
            task_type=TaskType.VIDEO_PROCESSING,
            status=TaskStatus.PENDING,
            priority=1,
        )
        assert task.status == TaskStatus.PENDING
        for next_status in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            task_repo.update_task_status(task.id, next_status)
            assert task_repo.get_by_id(task.id).status == next_status
        assert [t.id for t in task_repo.get_by_project(project.id)] == [task.id]

    def test_repository_statistics_and_search(self, repos) -> None:
        project_repo, clip_repo, collection_repo, task_repo = repos
        project = project_repo.create(
            name="统计与搜索测试项目",
            description="这是一个用于搜索测试的项目",
            project_type=ProjectType.KNOWLEDGE,
            status=ProjectStatus.COMPLETED,
        )

        for i in range(5):
            clip_repo.create(
                project_id=project.id,
                title=f"包含关键词的切片{i + 1}" if i == 0 else f"切片{i + 1}",
                description="这个切片包含重要的关键词" if i == 0 else "",
                start_time=i * 60,
                end_time=(i + 1) * 60,
                duration=60,
                score=0.7 + i * 0.1,
                status=ClipStatus.COMPLETED,
            )
        for i in range(3):
            collection_repo.create(
                project_id=project.id,
                name=f"合集{i + 1}",
                theme=f"主题{i + 1}",
                clips_count=2,
                total_duration=120,
                status=CollectionStatus.COMPLETED,
            )
        for i in range(6):
            task_repo.create(
                project_id=project.id,
                name=f"任务{i + 1}",
                task_type=TaskType.VIDEO_PROCESSING,
                status=TaskStatus.COMPLETED if i < 5 else TaskStatus.FAILED,
            )

        p_stats = project_repo.get_project_statistics()
        assert p_stats["total"] >= 1 and p_stats["completed"] >= 1
        c_stats = clip_repo.get_clips_statistics(project.id)
        assert (
            c_stats["total"] == 5
            and c_stats["completed"] == 5
            and c_stats["avg_score"] > 0.7
        )
        col_stats = collection_repo.get_collections_statistics(project.id)
        assert col_stats["total"] == 3 and col_stats["completed"] == 3
        t_stats = task_repo.get_tasks_statistics(project.id)
        assert (t_stats["total"], t_stats["completed"], t_stats["failed"]) == (6, 5, 1)

        found_projects = project_repo.search_projects("搜索测试")
        assert [p.id for p in found_projects] == [project.id]
        found_clips = clip_repo.search_clips(project.id, "关键词")
        assert len(found_clips) == 1 and "关键词" in (
            found_clips[0].title + (found_clips[0].description or "")
        )
