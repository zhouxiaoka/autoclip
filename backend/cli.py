#!/usr/bin/env python3
"""
autoclip — 命令行出片（Facade；核心子命令按职责拆至 cli_parts/）。

    autoclip run video.mp4                         # 用桌面应用里配好的模型
    autoclip run video.mp4 --provider ollama       # 本地 Ollama（默认 qwen2.5:7b，无需 key）
    autoclip run video.mp4 --provider lmstudio --model qwen2.5-7b-instruct
    AUTOCLIP_API_KEY=sk-... autoclip run video.mp4 --provider openai --base-url https://api.deepseek.com/v1 --model deepseek-chat
    autoclip run video.mp4 --srt video.srt --min-score 0.6 --json
    autoclip list / show <project_id> / providers / doctor
    autoclip publish <project_id> --clip 2 --platform tiktok --platform youtube   # 经 Upload-Post 发到海外平台
    autoclip mcp install opencode                  # 把 AutoClip 写进 opencode 的 MCP 配置（默认全局）
    autoclip mcp install atomcode                  # 同上，写进 AtomCode 的 ~/.atomcode/mcp.json

产物与桌面应用共用同一个数据目录（mac: ~/Library/Application Support/AutoClip），
跑完在桌面应用首页就能看到。用 --data-dir 或 AUTOCLIP_DATA_DIR 可以换目录。

不装包也能用：`python -m backend.cli ...`；`pip install -e .` 之后有 `autoclip` 命令。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from backend import __version__

if __name__ == "__main__" and "backend.cli" not in sys.modules:
    sys.modules["backend.cli"] = sys.modules[__name__]
    if "backend" in sys.modules:
        setattr(sys.modules["backend"], "cli", sys.modules[__name__])

from backend.cli_parts.parser import _add_llm_args, build_parser
from backend.cli_parts.publish_commands import (
    _cli_bilibili_qr_login,
    _print_opencode_next_steps,
    _print_publish_status,
    _split_cli_platforms,
    cmd_export,
    cmd_mcp,
    cmd_mcp_install,
    cmd_publish,
)
from backend.cli_parts.run_commands import (
    _cmd_run_body,
    cmd_doctor,
    cmd_ingest,
    cmd_list,
    cmd_outputs,
    cmd_produce,
    cmd_providers,
    cmd_render,
    cmd_run,
    cmd_show,
)
from backend.services.local_runner import (
    PROVIDER_CHOICES,
    LLMOverride,
    RunRequest,
    configure_environment,
    setup_logging,
)

STAGE_NAMES = {
    "INGEST": "准备",
    "SUBTITLE": "字幕",
    "ANALYZE": "分析",
    "HIGHLIGHT": "选段",
    "EXPORT": "导出",
    "DONE": "完成",
}
_TTY = sys.stderr.isatty()


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _TTY else s


def _dim(s: str) -> str:
    return _c("2", s)


def _bold(s: str) -> str:
    return _c("1", s)


def _err(msg: str) -> None:
    print(_c("31", "error: ") + msg, file=sys.stderr)


def _llm_override(args: argparse.Namespace) -> LLMOverride:
    supplied = getattr(args, "api_key", None)
    if supplied:
        print("警告：--api-key 已弃用，请改用环境变量 AUTOCLIP_API_KEY。", file=sys.stderr)
    return LLMOverride(
        provider=getattr(args, "provider", None),
        model=getattr(args, "model", None),
        base_url=getattr(args, "base_url", None),
        api_key=supplied or os.getenv("AUTOCLIP_API_KEY"),
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_environment(Path(args.data_dir) if args.data_dir else None)
    setup_logging(verbose=args.verbose)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        _err("已中断")
        return 130


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "LLMOverride",
    "PROVIDER_CHOICES",
    "RunRequest",
    "STAGE_NAMES",
    "_TTY",
    "__version__",
    "_add_llm_args",
    "_bold",
    "_c",
    "_cli_bilibili_qr_login",
    "_cmd_run_body",
    "_dim",
    "_err",
    "_llm_override",
    "_print_opencode_next_steps",
    "_print_publish_status",
    "_split_cli_platforms",
    "build_parser",
    "cmd_doctor",
    "cmd_export",
    "cmd_ingest",
    "cmd_list",
    "cmd_mcp",
    "cmd_mcp_install",
    "cmd_outputs",
    "cmd_produce",
    "cmd_providers",
    "cmd_publish",
    "cmd_render",
    "cmd_run",
    "cmd_show",
    "configure_environment",
    "main",
    "setup_logging",
]
