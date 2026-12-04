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


@server.tool(
    name='list_recordings',
    description='只读扫描本机 OBS 录屏或指定目录下的视频文件，按修改时间倒序返回绝对路径、大小与时长线索。适合「扫描昨晚的 OBS 录屏」等一句话场景。',
)
def list_recordings(
    directory: Optional[str] = None,
    limit: int = 10,
    since_hours: Optional[float] = None,
) -> Dict[str, Any]:
    from datetime import datetime, timezone

    video_exts = {'.mp4', '.mkv', '.mov', '.webm', '.avi', '.flv'}
    candidates: List[Path] = []
    if directory and directory.strip():
        candidates.append(Path(directory).expanduser())
    else:
        try:
            from backend.services.obs import settings as obs_settings
            obs_dir = (obs_settings.read() or {}).get('directory')
            if isinstance(obs_dir, str) and obs_dir.strip():
                candidates.append(Path(obs_dir).expanduser())
        except Exception:  # noqa: BLE001
            pass
        home = Path.home()
        candidates.extend([home / 'Movies', home / 'Videos'])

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
            'ok': False,
            'error_code': 'invalid_input',
            'error': '未找到可用的录屏目录，请显式传入 directory 参数（例如 OBS 设置中的录像路径）。',
            'recordings': [],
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
            found.append((
                stat.st_mtime,
                {
                    'name': entry.name,
                    'path': str(entry.resolve()),
                    'size_mb': round(stat.st_size / (1024 * 1024), 2),
                    'modified_at': datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    'age_hours': round(max(0.0, (now_ts - stat.st_mtime) / 3600.0), 2),
                },
            ))
    except OSError as error:
        return {'ok': False, 'error_code': 'failed', 'error': str(error), 'recordings': []}

    found.sort(key=lambda pair: pair[0], reverse=True)
    return {
        'ok': True,
        'directory': str(target_dir),
        'count': len(found[:cap]),
        'recordings': [item for _, item in found[:cap]],
    }


@server.tool(name='start_quick_output', description='一键出片：本地视频或 HTTPS 的 YouTube / B 站链接，按 platforms 自动制作视频、封面和发布文案。支持 goal（auto/content/highlight/promo）、replay_source（obs/twitch_file 等游戏直播录屏源）、max_clips（1-20 数量上限）、start_sec/end_sec（超长录屏时间窗口）、portrait_layout（auto/crop/blur）以及 template（editorial/street/news/cinema/classic 及云端已安装模板，需 mcp_v2_tools 打开）。立即返回 project_id，之后用 get_quick_output_status 查询。')
def start_quick_output(source: str, platforms: Optional[List[str]] = None, name: Optional[str] = None,
                       srt_path: Optional[str] = None, instruction: str = '', browser: Optional[str] = None,
                       portrait_style: str = 'auto', template: Optional[str] = None,
                       goal: str = 'auto', replay_source: Optional[str] = None,
                       max_clips: Optional[int] = None, start_sec: Optional[float] = None,
                       end_sec: Optional[float] = None, portrait_layout: str = 'auto') -> Dict[str, Any]:
    from backend.services import mcp_jobs
    from backend.services import quick_output_runner as quick
    from backend.services.studio.template_choice import style_for_request
    try:
        project_id = quick.start(
            source,
            platforms or ['douyin'],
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
        "把一条切片发到 B 站（bilibili，本机 Cookie 直投）或海外平台（经 Upload-Post：tiktok / instagram / youtube / "
        "facebook / linkedin / x / threads / pinterest / bluesky …），一次可发多个平台。内部先按预设渲成片，再提交；"
        "海外平台返回 request_id（用 get_publish_status 查结果），B 站直投返回 bvid / url。"
        "extra 可透传海外平台字段；tid / visibility 控制 B 站分区与可见范围；scheduled_date（ISO-8601）定时发布。"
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
    tid: int = 21,
    visibility: str = "private",
) -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili
    from backend.services import upload_post_publisher as up

    overseas_raw: List[str] = []
    want_bili = False
    for raw in platforms:
        for part in str(raw).replace(";", ",").split(","):
            name = part.strip().lower()
            if not name:
                continue
            if name in ("bilibili", "b站"):
                want_bili = True
            else:
                overseas_raw.append(name)

    try:
        if want_bili and not overseas_raw:
            record = bili.publish_clip(bili.BilibiliPublishRequest(
                project_id=project_id, clip_id=clip_id, title=title, description=description,
                subtitles=subtitles, title_card=title_card, scheduled_date=scheduled_date,
                timezone=timezone, visibility=visibility, tid=tid,
            ))
            return {"ok": True, **record}
        if not want_bili:
            return up.publish_clip(up.PublishRequest(
                project_id=project_id, clip_id=clip_id, platforms=overseas_raw or platforms, user=user, preset=preset,
                title=title, description=description, subtitles=subtitles, title_card=title_card,
                scheduled_date=scheduled_date, timezone=timezone, extra=extra or {},
            ))
        up_res: Dict[str, Any] | None = None
        up_err: str | None = None
        try:
            up_res = up.publish_clip(up.PublishRequest(
                project_id=project_id, clip_id=clip_id, platforms=overseas_raw, user=user, preset=preset,
                title=title, description=description, subtitles=subtitles, title_card=title_card,
                scheduled_date=scheduled_date, timezone=timezone, extra=extra or {},
            ))
        except Exception as e:  # noqa: BLE001
            up_err = str(e)[:500]

        bili_rec: Dict[str, Any] | None = None
        bili_err: str | None = None
        try:
            bili_rec = bili.publish_clip(bili.BilibiliPublishRequest(
                project_id=project_id, clip_id=clip_id, title=title, description=description,
                subtitles=subtitles, title_card=title_card, scheduled_date=scheduled_date,
                timezone=timezone, visibility=visibility, tid=tid,
            ))
        except Exception as e:  # noqa: BLE001
            bili_err = str(e)[:500]

        up_out = up_res if up_res is not None else {"ok": False, "error": up_err}
        bili_out = {"ok": True, **bili_rec} if bili_rec is not None else {"ok": False, "error": bili_err}
        if up_err or bili_err:
            errors = [err for err in (up_err, bili_err) if err]
            return {
                "ok": False,
                "partial": (up_res is not None) or (bili_rec is not None),
                "error": "；".join(errors)[:500],
                "upload_post": up_out,
                "bilibili": bili_out,
            }
        return {"ok": True, "upload_post": up_out, "bilibili": bili_out}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


@server.tool(
    name="publish_bilibili",
    description=(
        "把一条切片直接投稿到 B 站（无需第三方网关，使用本机已登录的 B 站账号）。"
        "支持 Studio 成品（clip_id='studio-...' 或传 output_variant_id）与普通切片；"
        "UPOS 自动多线路容灾（bda2 / tx / qn）；默认 visibility='private'（仅自己可见），"
        "tid 默认 21（生活·日常；如 188 科技、201 知识科普、17 游戏）；"
        "scheduled_date（ISO-8601）定时发布需晚于当前时间至少 2 小时。"
        "未配置账号时可在桌面端「设置 → 发布」扫码登录，或运行 `autoclip publish --bilibili-login`。"
    ),
)
def publish_bilibili(
    project_id: str,
    clip_id: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
    tid: int = 21,
    visibility: str = "private",
    subtitles: bool = True,
    title_card: bool = True,
    scheduled_date: Optional[str] = None,
    timezone: Optional[str] = None,
    output_variant_id: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili

    if visibility not in ("private", "public"):
        return {"ok": False, "error": "visibility 只能是 private 或 public"}
    try:
        record = bili.publish_clip(bili.BilibiliPublishRequest(
            project_id=project_id, clip_id=clip_id, output_variant_id=output_variant_id,
            title=title, description=description, subtitles=subtitles, title_card=title_card,
            scheduled_date=scheduled_date, timezone=timezone, visibility=visibility, tid=tid,
        ))
        return {"ok": True, **record}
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
    description="查看 Upload-Post profile / 已连接海外平台，以及本机 B 站账号配置状态与可用分区。",
)
def list_publish_profiles() -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili
    from backend.services import upload_post_publisher as up

    cfg = up.load_config()
    bcfg = bili.load_config()
    out: Dict[str, Any] = {
        "configured": cfg.configured,
        "source": cfg.source,
        "default_user": cfg.user,
        "platforms": up.PLATFORMS,
        "bilibili": bcfg.public(),
        "bilibili_partitions": list(bili.PARTITIONS),
    }
    if not cfg.configured:
        out["hint"] = "先设置 UPLOAD_POST_API_KEY 或 `autoclip publish --api-key … --user … --save`（https://app.upload-post.com/api-keys）；B 站可用 `autoclip publish --bilibili-login` 扫码登录"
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


# ---------------------------------------------------------------- MCP prompt recipes ---
@server.prompt(
    name='clip_obs_gaming_highlights',
    description='扫描昨晚的 OBS 游戏录屏，找出团灭/尖叫/反杀等高光片段，配高亮情绪字幕并导出多条竖屏 Shorts/TikTok/抖音。',
)
def prompt_clip_obs_gaming_highlights(
    focus: str = '团灭、尖叫、残血反杀与爆笑翻车',
    max_clips: int = 5,
    platform: str = 'youtube_shorts',
    since_hours: int = 24,
) -> str:
    return (
        f'请按以下步骤帮我把最近的 OBS 录屏做成游戏高光竖屏短视频：\n'
        f'1. 先调用 `check_environment` 确认本机 ffmpeg 与模型环境就绪。\n'
        f'2. 调用 `list_recordings(since_hours={since_hours}, limit=10)` 找出昨晚或最近的 OBS 录屏绝对路径；如找到多条，优先选最新且体积最大的录屏并向我确认。\n'
        f'3. 调用 `list_styles` 查看已安装风格，优先选高对比情绪字幕模板（如 `street`、`streamer_pip` 或 `streamer_split`）。\n'
        f'4. 调用 `start_quick_output`，传入：\n'
        f'   - `source`: 选中的录屏绝对路径\n'
        f'   - `platforms`: ["{platform}"]\n'
        f'   - `goal`: "highlight"\n'
        f'   - `replay_source`: "obs"\n'
        f'   - `max_clips`: {max_clips}\n'
        f'   - `portrait_layout`: "crop"\n'
        f'   - `template`: 选定的情绪字幕模板\n'
        f'   - `instruction`: "重点找出{focus}片段，保留完整反应前因后果，字幕突出情绪关键词"\n'
        f'5. 按 `poll_after_sec` 轮询 `get_quick_output_status`，完成后带 `export_kits=true` 返回每条成片的视频、封面、文案与 ZIP 路径。'
    )


@server.prompt(
    name='clip_podcast_to_shorts',
    description='把一条 YouTube/B 站播客或本地访谈长视频切成多平台竖屏成片、封面与发布包。',
)
def prompt_clip_podcast_to_shorts(
    source: str,
    platforms: str = 'youtube_shorts,douyin',
    template: str = 'editorial',
    max_clips: int = 5,
) -> str:
    return (
        f'请使用 AutoClip 处理 `{source}`：\n'
        f'1. 调用 `get_version` 与 `list_styles` 确认版本与 `{template}` 风格可用。\n'
        f'2. 调用 `start_quick_output(source="{source}", platforms={[p.strip() for p in platforms.split(",") if p.strip()]}, goal="content", template="{template}", max_clips={max_clips}, portrait_layout="crop")`。\n'
        f'3. 按 `poll_after_sec` 轮询 `get_quick_output_status` 并汇报进度。\n'
        f'4. 终态后调用 `get_quick_output_status(project_id=..., export_kits=true)` 交付视频、封面、发布文案与 ZIP 路径。'
    )


@server.prompt(
    name='clip_zero_api_key',
    description='零 API Key 模式：本地下载转写后，直接由当前 Claude Code / Cursor / Codex 宿主 Agent 读字幕选段并调用本地渲染引擎出片。',
)
def prompt_clip_zero_api_key(
    source: str,
    platform: str = 'youtube_shorts',
    template: str = 'editorial',
) -> str:
    return (
        f'请使用零 API Key 模式处理 `{source}`（不消耗额外模型 API Key，直接复用当前 Agent 能力）：\n'
        f'1. 调用 `prepare_media(source="{source}")` 在本地完成下载与字幕转写，获取 `project_id` 与 `srt_path`。\n'
        f'2. 阅读字幕内容，亲自挑选 3–5 个观点完整、开头自带钩子的高光片段，规划好每条的 `start`、`end`、`title`、`hook`、`cover_title`、`caption`、`tags`。\n'
        f'3. 调用 `render_from_plan(project_id=..., clips=[...], platforms=["{platform}"], template="{template}", export_kits=true)` 完成本地渲染并交付成片、封面与发布包。'
    )


@server.prompt(
    name='clone_viral_style',
    description='参考一条爆款短视频，提取并克隆其字幕排版/配色风格为全新 AutoClip 模板并套用出片。',
)
def prompt_clone_viral_style(reference_video: str, target_video: str) -> str:
    return (
        f'请按 `skills/template-cloner/SKILL.md` 拆解参考视频 `{reference_video}` 的视觉排版、字体与配色，生成并热安装为新的 AutoClip 模板；'
        f'然后调用 `list_styles` 确认新模板已就绪，再用 `start_quick_output` 把 `{target_video}` 按新模板渲染成片并导出发布包。'
    )


@server.prompt(
    name='batch_repurpose_folder',
    description='串行扫描本地目录中的多条长视频，依次生成发布包并汇总结果表。',
)
def prompt_batch_repurpose_folder(
    directory: str,
    platform: str = 'douyin',
    template: str = 'editorial',
) -> str:
    return (
        f'请串行批量处理目录 `{directory}` 中的视频（一次只提交一条，禁止并行）：\n'
        f'1. 调用 `list_recordings(directory="{directory}", limit=20)` 列出全部待处理视频并与我确认清单。\n'
        f'2. 逐条调用 `start_quick_output(source=..., platforms=["{platform}"], template="{template}")` 并轮询至终态后 `export_kits=true`。\n'
        f'3. 全部完成后汇总成表格（来源、project_id、状态、发布包 ZIP 路径）；失败项单独列出，不重跑已成功条目。'
    )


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
