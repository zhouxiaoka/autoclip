"""Argument parser construction for the `autoclip` CLI."""
from __future__ import annotations

import argparse

from backend import __version__
from backend.services.local_runner import PROVIDER_CHOICES


def _cli():
    from backend import cli

    return cli


def _add_llm_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("模型（不填则用桌面应用设置页里的配置）")
    g.add_argument(
        "--provider",
        choices=PROVIDER_CHOICES,
        help="dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / apimart，或本地预设 ollama / lmstudio",
    )
    g.add_argument("--model", help="模型名，如 qwen-plus、gpt-4o-mini、qwen2.5:7b")
    g.add_argument("--base-url", help="OpenAI 兼容接口地址（provider=openai 时用；ollama/lmstudio 有默认值）")
    g.add_argument("--api-key", help="已弃用。请改用环境变量 AUTOCLIP_API_KEY；仍传入时会在 stderr 打印警告")


def build_parser() -> argparse.ArgumentParser:
    c = _cli()
    p = argparse.ArgumentParser(
        prog="autoclip",
        description="AutoClip 命令行：一条命令把长视频切成高光片段。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=c.__doc__.split("\n\n", 1)[1] if c.__doc__ else None,
    )
    p.add_argument("--data-dir", help="数据目录（默认与桌面应用共用；也可用 AUTOCLIP_DATA_DIR）")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="在终端输出后端日志")
    sub = p.add_subparsers(dest="cmd", required=True)

    q = sub.add_parser("produce", help="1.5 一键出片：平台视频、封面、发布文案与发布包（共用桌面设置）")
    q.add_argument("source", help="本地视频路径或 HTTPS 的 YouTube / B 站链接")
    q.add_argument(
        "--platform",
        action="append",
        help="平台，可重复：douyin / xiaohongshu / wechat_channels / kuaishou / bilibili / tiktok / instagram_reels / youtube_shorts / youtube_long / x / linkedin / threads / bluesky",
    )
    q.add_argument("--name")
    q.add_argument("--srt", help="本地 SRT 字幕文件")
    q.add_argument("--instruction", default="")
    q.add_argument(
        "--portrait-style",
        choices=["auto", "interview", "podcast"],
        default="auto",
        help="竖版版式；画幅和文字语言仍按平台",
    )
    q.add_argument(
        "--template",
        help="剪辑风格（动态支持内置与已安装模板，以及 classic 经典；可通过 list_styles 或 /api/v1/studio/templates 查询）",
    )
    q.add_argument("--browser", choices=["chrome", "edge", "firefox", "safari"])
    q.add_argument("--timeout", type=float, default=7200, help="等待秒数；超时不会取消项目")
    q.add_argument("--json", action="store_true", help="只在 stdout 输出 JSON 结果")
    q.set_defaults(func=c.cmd_produce)

    outputs = sub.add_parser("outputs", help="查询一键出片进度和文件路径（不触发生成）")
    outputs.add_argument("project_id")
    outputs.add_argument("--export-kits", action="store_true", help="为已完成的版本写入发布包 ZIP")
    outputs.set_defaults(func=c.cmd_outputs)

    ing = sub.add_parser("ingest", help="零 API Key 导入并本地转写视频，输出 project_id 与字幕供外部 Agent 分析")
    ing.add_argument("source", help="本地视频路径或 HTTPS YouTube / B 站链接")
    ing.add_argument("--name", help="项目名称")
    ing.add_argument("--srt", help="已有字幕文件（跳过本地转写）")
    ing.add_argument("--browser", choices=["chrome", "edge", "firefox", "safari"], help="下载链接时读取 Cookie 的浏览器")
    ing.add_argument("--no-transcribe", action="store_true", help="跳过本地语音转写")
    ing.add_argument("--keyframes", action="store_true", help="同时抽取低清关键帧供视觉分析")
    ing.set_defaults(func=c.cmd_ingest)

    rnd = sub.add_parser("render", help="零 API Key 按外部 JSON 切片方案渲染成片、封面与发布包")
    rnd.add_argument("project_id", help="ingest 返回的 project_id")
    rnd.add_argument("--plan", required=True, help="JSON 切片方案文件路径（含 clips 数组）")
    rnd.add_argument("--platform", action="append", help="覆盖方案里的目标平台，可重复传入")
    rnd.add_argument("--template", help="覆盖剪辑模板 ID（如 editorial、solo_magenta、depth_billboard）")
    rnd.add_argument("--no-subtitles", action="store_true", help="不烧录字幕")
    rnd.add_argument("--brand-outro", action="store_true", help="追加品牌片尾")
    rnd.add_argument(
        "--portrait-layout",
        choices=["auto", "crop", "blur"],
        help="竖屏成片排版：crop 裁满（auto 默认）；blur 保留完整画面并用模糊背景填充，适合录屏、PPT、图表",
    )
    rnd.add_argument("--no-kits", action="store_true", help="不打包 ZIP 发布包")
    rnd.set_defaults(func=c.cmd_render)

    r = sub.add_parser("run", help="处理一条视频，输出切片与合集")
    r.add_argument("video", help="视频文件路径")
    r.add_argument("--srt", help="已有字幕文件（没有则本地 Whisper 转写）")
    r.add_argument("--name", help="项目名（默认取文件名）")
    r.add_argument(
        "--category",
        default="default",
        choices=["default", "knowledge", "business", "opinion", "experience", "speech", "content_review", "entertainment"],
        help="内容类型，影响提示词",
    )
    r.add_argument("--min-score", type=float, help="最低评分阈值 0–1（默认 0.7；切片为 0 时调低）")
    r.add_argument("--copy", action="store_true", help="把视频复制进项目目录（默认硬链接，不占双份空间）")
    r.add_argument("--no-db", action="store_true", help="不写 SQLite（桌面应用里就看不到这个项目）")
    r.add_argument("--json", action="store_true", help="以 JSON 输出结果（给脚本 / agent 用）")
    c._add_llm_args(r)
    r.set_defaults(func=c.cmd_run)

    l = sub.add_parser("list", help="列出项目")
    l.add_argument("--limit", type=int, default=30)
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=c.cmd_list)

    s = sub.add_parser("show", help="查看一个项目的切片与文件路径")
    s.add_argument("project_id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=c.cmd_show)

    pr = sub.add_parser("providers", help="列出可用的模型提供商与本地预设")
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=c.cmd_providers)

    d = sub.add_parser("doctor", help="检查 ffmpeg / Whisper / 模型连接")
    d.add_argument("--json", action="store_true")
    c._add_llm_args(d)
    d.set_defaults(func=c.cmd_doctor)

    rt = sub.add_parser("runtime", help="安装或检查按需本地运行时（framing / packaging / whisper / sensevoice）")
    rt_sub = rt.add_subparsers(dest="runtime_cmd", required=True)
    rti = rt_sub.add_parser("install", help="安装按需本地运行时（自动兼容 pip 与 uvx 环境）")
    rti.add_argument(
        "component",
        choices=["framing", "packaging", "whisper", "sensevoice", "all"],
        help="要安装的运行时组件：framing（竖屏说话人识别）、packaging（HTML 模板渲染）、whisper、sensevoice 或 all",
    )
    rti.add_argument("--index-url", help="自定义 HTTPS pip 索引源（默认自动选 PyPI / 清华镜像）")
    rti.add_argument("--json", action="store_true")
    rti.set_defaults(func=c.cmd_runtime_install)

    m = sub.add_parser(
        "mcp", help="以 MCP server（stdio）方式运行，供 Cursor / Claude / opencode 调用；install 子命令自动写客户端配置"
    )
    m.set_defaults(func=c.cmd_mcp)
    mi_sub = m.add_subparsers(dest="mcp_cmd")
    mi = mi_sub.add_parser("install", help="把 AutoClip 写进 MCP 客户端配置（目前支持 opencode）")
    mi.add_argument("client", nargs="?", default="opencode", choices=["opencode"], help="MCP 客户端（默认 opencode）")
    mi.add_argument(
        "--scope",
        choices=["global", "project"],
        default="global",
        help="global=~/.config/opencode/opencode.json；project=<--dir 目录>/opencode.json",
    )
    mi.add_argument("--dir", help="project 模式的项目目录（默认当前目录）")
    mi.add_argument("--name", default="autoclip", help="配置里的 MCP 服务名（默认 autoclip）")
    mi.add_argument("--print", dest="print_only", action="store_true", help="只打印配置片段，不改文件")
    mi.add_argument("--force", action="store_true", help="现有配置含注释 / 尾随逗号时，先备份再重写为纯 JSON")
    mi.add_argument("--json", action="store_true")

    e = sub.add_parser("export", help="把切片渲成可发布成片（9:16 / 烧字幕 / 标题卡）")
    e.add_argument("project_id")
    e.add_argument("--preset", default="douyin", choices=["douyin", "xiaohongshu", "shorts", "bilibili", "original"])
    e.add_argument("--clip", action="append", help="切片 id，可重复；不填则导出全部")
    e.add_argument("--no-subtitles", action="store_true")
    e.add_argument("--no-title", action="store_true")
    e.add_argument("--list-presets", action="store_true")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=c.cmd_export)

    pu = sub.add_parser(
        "publish", help="把切片发到 B 站（直投）或 TikTok / Instagram / YouTube Shorts / X 等海外平台（Upload-Post）"
    )
    pu.add_argument("project_id", nargs="?")
    pu.add_argument("--clip", action="append", help="切片 id，可重复；不填则全部（需 --yes）")
    pu.add_argument(
        "--platform",
        action="append",
        help="平台，可重复或逗号分隔：bilibili, tiktok, instagram, youtube, facebook, linkedin, x, threads, pinterest, bluesky …",
    )
    pu.add_argument("--user", help="Upload-Post profile（默认用已保存的）")
    pu.add_argument(
        "--preset",
        choices=["douyin", "xiaohongshu", "shorts", "bilibili", "original"],
        help="发布导出预设；不填按平台自动选（竖屏平台 shorts，否则 original）",
    )
    pu.add_argument("--title", help="标题（默认切片标题）")
    pu.add_argument("--description", help="描述（YouTube / LinkedIn / Facebook / Pinterest / B 站）")
    pu.add_argument("--tid", type=int, default=21, help="B 站投稿分区 ID（默认 21 生活·日常；常用：188 科技、201 知识科普、17 游戏）")
    pu.add_argument("--visibility", choices=["private", "public"], default="private", help="B 站可见范围（默认 private 仅自己可见）")
    pu.add_argument("--no-subtitles", action="store_true")
    pu.add_argument("--no-title", action="store_true", help="不加标题卡")
    pu.add_argument("--schedule", help="定时发布，ISO-8601，如 2026-10-01T09:00:00（B 站须晚于当前时间两小时）")
    pu.add_argument("--timezone", help="IANA 时区，配合 --schedule，如 Asia/Shanghai")
    pu.add_argument(
        "--extra",
        action="append",
        metavar="KEY=VALUE",
        help="平台专属字段透传，如 privacy_level=SELF_ONLY、privacyStatus=unlisted、facebook_page_id=…",
    )
    pu.add_argument("--wait", action="store_true", help="提交后等到各平台出结果")
    pu.add_argument("--timeout", type=float, default=600, help="--wait 的最长等待秒数")
    pu.add_argument("--yes", action="store_true", help="不指定 --clip 时确认发全部切片")
    pu.add_argument("--api-key", help="临时指定 Upload-Post API Key（配合 --save 可保存）")
    pu.add_argument("--bilibili-cookie", help="B 站 Cookie（含 SESSDATA、bili_jct、DedeUserID，配合 --save 可保存）")
    pu.add_argument("--bilibili-login", action="store_true", help="终端扫码登录 B 站并保存 Cookie 到本机")
    pu.add_argument("--save", action="store_true", help="把 --api-key / --user / --bilibili-cookie 保存到数据目录")
    pu.add_argument("--list-profiles", action="store_true", help="列出 Upload-Post profile 及 B 站账号状态")
    pu.add_argument("--status", metavar="REQUEST_ID", help="查询一次发布的各平台结果")
    pu.add_argument("--json", action="store_true")
    pu.set_defaults(func=c.cmd_publish)
    return p
