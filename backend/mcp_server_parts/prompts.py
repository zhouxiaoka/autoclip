"""MCP prompt recipes exposed by the AutoClip MCP server."""
from __future__ import annotations

from typing import Any


def prompt_clip_obs_gaming_highlights(
    focus: str = "团灭、尖叫、残血反杀与爆笑翻车",
    max_clips: int = 5,
    platform: str = "youtube_shorts",
    since_hours: int = 24,
) -> str:
    return (
        f"请按以下步骤帮我把最近的 OBS 录屏做成游戏高光竖屏短视频：\n"
        f"1. 先调用 `check_environment` 确认本机 ffmpeg 与模型环境就绪。\n"
        f"2. 调用 `list_recordings(since_hours={since_hours}, limit=10)` 找出昨晚或最近的 OBS 录屏绝对路径；如找到多条，优先选最新且体积最大的录屏并向我确认。\n"
        f"3. 调用 `list_styles` 查看已安装风格，优先选高对比情绪字幕模板（如 `street`、`streamer_pip` 或 `streamer_split`）。\n"
        f"4. 调用 `start_quick_output`，传入：\n"
        f"   - `source`: 选中的录屏绝对路径\n"
        f'   - `platforms`: ["{platform}"]\n'
        f'   - `goal`: "highlight"\n'
        f'   - `replay_source`: "obs"\n'
        f"   - `max_clips`: {max_clips}\n"
        f'   - `portrait_layout`: "crop"\n'
        f"   - `template`: 选定的情绪字幕模板\n"
        f'   - `instruction`: "重点找出{focus}片段，保留完整反应前因后果，字幕突出情绪关键词"\n'
        f"5. 按 `poll_after_sec` 轮询 `get_quick_output_status`，完成后带 `export_kits=true` 返回每条成片的视频、封面、文案与 ZIP 路径。"
    )


def prompt_clip_podcast_to_shorts(
    source: str,
    platforms: str = "youtube_shorts,douyin",
    template: str = "editorial",
    max_clips: int = 5,
) -> str:
    return (
        f"请使用 AutoClip 处理 `{source}`：\n"
        f"1. 调用 `get_version` 与 `list_styles` 确认版本与 `{template}` 风格可用。\n"
        f'2. 调用 `start_quick_output(source="{source}", platforms={[p.strip() for p in platforms.split(",") if p.strip()]}, goal="content", template="{template}", max_clips={max_clips}, portrait_layout="crop")`。\n'
        f"3. 按 `poll_after_sec` 轮询 `get_quick_output_status` 并汇报进度。\n"
        f"4. 终态后调用 `get_quick_output_status(project_id=..., export_kits=true)` 交付视频、封面、发布文案与 ZIP 路径。"
    )


def prompt_clip_zero_api_key(
    source: str,
    platform: str = "youtube_shorts",
    template: str = "editorial",
) -> str:
    return (
        f"请使用零 API Key 模式处理 `{source}`（不消耗额外模型 API Key，直接复用当前 Agent 能力）：\n"
        f'1. 调用 `prepare_media(source="{source}")` 在本地完成下载与字幕转写，获取 `project_id` 与 `srt_path`。\n'
        f"2. 阅读字幕内容，亲自挑选 3–5 个观点完整、开头自带钩子的高光片段，规划好每条的 `start`、`end`、`title`、`hook`、`cover_title`、`caption`、`tags`。\n"
        f'3. 调用 `render_from_plan(project_id=..., clips=[...], platforms=["{platform}"], template="{template}", export_kits=true)` 完成本地渲染并交付成片、封面与发布包。'
    )


def prompt_clone_viral_style(reference_video: str, target_video: str) -> str:
    return (
        f"请按 `skills/template-cloner/SKILL.md` 拆解参考视频 `{reference_video}` 的视觉排版、字体与配色，生成并热安装为新的 AutoClip 模板；"
        f"然后调用 `list_styles` 确认新模板已就绪，再用 `start_quick_output` 把 `{target_video}` 按新模板渲染成片并导出发布包。"
    )


def prompt_batch_repurpose_folder(
    directory: str,
    platform: str = "douyin",
    template: str = "editorial",
) -> str:
    return (
        f"请串行批量处理目录 `{directory}` 中的视频（一次只提交一条，禁止并行）：\n"
        f'1. 调用 `list_recordings(directory="{directory}", limit=20)` 列出全部待处理视频并与我确认清单。\n'
        f'2. 逐条调用 `start_quick_output(source=..., platforms=["{platform}"], template="{template}")` 并轮询至终态后 `export_kits=true`。\n'
        f"3. 全部完成后汇总成表格（来源、project_id、状态、发布包 ZIP 路径）；失败项单独列出，不重跑已成功条目。"
    )


def register_prompts(server: Any) -> None:
    server.prompt(
        name="clip_obs_gaming_highlights",
        description="扫描昨晚的 OBS 游戏录屏，找出团灭/尖叫/反杀等高光片段，配高亮情绪字幕并导出多条竖屏 Shorts/TikTok/抖音。",
    )(prompt_clip_obs_gaming_highlights)
    server.prompt(
        name="clip_podcast_to_shorts",
        description="把一条 YouTube/B 站播客或本地访谈长视频切成多平台竖屏成片、封面与发布包。",
    )(prompt_clip_podcast_to_shorts)
    server.prompt(
        name="clip_zero_api_key",
        description="零 API Key 模式：本地下载转写后，直接由当前 Claude Code / Cursor / Codex 宿主 Agent 读字幕选段并调用本地渲染引擎出片。",
    )(prompt_clip_zero_api_key)
    server.prompt(
        name="clone_viral_style",
        description="参考一条爆款短视频，提取并克隆其字幕排版/配色风格为全新 AutoClip 模板并套用出片。",
    )(prompt_clone_viral_style)
    server.prompt(
        name="batch_repurpose_folder",
        description="串行扫描本地目录中的多条长视频，依次生成发布包并汇总结果表。",
    )(prompt_batch_repurpose_folder)
