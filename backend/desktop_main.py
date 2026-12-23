"""
桌面模式主启动文件
使用统一的 app_factory 创建应用，支持端口自动分配
"""
import asyncio
import os
import sys
import logging
import signal
import socket
import threading
import time
import uvicorn
from pathlib import Path
from typing import Optional, Dict, Any
from fastapi import FastAPI

# 添加项目根目录到Python路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

app_data_dir = Path(os.getenv("AUTOCLIP_APP_DIR", "~/Library/Application Support/AutoClip")).expanduser()
app_data_dir.mkdir(parents=True, exist_ok=True)
(app_data_dir / "logs").mkdir(parents=True, exist_ok=True)
os.environ.setdefault("AUTOCLIP_APP_DIR", str(app_data_dir))
os.environ.setdefault("AUTOCLIP_DATA_DIR", str(app_data_dir))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{app_data_dir / 'autoclip.db'}")
os.environ.setdefault("LOG_FILE", str(app_data_dir / "logs" / "backend.log"))

from backend.app_factory import create_app
from backend.core.desktop_config import (
    get_desktop_config, 
    is_desktop_mode, 
    ensure_desktop_directories
)

_SELF_PIPE_ERRNOS = frozenset({10013, 10054, 10061})


def _is_loopback_self_pipe_error(exc: BaseException) -> bool:
    """True when asyncio ProactorEventLoop._make_self_pipe fails under Windows VPN/firewall loopback blocks."""
    if isinstance(exc, ConnectionError):
        return True
    if isinstance(exc, OSError):
        winerr = getattr(exc, "winerror", None)
        if winerr in _SELF_PIPE_ERRNOS or getattr(exc, "errno", None) in _SELF_PIPE_ERRNOS:
            return True
        msg = str(exc or "").lower()
        return any(tok in msg for tok in ("socketpair", "self_pipe", "10061", "10013", "10054", "actively refused"))
    return False


def _bind_ephemeral_listen_socket(host: str, *, attempts: int = 8, backlog: int = 128) -> socket.socket:
    """Bind and listen on an OS-assigned ephemeral port, retrying Windows WinError 10013/10048 collisions."""
    last_error: OSError | None = None
    for _ in range(max(1, attempts)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, 0))
            sock.listen(backlog)
            return sock
        except OSError as error:
            last_error = error
            try:
                sock.close()
            except OSError:
                pass
    assert last_error is not None
    raise last_error


def _run_uvicorn_with_loop_fallback(server, sockets, logger) -> None:
    """Run uvicorn.Server with Windows self-pipe loopback retry and SelectorEventLoopPolicy fallback (PYTHON-FASTAPI-97)."""
    backoffs = (0.35, 0.8)
    for attempt in range(len(backoffs) + 1):
        try:
            server.run(sockets=sockets)
            return
        except (ConnectionError, OSError) as exc:
            if attempt >= len(backoffs) or not _is_loopback_self_pipe_error(exc):
                raise
            if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
                try:
                    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                except Exception:  # noqa: BLE001
                    pass
            # Uvicorn 0.34+/0.52 passes config.get_loop_factory() directly to asyncio.run(),
            # bypassing the global event loop policy; override the factory so retries truly use SelectorEventLoop.
            selector_cls = getattr(asyncio, "SelectorEventLoop", None)
            cfg = getattr(server, "config", None)
            if selector_cls is not None and cfg is not None and hasattr(cfg, "get_loop_factory"):
                cfg.get_loop_factory = lambda _cls=selector_cls: _cls
            delay = backoffs[attempt]
            logger.warning(
                "Uvicorn event-loop self-pipe startup error (%s); retrying in %.2fs (attempt %d/%d)",
                type(exc).__name__,
                delay,
                attempt + 1,
                len(backoffs),
            )
            time.sleep(delay)


class DesktopServiceManager:
    """桌面服务管理器。Studio 在本进程线程池执行，不再拉起 Celery。"""
    
    def __init__(self):
        self.config = get_desktop_config()
        self.app: Optional[FastAPI] = None
        self.server_thread: Optional[threading.Thread] = None
        self.is_running = False
        self.start_time: Optional[float] = None
        self.actual_port: Optional[int] = None
        self.server: Optional[uvicorn.Server] = None
        self.parent_watch: Optional[threading.Thread] = None
        
        # 确保目录存在
        if not ensure_desktop_directories():
            raise RuntimeError("创建桌面目录失败")

        # 设置日志
        self._setup_logging()
    
    def _setup_logging(self):
        """设置日志配置"""
        logging.basicConfig(
            level=getattr(logging, self.config.log_level.upper()),
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(self.config.paths.data_dir / "logs" / "autoclip.log"),
                logging.StreamHandler()
            ]
        )
        from backend.core.log_redaction import install_log_redaction
        install_log_redaction()
        self.logger = logging.getLogger(__name__)
    
    def _create_fastapi_app(self) -> FastAPI:
        """创建FastAPI应用"""
        # 使用统一的 app_factory
        app = create_app(mode="desktop")
        
        # 添加桌面专用路由
        @app.get("/desktop/info")
        async def desktop_info():
            """桌面应用信息"""
            return {
                "app_name": self.config.app_name,
                "app_version": self.config.app_version,
                "data_dir": str(self.config.paths.data_dir),
                "config": self.config.dict()
            }
        
        return app

    # 桌面模式不启动 Celery；Studio 任务在本进程线程池执行
    def _start_fastapi_server(self):
        """启动FastAPI服务器"""
        try:
            server_socket = _bind_ephemeral_listen_socket(self.config.host)
            self.actual_port = server_socket.getsockname()[1]

            config = uvicorn.Config(
                self.app,
                host=self.config.host,
                port=self.actual_port,
                log_level=self.config.log_level.lower(),
                access_log=False
            )
            # D4: uvicorn.Config rebuilds handlers (propagate=False, empty filters).
            # Re-attach the unified redacting filter after that final log setup.
            from backend.core.log_redaction import install_log_redaction
            install_log_redaction()
            server = uvicorn.Server(config)
            self.server = server

            # 输出端口信息到 stdout（供 Rust 读取）
            print(f"PORT={self.actual_port}", flush=True)
            print(f"BACKEND_URL=http://{self.config.host}:{self.actual_port}", flush=True)
            
            # 将端口写入文件（备用方案；Windows 数据盘瞬时锁死或满盘时绝不阻断已监听的服务）
            port_file = self.config.paths.data_dir / "backend.port"
            try:
                port_file.parent.mkdir(parents=True, exist_ok=True)
                port_file.write_text(str(self.actual_port), encoding="utf-8")
            except OSError as port_err:
                self.logger.warning(f"写入备用端口文件失败（不影响主服务启动）: {port_err}")
            
            self.logger.info(f"🚀 后端服务启动在端口: {self.actual_port}")
            
            # 运行服务器（Windows 本机 VPN/防火墙拦截 loopback self-pipe 时自动回退重试）
            _run_uvicorn_with_loop_fallback(server, [server_socket], self.logger)
            
        except Exception as e:
            self.logger.error(f"❌ FastAPI 服务器启动失败: {e}")
            print(f"BACKEND_ERROR={e}", flush=True)
            self.is_running = False
            raise
    
    def start(self):
        """启动所有服务"""
        if self.is_running:
            self.logger.warning("服务已在运行中")
            return
        
        try:
            self.start_time = time.time()
            
            # 创建FastAPI应用
            self.app = self._create_fastapi_app()

            # Studio renders in-process. Do not start a desktop Celery worker.
            self.is_running = True

            # 启动FastAPI服务器
            self.server_thread = threading.Thread(
                target=self._start_fastapi_server,
                daemon=True
            )
            self.server_thread.start()
            
            self.logger.info(f"🚀 AutoClip Desktop 服务启动成功")
            self.logger.info(f"🌐 API地址: http://{self.config.host}:<dynamic>")
            
        except Exception as e:
            self.logger.error(f"❌ 服务启动失败: {e}")
            self.stop()
            raise
    
    def stop(self):
        """停止所有服务"""
        if not self.is_running:
            return
        
        try:
            self.logger.info("🛑 正在停止服务...")

            # 停止FastAPI服务器 - 使用优雅关闭而不是发送信号
            if self.server_thread and self.server_thread.is_alive():
                # 等待服务器线程自然结束
                self.server_thread.join(timeout=5)
                if self.server_thread.is_alive():
                    self.logger.warning("服务器线程未能在5秒内结束")
            
            self.is_running = False
            self.start_time = None
            self.logger.info("✅ 服务已停止")
            
        except Exception as e:
            self.logger.error(f"❌ 停止服务失败: {e}")
    
    def shutdown_for_lost_parent(self, parent_pid: int, *, exit=os._exit, grace: float = 5.0) -> None:
        """The desktop app died without stopping us (kill -9, crash; RC156 #20): exit cleanly.

        - children first (ffmpeg, Whisper/SenseVoice runtimes) so nothing keeps encoding or holding files;
        - uvicorn stops accepting requests and finishes the ones in flight (bounded by `grace`);
        - pooled SQLite connections are closed; studio.json writes are atomic (temp file + replace)
          and interrupted generations are settled by restart recovery on the next launch;
        - then the process exits, without waiting for pipeline worker threads that may be in a
          minutes-long model call.
        """
        from backend.core import parent_watch
        from backend.core import project_cancellation
        project_cancellation.begin_shutdown()
        self.logger.warning('🛑 桌面应用 (pid %s) 已退出，后端随之关闭', parent_pid)
        try:
            killed = parent_watch.terminate_children()
            if killed:
                self.logger.info('已结束 %d 个子进程', killed)
        except Exception as error:  # noqa: BLE001 - keep going: exiting matters more
            self.logger.warning('结束子进程失败: %s', type(error).__name__)
        if self.server is not None:
            self.server.should_exit = True
        if self.server_thread and self.server_thread.is_alive():
            self.server_thread.join(timeout=grace)
        try:
            from backend.core.database import engine
            engine.dispose()
        except Exception as error:  # noqa: BLE001
            self.logger.warning('关闭数据库连接失败: %s', type(error).__name__)
        self.is_running = False
        logging.shutdown()
        exit(0)

    def get_status(self) -> Dict[str, Any]:
        """获取服务状态"""
        return {
            "is_running": self.is_running,
            "start_time": self.start_time,
            "uptime": time.time() - self.start_time if self.start_time else 0,
            "config": {
                "host": self.config.host,
                "port": self.config.port,
                "debug": self.config.debug_mode,
                "version": self.config.app_version
            }
        }
    
    def health_check(self) -> Dict[str, Any]:
        """健康检查"""
        try:
            import requests
            port = self.actual_port or self.config.port
            response = requests.get(
                f"http://{self.config.host}:{port}/health",
                timeout=5
            )
            
            if response.status_code == 200:
                return {
                    "status": "healthy",
                    "response": response.json(),
                    "port": port
                }
            else:
                return {
                    "status": "unhealthy",
                    "error": f"HTTP {response.status_code}",
                    "port": port
                }
                
        except Exception as e:
            return {
                "status": "unhealthy",
                "error": str(e),
                "port": self.actual_port or self.config.port
            }

# 全局服务管理器实例
service_manager = None

def get_service_manager() -> DesktopServiceManager:
    """获取服务管理器实例"""
    global service_manager
    if service_manager is None:
        service_manager = DesktopServiceManager()
    return service_manager

def main():
    """主函数"""
    # 设置桌面模式环境变量
    os.environ["AUTOCLIP_DESKTOP_MODE"] = "true"
    os.environ["AUTOCLIP_MODE"] = "desktop"
    
    # 检查桌面模式
    if not is_desktop_mode():
        print("❌ 此应用仅在桌面模式下运行")
        sys.exit(1)
    
    # 获取服务管理器
    manager = get_service_manager()
    config = manager.config
    
    print(f"🚀 启动 AutoClip Desktop v{config.app_version}")
    print(f"📁 数据目录: {config.paths.data_dir}")
    print(f"🌐 服务地址: http://{config.host}:0 (自动分配端口)")
    
    # 设置信号处理
    def signal_handler(signum, frame):
        print(f"\n🛑 收到停止信号 ({signum})，正在关闭服务...")
        if manager.is_running:
            manager.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    # pip children never outlive the backend (registry + atexit + chained SIGTERM/SIGINT).
    from backend.services import child_guard
    child_guard.install_hooks()
    
    # Kill ffmpeg left by a previous backend that was kill -9'd, then stamp our own children.
    from backend.core import orphan_reaper
    orphan_reaper.reap_orphans()
    orphan_reaper.mark_environment()

    # 1.5.9: faulthandler + run heartbeat for crash-scene recovery (A1-C/D).
    try:
        from backend.services.studio import run_heartbeat
        run_heartbeat.enable_faulthandler()
        run_heartbeat.start()
    except Exception:  # noqa: BLE001 - monitoring helpers must not block launch
        pass

    try:
        # 启动服务
        manager.start()
        # Launched by the desktop shell: exit with it even after kill -9 / a crash (RC156 #20).
        from backend.core import parent_watch
        manager.parent_watch = parent_watch.start(manager.shutdown_for_lost_parent)
        
        # 保持主线程运行
        while manager.is_running:
            time.sleep(1)
            
    except KeyboardInterrupt:
        print("\n🛑 收到中断信号，正在关闭服务...")
        manager.stop()
    except Exception as e:
        print(f"❌ 服务运行失败: {e}")
        manager.stop()
        sys.exit(1)

if __name__ == "__main__":
    main()
