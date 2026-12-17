"""
统一的后端应用工厂函数
支持 web 和 desktop 两种模式
"""
import logging
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend import __version__
from backend.services import ytdlp_runtime as _ytdlp_runtime
# Activate any user-installed yt-dlp hot-update before API routers import yt_dlp (Wave 1 1-9).
_ytdlp_runtime.ensure_on_path()
from backend.api.v1 import api_router
from backend.api.v1.health import router as health_router
from backend.core.database import engine
from backend.models.base import Base
from backend.core.config import get_logging_config, get_api_key
from backend.core.error_middleware import (
    global_exception_handler,
    validation_exception_handler,
    http_exception_handler_safe,
)
from fastapi.exceptions import RequestValidationError
from fastapi import HTTPException
from backend.core.local_origin_guard import LocalOriginGuard, allowed_origins

logger = logging.getLogger(__name__)
WEB_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"

def create_app(mode: str = "web") -> FastAPI:
    """
    创建 FastAPI 应用实例
    
    Args:
        mode: 运行模式，支持 "web" 或 "desktop"
    """
    # 设置模式环境变量
    os.environ["AUTOCLIP_MODE"] = mode

    if mode == "desktop":
        from backend.core.windows_asyncio import install_windows_proactor_cleanup
        install_windows_proactor_cleanup()

    try:
        from backend.core.sentry_setup import init_sentry
        init_sentry(mode)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Sentry 初始化失败（忽略）: {e}")
    
    # 配置日志
    logging_config = get_logging_config()
    logging.basicConfig(
        level=getattr(logging, logging_config["level"]),
        format=logging_config["format"],
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(logging_config["file"])
        ]
    )
    from backend.core.log_redaction import install_log_redaction
    install_log_redaction()
    
    # 创建 FastAPI 应用
    app = FastAPI(
        title="AutoClip API",
        description="AI视频切片处理API",
        version=__version__,
        docs_url="/docs",
        redoc_url="/redoc"
    )
    
    # 设置应用状态
    app.state.mode = mode
    if mode == "desktop":
        from backend.api.v1.replay_channels import router as replay_router
        app.include_router(replay_router, prefix="/api/v1/replay-channels")
        from backend.api.v1.obs import router as obs_router
        from backend.services.obs.listener import Monitor
        app.state.obs = Monitor()
        app.include_router(obs_router, prefix="/api/v1/obs")
    
    # 来源守卫在内、CORS 在外：预检由 CORS 应答，其他网页的写请求由守卫拦下。
    # 以前是 allow_origins=["*"] + allow_credentials，任意网页都能读设置里的 API Key。
    from backend.core.api_auth import ApiTokenAuthMiddleware

    origins = allowed_origins()
    app.add_middleware(ApiTokenAuthMiddleware)
    app.add_middleware(LocalOriginGuard, origins=origins, enforce_local_host=(mode == "desktop"))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # 注册全局异常处理器（RequestValidationError / HTTPException 必须单独挂上，
    # 否则 FastAPI 默认 handler 会把 detail[].input 里的 api_key 原样回给客户端）
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(HTTPException, http_exception_handler_safe)
    app.add_exception_handler(Exception, global_exception_handler)
    
    # 启动事件
    @app.on_event("startup")
    async def startup_event():
        logger.info(f"启动 AutoClip API 服务 (模式: {mode})...")
        from backend.core.settings_auth import warn_if_non_loopback_without_token
        warn_if_non_loopback_without_token()
        try:
            from backend.core.secret_store import migrate_plaintext_secrets_on_startup
            migrate_plaintext_secrets_on_startup()
        except Exception:  # noqa: BLE001
            logger.warning("启动期 API Key 加密迁移跳过")
        
        # 确保数据库表已创建
        Base.metadata.create_all(bind=engine)
        logger.info("数据库表创建完成")
        try:
            from backend.services.publish_runner import get_publish_runner
            get_publish_runner().reconcile_interrupted_jobs()
        except Exception:  # noqa: BLE001
            logger.warning("发布任务启动恢复跳过")
        try:
            from backend.core.project_enum_migration import normalize_legacy_project_enums
            changed = normalize_legacy_project_enums(engine)
            if changed:
                logger.info("已将 %s 条项目记录中的旧枚举值改写为当前版本可识别的值", changed)
        except Exception:
            logger.exception("清洗项目枚举旧值失败，列表读取会使用降级值")
        queue_reconciled = False
        try:
            # Read the dead instance's shutdown marker before project recovery
            # releases it; that marker decides crash continuation vs user quit.
            from backend.services.studio import import_queue
            import_queue.reconcile_startup()
            queue_reconciled = True
        except Exception:
            logger.exception("持久批量导入队列恢复失败；队列文件已保留")
        recovered_projects: list[str] = []
        try:
            # 上次进程被结束时还在跑的 Studio 任务不会再继续：标为失败并写明原因（RC156 #13）
            from backend.services.studio.restart_recovery import reconcile_interrupted_projects
            recovered_projects = reconcile_interrupted_projects()
        except Exception:
            logger.exception("Studio 重启恢复失败，打开项目时会再次尝试")
        try:
            from backend.services.studio.terminal_outbox import replay_unsent
            replay_unsent()
        except Exception:
            logger.exception("未发出的终态事件补发失败")
        try:
            # 只清 projects 根下、库里没有对应行的残留目录；库读失败则什么都不删（RC156 PR4）
            from backend.services.project_orphan_cleanup import cleanup_orphan_project_directories
            cleanup_orphan_project_directories()
        except Exception:
            logger.exception("清理无数据库行的残留项目目录失败")
        try:
            from backend.services import video_encoder
            video_encoder.warm_up_encoder_probe()
        except Exception:
            logger.debug("跳过硬件编码器后台预探测", exc_info=True)
        
        # 加载 API 密钥到环境变量
        api_key = get_api_key()
        if api_key:
            os.environ["DASHSCOPE_API_KEY"] = api_key
            logger.info("API 密钥已加载到环境变量")
        else:
            logger.warning("未找到 API 密钥配置")
        
        # 单内核持久队列与中断任务自动恢复（Desktop 与 Web/Docker 统一启用）
        if queue_reconciled:
            try:
                from backend.services.studio import import_queue
                import_queue.start_background()
            except Exception:
                logger.exception("持久批量导入队列调度启动失败；队列文件已保留")
        if recovered_projects:
            try:
                from backend.services.studio.restart_recovery import auto_resume_in_background
                auto_resume_in_background(recovered_projects)
            except Exception:
                logger.exception("Studio 中断任务自动续跑失败，用户可在界面手动重试")
        try:
            from backend.pipeline.runner import reconcile_startup_tasks
            reconcile_startup_tasks()
        except Exception:
            logger.exception("单内核遗留流水线任务恢复失败")

        # 桌面专属设备与诊断初始化
        if mode == "desktop":
            import asyncio
            from backend.services.diagnostics import queue, upload
            from backend.services.replay_channels import maintain_twitch
            try:
                queue.clean_unclaimed_excerpts()
            except (OSError, ValueError):
                logger.warning("无法核对旧诊断片段，已保留本地文件")
            if any(row.get("status") in queue.OPEN or row.get("status") == "delete_pending"
                   for row in queue.list_items()):
                upload.wake()
            app.state.replay_validation = asyncio.create_task(maintain_twitch())
            app.state.obs.start()
            logger.info("桌面模式：使用本地队列和 SQLite")
        else:
            logger.info("Web/Docker 单内核模式：使用本地 SQLite 持久队列与有界线程池")
        
        logger.info("WebSocket 网关服务已禁用，使用新的简化进度系统")
    
    # 关闭事件
    @app.on_event("shutdown")
    async def shutdown_event():
        logger.info("正在关闭 AutoClip API 服务...")
        try:
            if mode != "desktop":
                try:
                    from backend.services.studio import shutdown_marker
                    shutdown_marker.mark("user_quit")
                except Exception:
                    logger.warning("记录 Web/Docker 优雅停机标记失败", exc_info=True)
            try:
                from backend.services.studio import import_queue
                import_queue.stop_background()
            except Exception:
                logger.warning("停止持久批量导入队列失败", exc_info=True)
            try:
                from backend.pipeline.runner import shutdown_pipeline_runner
                shutdown_pipeline_runner(timeout=2.0)
            except Exception:
                logger.warning("停止单内核流水线执行器失败", exc_info=True)
            if mode == "desktop":
                import asyncio
                from backend.services import replay_channels
                replay_task = getattr(app.state, "replay_validation", None)
                if replay_task is not None:
                    replay_task.cancel()
                    await asyncio.gather(replay_task, return_exceptions=True)
                for provider in list(replay_channels.locks):
                    await asyncio.to_thread(replay_channels.stop_attempt, provider)
                obs = getattr(app.state, "obs", None)
                if obs is not None:
                    await obs.stop()
        finally:
            from backend.services import child_guard
            child_guard.kill_all()
            logger.info("WebSocket 网关服务已禁用")
    
    # 注册路由
    app.include_router(health_router, prefix="/api/health", tags=["health"])
    app.include_router(api_router, prefix="/api/v1")
    # local-only shutdown intent from the desktop shell (token-guarded).
    from backend.api.internal import router as internal_router
    app.include_router(internal_router, tags=["internal"])
    
    # 添加 video-categories 路由（统一到 api_router 中）
    @app.get("/api/v1/video-categories")
    async def get_video_categories():
        """获取视频分类配置."""
        return {
            "categories": [
                {
                    "value": "default",
                    "name": "默认",
                    "description": "通用视频内容处理",
                    "icon": "🎬",
                    "color": "#4facfe"
                },
                {
                    "value": "knowledge",
                    "name": "知识科普",
                    "description": "科学、技术、历史、文化等知识类内容",
                    "icon": "📚",
                    "color": "#52c41a"
                },
                {
                    "value": "entertainment",
                    "name": "娱乐",
                    "description": "游戏、音乐、电影等娱乐内容",
                    "icon": "🎮",
                    "color": "#722ed1"
                },
                {
                    "value": "business",
                    "name": "商业",
                    "description": "商业、创业、投资等商业内容",
                    "icon": "💼",
                    "color": "#fa8c16"
                },
                {
                    "value": "experience",
                    "name": "经验分享",
                    "description": "个人经历、生活感悟等经验内容",
                    "icon": "🌟",
                    "color": "#eb2f96"
                },
                {
                    "value": "opinion",
                    "name": "观点评论",
                    "description": "时事评论、观点分析等评论内容",
                    "icon": "💭",
                    "color": "#13c2c2"
                },
                {
                    "value": "speech",
                    "name": "演讲",
                    "description": "公开演讲、讲座等演讲内容",
                    "icon": "🎤",
                    "color": "#f5222d"
                }
            ],
            "default_category": "default"
        }
    
    # 根健康检查
    @app.get("/health")
    async def root_health():
        try:
            return {
                "status": "ok",
                "mode": mode,
                "version": __version__
            }
        except Exception as e:
            return JSONResponse(
                status_code=500, 
                content={"status": "error", "detail": str(e)}
            )
    
    # HashRouter only needs index.html at /. Mount last so API routes retain
    # precedence; expose only the built frontend, never the project/data root.
    if mode == "web" and (WEB_DIST_DIR / "index.html").is_file():
        app.mount("/", StaticFiles(directory=WEB_DIST_DIR, html=True), name="frontend")

    return app
