"""Regression tests for YouTube/Bilibili URL and browser validation (#1431)."""

import ast
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse


def _load_youtube_validators():
    """Load validator helpers via AST without importing FastAPI/yt-dlp."""
    src = Path(__file__).resolve().parents[1] / "api" / "v1" / "youtube.py"
    text = src.read_text(encoding="utf-8")
    tree = ast.parse(text)
    wanted_assigns = {"_ALLOWED_YT_HOSTS", "_ALLOWED_COOKIES_BROWSERS"}
    wanted_funcs = {"validate_youtube_url", "validate_browser_name"}
    mod = ast.Module(body=[], type_ignores=[])
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in wanted_assigns for t in node.targets
        ):
            mod.body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in wanted_funcs:
            mod.body.append(node)
    ns = {"Optional": Optional, "urlparse": urlparse}
    exec(compile(mod, str(src), "exec"), ns)
    return ns["validate_youtube_url"], ns["validate_browser_name"], text


def test_validate_youtube_url_accepts_valid_and_rejects_spoofed_or_flags():
    validate_youtube_url, _, text = _load_youtube_validators()

    assert validate_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert validate_youtube_url("https://youtube.com/shorts/abc123")
    assert validate_youtube_url("https://music.youtube.com/watch?v=abc")
    assert validate_youtube_url("https://youtu.be/dQw4w9WgXcQ")
    assert validate_youtube_url("http://m.youtube.com/watch?v=abc")

    assert not validate_youtube_url("")
    assert not validate_youtube_url("https://evil.example/?youtube.com")
    assert not validate_youtube_url("https://evil-youtube.com/watch?v=1")
    assert not validate_youtube_url("--exec=whoami#youtube.com")
    assert not validate_youtube_url("file:///etc/passwd#youtube.com")
    assert not validate_youtube_url("ftp://youtube.com/video")

    assert 'cmd.extend(["--", url.strip()])' in text


def test_validate_browser_name_allowlist():
    _, validate_browser_name, _ = _load_youtube_validators()

    assert validate_browser_name(None) is None
    assert validate_browser_name("") is None
    assert validate_browser_name("Chrome") == "chrome"
    assert validate_browser_name(" firefox ") == "firefox"
    assert validate_browser_name("safari") == "safari"
    assert validate_browser_name("--evil-flag") is None
    assert validate_browser_name("unknown_browser") is None


def test_bilibili_download_validates_url():
    src = Path(__file__).resolve().parents[1] / "api" / "v1" / "bilibili.py"
    text = src.read_text(encoding="utf-8")
    idx = text.index("async def create_bilibili_download_task")
    body = text[idx : idx + 400]
    assert "validate_bilibili_url(request.url)" in body
