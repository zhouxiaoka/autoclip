"""
AutoClip MCP server（stdio；Facade，核心工具与提示词按职责拆至 mcp_server_parts/）。
"""
from __future__ import annotations

import inspect
import logging
import sys
import threading
import time
from typing import Any, Dict

from backend import __version__

if __name__ == "__main__" and "backend.mcp_server" not in sys.modules:
    sys.modules["backend.mcp_server"] = sys.modules[__name__]
    if "backend" in sys.modules:
        setattr(sys.modules["backend"], "mcp_server", sys.modules[__name__])

from backend.services import mcp_telemetry
from backend.services.local_runner import (
    LLMOverride,
    RunRequest,
    configure_environment,
    setup_logging,
)

logger = logging.getLogger(__name__)

try:  # mcp 2.x
    from mcp.server.mcpserver import Context, MCPServer as _Server  # type: ignore
except ImportError:  # mcp 1.x
    try:
        from mcp.server.fastmcp import Context, FastMCP as _Server  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise SystemExit("缺少 mcp SDK：pip install mcp") from e

from backend.mcp_server_parts.prompts import (  # noqa: E402
    prompt_batch_repurpose_folder,
    prompt_clip_obs_gaming_highlights,
    prompt_clip_podcast_to_shorts,
    prompt_clip_zero_api_key,
    prompt_clone_viral_style,
    register_prompts,
)
from backend.mcp_server_parts.publish_and_v2 import (  # noqa: E402
    _disabled,
    _present_tool,
    _sync_v2_tools,
    _v2_enabled,
    cancel_job,
    check_environment,
    export_clip,
    get_publish_status,
    list_publish_profiles,
    list_styles,
    publish_bilibili,
    publish_clip,
    register_publish_tools,
)
from backend.mcp_server_parts.quick_and_jobs import (  # noqa: E402
    _env_api_key,
    _job_update,
    _make_override,
    _make_request,
    _run_job,
    clip_video,
    get_job_status,
    get_project,
    get_quick_output_status,
    get_version,
    list_projects,
    list_providers,
    list_recordings,
    prepare_media_tool,
    register_core_tools,
    render_from_plan_tool,
    start_clip_job,
    start_quick_output,
)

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
    **({"version": __version__} if "version" in inspect.signature(_Server).parameters else {}),
)

_jobs: Dict[str, Dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_pipeline_lock = threading.Lock()

LEGACY_TOOLS = frozenset({
    "clip_video",
    "start_clip_job",
    "get_job_status",
    "export_clip",
    "publish_clip",
    "get_publish_status",
    "list_publish_profiles",
})
_V2_SPECS = (
    (cancel_job, "cancel_job", "取消一条仍在进行的出片或切片任务，停掉它的 ffmpeg。不删除已写出的成片。查不到返回 unknown。"),
    (
        list_styles,
        "list_styles",
        "列出剪辑风格 id：editorial（杂志风）、street（街头快剪）、news（新闻）、cinema（电影）、classic（经典）。传给 start_quick_output 的 template 或 CLI 的 --template。",
    ),
)

register_core_tools(server)
register_publish_tools(server)
register_prompts(server)

_original_list_tools = server.list_tools


async def _list_tools():
    _sync_v2_tools()
    return [_present_tool(tool) for tool in await _original_list_tools()]


server.list_tools = _list_tools  # type: ignore[method-assign]

_original_call_tool = server.call_tool


async def _call_tool(name, arguments, context=None):
    started = time.perf_counter()
    client = mcp_telemetry.client_from_context(context)
    try:
        result = await _original_call_tool(name, arguments, context)
    except Exception:
        mcp_telemetry.record(name, client, started, ok=False, error_code="failed")
        raise
    ok, error_code, job_id, terminal = mcp_telemetry.outcome_from_result(result)
    mcp_telemetry.record(name, client, started, ok=ok, error_code=error_code, job_id=job_id, terminal=terminal)
    return result


server.call_tool = _call_tool  # type: ignore[method-assign]


async def _serve_stdio() -> None:
    """stdout 是 MCP 协议通道；将真正 stdout 交给 MCP 传输层，sys.stdout 重定向到 stderr。"""
    import io
    import anyio
    from mcp.server.stdio import stdio_server

    real_stdout = anyio.wrap_file(io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", write_through=True))
    real_stdin = anyio.wrap_file(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8"))
    sys.stdout = sys.stderr

    lowlevel = getattr(server, "_lowlevel_server", None) or getattr(server, "_mcp_server")
    async with stdio_server(stdin=real_stdin, stdout=real_stdout) as (read_stream, write_stream):
        await lowlevel.run(read_stream, write_stream, lowlevel.create_initialization_options())


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="autoclip-mcp",
        description="AutoClip MCP stdio server (for Claude Code, Codex, Cursor, opencode, etc.).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.parse_args(argv)
    configure_environment()
    setup_logging(verbose=False)
    import anyio

    anyio.run(_serve_stdio)
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "Context",
    "INSTRUCTIONS",
    "LEGACY_TOOLS",
    "LLMOverride",
    "RunRequest",
    "_V2_SPECS",
    "_call_tool",
    "_disabled",
    "_env_api_key",
    "_job_update",
    "_jobs",
    "_jobs_lock",
    "_list_tools",
    "_make_override",
    "_make_request",
    "_pipeline_lock",
    "_present_tool",
    "_run_job",
    "_serve_stdio",
    "_sync_v2_tools",
    "_v2_enabled",
    "cancel_job",
    "check_environment",
    "clip_video",
    "export_clip",
    "get_job_status",
    "get_project",
    "get_publish_status",
    "get_quick_output_status",
    "get_version",
    "list_projects",
    "list_providers",
    "list_publish_profiles",
    "list_recordings",
    "list_styles",
    "main",
    "prepare_media_tool",
    "prompt_batch_repurpose_folder",
    "prompt_clip_obs_gaming_highlights",
    "prompt_clip_podcast_to_shorts",
    "prompt_clip_zero_api_key",
    "prompt_clone_viral_style",
    "publish_bilibili",
    "publish_clip",
    "render_from_plan_tool",
    "server",
    "start_clip_job",
    "start_quick_output",
]
