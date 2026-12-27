"""把 AutoClip 接入 AtomCode（mcp.json 的 mcpServers 配置）。

AtomCode（https://github.com/atomgit-atomcode/atomcode）的本地 MCP server 写在 mcpServers 段：

    {
      "mcpServers": {
        "autoclip": { "command": "/abs/path/autoclip", "args": ["mcp"], "timeout_ms": 3600000 }
      }
    }

- 全局配置：`~/.atomcode/mcp.json`（`ATOMCODE_HOME` 可改目录）
- 项目配置：`<项目>/.mcp.json`，项目覆盖全局；要在 AtomCode 里执行 `/mcp trust` 信任该项目后才会启动
- 条目没有 cwd 字段，模块回退只靠 `PYTHONPATH`
- `timeout_ms` 默认 30 秒，clip_video 要几分钟，所以新条目写 1 小时

对应 CLI：`autoclip mcp install atomcode`。启动命令探测与 JSONC 解析复用 opencode_setup。
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from backend.services.opencode_setup import DEFAULT_SERVER_NAME, detect_server, parse_config_text

TOOL_TIMEOUT_MS = 3_600_000


def atomcode_config_path(scope: str = "global", project_dir: Optional[Path] = None) -> Path:
    """目标配置文件：global → ~/.atomcode/mcp.json；project → <目录>/.mcp.json。"""
    if scope == "project":
        base = Path(project_dir).expanduser() if project_dir else Path.cwd()
        return base / ".mcp.json"
    home = os.environ.get("ATOMCODE_HOME")
    return (Path(home) if home else Path.home() / ".atomcode") / "mcp.json"


def build_entry(server: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """AtomCode `mcpServers` 段里的 autoclip 条目（stdio）。"""
    server = server or detect_server()
    command, *args = server["command"]
    entry: Dict[str, Any] = {"command": command, "args": args}
    if server.get("environment"):
        entry["env"] = dict(server["environment"])
    entry["timeout_ms"] = TOOL_TIMEOUT_MS
    return entry


def render_snippet(entry: Dict[str, Any], name: str = DEFAULT_SERVER_NAME) -> str:
    """手动合并进 AtomCode 配置时用的 JSON 片段。"""
    return json.dumps({"mcpServers": {name: entry}}, ensure_ascii=False, indent=2)


def _is_mergeable(item: Any) -> bool:
    """已有条目能否安全合并：条目与 env 是对象，PYTHONPATH 是字符串（env / PYTHONPATH 可缺省或为 null）。"""
    if not isinstance(item, dict):
        return False
    env = item.get("env")
    if env is None:
        return True
    return isinstance(env, dict) and isinstance(env.get("PYTHONPATH"), (str, type(None)))


def _merge_entry(existing: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    """重装只更新 command / args 与回退用的 PYTHONPATH，用户自己的 env、timeout_ms、disabled 等保留。"""
    merged = {**entry, **existing, "command": entry["command"], "args": entry["args"]}
    if "env" in entry:
        env = dict(existing.get("env") or {})
        ours = entry["env"]["PYTHONPATH"]
        paths = env["PYTHONPATH"].split(os.pathsep) if env.get("PYTHONPATH") else []
        env["PYTHONPATH"] = os.pathsep.join([ours, *(p for p in paths if p != ours)])
        merged["env"] = env
    return merged


def install_atomcode(
    target: Path,
    *,
    server: Optional[Dict[str, Any]] = None,
    name: str = DEFAULT_SERVER_NAME,
    force: bool = False,
) -> Dict[str, Any]:
    """把 autoclip 合并写进 AtomCode 配置；报告字段与 action 取值同 install_opencode。"""
    server = server or detect_server()
    entry = build_entry(server)
    report: Dict[str, Any] = {
        "ok": False,
        "action": "manual",
        "path": str(target),
        "entry": entry,
        "snippet": render_snippet(entry, name=name),
        "backup": None,
        "warnings": [],
        "error": None,
        "hint": None,
    }

    exists = target.is_file()
    data: Dict[str, Any] = {}
    lenient = False
    if exists:
        try:
            data, lenient = parse_config_text(target.read_text(encoding="utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            report.update(error=f"现有配置无法解析：{e}", hint="为免误删，请手动把下面的片段合并进配置")
            return report
        if lenient and not force:
            report.update(
                error="现有配置带注释 / 尾随逗号，重写会丢注释，没有动它",
                hint=f"确认可接受时重跑并加 --force（会先备份为 {target.name}.bak）",
            )
            return report

    # AtomCode 也认旧键 servers，但两个键同时出现会让整份配置解析失败，所以合并成 mcpServers 一个。
    sections = [data[key] for key in ("servers", "mcpServers") if data.get(key) is not None]
    if not all(isinstance(section, dict) for section in sections):
        report.update(action="error", error="配置里的 mcpServers 字段不是对象，未改动", hint="请手动清理该字段后重试")
        return report
    # 两段里有同名条目时逐字段合并，env 再逐键合并，冲突以 mcpServers 为准。
    same_name = [section[name] for section in sections if name in section]
    if not all(_is_mergeable(item) for item in same_name):
        report.update(action="error", error=f"现有的 {name} 条目格式不对，未改动", hint="请手动修正或删除该条目后重试")
        return report
    servers = {key: value for section in sections for key, value in section.items()}

    existing = {key: value for item in same_name for key, value in item.items()}
    envs = [item["env"] for item in same_name if item.get("env")]
    if envs:
        existing["env"] = {key: value for env in envs for key, value in env.items()}
    if same_name:
        entry = _merge_entry(existing, entry)
    report.update(entry=entry, snippet=render_snippet(entry, name=name))
    if existing == entry and "servers" not in data:
        report.update(ok=True, action="unchanged")
        return report

    servers[name] = entry
    data.pop("servers", None)
    data["mcpServers"] = servers

    backup: Optional[Path] = None
    if exists:
        backup = target.with_name(target.name + ".bak")
        shutil.copy2(target, backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if lenient:
        report["warnings"].append(f"原配置的注释 / 尾随逗号未保留，已重写为纯 JSON（备份：{backup}）")
    if entry.get("disabled") is True:
        report["warnings"].append("原有条目 disabled=true，AtomCode 不会加载它；本次未改动该字段")
    if server.get("kind") == "module":
        report["warnings"].append("PATH 里没有 autoclip 命令，已回退到 python -m backend.mcp_server（依赖 PYTHONPATH）")

    report.update(ok=True, action="updated" if exists else "created", backup=str(backup) if backup else None)
    return report
