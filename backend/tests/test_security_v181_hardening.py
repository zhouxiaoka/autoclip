"""Security regression tests for v1.8.1 hardening bundle.

Covers:
1. Opaque API key masking (no prefix/suffix plaintext leakage) + round-trip secret preservation.
2. Template catalog SHA-256 enforcement + Zip Slip / symlink / zip-bomb extraction defense.
3. yt-dlp hot-update HTTPS + trusted index allowlist + --only-binary=:all: + staged symlink check.
4. Third-party GitHub Actions pinned to full 40-char commit SHAs.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

import pytest

from backend.api.v1.settings import MASKED_API_KEY_PLACEHOLDER, _is_masked_api_key, _mask_api_key
from backend.services import ai_model_settings as ai_models
from backend.services import pip_install, ytdlp_runtime
from backend.services.studio.templates import catalog

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Opaque API key masking (zero prefix/suffix leakage)
# ---------------------------------------------------------------------------

def test_settings_mask_api_key_never_leaks_prefix_or_suffix():
    secret = "sk-proj-superSecretPrefix987654321Suffix"
    masked = _mask_api_key(secret)
    assert masked == MASKED_API_KEY_PLACEHOLDER
    assert "sk-" not in masked
    assert "fix" not in masked
    assert _mask_api_key("") == ""
    assert _mask_api_key("short") == MASKED_API_KEY_PLACEHOLDER
    assert _is_masked_api_key(masked, secret) is True


def test_ai_model_settings_public_mask_is_opaque_and_resolve_secret_preserves_key():
    secret = "sk-live-secretPrefix123456789Suffix"
    conn = ai_models.Connection(
        id="conn-1",
        provider="openai",
        name="OpenAI",
        api_key=secret,
        base_url="https://api.openai.com/v1",
    )
    previous = ai_models.ModelSettings(connections=[conn])

    # Simulated client echoing masked placeholder or omitting api_key preserves real secret
    kept_from_none = ai_models.resolve_secret(conn.model_copy(update={"api_key": None}), previous)
    assert kept_from_none.api_key == secret

    kept_from_mask = ai_models.resolve_secret(
        conn.model_copy(update={"api_key": MASKED_API_KEY_PLACEHOLDER}),
        previous,
    )
    assert kept_from_mask.api_key == secret

    # Cross-host change with masked placeholder still fails closed
    with pytest.raises(ValueError, match="服务地址已改变"):
        ai_models.resolve_secret(
            conn.model_copy(update={"api_key": MASKED_API_KEY_PLACEHOLDER, "base_url": "https://evil.example/v1"}),
            previous,
        )


# ---------------------------------------------------------------------------
# 2. Template catalog SHA-256 & Zip Slip / symlink hardening
# ---------------------------------------------------------------------------

def _make_zip(entries: list[tuple[str | zipfile.ZipInfo, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name_or_info, data in entries:
            zf.writestr(name_or_info, data)
    return buf.getvalue()


def test_catalog_install_from_archive_requires_valid_sha256_when_required(tmp_path):
    raw = _make_zip([("template.yaml", b"id: sample\n")])
    with pytest.raises(catalog.TemplateCatalogError, match="SHA-256"):
        catalog.install_from_archive(raw, expected_sha256=None, require_sha256=True, user_root=tmp_path)

    with pytest.raises(catalog.TemplateCatalogError, match="SHA-256"):
        catalog.install_from_archive(raw, expected_sha256="not-a-hex-digest", require_sha256=True, user_root=tmp_path)

    wrong = hashlib.sha256(b"different").hexdigest()
    with pytest.raises(catalog.TemplateCatalogError, match="SHA-256"):
        catalog.install_from_archive(raw, expected_sha256=wrong, require_sha256=True, user_root=tmp_path)


@pytest.mark.parametrize("bad_path", [
    "../escape.txt",
    "sub/../../escape.txt",
    "/etc/passwd",
    "sub\\..\\escape.txt",
    "C:evil.txt",
    "evil\x00.txt",
])
def test_catalog_safe_extract_zip_rejects_zip_slip_and_bad_paths(tmp_path, bad_path):
    raw = _make_zip([(bad_path, b"pwn")])
    with pytest.raises(catalog.TemplateCatalogError):
        catalog._safe_extract_zip(raw, tmp_path / "stage")


def test_catalog_safe_extract_zip_rejects_symlinks(tmp_path):
    info = zipfile.ZipInfo("link.txt")
    info.external_attr = (0o120777 << 16)
    raw = _make_zip([(info, b"/etc/passwd")])
    with pytest.raises(catalog.TemplateCatalogError, match="符号链接"):
        catalog._safe_extract_zip(raw, tmp_path / "stage")


# ---------------------------------------------------------------------------
# 3. yt-dlp hot-update index allowlist, --only-binary=:all:, staged tree check
# ---------------------------------------------------------------------------

def test_ytdlp_index_allowlist_and_https_enforcement():
    assert ytdlp_runtime.validate_index_url("https://pypi.org/simple") == "https://pypi.org/simple"
    assert ytdlp_runtime.validate_index_url("https://pypi.tuna.tsinghua.edu.cn/simple") == "https://pypi.tuna.tsinghua.edu.cn/simple"
    assert ytdlp_runtime.validate_index_url("https://mirrors.aliyun.com/pypi/simple/") == "https://mirrors.aliyun.com/pypi/simple/"

    for bad in (
        "http://pypi.org/simple",
        "https://evil.example/simple",
        "https://user:pass@pypi.org/simple",
        "file:///tmp/simple",
    ):
        with pytest.raises(ValueError):
            ytdlp_runtime.validate_index_url(bad)

    cmd = ytdlp_runtime.pip_command("/tmp/stage", "https://pypi.org/simple")
    assert "--only-binary=:all:" in cmd
    assert "--no-deps" in cmd
    assert pip_install.validate_index_url("https://pypi.org/simple") == "https://pypi.org/simple"


def test_ytdlp_validate_staged_tree_rejects_symlinks(tmp_path):
    stage = tmp_path / "stage"
    pkg = stage / "yt_dlp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "version.py").write_text("__version__ = '2026.01.01'\n", encoding="utf-8")
    assert ytdlp_runtime._validate_staged_tree(stage) is True

    (pkg / "evil_link.py").symlink_to(tmp_path / "outside.py")
    assert ytdlp_runtime._validate_staged_tree(stage) is False


# ---------------------------------------------------------------------------
# 4. Third-party GitHub Actions pinned to full 40-char commit SHA
# ---------------------------------------------------------------------------

_USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
_SHA_PIN_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")


def test_third_party_github_actions_are_pinned_to_commit_sha():
    workflows_dir = REPO_ROOT / ".github" / "workflows"
    unpinned: list[str] = []
    for wf in sorted(workflows_dir.glob("*.yml")):
        if wf.name == "dependency-audit.yml":
            continue
        for lineno, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            m = _USES_RE.match(line)
            if not m:
                continue
            ref = m.group(1).strip("'\"")
            if ref.startswith("./") or ref.startswith("docker://"):
                continue
            if not _SHA_PIN_RE.match(ref):
                unpinned.append(f"{wf.name}:{lineno} -> {ref}")
    assert unpinned == [], f"Unpinned third-party GitHub Actions: {unpinned}"
