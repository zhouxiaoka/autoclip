#!/usr/bin/env python3
"""
统一改版本号 + 滚动 CHANGELOG，周更用。

    python scripts/bump_version.py 1.3.0            # 改文件、滚 CHANGELOG，不提交
    python scripts/bump_version.py 1.3.0 --commit   # 顺带 git commit（不打 tag，tag 由人打）
    python scripts/bump_version.py --check          # 只检查各处版本号是否一致（CI 可用）

会改：
  src-tauri/tauri.conf.json  "version"
  src-tauri/Cargo.toml       version = "..."（[package] 段）
  src-tauri/Cargo.lock       autoclip-desktop 的 version
  pyproject.toml             version = "..."（[project] 段）
  server.json                顶层 "version" 与 packages[].version
  mcpb/manifest.json         "version"
  mcpb/pyproject.toml        [project] version 与 autoclip-mcp==... 依赖版本
  backend/core/desktop_config.py  AUTOCLIP_APP_VERSION 的回退值
  backend/__init__.py        CLI / MCP 的 __version__
  CHANGELOG.md               [未发布] → [X.Y.Z] - YYYY-MM-DD，再插入一个空的 [未发布]；底部 compare 链接

`--check` 要求桌面壳、Cargo、桌面回退值和 __version__ 同为 X.Y.Z。
pyproject 的发行版本可以与之相同，也可以是同一个 X.Y.Z 的 PEP 440 post 发行
（例如产品 1.5.7、PyPI 1.5.7.post1）。下一次 `bump_version.py X.Y.Z` 会把
pyproject 一并改回新产品版本。

只用标准库。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/zhouxiaoka/autoclip"

TAURI_CONF = ROOT / "src-tauri" / "tauri.conf.json"
CARGO_TOML = ROOT / "src-tauri" / "Cargo.toml"
CARGO_LOCK = ROOT / "src-tauri" / "Cargo.lock"
PYPROJECT = ROOT / "pyproject.toml"
SERVER_JSON = ROOT / "server.json"
MCPB_MANIFEST = ROOT / "packaging" / "mcpb" / "manifest.json"
MCPB_PYPROJECT = ROOT / "packaging" / "mcpb" / "pyproject.toml"
CLAUDE_PLUGIN = ROOT / ".claude-plugin" / "plugin.json"
HOMEBREW_CASK = ROOT / "packaging" / "homebrew" / "autoclip.rb"
WINGET_DIR = ROOT / "packaging" / "winget"
DESKTOP_CONFIG = ROOT / "backend" / "core" / "desktop_config.py"
PACKAGE_INIT = ROOT / "backend" / "__init__.py"
CHANGELOG = ROOT / "docs" / "CHANGELOG.md"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
LOCK_VERSION = re.compile(r'(^name = "autoclip-desktop"\nversion = ")[^"]+("$)', re.MULTILINE)
MCPB_DEP_VERSION = re.compile(r'("autoclip-mcp==)[^"]+(")')
PYPROJECT_KEY = "pyproject.toml"
PYPI_VERSION_KEYS = frozenset({"pyproject.toml", "server.json:package", "mcpb/pyproject.toml:dep"})


def pypi_version_matches_product(product: str, pypi: str) -> bool:
    """PyPI 发行号等于产品版本，或是它的 1.5.7.post1 这种 post 发行。"""
    if not SEMVER.fullmatch(product or ""):
        return False
    if pypi == product:
        return True
    return re.fullmatch(re.escape(product) + r"\.post[1-9]\d*", pypi or "") is not None


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _write(p: Path, s: str) -> None:
    p.write_text(s, encoding="utf-8")


# ------------------------------------------------------------------ readers ---

def current_versions() -> dict[str, str]:
    out: dict[str, str] = {}
    out["tauri.conf.json"] = json.loads(_read(TAURI_CONF))["version"]

    m = re.search(r'^\[package\][^\[]*?^version\s*=\s*"([^"]+)"', _read(CARGO_TOML), re.MULTILINE | re.DOTALL)
    out["Cargo.toml"] = m.group(1) if m else "?"

    m = LOCK_VERSION.search(_read(CARGO_LOCK))
    out["Cargo.lock"] = m.group(0).split('version = "', 1)[1].rstrip('"') if m else "?"

    m = re.search(r'^\[project\][^\[]*?^version\s*=\s*"([^"]+)"', _read(PYPROJECT), re.MULTILINE | re.DOTALL)
    out["pyproject.toml"] = m.group(1) if m else "?"

    if SERVER_JSON.is_file():
        srv = json.loads(_read(SERVER_JSON))
        out["server.json"] = str(srv.get("version") or "?")
        pkgs = srv.get("packages") or []
        out["server.json:package"] = str(pkgs[0].get("version") or "?") if pkgs and isinstance(pkgs[0], dict) else "?"

    if MCPB_MANIFEST.is_file():
        out["mcpb/manifest.json"] = str(json.loads(_read(MCPB_MANIFEST)).get("version") or "?")

    if MCPB_PYPROJECT.is_file():
        mcpb_text = _read(MCPB_PYPROJECT)
        m = re.search(r'^\[project\][^\[]*?^version\s*=\s*"([^"]+)"', mcpb_text, re.MULTILINE | re.DOTALL)
        out["mcpb/pyproject.toml"] = m.group(1) if m else "?"
        m_dep = MCPB_DEP_VERSION.search(mcpb_text)
        out["mcpb/pyproject.toml:dep"] = m_dep.group(0).split("==", 1)[1].rstrip('"') if m_dep else "?"

    if CLAUDE_PLUGIN.is_file():
        out[".claude-plugin/plugin.json"] = str(json.loads(_read(CLAUDE_PLUGIN)).get("version") or "?")

    m = re.search(r'os\.getenv\("AUTOCLIP_APP_VERSION",\s*"([^"]+)"\)', _read(DESKTOP_CONFIG))
    out["desktop_config.py"] = m.group(1) if m else "?"
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', _read(PACKAGE_INIT), re.MULTILINE)
    out["backend/__init__.py"] = m.group(1) if m else "?"
    return out


def dist_manifest_versions() -> dict[str, str]:
    """Read versions from Homebrew cask and WinGet manifests (updated on release via update_pkg_manifests.py)."""
    out: dict[str, str] = {}
    if HOMEBREW_CASK.is_file():
        m = re.search(r'^\s*version\s+"([^"]+)"', _read(HOMEBREW_CASK), re.MULTILINE)
        out["homebrew/autoclip.rb"] = m.group(1) if m else "?"
    if WINGET_DIR.is_dir():
        for path in sorted(WINGET_DIR.glob("*.yaml")):
            m = re.search(r"^PackageVersion:\s*['\"]?([^'\"\s]+)['\"]?", _read(path), re.MULTILINE)
            out[f"winget/{path.name}"] = m.group(1) if m else "?"
    return out


# ------------------------------------------------------------------ writers ---

def set_version(new: str) -> None:
    conf = json.loads(_read(TAURI_CONF))
    conf["version"] = new
    _write(TAURI_CONF, json.dumps(conf, ensure_ascii=False, indent=2) + "\n")

    def _sub_section(text: str, section: str) -> str:
        # 只替换指定 [section] 段里的第一个 version =，别碰依赖表里的 version
        pattern = re.compile(rf'(^\[{re.escape(section)}\][^\[]*?^version\s*=\s*")[^"]+(")', re.MULTILINE | re.DOTALL)
        new_text, n = pattern.subn(rf"\g<1>{new}\g<2>", text, count=1)
        if n != 1:
            raise SystemExit(f"没找到 [{section}] 段的 version 字段")
        return new_text

    _write(CARGO_TOML, _sub_section(_read(CARGO_TOML), "package"))
    locked, n = LOCK_VERSION.subn(rf'\g<1>{new}\g<2>', _read(CARGO_LOCK), count=1)
    if n != 1:
        raise SystemExit("Cargo.lock 里没找到 autoclip-desktop 版本")
    _write(CARGO_LOCK, locked)
    _write(PYPROJECT, _sub_section(_read(PYPROJECT), "project"))

    if SERVER_JSON.is_file():
        srv = json.loads(_read(SERVER_JSON))
        srv["version"] = new
        for pkg in srv.get("packages") or []:
            if isinstance(pkg, dict) and pkg.get("identifier") == "autoclip-mcp":
                pkg["version"] = new
        _write(SERVER_JSON, json.dumps(srv, ensure_ascii=False, indent=2) + "\n")

    if MCPB_MANIFEST.is_file():
        manifest = json.loads(_read(MCPB_MANIFEST))
        manifest["version"] = new
        _write(MCPB_MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    if MCPB_PYPROJECT.is_file():
        mcpb_text = _sub_section(_read(MCPB_PYPROJECT), "project")
        mcpb_text, dep_n = MCPB_DEP_VERSION.subn(rf'\g<1>{new}\g<2>', mcpb_text, count=1)
        if dep_n != 1:
            raise SystemExit("mcpb/pyproject.toml 里没找到 autoclip-mcp== 依赖版本")
        _write(MCPB_PYPROJECT, mcpb_text)

    if CLAUDE_PLUGIN.is_file():
        plugin = json.loads(_read(CLAUDE_PLUGIN))
        plugin["version"] = new
        _write(CLAUDE_PLUGIN, json.dumps(plugin, ensure_ascii=False, indent=2) + "\n")

    dc = _read(DESKTOP_CONFIG)
    dc_new, n = re.subn(r'(os\.getenv\("AUTOCLIP_APP_VERSION",\s*")[^"]+(")', rf"\g<1>{new}\g<2>", dc, count=1)
    if n != 1:
        raise SystemExit("desktop_config.py 里没找到 AUTOCLIP_APP_VERSION 回退值")
    _write(DESKTOP_CONFIG, dc_new)
    package, n = re.subn(r'(^__version__\s*=\s*")[^"]+("$)', rf"\g<1>{new}\g<2>", _read(PACKAGE_INIT), count=1, flags=re.MULTILINE)
    if n != 1:
        raise SystemExit("backend/__init__.py 里没找到 __version__")
    _write(PACKAGE_INIT, package)


def roll_changelog(new: str, today: str) -> None:
    text = _read(CHANGELOG)
    if f"## [{new}]" in text:
        print(f"CHANGELOG 已有 [{new}]，跳过滚动")
        return
    if "## [未发布]" not in text:
        raise SystemExit("CHANGELOG.md 里没有 `## [未发布]` 段")

    text = text.replace(
        "## [未发布]",
        f"## [未发布]\n\n_（本周尚无改动）_\n\n## [{new}] - {today}",
        1,
    )

    # 底部链接：把 Unreleased 指到新 tag，并补一条新版本的 compare 链接
    prev = None
    m = re.search(r"^- \[Unreleased\]: .*/compare/v([\d.]+)\.\.\.HEAD$", text, re.MULTILINE)
    if m:
        prev = m.group(1)
        text = re.sub(
            r"^- \[Unreleased\]: .*$",
            f"- [Unreleased]: {REPO_URL}/compare/v{new}...HEAD",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        link = (f"- [{new}]: {REPO_URL}/compare/v{prev}...v{new}" if prev != new
                else f"- [{new}]: {REPO_URL}/releases/tag/v{new}")
        text = text.replace(
            f"- [Unreleased]: {REPO_URL}/compare/v{new}...HEAD",
            f"- [Unreleased]: {REPO_URL}/compare/v{new}...HEAD\n{link}",
            1,
        )
    _write(CHANGELOG, text)


# --------------------------------------------------------------------- main ---

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", nargs="?", help="新版本号，如 1.3.0")
    ap.add_argument("--check", action="store_true", help="只检查各处版本号是否一致")
    ap.add_argument("--commit", action="store_true", help="改完后 git commit -m 'chore: release vX.Y.Z'")
    ap.add_argument("--date", default=dt.datetime.now(tz=dt.timezone.utc).astimezone().date().isoformat(), help="CHANGELOG 用的日期，默认今天")
    args = ap.parse_args(argv)

    versions = current_versions()
    if args.check or not args.version:
        product_versions = {k: v for k, v in versions.items() if k not in PYPI_VERSION_KEYS}
        distinct = set(product_versions.values())
        pypi = versions.get(PYPROJECT_KEY, "")
        pypi_versions = {k: v for k, v in versions.items() if k in PYPI_VERSION_KEYS}
        for k, v in versions.items():
            print(f"{k:24s} {v}")
        product = next(iter(distinct)) if len(distinct) == 1 else ""
        if (
            len(distinct) != 1
            or not pypi_version_matches_product(product, pypi)
            or any(v != pypi for v in pypi_versions.values())
        ):
            print("版本号不一致", file=sys.stderr)
            return 1
        dist_versions = dist_manifest_versions()
        if dist_versions:
            for k, v in dist_versions.items():
                print(f"{k:24s} {v}")
            if len(set(dist_versions.values())) != 1 or "?" in dist_versions.values():
                print("分发清单（Homebrew / WinGet）版本号不一致", file=sys.stderr)
                return 1
        if pypi == product:
            print(f"一致：{product}")
        else:
            print(f"一致：产品 {product}，PyPI {pypi}")
        return 0

    new = args.version.lstrip("v")
    if not SEMVER.match(new):
        raise SystemExit(f"版本号要是 X.Y.Z：{args.version}")

    set_version(new)
    roll_changelog(new, args.date)
    print(f"已把 {', '.join(versions)} 改为 {new}，CHANGELOG 已滚动到 [{new}] - {args.date}")

    if args.commit:
        candidates = (
            TAURI_CONF, CARGO_TOML, CARGO_LOCK, PYPROJECT,
            SERVER_JSON, MCPB_MANIFEST, MCPB_PYPROJECT, CLAUDE_PLUGIN,
            DESKTOP_CONFIG, PACKAGE_INIT, CHANGELOG,
        )
        files = [str(p.relative_to(ROOT)) for p in candidates if p.is_file()]
        subprocess.run(["git", "add", *files], cwd=ROOT, check=True)
        subprocess.run(["git", "commit", "-m", f"chore: release v{new}"], cwd=ROOT, check=True)
        print("已提交未公开候选源码。下一步：推送候选分支，运行未打标签的 Desktop Build；双平台产品验收和 Internal Acceptance 通过后，才在被验收提交创建带验收回执的标签。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
