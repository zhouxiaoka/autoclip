"""
统一路径管理工具
解决项目中路径构建不一致的问题
"""

import os
from pathlib import Path
from typing import Optional

DESKTOP_TRUE_VALUES = {"1", "true", "yes", "on"}


def is_desktop_mode() -> bool:
    """判断当前是否为桌面运行模式"""
    return (
        os.getenv("AUTOCLIP_DESKTOP_MODE", "").lower() in DESKTOP_TRUE_VALUES
        or os.getenv("AUTOCLIP_MODE", "").lower() == "desktop"
    )

def get_project_root() -> Path:
    """
    获取项目根目录
    从backend目录向上查找，直到找到包含frontend和backend的目录
    """
    current_path = Path(__file__).parent  # backend/core/
    
    # 向上查找项目根目录
    while current_path.parent != current_path:  # 未到达根目录
        if (current_path.parent / "frontend").exists() and (current_path.parent / "backend").exists():
            return current_path.parent
        current_path = current_path.parent
    
    # 如果没找到，使用默认路径
    return Path(__file__).parent.parent.parent

def get_data_directory() -> Path:
    """获取数据目录"""
    configured_data_dir = os.getenv("AUTOCLIP_DATA_DIR")
    if configured_data_dir:
        data_dir = Path(configured_data_dir).expanduser()
    elif is_desktop_mode():
        app_dir = os.getenv("AUTOCLIP_APP_DIR", "~/Library/Application Support/AutoClip")
        data_dir = Path(app_dir).expanduser()
    else:
        # 统一使用项目根目录下的data目录，与config.py保持一致
        data_dir = get_project_root() / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir

def get_projects_directory() -> Path:
    """获取项目目录"""
    projects_dir = get_data_directory() / "projects"
    projects_dir.mkdir(parents=True, exist_ok=True)
    return projects_dir

def get_output_directory() -> Path:
    """获取输出目录"""
    output_dir = get_data_directory() / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir

def get_project_directory(project_id: str) -> Path:
    """获取项目目录"""
    project_dir = get_projects_directory() / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir

def get_project_raw_directory(project_id: str) -> Path:
    """获取项目原始文件目录"""
    raw_dir = get_project_directory(project_id) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    return raw_dir





def get_settings_file_path() -> Path:
    """获取设置文件路径"""
    return get_data_directory() / "settings.json"

def get_uploads_directory() -> Path:
    """获取上传目录"""
    uploads_dir = get_data_directory() / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    return uploads_dir

def get_temp_directory() -> Path:
    """获取临时目录"""
    temp_dir = get_data_directory() / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    return temp_dir







def get_log_file_path() -> Path:
    """获取日志文件路径"""
    configured_log_file = os.getenv("LOG_FILE")
    if configured_log_file:
        log_file = Path(configured_log_file).expanduser()
        log_file.parent.mkdir(parents=True, exist_ok=True)
        return log_file
    if is_desktop_mode() or os.getenv("AUTOCLIP_DATA_DIR"):
        logs_dir = get_data_directory() / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir / "backend.log"
    return get_project_root() / "backend.log"

def get_cache_directory() -> Path:
    """获取缓存目录"""
    cache_dir = get_data_directory() / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def cleanup_temp_files(max_age_hours: int = 24):
    """清理临时文件"""
    import time
    temp_dir = get_temp_directory()
    current_time = time.time()
    
    for file_path in temp_dir.iterdir():
        if file_path.is_file():
            file_age = current_time - file_path.stat().st_mtime
            if file_age > (max_age_hours * 3600):
                try:
                    file_path.unlink()
                except Exception as e:
                    print(f"清理临时文件失败: {file_path}, 错误: {e}")

