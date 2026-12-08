"""
任务Repository
提供任务相关的数据访问操作
"""

from typing import List, Optional
import logging
from sqlalchemy.orm import Session
from sqlalchemy import desc, asc, func
from .base import BaseRepository
from ..models.task import Task, TaskStatus, TaskType

logger = logging.getLogger(__name__)

class TaskRepository(BaseRepository[Task]):
    """任务Repository类"""
    
    def __init__(self, db: Session):
        super().__init__(Task, db)
    
    def find_all(self, skip: int = 0, limit: int = 100, **filters) -> List[Task]:
        """
        获取所有任务，支持过滤和分页
        
        Args:
            skip: 跳过的记录数
            limit: 返回的记录数限制
            **filters: 过滤条件
            
        Returns:
            任务列表
        """
        query = self.db.query(self.model)
        
        # 应用过滤条件
        for key, value in filters.items():
            if hasattr(self.model, key) and value is not None:
                query = query.filter(getattr(self.model, key) == value)
        
        return query.offset(skip).limit(limit).all()
    
    def get_by_project(self, project_id: str) -> List[Task]:
        """
        获取项目的所有任务
        
        Args:
            project_id: 项目ID
            
        Returns:
            任务列表
        """
        return self.find_by(project_id=project_id)
    
    def get_by_status(self, status: TaskStatus) -> List[Task]:
        """
        根据状态获取任务列表
        
        Args:
            status: 任务状态
            
        Returns:
            任务列表
        """
        return self.find_by(status=status)
    
    
    def get_by_project_and_status(self, project_id: str, status: TaskStatus) -> List[Task]:
        """
        根据项目和状态获取任务列表
        
        Args:
            project_id: 项目ID
            status: 任务状态
            
        Returns:
            任务列表
        """
        return self.find_by(project_id=project_id, status=status)
    
    
    
    
    
    
    
    
    
    def update_task_status(self, task_id: str, status: TaskStatus) -> Optional[Task]:
        """
        更新任务状态
        
        Args:
            task_id: 任务ID
            status: 新状态
            
        Returns:
            更新后的任务实例或None
        """
        return self.update(task_id, status=status)
    
    def update_task_progress(self, task_id: str, progress: float) -> Optional[Task]:
        """
        更新任务进度
        
        Args:
            task_id: 任务ID
            progress: 进度百分比
            
        Returns:
            更新后的任务实例或None
        """
        return self.update(task_id, progress=progress)
    
    
    
    def get_tasks_statistics(self, project_id: str = None) -> dict:
        """
        获取任务统计信息
        
        Args:
            project_id: 项目ID，如果为None则统计所有项目
            
        Returns:
            统计信息字典
        """
        query = self.db.query(self.model)
        if project_id:
            query = query.filter(self.model.project_id == project_id)
        
        total_tasks = query.count()
        pending_tasks = query.filter(self.model.status == TaskStatus.PENDING).count()
        running_tasks = query.filter(self.model.status == TaskStatus.RUNNING).count()
        completed_tasks = query.filter(self.model.status == TaskStatus.COMPLETED).count()
        failed_tasks = query.filter(self.model.status == TaskStatus.FAILED).count()
        
        return {
            "total": total_tasks,
            "pending": pending_tasks,
            "running": running_tasks,
            "completed": completed_tasks,
            "failed": failed_tasks,
            "success_rate": (completed_tasks / total_tasks * 100) if total_tasks > 0 else 0
        }
    
    
    
    
