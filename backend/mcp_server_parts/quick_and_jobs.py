"""Core MCP tools: version, zero-key prepare/render, recordings scan, quick output, and legacy clip jobs."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend import __version__
from backend.services.local_runner import LLMOverride, RunRequest

try:  # mcp 2.x
    from mcp.server.mcpserver import Context  # type: ignore
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import Context  # type: ignore

logger = logging.getLogger("backend.mcp_server")


def _mcp():
    from backend import mcp_server

    return mcp_server


def get_version() -> Dict[str, Any]:
    return {"version": __version__}


def prepare_media_tool(
    source: str,
    name: Optional[str] = None,
    srt_path: Optional[str] = None,
    browser: Optional[str] = None,
    transcribe: bool = True,
    extract_keyframes: bool = False,
) -> Dict[str, Any]:
    from backend.services import zero_key_pipeline

    try:
        return zero_key_pipeline.prepare_media(
            source,
            name=name,
            srt_path=srt_path,
            browser=browser,
            transcribe=transcribe,
            extract_keyframes=extract_keyframes,
        )
    except (ValueError, FileNotFoundError) as error:
        return {"ok": False, "error_code": "invalid_input", "error": str(error), "llm_calls": 0}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error_code": "failed", "error": str(error), "llm_calls": 0}


def render_from_plan_tool(
    project_id: str,
    clips: List[Dict[str, Any]],
    platforms: Optional[List[str]] = None,
    template: Optional[str] = None,
    subtitles: bool = True,
    brand_outro: bool = False,
    export_kits: bool = True,
    portrait_layout: str = "auto",
) -> Dict[str, Any]:
    from backend.services import zero_key_pipeline

    try:
        return zero_key_pipeline.render_from_plan(
            project_id,
            {
                "clips": clips,
                "platforms": platforms or ["douyin"],
                "template": template,
                "subtitles": subtitles,
                "brand_outro": brand_outro,
                "portrait_layout": portrait_layout,
            },
            export_kits=export_kits,
        )
    except (ValueError, FileNotFoundError) as error:
        return {"ok": False, "error_code": "invalid_input", "error": str(error), "llm_calls": 0}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error_code": "failed", "error": str(error), "llm_calls": 0}


def list_recordings(
    directory: Optional[str] = None,
    limit: int = 10,
    since_hours: Optional[float] = None,
) -> Dict[str, Any]:
    from datetime import datetime, timezone

    video_exts = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv"}
    candidates: List[Path] = []
    if directory and directory.strip():
        candidates.append(Path(directory).expanduser())
    else:
        try:
            from backend.services.obs import settings as obs_settings

            obs_dir = (obs_settings.read() or {}).get("directory")
            if isinstance(obs_dir, str) and obs_dir.strip():
                candidates.append(Path(obs_dir).expanduser())
        except Exception:  # noqa: BLE001
            pass
        home = Path.home()
        candidates.extend([home / "Movies", home / "Videos"])

    target_dir: Optional[Path] = None
    for cand in candidates:
        try:
            resolved = cand.resolve()
            if resolved.is_dir():
                target_dir = resolved
                break
        except OSError:
            continue

    if target_dir is None:
        return {
            "ok": False,
            "error_code": "invalid_input",
            "error": "未找到可用的录屏目录，请显式传入 directory 参数（例如 OBS 设置中的录像路径）。",
            "recordings": [],
        }

    cap = max(1, min(int(limit or 10), 50))
    now_ts = time.time()
    cutoff_ts = now_ts - float(since_hours) * 3600.0 if since_hours is not None else None
    found: List[tuple[float, Dict[str, Any]]] = []
    try:
        for entry in target_dir.iterdir():
            if not entry.is_file() or entry.suffix.lower() not in video_exts:
                continue
            stat = entry.stat()
            if cutoff_ts is not None and stat.st_mtime < cutoff_ts:
                continue
            found.append(
                (
                    stat.st_mtime,
                    {
                        "name": entry.name,
                        "path": str(entry.resolve()),
                        "size_mb": round(stat.st_size / (1024 * 1024), 2),
                        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                        "age_hours": round(max(0.0, (now_ts - stat.st_mtime) / 3600.0), 2),
                    },
                )
            )
    except OSError as error:
        return {"ok": False, "error_code": "failed", "error": str(error), "recordings": []}

    found.sort(key=lambda pair: pair[0], reverse=True)
    return {
        "ok": True,
        "directory": str(target_dir),
        "count": len(found[:cap]),
        "recordings": [item for _, item in found[:cap]],
    }


def start_quick_output(
    source: str,
    platforms: Optional[List[str]] = None,
    name: Optional[str] = None,
    srt_path: Optional[str] = None,
    instruction: str = "",
    browser: Optional[str] = None,
    portrait_style: str = "auto",
    template: Optional[str] = None,
    goal: str = "auto",
    replay_source: Optional[str] = None,
    max_clips: Optional[int] = None,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    portrait_layout: str = "auto",
) -> Dict[str, Any]:
    from backend.services import mcp_jobs
    from backend.services import quick_output_runner as quick
    from backend.services.studio.template_choice import style_for_request

    try:
        project_id = quick.start(
            source,
            platforms or ["douyin"],
            name=name,
            srt_path=srt_path,
            instruction=instruction,
            browser=browser,
            portrait_style=portrait_style,
            template=template,
            goal=goal,
            replay_source=replay_source,
            max_clips=max_clips,
            start_sec=start_sec,
            end_sec=end_sec,
            portrait_layout=portrait_layout,
        )
    except quick.StyleDisabled as error:
        return {
            "ok": False,
            "error_code": "disabled",
            "error": str(error),
            **mcp_jobs.progress_fields(status="failed"),
        }
    except (ValueError, FileNotFoundError) as error:
        return {
            "ok": False,
            "error_code": "invalid_input",
            "error": str(error),
            **mcp_jobs.progress_fields(status="failed"),
        }
    mcp_jobs.write_job(project_id, status="running", progress=0, stage="screening", kind="quick", error_code="none")
    record = mcp_jobs.read_job(project_id) or {}
    return {
        "ok": True,
        "version": __version__,
        "project_id": project_id,
        **style_for_request(template),
        **mcp_jobs.progress_fields(status="running", progress=0, stage="screening", started_at=record.get("started_at")),
    }


def get_quick_output_status(project_id: str, export_kits: bool = False) -> Dict[str, Any]:
    from backend.services import mcp_jobs
    from backend.services import quick_output_runner as quick

    if not mcp_jobs.valid_id(project_id):
        return mcp_jobs.lookup(project_id)
    try:
        result = quick.status(project_id, export_kits=export_kits)
    except FileNotFoundError:
        return mcp_jobs.lookup(project_id)
    except ValueError as error:
        return {
            "ok": False,
            "project_id": project_id,
            "error_code": "invalid_input",
            "error": str(error),
            **mcp_jobs.progress_fields(status="unknown"),
        }
    view = mcp_jobs.progress_fields(
        status=result.get("status") or "unknown",
        progress=result.get("progress"),
        stage=result.get("stage") or result.get("phase"),
    )
    view.update(result)
    return {"ok": result.get("status") not in ("failed", "unknown", "interrupted", "cancelled"), **view}


def _job_update(project_id: str, **fields: Any) -> None:
    m = _mcp()
    with m._jobs_lock:
        m._jobs.setdefault(project_id, {})
        m._jobs[project_id].update(fields)
        snapshot = dict(m._jobs[project_id])
    from backend.services import mcp_jobs

    mcp_jobs.write_job(
        project_id,
        status=snapshot.get("status"),
        progress=snapshot.get("percent", snapshot.get("progress")),
        stage=snapshot.get("stage"),
        kind=snapshot.get("kind") or "clip",
        result=snapshot.get("result"),
        error_code=snapshot.get("error_code"),
    )


def _run_job(req: RunRequest, override: LLMOverride, link: bool) -> Dict[str, Any]:
    """阻塞执行；在线程里调用。"""
    from backend.services.local_runner import configure_llm, prepare_project, run_pipeline, summarize_project
    from backend.services.studio.preflight import SourceRejected
    from backend.services.studio.readiness import TranscriptionNotReady

    m = _mcp()
    with m._pipeline_lock:
        try:
            info = configure_llm(override)
            video_in_raw = prepare_project(req, link=link)
            m._job_update(req.project_id, status="running", llm=info, percent=0, stage="INGEST", message="开始")

            def on_progress(p: Dict[str, Any]) -> None:
                m._job_update(
                    req.project_id, percent=p.get("percent", 0), stage=p.get("stage"), message=p.get("message")
                )

            result = run_pipeline(req, video_in_raw, on_progress=on_progress)
            if result.get("status") != "succeeded":
                from backend.services.mcp_telemetry import normalize_error

                m._job_update(
                    req.project_id,
                    status="failed",
                    error_code=normalize_error(result.get("error_code"), ok=False),
                    error=result.get("error") or "处理失败",
                )
                return m._jobs[req.project_id]
            summary = summarize_project(req.project_id)
            m._job_update(
                req.project_id,
                status="completed",
                percent=100,
                stage="DONE",
                message="完成",
                error_code="none",
                result=summary,
            )
            return m._jobs[req.project_id]
        except SourceRejected as e:
            m._job_update(req.project_id, status="failed", error_code=e.code, error=str(e)[:500])
            return m._jobs[req.project_id]
        except TranscriptionNotReady as e:
            m._job_update(req.project_id, status="failed", error_code="invalid_input", error=str(e)[:500])
            return m._jobs[req.project_id]
        except Exception as e:  # noqa: BLE001
            logger.exception("MCP 任务失败")
            m._job_update(req.project_id, status="failed", error_code="failed", error=str(e)[:500])
            return m._jobs[req.project_id]


def _make_request(
    video_path: str, srt_path: Optional[str], name: Optional[str], category: str, min_score: Optional[float]
) -> RunRequest:
    return RunRequest(
        video=Path(video_path),
        srt=Path(srt_path) if srt_path else None,
        name=name,
        category=category or "default",
        min_score=min_score,
    )


def _env_api_key() -> Optional[str]:
    raw = (os.getenv("AUTOCLIP_API_KEY") or "").strip()
    if not raw or (raw.startswith("${") and raw.endswith("}")):
        return None
    return raw


def _make_override(provider: Optional[str], model: Optional[str], base_url: Optional[str]) -> LLMOverride:
    return LLMOverride(provider=provider, model=model, base_url=base_url, api_key=_mcp()._env_api_key())


async def clip_video(
    video_path: str,
    ctx: Context,
    srt_path: Optional[str] = None,
    name: Optional[str] = None,
    category: str = "default",
    min_score: Optional[float] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    m = _mcp()
    req = m._make_request(video_path, srt_path, name, category, min_score)
    override = m._make_override(provider, model, base_url)
    m._job_update(req.project_id, status="queued", percent=0, video=str(req.video))

    task = asyncio.create_task(asyncio.to_thread(m._run_job, req, override, True))
    last_percent = -1
    while not task.done():
        await asyncio.sleep(1.0)
        job = m._jobs.get(req.project_id, {})
        pct = int(job.get("percent") or 0)
        if pct != last_percent:
            last_percent = pct
            try:
                await ctx.report_progress(pct, 100, f"{job.get('stage', '')} {job.get('message', '')}".strip())
            except Exception:  # noqa: BLE001
                pass
    job = task.result()
    if job.get("status") != "completed":
        return {
            "ok": False,
            "project_id": req.project_id,
            "error_code": job.get("error_code") or "failed",
            "error": job.get("error", "处理失败"),
        }
    return {"ok": True, **job["result"], "llm": job.get("llm")}


def start_clip_job(
    video_path: str,
    srt_path: Optional[str] = None,
    name: Optional[str] = None,
    category: str = "default",
    min_score: Optional[float] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.services import mcp_jobs

    m = _mcp()
    req = m._make_request(video_path, srt_path, name, category, min_score)
    if not req.video.expanduser().exists():
        return {
            "ok": False,
            "error_code": "invalid_input",
            "error": f"视频不存在: {req.video}",
            **mcp_jobs.progress_fields(status="failed"),
        }
    override = m._make_override(provider, model, base_url)
    m._job_update(req.project_id, status="queued", percent=0, stage="queued", video=str(req.video))
    record = mcp_jobs.read_job(req.project_id) or {}
    t = threading.Thread(
        target=m._run_job, args=(req, override, True), daemon=True, name=f"autoclip-{req.project_id[:8]}"
    )
    t.start()
    return {
        "ok": True,
        "project_id": req.project_id,
        "hint": "用 get_job_status 轮询，间隔见 poll_after_sec。",
        **mcp_jobs.progress_fields(status="queued", progress=0, stage="queued", started_at=record.get("started_at")),
    }


def get_job_status(project_id: str) -> Dict[str, Any]:
    from backend.services import mcp_jobs

    return mcp_jobs.lookup(project_id)


def get_project(project_id: str) -> Dict[str, Any]:
    from backend.services.local_runner import summarize_project

    try:
        return {"ok": True, **summarize_project(project_id)}
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


def list_projects(limit: int = 20) -> List[Dict[str, Any]]:
    from backend.services.local_runner import list_projects as _list

    return _list(limit=limit)


def list_providers() -> Dict[str, Any]:
    from backend.core.llm_manager import get_llm_manager
    from backend.core.local_presets import presets_as_dicts

    return {
        "current": get_llm_manager().get_current_provider_info(),
        "cloud": [
            "dashscope",
            "openai",
            "gemini",
            "deepseek",
            "seed",
            "kimi",
            "glm",
            "grok",
            "infistar",
            "api88",
            "apimart",
            "cometapi",
            "novita",
        ],
        "local_presets": presets_as_dicts(),
    }


def register_core_tools(server: Any) -> None:
    server.tool(name="get_version", description="读取 AutoClip CLI / MCP 的版本号，核对同事的测试环境。")(get_version)
    server.tool(
        name="prepare_media",
        description="零 API Key 预处理（不调用任何 LLM）：导入本地视频或 HTTPS YouTube/B 站链接，执行本地转写并返回 project_id、视频时长、srt_path 与字幕分段，供当前 Agent 用自身订阅额度分析高光后再调用 render_from_plan 出片。",
    )(prepare_media_tool)
    server.tool(
        name="render_from_plan",
        description=(
            "零 API Key 出片（不调用任何 LLM）：接收当前 Agent 生成的 clips 切片方案（每条含 title、start、end 或 scenes，"
            "以及可选 hook/burn_hook/cover_title/caption/tags；hook 默认仅作封面/文案元数据，不烧进视频开头，需烧录时显式设 burn_hook=true "
            "且会自动与前 4.5 秒字幕去重）。按 platforms 与 template 本地渲染成片、默认排版封面与 ZIP 发布包；"
            "template 支持全部内置与 370+ 云端目录模板按需自动下载安装，省略时自动匹配推荐模板，传 classic 可显式关闭包装。"
            "portrait_layout（auto/crop/blur）：crop 自动启用说话人追踪与双人全景防裁切，blur 保留完整画面适合录屏/PPT/图表。"
        ),
    )(render_from_plan_tool)
    server.tool(
        name="list_recordings",
        description="只读扫描本机 OBS 录屏或指定目录下的视频文件，按修改时间倒序返回绝对路径、大小与时长线索。适合「扫描昨晚的 OBS 录屏」等一句话场景。",
    )(list_recordings)
    server.tool(
        name="start_quick_output",
        description="一键出片：本地视频或 HTTPS 的 YouTube / B 站链接，按 platforms 自动制作视频、封面和发布文案。支持 goal（auto/content/highlight/promo）、replay_source（obs/twitch_file 等游戏直播录屏源）、max_clips（1-20 数量上限）、start_sec/end_sec（超长录屏时间窗口）、portrait_layout（auto/crop/blur）以及 template（editorial/street/news/cinema/classic 及云端已安装模板，需 mcp_v2_tools 打开）。立即返回 project_id，之后用 get_quick_output_status 查询。",
    )(start_quick_output)
    server.tool(
        name="get_quick_output_status",
        description="查询一键出片状态。返回 progress、stage、eta、poll_after_sec，以及各平台的视频、封面和文案。完成后用 export_kits=true 获取发布包 ZIP 路径。查不到的任务是 unknown，进程不在是 interrupted。此工具不调用模型或启动制作。",
    )(get_quick_output_status)
    server.tool(
        name="clip_video",
        description=(
            "把一条本地视频切成高光片段（同步，耗时数分钟到数十分钟，期间会发进度）。"
            "返回切片列表（标题 / 起止时间 / 评分 / mp4 路径）与合集。"
            "provider 可选 dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / apimart / ollama / lmstudio；不填用桌面应用里已配置的模型。"
        ),
    )(clip_video)
    server.tool(
        name="start_clip_job",
        description="后台开始出片，立刻返回 project_id；之后用 get_job_status 轮询进度和结果。适合客户端对单次工具调用有超时限制的情况。",
    )(start_clip_job)
    server.tool(
        name="get_job_status",
        description="查询 start_clip_job 开始的任务。返回 progress、stage、eta、poll_after_sec。没有记录是 unknown，工作进程不在是 interrupted，不会把查不到的项目报成 completed。",
    )(get_job_status)
    server.tool(
        name="get_project",
        description="读取一个已处理项目的切片（标题 / 时间 / 评分 / 文件）、合集与输出目录。",
    )(get_project)
    server.tool(name="list_projects", description="列出最近的 AutoClip 项目（与桌面应用共用数据目录）。")(list_projects)
    server.tool(
        name="list_providers",
        description="可用的模型提供商与本地预设（ollama / lmstudio 的默认地址与模型），以及当前正在用的配置。",
    )(list_providers)
