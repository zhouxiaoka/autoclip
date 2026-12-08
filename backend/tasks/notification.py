"""Celery notification tasks."""
from datetime import datetime
import logging
from typing import Any, Dict, Optional

from celery import shared_task

logger = logging.getLogger(__name__)


def _emit(project_id: str, task_id: str, kind: str, message: str, **extra: Any) -> Dict[str, Any]:
    payload = {
        "project_id": project_id,
        "task_id": task_id,
        "type": kind,
        "message": message,
        "timestamp": datetime.utcnow().isoformat(),
        **{k: v for k, v in extra.items() if v is not None},
    }
    log_fn = logger.error if kind == "error" else logger.info
    log_fn("通知已发送: %s", payload)
    return {"success": True, "project_id": project_id, "task_id": task_id, "notification": payload, "message": "通知发送成功"}


@shared_task(bind=True, name="backend.tasks.notification.send_processing_notification")
def send_processing_notification(self, project_id: str, task_id: str, message: str, notification_type: str = "info") -> Dict[str, Any]:
    return _emit(project_id, task_id, notification_type, message)


@shared_task(bind=True, name="backend.tasks.notification.send_error_notification")
def send_error_notification(self, project_id: str, task_id: str, error_message: str, error_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _emit(project_id, task_id, "error", error_message, details=error_details)


@shared_task(bind=True, name="backend.tasks.notification.send_completion_notification")
def send_completion_notification(self, project_id: str, task_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
    return _emit(project_id, task_id, "success", "处理完成", result=result)
