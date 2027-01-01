"""
本地运行器：不起 FastAPI、不起 Celery，在当前进程里把一条视频跑完整条流水线。

给 `autoclip` CLI（backend/cli.py）和 MCP server（backend/mcp_server.py）共用。
复用的是桌面端真正在用的 `SimplePipelineAdapter`，产物目录、metadata、SQLite 记录
都和桌面应用一致——CLI 出的片，打开桌面应用也能看到。

注意：`configure_environment()` 必须在 import 任何 `backend.core.database` 相关模块之前调用，
因为 SQLAlchemy engine 在 import 时就按 `DATABASE_URL` 建好了。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

PROVIDER_CHOICES = ("dashscope", "openai", "gemini", "deepseek", "seed", "kimi", "glm", "grok", "infistar", "api88", "apimart", "cometapi", "novita", "ollama", "lmstudio")


# ---------------------------------------------------------------- environment ---
def default_app_dir() -> Path:
    """与桌面应用一致的数据目录：mac 为 ~/Library/Application Support/AutoClip。"""
    env = os.getenv("AUTOCLIP_DATA_DIR") or os.getenv("AUTOCLIP_APP_DIR")
    if env:
        return Path(env).expanduser()
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "AutoClip"
    if system == "Windows":
        base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "AutoClip"
    xdg = os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "AutoClip"


def configure_environment(data_dir: Optional[Path] = None, quiet: bool = True) -> Path:
    """
    设定数据目录 / 数据库 / 日志相关环境变量。返回实际数据目录。
    必须在 import backend.core.database 之前调用。
    """
    # Headless model/MCP connections need the same reset cleanup as the desktop
    # runtime. The shim is idempotent and applies only to Windows CPython 3.13.
    from backend.core.windows_asyncio import install_windows_proactor_cleanup
    install_windows_proactor_cleanup()
    target = (data_dir or default_app_dir()).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    (target / "logs").mkdir(parents=True, exist_ok=True)
    os.environ["AUTOCLIP_APP_DIR"] = str(target)
    os.environ["AUTOCLIP_DATA_DIR"] = str(target)
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{target / 'autoclip.db'}")
    os.environ.setdefault("LOG_FILE", str(target / "logs" / "cli.log"))
    # 流水线内部日志很吵；CLI 默认只看进度，日志落文件
    if quiet:
        os.environ.setdefault("AUTOCLIP_CLI_QUIET", "1")
    # 让 `backend.*` 可 import（从任意 cwd 运行 `python -m backend.cli`）
    root = str(Path(__file__).resolve().parent.parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    return target


def setup_logging(verbose: bool = False) -> None:
    """CLI 日志策略：文件里全量，终端只在 --verbose 时输出 backend 日志。"""
    log_file = os.getenv("LOG_FILE")
    handlers: List[logging.Handler] = []
    if log_file:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(fh)
    if verbose:
        sh = logging.StreamHandler(sys.stderr)
        sh.setLevel(logging.INFO)
        sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        handlers.append(sh)
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    from backend.core.log_redaction import install_log_redaction
    install_log_redaction()
    if not verbose:
        # 第三方库的 WARNING 也不要刷屏
        for noisy in ("httpx", "openai", "urllib3", "faster_whisper", "sqlalchemy"):
            logging.getLogger(noisy).setLevel(logging.ERROR)


# ---------------------------------------------------------------- LLM config ---
@dataclass
class LLMOverride:
    provider: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None

    def is_empty(self) -> bool:
        return not any([self.provider, self.model, self.base_url, self.api_key])


def configure_llm(override: LLMOverride) -> Dict[str, Any]:
    """
    应用命令行给的 provider / model / base_url / api_key。
    没给任何覆盖 → 直接用桌面应用的 settings.json。
    给了 → 在数据目录下写一份 `cli-settings.json`（平铺格式，不动用户的正式设置），
          用它初始化全局 LLMManager。返回当前 provider 信息。
    """
    from backend.core.llm_manager import get_llm_manager, initialize_llm_manager
    from backend.core.local_presets import resolve_provider, LOCAL_PRESETS
    from backend.core.cloud_presets import resolve_cloud_preset
    from backend.core.path_utils import get_data_directory

    if override.is_empty():
        return get_llm_manager().get_current_provider_info()

    base = get_llm_manager()  # 读取用户正式设置作为底稿（key 等）
    settings = dict(base.settings)
    settings.pop("llm_provider_preset", None)
    settings.pop("cloud_preset", None)

    provider_in = (override.provider or settings.get("llm_provider") or "dashscope").lower()
    cloud = resolve_cloud_preset(provider_in, override.base_url)
    if cloud:
        provider, base_url, cloud_preset = cloud
        settings["llm_provider"] = provider_in
        settings["openai_base_url"] = base_url
        if override.model:
            settings["model_name"] = override.model
        elif (override.provider or "").lower() in (cloud_preset.key,):
            settings["model_name"] = cloud_preset.default_model
        if override.api_key is not None:
            settings[cloud_preset.api_key_setting] = override.api_key
    else:
        provider, base_url, preset = resolve_provider(provider_in, override.base_url or (settings.get("openai_base_url") if provider_in == "openai" else ""))
        settings["llm_provider"] = provider_in if preset else provider
        if provider == "openai":
            settings["openai_base_url"] = base_url
        if override.model:
            settings["model_name"] = override.model
        elif preset and LOCAL_PRESETS[preset].default_model and (override.provider or "").lower() in LOCAL_PRESETS:
            settings["model_name"] = LOCAL_PRESETS[preset].default_model
        if override.api_key is not None:
            key_field = {
                "dashscope": "dashscope_api_key", "openai": "openai_api_key",
                "gemini": "gemini_api_key", "siliconflow": "siliconflow_api_key",
                "deepseek": "deepseek_api_key",
                "kimi": "kimi_api_key", "glm": "glm_api_key", "grok": "grok_api_key", "infistar": "infistar_api_key", "api88": "api88_api_key", "apimart": "apimart_api_key", "cometapi": "cometapi_api_key", "novita": "novita_api_key", "poyo": "poyo_api_key",
                "seed": "seed_api_key",
            }.get(provider)
            if key_field:
                settings[key_field] = override.api_key

    cli_settings = get_data_directory() / "cli-settings.json"
    cli_settings.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    manager = initialize_llm_manager(cli_settings)
    info = manager.get_current_provider_info()
    if not info.get("available"):
        raise RuntimeError(
            f"LLM 提供商 {info.get('provider')} 未就绪：需要自备 API Key（或本机服务地址）。"
            f" 请设置环境变量 AUTOCLIP_API_KEY 并用 --provider / --base-url 指定（如 `AUTOCLIP_API_KEY=... autoclip run video.mp4 --provider openai`），"
            f"或使用免 API Key 链路 `autoclip ingest <video>` → `autoclip render <project_id> --plan plan.json`。"
        )
    return info


HEADLESS_LLM_HINT = (
    "请设置环境变量 AUTOCLIP_API_KEY 并用 `AUTOCLIP_API_KEY=... autoclip run <video> --provider openai --model gpt-4o-mini` 指定模型"
    "（或启动本机 Ollama / LM Studio），或使用免 API Key 零密钥链路："
    "`autoclip ingest <video> --srt <srt>` → `autoclip render <project_id> --plan plan.json`。"
)


def check_llm_connection() -> Dict[str, Any]:
    """用当前全局 LLMManager 发一条最短请求，返回 {ok, provider, model, error}."""
    from backend.core.llm_manager import get_llm_manager
    m = get_llm_manager()
    info = m.get_current_provider_info()
    if not m.current_provider:
        return {
            "ok": False,
            **info,
            "error": f"未配置 API Key。需要自备密钥：{HEADLESS_LLM_HINT}",
        }
    base_url = info.get("base_url")
    if base_url:
        # 本地 / 自建服务先探一下地址，避免 SDK 重试半天只留下一句「连接失败」
        try:
            import httpx
            from backend.core.llm_providers import is_local_url
            httpx.get(f"{base_url.rstrip('/')}/models", timeout=2.0, headers={"Authorization": "Bearer EMPTY"},
                      trust_env=not is_local_url(base_url))
        except Exception as e:  # noqa: BLE001
            from backend.core.local_presets import LOCAL_PRESETS
            preset = LOCAL_PRESETS.get(info.get("provider") or "")
            tip = f"请先启动 {preset.display_name.split('（')[0]}（{preset.docs_url}）" if preset else "请检查地址是否正确、服务是否已启动"
            return {"ok": False, **info, "error": f"{base_url} 不可达：{type(e).__name__}。{tip}"}
    from backend.core.local_presets import context_hint_for
    hint = context_hint_for(m.settings)
    try:
        ok = bool(m.current_provider.test_connection())
        return {
            "ok": ok,
            **info,
            "error": None if ok else f"连接测试失败。请核对环境变量 AUTOCLIP_API_KEY / 提供商 / 模型名后重试；{HEADLESS_LLM_HINT}",
            **({"context_hint": hint} if hint else {}),
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, **info, "error": str(e)[:300]}


# ---------------------------------------------------------------- project ---
@dataclass
class RunRequest:
    video: Path
    srt: Optional[Path] = None
    name: Optional[str] = None
    category: str = "default"
    min_score: Optional[float] = None
    whisper_model: str = "base"
    register_db: bool = True
    project_id: str = field(default_factory=lambda: str(uuid.uuid4()))


def _write_project_json(project_dir: Path, req: RunRequest, extra: Optional[Dict[str, Any]] = None) -> None:
    """`DataSyncService` 会读 project.json 拿名字；顺手把来源记下来。"""
    meta = {
        "project_name": req.name or req.video.stem,
        "description": f"由 autoclip CLI 从 {req.video} 创建",
        "created_at": datetime.now().isoformat(),
        "source": {"video": str(req.video), "srt": str(req.srt) if req.srt else None, "via": "cli"},
        "video_category": req.category,
        **(extra or {}),
    }
    (project_dir / "project.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _register_project(req: RunRequest, video_path: Path) -> None:
    """在 SQLite 里建项目行，这样桌面应用首页能直接看到并进入详情页。"""
    from backend.core.database import SessionLocal, create_tables
    from backend.models.project import Project, ProjectStatus, ProjectType

    create_tables()
    db = SessionLocal()
    try:
        if db.query(Project).filter(Project.id == req.project_id).first():
            return
        try:
            ptype = ProjectType(req.category)
        except ValueError:
            ptype = ProjectType.DEFAULT if hasattr(ProjectType, "DEFAULT") else list(ProjectType)[0]
        thumbnail = None
        try:
            # 桌面首页卡片要缩略图；和上传流程一样用 ffmpeg 抽一帧转 base64
            from backend.utils.thumbnail_generator import generate_project_thumbnail
            thumbnail = generate_project_thumbnail(req.project_id, video_path)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"缩略图生成失败: {e}")
        project = Project(
            id=req.project_id,
            name=req.name or req.video.stem,
            description=f"由 autoclip CLI 从 {req.video.name} 创建",
            project_type=ptype,
            status=ProjectStatus.PROCESSING,
            video_path=str(video_path),
            thumbnail=thumbnail,
            processing_config={"source": "cli"},
            project_metadata={"source_url": None, "via": "cli", "original_video": str(req.video), "input_origin": "file"},
        )
        db.add(project)
        db.commit()
        try:
            from backend.services.diagnostics.source import record_input_origin
            record_input_origin(str(project.id), "file")
        except Exception:  # noqa: BLE001 - CLI import still proceeds if the diagnostics note cannot be written
            logger.warning("input origin was not recorded", exc_info=True)
    finally:
        db.close()


def _set_project_status(project_id: str, status: str, error: Optional[str] = None, error_code: Optional[str] = None) -> None:
    try:
        from backend.core.database import SessionLocal
        from backend.models.project import Project, ProjectStatus

        db = SessionLocal()
        try:
            p = db.query(Project).filter(Project.id == project_id).first()
            if not p:
                return
            p.status = ProjectStatus(status)
            p.updated_at = datetime.utcnow()
            if status == "completed":
                p.completed_at = datetime.utcnow()
            if error is not None:
                # Project 表没有 error_message 列；CLI 路径也不建 Task 行，所以记到 metadata，
                # ProjectService.latest_error_message 会回退读它，桌面首页 / 详情页照样能看到原因
                meta = dict(p.project_metadata or {})
                meta["last_error"] = error[:2000]
                if error_code:
                    meta["last_error_code"] = error_code
                p.project_metadata = meta
            db.commit()
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"更新项目状态失败: {e}")


def prepare_project(req: RunRequest, link: bool = True) -> Path:
    """
    CLI / MCP 建项入口：先跑 1.5.7 门禁（content 路线），再把视频放进 raw/（见 place_video）。
    返回 raw 里的视频路径。
    """
    _resolve_inputs(req)
    from backend.services.studio import preflight
    # The pipeline only sees the SRT copied below (explicit --srt), so a stray input.srt next to the
    # source does not count; the content route always transcribes, whatever the global analysis mode.
    preflight.check(preflight.ResolvedInputs(req.video, req.srt, entry='content'))
    return _place_resolved(req, link)


def _resolve_inputs(req: RunRequest) -> None:
    req.video = req.video.expanduser().resolve()
    if not req.video.exists():
        raise FileNotFoundError(f"视频不存在: {req.video}")
    if req.srt:
        req.srt = req.srt.expanduser().resolve()
        if not req.srt.exists():
            raise FileNotFoundError(f"字幕不存在: {req.srt}")


def place_video(req: RunRequest, link: bool = True) -> Path:
    """
    建项目目录、把视频放进 raw/（默认硬链接，失败则复制；`link=False` 强制复制）。不做门禁：
    调用方（prepare_project、quick output）各自在建项入口判一次（ ）。
    """
    _resolve_inputs(req)
    return _place_resolved(req, link)


def _place_resolved(req: RunRequest, link: bool) -> Path:
    from backend.core.path_utils import get_project_directory
    project_dir = get_project_directory(req.project_id)
    raw_dir = project_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    target = raw_dir / f"input{req.video.suffix.lower() or '.mp4'}"
    if not target.exists():
        linked = False
        if link:
            try:
                os.link(req.video, target)
                linked = True
            except OSError:
                linked = False
        if not linked:
            shutil.copy2(req.video, target)
    if req.srt:
        srt_target = raw_dir / "input.srt"
        if not srt_target.exists():
            shutil.copy2(req.srt, srt_target)
    _write_project_json(project_dir, req)
    if req.register_db:
        _register_project(req, target)
    return target


ProgressFn = Callable[[Dict[str, Any]], None]


def run_pipeline(req: RunRequest, video_in_raw: Path, on_progress: Optional[ProgressFn] = None) -> Dict[str, Any]:
    """同步跑完整条流水线（阻塞）。返回 adapter 的结果 dict（status: succeeded / failed）。"""
    from backend.services.simple_progress import add_progress_listener, remove_progress_listener
    from backend.services.simple_pipeline_adapter import SimplePipelineAdapter

    import backend.pipeline.step3_scoring as step3
    # CLI 显式给的阈值优先于设置页；没给就让 step3 自己读设置页 / 默认值
    step3.MIN_SCORE_OVERRIDE = float(req.min_score) if req.min_score is not None else None

    srt_in_raw = video_in_raw.parent / "input.srt"
    srt_arg = str(srt_in_raw) if srt_in_raw.exists() else ""

    listener = None
    if on_progress:
        def listener(payload: Dict[str, Any]) -> None:  # noqa: E306
            if payload.get("project_id") == req.project_id:
                on_progress(payload)
        add_progress_listener(listener)
    try:
        adapter = SimplePipelineAdapter(req.project_id, task_id=f"cli-{req.project_id[:8]}")
        result = asyncio.run(adapter.process_project_sync(str(video_in_raw), srt_arg))
    finally:
        if listener:
            remove_progress_listener(listener)

    if req.register_db:
        if result.get("status") == "succeeded":
            _set_project_status(req.project_id, "completed")
        else:
            _set_project_status(req.project_id, "failed", result.get("error"), result.get("error_code"))
    return result


# ---------------------------------------------------------------- results ---
def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def normalize_score(score: Any) -> Optional[int]:
    """流水线评分有 0–1 / 0–10 两种口径，统一成 0–100 整数（与前端 ClipCard 一致）。"""
    if not isinstance(score, (int, float)):
        return None
    s = float(score)
    if s <= 1:
        s *= 100
    elif s <= 10:
        s *= 10
    return int(round(max(0, min(100, s))))


def summarize_project(project_id: str) -> Dict[str, Any]:
    """从项目目录读出切片 / 合集 / 文件路径，给 CLI --json 和 MCP 返回。"""
    from backend.core.path_utils import get_projects_directory

    project_dir = get_projects_directory() / project_id
    if not project_dir.exists():
        raise FileNotFoundError(f"项目不存在: {project_id}")
    meta_dir = project_dir / "metadata"
    out_dir = project_dir / "output"
    project_meta = _load_json(project_dir / "project.json", {})
    if not project_meta.get("project_name"):
        row = _db_projects().get(project_id)
        if row:
            project_meta["project_name"] = row.get("name")
    clips_meta: List[Dict[str, Any]] = _load_json(meta_dir / "clips_metadata.json", [])
    collections_meta: List[Dict[str, Any]] = _load_json(meta_dir / "collections_metadata.json", [])
    video_out = _load_json(out_dir / "step6_video_output.json", {})
    clip_paths: List[str] = video_out.get("clip_paths", []) or []
    collection_paths: List[str] = video_out.get("collection_paths", []) or []

    def find_path(prefix: str, pool: List[str]) -> Optional[str]:
        for p in pool:
            if Path(p).name.startswith(prefix):
                return p
        return None

    clips = []
    for c in clips_meta:
        cid = str(c.get("id"))
        clips.append({
            "id": cid,
            "title": c.get("generated_title") or c.get("title") or c.get("outline"),
            "outline": c.get("outline"),
            "start_time": c.get("start_time"),
            "end_time": c.get("end_time"),
            "score": c.get("final_score"),
            "score_100": normalize_score(c.get("final_score")),
            "reason": c.get("recommend_reason"),
            "file": find_path(f"{cid}_", clip_paths),
        })
    clips.sort(key=lambda x: -(x["score_100"] or 0))
    collections = []
    for col in collections_meta:
        title = col.get("collection_title") or ""
        collections.append({
            "id": str(col.get("id")),
            "title": title,
            "summary": col.get("collection_summary"),
            "clip_ids": [str(x) for x in col.get("clip_ids", [])],
            "file": next((p for p in collection_paths if title and title[:12] in Path(p).name), None),
        })
    return {
        "project_id": project_id,
        "name": project_meta.get("project_name") or project_id[:8],
        "project_dir": str(project_dir),
        "clips_dir": str(out_dir / "clips"),
        "collections_dir": str(out_dir / "collections"),
        "clips": clips,
        "collections": collections,
        "counts": {"clips": len(clips), "collections": len(collections)},
        "source": project_meta.get("source"),
    }


def _db_projects() -> Dict[str, Dict[str, Any]]:
    """SQLite 里的项目（桌面应用建的项目没有 project.json，名字 / 状态在这里）。读不到就返回空。"""
    try:
        from backend.core.database import SessionLocal
        from backend.models.project import Project

        db = SessionLocal()
        try:
            rows = db.query(Project).all()
            out = {}
            for p in rows:
                status = p.status.value if hasattr(p.status, "value") else str(p.status or "")
                out[p.id] = {"name": p.name, "status": status.lower(), "video_path": p.video_path,
                             "clips": len(getattr(p, "clips", []) or [])}
            return out
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"读取数据库项目失败: {e}")
        return {}


def list_projects(limit: int = 50) -> List[Dict[str, Any]]:
    """数据目录下的项目（按修改时间倒序），名字 / 状态优先取 SQLite，其次看文件。"""
    from backend.core.path_utils import get_projects_directory

    db_rows = _db_projects()
    items = []
    for d in get_projects_directory().iterdir():
        if not d.is_dir():
            continue
        meta = _load_json(d / "project.json", {})
        clips = _load_json(d / "metadata" / "clips_metadata.json", [])
        video_out = _load_json(d / "output" / "step6_video_output.json", {})
        fs_status = "completed" if video_out.get("clip_paths") else ("processed" if clips else "pending")
        row = db_rows.get(d.name, {})
        items.append({
            "project_id": d.name,
            "name": meta.get("project_name") or row.get("name") or d.name[:8],
            "status": row.get("status") or fs_status,
            "clips": len(clips) or row.get("clips", 0),
            "updated_at": datetime.fromtimestamp(d.stat().st_mtime).isoformat(timespec="seconds"),
            "via": (meta.get("source") or {}).get("via") if isinstance(meta.get("source"), dict) else None,
        })
    items.sort(key=lambda x: x["updated_at"], reverse=True)
    return items[:limit]


# ---------------------------------------------------------------- doctor ---
def _ffmpeg_has_libass(ffmpeg_bin: str) -> bool:
    """Return True when the ffmpeg binary has libass (subtitles/ass filter) compiled in."""
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        return bool(re.search(r"\b(?:subtitles|ass)\b", out))
    except Exception:  # noqa: BLE001
        return False


def environment_report() -> Dict[str, Any]:
    """ffmpeg / whisper 运行时 / LLM 配置 / 数据目录一览，给 `autoclip doctor` 和 MCP 用。"""
    from backend.core.path_utils import get_data_directory
    from backend.services import whisper_runtime

    report: Dict[str, Any] = {"data_dir": str(get_data_directory()), "python": sys.version.split()[0]}
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path
        ff = get_ffmpeg_path()
        exists = bool(ff and (Path(ff).exists() or shutil.which(ff)))
        if not exists:
            report["ffmpeg"] = {"ok": False, "path": ff, "libass": False, "error": "未找到 ffmpeg"}
        else:
            has_libass = _ffmpeg_has_libass(ff)
            if has_libass:
                report["ffmpeg"] = {"ok": True, "path": ff, "libass": True}
            else:
                report["ffmpeg"] = {
                    "ok": False,
                    "path": ff,
                    "libass": False,
                    "error": (
                        f"{ff} 缺少 libass（subtitles/ass 滤镜），无法烧录字幕。"
                        "macOS 建议下载内置静态 FFmpeg 的 AutoClip 桌面版，或运行 "
                        "brew install homebrew-ffmpeg/ffmpeg/ffmpeg --with-libass"
                    ),
                }
    except Exception as e:  # noqa: BLE001
        report["ffmpeg"] = {"ok": False, "libass": False, "error": str(e)}
    try:
        st = whisper_runtime.get_status()
        report["whisper"] = {"ok": st.get("status") == "installed", "status": st.get("status"), "models_dir": str(whisper_runtime.get_models_dir())}
    except Exception as e:  # noqa: BLE001
        report["whisper"] = {"ok": False, "error": str(e)}
    try:
        from backend.services import packaging_runtime

        pst = packaging_runtime.get_status()
        browser_info = pst.get("browser") if isinstance(pst.get("browser"), dict) else {}
        browser_ready = bool(browser_info.get("ready", False))
        pkg_installed = bool(packaging_runtime.is_installed())
        pkg_ok = bool(pkg_installed and browser_ready)
        pw_version = None
        if pkg_installed:
            try:
                import importlib.metadata

                packaging_runtime.ensure_on_path()
                pw_version = importlib.metadata.version("playwright")
            except Exception:  # noqa: BLE001
                pw_version = None
        report["packaging"] = {
            "ok": pkg_ok,
            "status": pst.get("status") or ("installed" if pkg_ok else "not_installed"),
            "installed": pkg_installed,
            "browser_ready": browser_ready,
            "playwright_version": pw_version,
            "install_command": "autoclip runtime install packaging",
        }
    except Exception as e:  # noqa: BLE001
        report["packaging"] = {
            "ok": False,
            "status": "error",
            "installed": False,
            "browser_ready": False,
            "playwright_version": None,
            "install_command": "autoclip runtime install packaging",
            "error": str(e),
        }
    report["llm"] = check_llm_connection()
    ff_ok = bool(report["ffmpeg"].get("ok"))
    pkg_ready = bool(report["packaging"].get("ok"))
    report["zero_key_render"] = {
        "ok": ff_ok,
        "html_templates_ready": bool(ff_ok and pkg_ready),
        "note": (
            "自带 SRT 时无需 LLM API Key：可直接运行 `autoclip ingest <video> --srt <srt>` → `autoclip render <project_id> --plan plan.json`"
            + ("" if pkg_ready else "（HTML/V3 模板需先运行 `autoclip runtime install packaging`）")
        ),
    }
    try:
        # Same visual check as the app's readiness (capability=auto resolves like the pipeline).
        from backend.services import ai_model_settings as ai_models
        from backend.services.studio.readiness import _visual
        report["visual"] = _visual(ai_models.for_editing())
    except Exception as e:  # noqa: BLE001
        report["visual"] = {"ok": False, "error": type(e).__name__}
    return report


def as_dict(obj: Any) -> Dict[str, Any]:
    return asdict(obj) if hasattr(obj, "__dataclass_fields__") else dict(obj)
