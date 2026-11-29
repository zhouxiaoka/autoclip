"""
AutoClip MCP server（stdio）——让 Cursor / Claude Code / 任何 MCP 客户端直接调 AutoClip 出片。

启动：
    autoclip mcp                       # 装了包
    python -m backend.mcp_server       # 仓库内

客户端配置示例（Cursor `~/.cursor/mcp.json` / Claude `claude mcp add` / opencode）：
    { "mcpServers": { "autoclip": { "command": "autoclip", "args": ["mcp"] } } }
    或 { "command": "/path/to/autoclip/venv/bin/python", "args": ["-m", "backend.mcp_server"],
         "env": { "PYTHONPATH": "/path/to/autoclip" } }
    opencode（opencode.json；一条命令：`autoclip mcp install opencode`，见 docs/OPENCODE.md）：
    { "mcp": { "autoclip": { "type": "local", "command": ["autoclip", "mcp"], "enabled": true } } }

工具：
    clip_video          同步出片（几分钟到几十分钟，带进度通知）
    start_clip_job      后台出片，立刻返回 project_id
    get_job_status      查进度 / 拿结果
    get_project         已完成项目的切片、合集与文件路径
    list_projects       最近项目
    list_providers      可用模型提供商与本地预设（ollama / lmstudio）
    check_environment   ffmpeg / Whisper / 模型连接体检
    export_clip         渲可发布成片（9:16 / 字幕 / 标题卡）
    publish_clip        经 Upload-Post 发到 TikTok / Instagram / YouTube Shorts 等海外平台
    get_publish_status  查各平台发布结果
    list_publish_profiles  Upload-Post 里可用的 profile 与已连接平台

依赖 `mcp` Python SDK（requirements.txt 已含；兼容 1.x FastMCP 与 2.x MCPServer）。
"""
from __future__ import annotations

import asyncio
import logging
import inspect
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from backend import __version__

from backend.services.local_runner import (
    LLMOverride,
    RunRequest,
    configure_environment,
    setup_logging,
)

logger = logging.getLogger(__name__)

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server, Context  # type: ignore
except ImportError:  # mcp 1.x
    try:
        from mcp.server.fastmcp import FastMCP as _Server, Context  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise SystemExit("缺少 mcp SDK：pip install mcp") from e

INSTRUCTIONS = """AutoClip 把长视频自动制作成适合指定平台的视频、封面、发布文案和 ZIP 发布包。
优先用 start_quick_output + get_quick_output_status；platforms 支持 douyin、xiaohongshu、bilibili、tiktok、reels、shorts、youtube_long。
共用桌面的模型与片尾设置；没有字幕时自动转写。完成后 export_kits=true 获取发布包。
【零 API Key 模式（复用当前 Claude Code / Codex / Cursor / Gemini 订阅额度）】：
如果未配置 AUTOCLIP_API_KEY 且桌面端也没有配模型，直接走两步零模型调用链路：
1) 调用 prepare_media(source=...) 获取 project_id 与本地转写字幕 transcript_preview / srt_path（0 LLM 调用）；
2) 由你（当前宿主 Agent）自行阅读字幕选出高光片段、标题与发布文案；
3) 调用 render_from_plan(project_id=..., clips=[...], platforms=[...], template=...) 本地渲染成片、封面与发布包（0 LLM 调用）。
需要旧的原始切片 / 合集时，用户给一个本地视频路径 → 调 clip_video（或 start_clip_job + get_job_status 轮询）→
把返回的切片列表（标题 / 时间段 / 评分 / 文件路径）整理给用户。
没有字幕时会用本地 Whisper 转写，首次较慢。想省钱或离线：provider="ollama"（需本机装 Ollama）。
切片为 0 通常是评分阈值过高，用 min_score=0.5 重试。"""

server = _Server(
    name="autoclip",
    instructions=INSTRUCTIONS,
    **({'version': __version__} if 'version' in inspect.signature(_Server).parameters else {}),
)


@server.tool(name='get_version', description='读取 AutoClip CLI / MCP 的版本号，核对同事的测试环境。')
def get_version() -> Dict[str, Any]:
    return {'version': __version__}


@server.tool(
    name='prepare_media',
    description='零 API Key 预处理（不调用任何 LLM）：导入本地视频或 HTTPS YouTube/B 站链接，执行本地转写并返回 project_id、视频时长、srt_path 与字幕分段，供当前 Agent 用自身订阅额度分析高光后再调用 render_from_plan 出片。',
)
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
        return {'ok': False, 'error_code': 'invalid_input', 'error': str(error), 'llm_calls': 0}
    except Exception as error:  # noqa: BLE001
        return {'ok': False, 'error_code': 'failed', 'error': str(error), 'llm_calls': 0}


@server.tool(
    name='render_from_plan',
    description='零 API Key 出片（不调用任何 LLM）：接收当前 Agent 生成的 clips 切片方案（每条含 title、start、end 或 scenes，以及可选 hook/cover_title/caption/tags），按 platforms 与 template 本地渲染成片、默认排版封面与 ZIP 发布包。',
)
def render_from_plan_tool(
    project_id: str,
    clips: List[Dict[str, Any]],
    platforms: Optional[List[str]] = None,
    template: Optional[str] = None,
    subtitles: bool = True,
    brand_outro: bool = False,
    export_kits: bool = True,
) -> Dict[str, Any]:
    from backend.services import zero_key_pipeline
    try:
        return zero_key_pipeline.render_from_plan(
            project_id,
            {
                'clips': clips,
                'platforms': platforms or ['douyin'],
                'template': template,
                'subtitles': subtitles,
                'brand_outro': brand_outro,
            },
            export_kits=export_kits,
        )
    except (ValueError, FileNotFoundError) as error:
        return {'ok': False, 'error_code': 'invalid_input', 'error': str(error), 'llm_calls': 0}
    except Exception as error:  # noqa: BLE001
        return {'ok': False, 'error_code': 'failed', 'error': str(error), 'llm_calls': 0}


@server.tool(name='start_quick_output', description='一键出片：本地视频或 HTTPS 的 YouTube / B 站链接，按 platforms 自动制作视频、封面和发布文案。template 可选 editorial / street / news / cinema / classic，且只在 mcp_v2_tools 打开时接受；关闭时传了风格返回 disabled。返回的 template 是实际用的风格，requested_template 是请求值。共用桌面 AI 与片尾设置，立即返回 project_id；之后用 get_quick_output_status 查询。')
def start_quick_output(source: str, platforms: Optional[List[str]] = None, name: Optional[str] = None,
                       srt_path: Optional[str] = None, instruction: str = '', browser: Optional[str] = None,
                       portrait_style: str = 'auto', template: Optional[str] = None) -> Dict[str, Any]:
    from backend.services import mcp_jobs
    from backend.services import quick_output_runner as quick
    from backend.services.studio.template_choice import style_for_request
    try:
        project_id = quick.start(source, platforms or ['douyin'], name=name, srt_path=srt_path, instruction=instruction,
                                 browser=browser, portrait_style=portrait_style, template=template)
    except quick.StyleDisabled as error:
        return {'ok': False, 'error_code': 'disabled', 'error': str(error),
                **mcp_jobs.progress_fields(status='failed')}
    except (ValueError, FileNotFoundError) as error:
        return {'ok': False, 'error_code': 'invalid_input', 'error': str(error),
                **mcp_jobs.progress_fields(status='failed')}
    mcp_jobs.write_job(project_id, status='running', progress=0, stage='screening', kind='quick', error_code='none')
    record = mcp_jobs.read_job(project_id) or {}
    return {'ok': True, 'version': __version__, 'project_id': project_id,
            **style_for_request(template),
            **mcp_jobs.progress_fields(status='running', progress=0, stage='screening', started_at=record.get('started_at'))}


@server.tool(name='get_quick_output_status', description='查询一键出片状态。返回 progress、stage、eta、poll_after_sec，以及各平台的视频、封面和文案。完成后用 export_kits=true 获取发布包 ZIP 路径。查不到的任务是 unknown，进程不在是 interrupted。此工具不调用模型或启动制作。')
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
        return {'ok': False, 'project_id': project_id, 'error_code': 'invalid_input', 'error': str(error),
                **mcp_jobs.progress_fields(status='unknown')}
    view = mcp_jobs.progress_fields(status=result.get('status') or 'unknown', progress=result.get('progress'),
                                    stage=result.get('stage') or result.get('phase'))
    view.update(result)
    return {'ok': result.get('status') not in ('failed', 'unknown', 'interrupted', 'cancelled'), **view}

# ---------------------------------------------------------------- job registry ---
_jobs: Dict[str, Dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_pipeline_lock = threading.Lock()  # 全局 LLM 配置是进程级的，任务串行跑


def _job_update(project_id: str, **fields: Any) -> None:
    with _jobs_lock:
        _jobs.setdefault(project_id, {})
        _jobs[project_id].update(fields)
        snapshot = dict(_jobs[project_id])
    from backend.services import mcp_jobs
    mcp_jobs.write_job(
        project_id,
        status=snapshot.get('status'),
        progress=snapshot.get('percent', snapshot.get('progress')),
        stage=snapshot.get('stage'),
        kind=snapshot.get('kind') or 'clip',
        result=snapshot.get('result'),
        error_code=snapshot.get('error_code'),
    )


def _run_job(req: RunRequest, override: LLMOverride, link: bool) -> Dict[str, Any]:
    """阻塞执行；在线程里调用。"""
    from backend.services.local_runner import configure_llm, prepare_project, run_pipeline, summarize_project
    from backend.services.studio.readiness import TranscriptionNotReady
    from backend.services.studio.preflight import SourceRejected

    with _pipeline_lock:
        try:
            info = configure_llm(override)
            video_in_raw = prepare_project(req, link=link)
            _job_update(req.project_id, status="running", llm=info, percent=0, stage="INGEST", message="开始")

            def on_progress(p: Dict[str, Any]) -> None:
                _job_update(req.project_id, percent=p.get("percent", 0), stage=p.get("stage"), message=p.get("message"))

            result = run_pipeline(req, video_in_raw, on_progress=on_progress)
            if result.get("status") != "succeeded":
                from backend.services.mcp_telemetry import normalize_error
                # keep a source failure's own code (source_unreadable...), never fold it into "failed".
                _job_update(req.project_id, status="failed", error_code=normalize_error(result.get("error_code"), ok=False),
                            error=result.get("error") or "处理失败")
                return _jobs[req.project_id]
            summary = summarize_project(req.project_id)
            _job_update(req.project_id, status="completed", percent=100, stage="DONE", message="完成",
                        error_code="none", result=summary)
            return _jobs[req.project_id]
        except SourceRejected as e:  # #284: the source's own code, never folded into invalid_input / failed
            _job_update(req.project_id, status="failed", error_code=e.code, error=str(e)[:500])
            return _jobs[req.project_id]
        except TranscriptionNotReady as e:  # only the 1.5.7 gate; other ValueErrors are product failures
            _job_update(req.project_id, status="failed", error_code="invalid_input", error=str(e)[:500])
            return _jobs[req.project_id]
        except Exception as e:  # noqa: BLE001
            logger.exception("MCP 任务失败")
            _job_update(req.project_id, status="failed", error_code="failed", error=str(e)[:500])
            return _jobs[req.project_id]


def _make_request(video_path: str, srt_path: Optional[str], name: Optional[str], category: str,
                  min_score: Optional[float]) -> RunRequest:
    return RunRequest(
        video=Path(video_path),
        srt=Path(srt_path) if srt_path else None,
        name=name,
        category=category or "default",
        min_score=min_score,
    )


def _env_api_key() -> Optional[str]:
    raw = (os.getenv("AUTOCLIP_API_KEY") or "").strip()
    # Ignore unexpanded ${...} placeholders passed by MCP hosts (e.g. .mcp.json) so saved desktop settings win.
    if not raw or (raw.startswith("${") and raw.endswith("}")):
        return None
    return raw


def _make_override(provider: Optional[str], model: Optional[str], base_url: Optional[str]) -> LLMOverride:
    # The key stays in the environment. It is not a tool argument, so it is not copied into the agent transcript.
    return LLMOverride(provider=provider, model=model, base_url=base_url, api_key=_env_api_key())


# ---------------------------------------------------------------- tools ---
@server.tool(
    name="clip_video",
    description=(
        "把一条本地视频切成高光片段（同步，耗时数分钟到数十分钟，期间会发进度）。"
        "返回切片列表（标题 / 起止时间 / 评分 / mp4 路径）与合集。"
        "provider 可选 dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / apimart / ollama / lmstudio；不填用桌面应用里已配置的模型。"
    ),
)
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
    req = _make_request(video_path, srt_path, name, category, min_score)
    override = _make_override(provider, model, base_url)
    _job_update(req.project_id, status="queued", percent=0, video=str(req.video))

    task = asyncio.create_task(asyncio.to_thread(_run_job, req, override, True))
    last_percent = -1
    while not task.done():
        await asyncio.sleep(1.0)
        job = _jobs.get(req.project_id, {})
        pct = int(job.get("percent") or 0)
        if pct != last_percent:
            last_percent = pct
            try:
                await ctx.report_progress(pct, 100, f"{job.get('stage', '')} {job.get('message', '')}".strip())
            except Exception:  # noqa: BLE001
                pass
    job = task.result()
    if job.get("status") != "completed":
        return {"ok": False, "project_id": req.project_id, "error_code": job.get("error_code") or "failed",
                "error": job.get("error", "处理失败")}
    return {"ok": True, **job["result"], "llm": job.get("llm")}


@server.tool(
    name="start_clip_job",
    description="后台开始出片，立刻返回 project_id；之后用 get_job_status 轮询进度和结果。适合客户端对单次工具调用有超时限制的情况。",
)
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
    req = _make_request(video_path, srt_path, name, category, min_score)
    if not req.video.expanduser().exists():
        return {"ok": False, "error_code": "invalid_input", "error": f"视频不存在: {req.video}",
                **mcp_jobs.progress_fields(status="failed")}
    override = _make_override(provider, model, base_url)
    _job_update(req.project_id, status="queued", percent=0, stage="queued", video=str(req.video))
    record = mcp_jobs.read_job(req.project_id) or {}
    t = threading.Thread(target=_run_job, args=(req, override, True), daemon=True, name=f"autoclip-{req.project_id[:8]}")
    t.start()
    return {"ok": True, "project_id": req.project_id, "hint": "用 get_job_status 轮询，间隔见 poll_after_sec。",
            **mcp_jobs.progress_fields(status="queued", progress=0, stage="queued", started_at=record.get("started_at"))}


@server.tool(name="get_job_status", description="查询 start_clip_job 开始的任务。返回 progress、stage、eta、poll_after_sec。没有记录是 unknown，工作进程不在是 interrupted，不会把查不到的项目报成 completed。")
def get_job_status(project_id: str) -> Dict[str, Any]:
    from backend.services import mcp_jobs
    return mcp_jobs.lookup(project_id)


@server.tool(name="get_project", description="读取一个已处理项目的切片（标题 / 时间 / 评分 / 文件）、合集与输出目录。")
def get_project(project_id: str) -> Dict[str, Any]:
    from backend.services.local_runner import summarize_project

    try:
        return {"ok": True, **summarize_project(project_id)}
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


@server.tool(name="list_projects", description="列出最近的 AutoClip 项目（与桌面应用共用数据目录）。")
def list_projects(limit: int = 20) -> List[Dict[str, Any]]:
    from backend.services.local_runner import list_projects as _list

    return _list(limit=limit)


@server.tool(name="list_providers", description="可用的模型提供商与本地预设（ollama / lmstudio 的默认地址与模型），以及当前正在用的配置。")
def list_providers() -> Dict[str, Any]:
    from backend.core.llm_manager import get_llm_manager
    from backend.core.local_presets import presets_as_dicts

    return {
        "current": get_llm_manager().get_current_provider_info(),
        "cloud": ["dashscope", "openai", "gemini", "deepseek", "seed", "kimi", "glm", "grok", "infistar", "api88", "apimart", "cometapi", "novita", "poyo"],
        "local_presets": presets_as_dicts(),
    }


@server.tool(
    name="export_clip",
    description=(
        "把一条已切好的片段渲成可直接发布的成片：9:16（抖音/小红书/Shorts）、烧字幕、标题卡。"
        "preset: douyin / xiaohongshu / shorts / bilibili / original。"
        "返回成片路径；同参数再导会走缓存。"
    ),
)
def export_clip(
    project_id: str,
    clip_id: str,
    preset: str = "douyin",
    subtitles: bool = True,
    title_card: bool = True,
) -> Dict[str, Any]:
    from backend.services.publish_export import ExportRequest, export_clip as _export
    try:
        return _export(ExportRequest(project_id, clip_id, preset, subtitles, title_card))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


@server.tool(
    name="publish_clip",
    description=(
        "把一条切片经 Upload-Post 发到海外平台（tiktok / instagram / youtube / facebook / linkedin / x / threads / "
        "pinterest / bluesky …），一次可发多个平台。内部先按预设渲成片（竖屏平台默认 shorts 9:16），再异步提交；"
        "返回 request_id，用 get_publish_status 查各平台结果。需要先配置 Upload-Post API Key"
        "（环境变量 UPLOAD_POST_API_KEY，或 autoclip publish --api-key … --save）和 profile（user）。"
        "extra 可透传平台字段，如 {\"privacy_level\": \"SELF_ONLY\", \"privacyStatus\": \"unlisted\"}；"
        "scheduled_date（ISO-8601）定时发布。"
    ),
)
def publish_clip(
    project_id: str,
    clip_id: str,
    platforms: List[str],
    user: Optional[str] = None,
    preset: Optional[str] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    subtitles: bool = True,
    title_card: bool = True,
    scheduled_date: Optional[str] = None,
    timezone: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    from backend.services import upload_post_publisher as up

    try:
        return up.publish_clip(up.PublishRequest(
            project_id=project_id, clip_id=clip_id, platforms=platforms, user=user, preset=preset,
            title=title, description=description, subtitles=subtitles, title_card=title_card,
            scheduled_date=scheduled_date, timezone=timezone, extra=extra or {},
        ))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


@server.tool(
    name="get_publish_status",
    description="查询 publish_clip 的结果：status（pending / processing / completed / failed）与每个平台的 success / url / error。processing 时每 10 秒查一次即可。",
)
def get_publish_status(request_id: str, project_id: Optional[str] = None) -> Dict[str, Any]:
    from backend.services import upload_post_publisher as up

    try:
        return up.get_status(request_id, project_id=project_id)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "request_id": request_id, "error": str(e)[:500]}


@server.tool(
    name="list_publish_profiles",
    description="Upload-Post API Key 下的 profile（user）列表及各自已连接的平台；用户不知道该填哪个 user 时先调这个。同时返回当前配置是否就绪。",
)
def list_publish_profiles() -> Dict[str, Any]:
    from backend.services import upload_post_publisher as up

    cfg = up.load_config()
    out: Dict[str, Any] = {"configured": cfg.configured, "source": cfg.source, "default_user": cfg.user, "platforms": up.PLATFORMS}
    if not cfg.configured:
        out["hint"] = "先设置 UPLOAD_POST_API_KEY 或 `autoclip publish --api-key … --user … --save`（https://app.upload-post.com/api-keys）"
        return out
    try:
        out["profiles"] = up.list_profiles(cfg)
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        out["ok"] = False
        out["error"] = str(e)[:500]
    return out


@server.tool(name="check_environment", description="体检：ffmpeg、Whisper 运行时、模型连接是否就绪。出片前先调一次能少踩坑。")
def check_environment(
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.services.local_runner import configure_llm, environment_report

    override = _make_override(provider, model, base_url)
    try:
        configure_llm(override)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    rep = environment_report()
    rep["ok"] = bool(rep["ffmpeg"]["ok"] and rep["llm"]["ok"])
    return rep


LEGACY_TOOLS = frozenset({
    'clip_video', 'start_clip_job', 'get_job_status', 'export_clip',
    'publish_clip', 'get_publish_status', 'list_publish_profiles',
})
_V2_SPECS: tuple = ()


def _v2_enabled() -> bool:
    from backend.services.studio.features import flag_enabled, resolve_features
    return flag_enabled(resolve_features(), 'mcp_v2_tools')


def _disabled(project_id: str = '') -> Dict[str, Any]:
    from backend.services import mcp_jobs
    body = mcp_jobs.progress_fields(status='unknown')
    return {'ok': False, 'project_id': project_id, 'error_code': 'disabled', **body}


def cancel_job(project_id: str) -> Dict[str, Any]:
    """Stop a running render. Finished videos stay; the job is marked cancelled."""
    if not _v2_enabled():
        return _disabled(project_id)
    from backend.services import mcp_jobs
    return mcp_jobs.cancel(project_id)


def list_styles() -> Dict[str, Any]:
    """Editing styles the produce/template parameter accepts. Includes installed templates."""
    if not _v2_enabled():
        return _disabled()
    from backend.services.studio.templates import registry as template_registry
    styles = [
        {'id': item.spec.id, 'name': item.spec.name.zh}
        for item in template_registry.list_loaded()
    ]
    styles.append({'id': 'classic', 'name': '经典'})
    return {'ok': True, 'styles': styles}


def _sync_v2_tools() -> None:
    manager = getattr(server, '_tool_manager', None)
    if manager is None:
        return
    current = {tool.name for tool in manager.list_tools()}
    enabled = _v2_enabled()
    for fn, name, description in _V2_SPECS:
        if enabled and name not in current:
            server.add_tool(fn, name=name, description=description)
        elif not enabled and name in current:
            server.remove_tool(name)


def _present_tool(tool):
    if tool.name not in LEGACY_TOOLS:
        return tool
    description = tool.description or ''
    if not description.startswith('deprecated:'):
        description = 'deprecated: ' + description
    meta = dict(tool.meta or {})
    meta['deprecated'] = True
    return tool.model_copy(update={'description': description, 'meta': meta})


_original_list_tools = server.list_tools


async def _list_tools():
    _sync_v2_tools()
    return [_present_tool(tool) for tool in await _original_list_tools()]


server.list_tools = _list_tools  # type: ignore[method-assign]
_V2_SPECS = (
    (cancel_job, 'cancel_job', '取消一条仍在进行的出片或切片任务，停掉它的 ffmpeg。不删除已写出的成片。查不到返回 unknown。'),
    (list_styles, 'list_styles', '列出剪辑风格 id：editorial（杂志风）、street（街头快剪）、news（新闻）、cinema（电影）、classic（经典）。传给 start_quick_output 的 template 或 CLI 的 --template。'),
)

from backend.services import mcp_telemetry

_original_call_tool = server.call_tool


async def _call_tool(name, arguments, context=None):
    started = time.perf_counter()
    client = mcp_telemetry.client_from_context(context)
    try:
        result = await _original_call_tool(name, arguments, context)
    except Exception:
        mcp_telemetry.record(name, client, started, ok=False, error_code='failed')
        raise
    ok, error_code, job_id, terminal = mcp_telemetry.outcome_from_result(result)
    mcp_telemetry.record(name, client, started, ok=ok, error_code=error_code, job_id=job_id, terminal=terminal)
    return result


server.call_tool = _call_tool  # type: ignore[method-assign]


# ---------------------------------------------------------------- entry ---
async def _serve_stdio() -> None:
    """
    stdout 是 MCP 协议通道。流水线里散落着 print()，一旦落到 stdout 就会把协议打坏，
    所以把真正的 stdout 交给 MCP 传输层，再把 sys.stdout 指到 stderr。
    """
    import io
    import anyio
    from mcp.server.stdio import stdio_server

    real_stdout = anyio.wrap_file(io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", write_through=True))
    real_stdin = anyio.wrap_file(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8"))
    sys.stdout = sys.stderr

    lowlevel = getattr(server, "_lowlevel_server", None) or getattr(server, "_mcp_server")
    async with stdio_server(stdin=real_stdin, stdout=real_stdout) as (read_stream, write_stream):
        await lowlevel.run(read_stream, write_stream, lowlevel.create_initialization_options())


def main() -> int:
    configure_environment()
    setup_logging(verbose=False)  # 日志只进文件，终端（stderr）保持安静
    import anyio

    anyio.run(_serve_stdio)
    return 0


if __name__ == "__main__":
    sys.exit(main())
