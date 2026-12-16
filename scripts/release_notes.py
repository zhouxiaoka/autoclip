#!/usr/bin/env python3
"""
从 CHANGELOG.md 抽出某个版本的段落，拼上「英文在上 + 中文在下」双语平台安装说明，给 GitHub Release 当正文。
desktop-build.yml 的 release job 调它；本地也可以预览：

    python scripts/release_notes.py v1.6.4            # 打印
    python scripts/release_notes.py v1.6.4 -o body.md

版本在 CHANGELOG 里找不到时只输出平台说明（不让发版失败）。只用标准库。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "docs" / "CHANGELOG.md"

_MACOS_NOTARIZED_MIN_VERSION = (1, 7, 3)


def _is_macos_notarized_version(ver: str) -> bool:
    """Return True if *ver* is v1.7.3 or later (official macOS Developer ID signing & notarization)."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", ver.lstrip("v"))
    if not m:
        return True
    return tuple(int(part) for part in m.groups()) >= _MACOS_NOTARIZED_MIN_VERSION


DOWNLOAD_NOTES_EN = """\
### Download & Install

| Platform | File | First Launch |
|---|---|---|
{macos_rows}\
| Windows 10/11 x64 | `AutoClip.Desktop_{ver}_x64-setup.exe` | Unsigned: SmartScreen → **More info → Run anyway** |
| CLI / MCP (Python 3.11+) | `autoclip-{ver}-cli-mcp.zip` / `autoclip_mcp-{ver}-py3-none-any.whl` | Setup & model config included in ZIP; requires FFmpeg |

- **Zero runtime prerequisites**: Both desktop installers bundle portable Python and static FFmpeg. The Windows installer is per-user (no admin rights required) and downloads WebView2 automatically if missing.
- **Intel Mac / Linux**: No desktop installer is provided; use Docker (`DOCKER.md`), `uvx autoclip-mcp`, or install the CLI from source (`python -m pip install --no-deps .`).
- **Quick CLI / MCP & Skill install**: Run `uvx autoclip-mcp` to install and start the MCP server, and `npx skills add zhouxiaoka/autoclip` to install the skill.
- **Verification & code signing**: {signing_note} All releases are built publicly via GitHub Actions `Desktop Build`; verify SHA-256 hashes against the attached `build-provenance.json` before running (Windows: `Get-FileHash AutoClip.Desktop_{ver}_x64-setup.exe -Algorithm SHA256`; macOS: `shasum -a 256 AutoClip.Desktop_{ver}_aarch64.dmg`). If a listed file is missing, that platform's build failed for this tag — check the Desktop Build workflow run.
- **First run & transcription**: If your project list is empty, click **Try Sample Project** on the home screen (bundled offline, no API key required). Videos without subtitles download the local transcription component on first use (~220 MB, up to ~15 min on slow networks); if slow or blocked, switch to cloud transcription in **Settings → Default Models → Speech to Subtitles**.
"""

_MACOS_ROWS_EN_NOTARIZED = (
    "| macOS (Apple Silicon) | `AutoClip.Desktop_{ver}_aarch64.dmg` | "
    "**Signed with Apple Developer ID & notarized by Apple (v1.7.3+)** — drag to Applications and double-click to open directly |\n"
)
_MACOS_ROWS_EN_UNSIGNED = (
    "| macOS 15+ (Apple Silicon) | `AutoClip.Desktop_{ver}_aarch64.dmg` | "
    "Double-click once. If blocked: System Settings → Privacy & Security → **Open Anyway** ([Apple](https://developer.apple.com/news/?id=saqachfa)) |\n"
    "| Older macOS (Apple Silicon) | Same as above | Unsigned / unnotarized: right-click app → **Open** |\n"
)
_SIGNING_NOTE_EN_NOTARIZED = (
    "Starting in v1.7.3, macOS (Apple Silicon) builds are signed with an Apple Developer ID certificate and notarized by Apple. "
    "Windows x64 installers are not yet code-signed (tracked in [#119](https://github.com/zhouxiaoka/autoclip/issues/119))."
)
_SIGNING_NOTE_EN_UNSIGNED = (
    "Installers for this version were not code-signed / notarized ([#119](https://github.com/zhouxiaoka/autoclip/issues/119))."
)

FEEDBACK_NOTES_EN = """\
### Feedback
- Known issues & status: #96 · Bug reports: [Issue Templates](https://github.com/zhouxiaoka/autoclip/issues/new/choose) · Ideas & usage: [Discussions](https://github.com/zhouxiaoka/autoclip/discussions)
"""

DOWNLOAD_NOTES_ZH = """\
### 下载与安装

| 平台 | 文件 | 首次打开 |
|---|---|---|
{macos_rows}\
| Windows 10/11 x64 | `AutoClip.Desktop_{ver}_x64-setup.exe` | 未签名：SmartScreen → **更多信息 → 仍要运行** |
| CLI / MCP（Python 3.11+） | `autoclip-{ver}-cli-mcp.zip` / `autoclip_mcp-{ver}-py3-none-any.whl` | ZIP 内含安装与模型配置说明，需 FFmpeg |

- **开箱即用**：两个桌面包均内置便携 Python 与静态 FFmpeg，无需预装环境；Windows 安装包按用户安装，不需要管理员权限，缺 WebView2 会自动下载。
- **Intel Mac / Linux**：目前没有桌面安装包，请使用 Docker（`DOCKER.md`）、`uvx autoclip-mcp`，或从源码安装（在仓库根目录执行 `python -m pip install --no-deps .`）。
- **快捷安装 MCP / Skill**：不下载 ZIP 时，可执行 `uvx autoclip-mcp` 安装并启动 MCP，`npx skills add zhouxiaoka/autoclip` 安装 skill。
- **校验与签名说明**：{signing_note}所有安装包均由公开 GitHub Actions `Desktop Build` 构建，运行前可在附件 `build-provenance.json` 核对安装包 SHA-256（Windows：`Get-FileHash AutoClip.Desktop_{ver}_x64-setup.exe -Algorithm SHA256`；macOS：`shasum -a 256 AutoClip.Desktop_{ver}_aarch64.dmg`）。
- **首次体验与转写**：安装后若项目列表为空，可点首页「用示例项目看看效果」（内置离线示例，无需 API Key）。没有字幕的视频首次会下载本地转写组件（约 220 MB，国内网络约 15 分钟）；装不上或太慢时，可在「设置 → 默认模型 → 语音转字幕」改用百炼云端转写（音频会上传到云端），导入被拦住时可直接点「改用云端转写」。
"""

_MACOS_ROWS_ZH_NOTARIZED = (
    "| macOS（Apple Silicon） | `AutoClip.Desktop_{ver}_aarch64.dmg` | "
    "**已通过 Apple Developer ID 签名与 Apple 公证（v1.7.3+）**——拖入「应用程序」后直接双击打开 |\n"
)
_MACOS_ROWS_ZH_UNSIGNED = (
    "| macOS 15 及以上（Apple Silicon） | `AutoClip.Desktop_{ver}_aarch64.dmg` | "
    "双击一次。若被拦截：系统设置 → 隐私与安全性 → **仍要打开**（[Apple](https://developer.apple.com/news/?id=saqachfa)） |\n"
    "| 较旧的 macOS（Apple Silicon） | 同上 | 未公证：右键应用 → **打开** |\n"
)
_SIGNING_NOTE_ZH_NOTARIZED = (
    "自 v1.7.3 起，macOS（Apple Silicon）安装包已通过 Apple Developer ID 签名与 Apple 公证；"
    "Windows x64 安装包目前尚未签名（进度见 [#119](https://github.com/zhouxiaoka/autoclip/issues/119)）。"
)
_SIGNING_NOTE_ZH_UNSIGNED = (
    "该版本桌面包尚未购置代码签名 / Apple 公证（[#119](https://github.com/zhouxiaoka/autoclip/issues/119)）。"
)

FEEDBACK_NOTES_ZH = """\
### 反馈
- 已知问题与当前状态：#96 · 能复现的故障走 [Issue 模板](https://github.com/zhouxiaoka/autoclip/issues/new/choose) · 想法与用法走 [Discussions](https://github.com/zhouxiaoka/autoclip/discussions)
"""

_EN_SUBHEADINGS = {
    "what's new",
    "whats new",
    "added",
    "new",
    "fixes & improvements",
    "fixes and improvements",
    "changed",
    "fixed",
    "improvements",
    "security",
    "breaking changes",
}

_HIGHLIGHT_HEADINGS = {"要点", "用户更新要点", "highlights"}


def changelog_section(version: str) -> str | None:
    """返回 `## [version]` 到下一个 `## [` 之间的正文（不含标题行）。"""
    if not CHANGELOG.exists():
        return None
    text = CHANGELOG.read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.MULTILINE | re.DOTALL)
    if not m:
        return None
    body = m.group(1).strip()
    return body or None


def _split_highlights(body: str) -> tuple[str | None, str | None]:
    """从 `### 要点` 段中拆分 `#### English` 与 `#### 中文`（任意顺序）。"""
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    unscoped: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^####\s+(.+?)\s*$", line.strip())
        if m:
            title = m.group(1).strip().lower()
            if title in {"english", "en"}:
                current = "en"
                blocks.setdefault("en", [])
                continue
            if title in {"中文", "简体中文", "chinese", "zh", "zh-cn"}:
                current = "zh"
                blocks.setdefault("zh", [])
                continue
            current = None
            continue
        if current is not None:
            blocks[current].append(line)
        else:
            unscoped.append(line)
    en_text = "\n".join(blocks.get("en", [])).strip() or None
    zh_text = "\n".join(blocks.get("zh", [])).strip() or None
    if en_text is None and zh_text is None:
        raw = "\n".join(unscoped).strip()
        if raw:
            zh_text = raw
    return en_text, zh_text


def split_bilingual_changelog(section: str) -> tuple[str, str]:
    """把 CHANGELOG 单版本段落拆分为 (English markdown, 中文 markdown)。"""
    matches = list(re.finditer(r"^###\s+([^\n]+)$", section, re.MULTILINE))
    if not matches:
        return "", section.strip()

    en_parts: list[str] = []
    zh_parts: list[str] = []

    preamble = section[: matches[0].start()].strip()
    if preamble:
        zh_parts.append(preamble)

    for idx, match in enumerate(matches):
        heading = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(section)
        body = section[start:end].strip()
        if not body:
            continue
        lower = heading.lower()
        if lower in _HIGHLIGHT_HEADINGS:
            en_hl, zh_hl = _split_highlights(body)
            if en_hl:
                en_parts.append(f"### Highlights\n\n{en_hl}")
            if zh_hl:
                zh_parts.append(f"### 更新要点\n\n{zh_hl}")
        elif lower in _EN_SUBHEADINGS or re.fullmatch(r"[A-Za-z0-9 &/'’\-:+()]+", heading):
            en_parts.append(f"### {heading}\n\n{body}")
        else:
            zh_parts.append(f"### {heading}\n\n{body}")

    return "\n\n".join(en_parts).strip(), "\n\n".join(zh_parts).strip()


def build(tag: str) -> str:
    ver = tag.lstrip("v")
    section = changelog_section(ver)
    en_changes = ""
    zh_changes = ""
    if section:
        en_changes, zh_changes = split_bilingual_changelog(section)

    notarized = _is_macos_notarized_version(ver)
    macos_rows_en = (_MACOS_ROWS_EN_NOTARIZED if notarized else _MACOS_ROWS_EN_UNSIGNED).format(ver=ver)
    macos_rows_zh = (_MACOS_ROWS_ZH_NOTARIZED if notarized else _MACOS_ROWS_ZH_UNSIGNED).format(ver=ver)
    signing_note_en = _SIGNING_NOTE_EN_NOTARIZED if notarized else _SIGNING_NOTE_EN_UNSIGNED
    signing_note_zh = _SIGNING_NOTE_ZH_NOTARIZED if notarized else _SIGNING_NOTE_ZH_UNSIGNED

    parts = [
        f"## AutoClip Desktop v{ver}\n",
        "[English](#english) · [中文](#中文)\n",
        "## English\n",
    ]
    if en_changes:
        parts.append(en_changes + "\n")
    else:
        parts.append(
            f"_Full changelog: [docs/CHANGELOG.md](https://github.com/zhouxiaoka/autoclip/blob/main/docs/CHANGELOG.md)._\n"
        )
    parts.append(DOWNLOAD_NOTES_EN.format(ver=ver, macos_rows=macos_rows_en, signing_note=signing_note_en))
    parts.append(FEEDBACK_NOTES_EN)
    parts.append("---\n")
    parts.append("## 中文\n")
    if zh_changes:
        parts.append(zh_changes + "\n")
    else:
        parts.append(
            f"_docs/CHANGELOG.md 里没有 [{ver}] 段；完整变更见 [docs/CHANGELOG.md](https://github.com/zhouxiaoka/autoclip/blob/main/docs/CHANGELOG.md)。_\n"
        )
    parts.append(DOWNLOAD_NOTES_ZH.format(ver=ver, macos_rows=macos_rows_zh, signing_note=signing_note_zh))
    parts.append(FEEDBACK_NOTES_ZH)
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tag", help="如 v1.6.4")
    ap.add_argument("-o", "--output", help="写到文件；不给则打印到 stdout")
    args = ap.parse_args(argv)

    body = build(args.tag)
    if args.output:
        Path(args.output).write_text(body, encoding="utf-8")
    else:
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
