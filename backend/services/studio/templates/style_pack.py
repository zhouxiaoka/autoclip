"""Declarative ``.autoclip-style.zip`` Style Pack export and hardened import.

A style pack is a portable, purely declarative archive designed for creator-to-creator
sharing without shipping executable HTML/JS/CSS:

    <template_id>.autoclip-style.zip
    ├── style-pack.json        # Strict StylePackManifest (metadata + fonts + StyleDocument v2)
    └── poster.webp            # Optional preview image (validated by magic bytes)

Security contract on import:
  1. Compressed size cap (5 MB), uncompressed size cap (10 MB), member count cap (16)
  2. Rejects symlinks (reuses ``catalog._is_symlink``), ``..``, absolute paths, backslashes
  3. Strict filename allowlist (no HTML/JS/CSS/SVG/scripts/binaries)
  4. Strict Pydantic ``StyleDocument`` v2 (``extra="forbid"``) + recursive XSS/SSRF/URL rejection
  5. Poster magic-byte verification (WebP/PNG/JPEG)
  6. Fresh local synthesis via ``cloner.synthesize_template_dir`` + ``registry.load_folder`` contract
  7. Atomic installation into ``user_templates_root()`` without overwriting built-in template IDs
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.core.failure_codes import UserFacingError
from backend.services.studio.templates import catalog, cloner, registry
from backend.services.studio.templates.cloner_parts.style_document import SOURCE_FILE, StyleDocument
from backend.services.studio.templates.spec import is_valid_template_slug

STYLE_PACK_FORMAT = 'autoclip-style-pack'
STYLE_PACK_VERSION = 1
STYLE_PACK_MANIFEST_NAME = 'style-pack.json'
STYLE_PACK_EXTENSION = '.autoclip-style.zip'

MAX_STYLE_PACK_BYTES = 5 * 1024 * 1024
MAX_STYLE_PACK_EXTRACTED_BYTES = 10 * 1024 * 1024
MAX_STYLE_PACK_MEMBERS = 16
MAX_POSTER_BYTES = 4 * 1024 * 1024

ALLOWED_POSTER_NAMES = frozenset({'poster.webp', 'poster.png', 'poster.jpg'})
ALLOWED_PACK_FILES = frozenset({STYLE_PACK_MANIFEST_NAME, SOURCE_FILE, *ALLOWED_POSTER_NAMES})
BUILTIN_TEMPLATE_IDS = frozenset({'editorial', 'street', 'news', 'cinema', 'editorial_landscape', 'classic'})

_SAFE_FONT_FAMILY_RE = re.compile(r'^[A-Za-z0-9 _\-.\u4e00-\u9fff]{1,80}$')
_UNSAFE_STRING_RE = re.compile(
    r'(<\s*/?\s*[a-zA-Z]|javascript\s*:|vbscript\s*:|data\s*:|https?\s*://|file\s*://|ftp\s*://|url\s*\(|@import\b|expression\s*\()',
    re.IGNORECASE,
)


class StylePackError(UserFacingError):
    """Raised when a style pack cannot be exported or fails security/schema validation."""


class FontMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    family: str = Field(min_length=1, max_length=80)
    weight: int = Field(default=700, ge=100, le=900)
    italic: bool = False
    fallback: Literal['sans', 'serif', 'mono', 'display'] = 'sans'

    @field_validator('family')
    @classmethod
    def validate_family(cls, value: str) -> str:
        cleaned = value.strip()
        if not _SAFE_FONT_FAMILY_RE.match(cleaned):
            raise ValueError('字体名称包含非法字符')
        return cleaned


class StylePackManifest(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    format: Literal['autoclip-style-pack'] = STYLE_PACK_FORMAT
    format_version: Literal[1] = STYLE_PACK_VERSION
    template_id: str = Field(min_length=2, max_length=32)
    name_zh: str = Field(min_length=1, max_length=40)
    name_en: str = Field(min_length=1, max_length=40)
    fonts: list[FontMetadata] = Field(default_factory=list, max_length=8)
    poster_file: Literal['poster.webp', 'poster.png', 'poster.jpg'] | None = None
    style_document: StyleDocument

    @field_validator('template_id')
    @classmethod
    def validate_template_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not is_valid_template_slug(cleaned):
            raise ValueError(f'无效的风格包 ID: {cleaned}')
        return cleaned

    @field_validator('name_zh', 'name_en')
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or _UNSAFE_STRING_RE.search(cleaned):
            raise ValueError('风格包名称包含不安全内容')
        return cleaned


def _assert_no_xss_or_ssrf(value: Any, path: str = '$') -> None:
    """Recursively reject HTML tags, script schemes, CSS url()/@import, and external URLs."""
    if isinstance(value, str):
        if _UNSAFE_STRING_RE.search(value):
            raise StylePackError(f'风格包包含不允许的脚本或外链内容 ({path})')
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and _UNSAFE_STRING_RE.search(k):
                raise StylePackError(f'风格包字段名包含不安全内容 ({path})')
            _assert_no_xss_or_ssrf(v, f'{path}.{k}')
        return
    if isinstance(value, list):
        for idx, item in enumerate(value):
            _assert_no_xss_or_ssrf(item, f'{path}[{idx}]')


def _validate_poster_bytes(filename: str, data: bytes) -> None:
    if not data or len(data) > MAX_POSTER_BYTES:
        raise StylePackError('风格包预览图大小超出限制（上限 4MB）')
    if filename == 'poster.webp':
        if not (len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP'):
            raise StylePackError('风格包预览图不是有效的 WebP 文件')
    elif filename == 'poster.png':
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise StylePackError('风格包预览图不是有效的 PNG 文件')
    elif filename == 'poster.jpg':
        if not data.startswith(b'\xff\xd8\xff'):
            raise StylePackError('风格包预览图不是有效的 JPEG 文件')
    else:
        raise StylePackError(f'不支持的预览图格式: {filename}')


def _extract_fonts_metadata(doc: StyleDocument) -> list[FontMetadata]:
    font = doc.caption.font
    family = str(getattr(font, 'family', '') or 'sans').strip()
    if not _SAFE_FONT_FAMILY_RE.match(family):
        family = 'sans'
    raw_weight = getattr(font, 'weight', 700)
    try:
        weight = max(100, min(900, int(raw_weight)))
    except (TypeError, ValueError):
        weight = 700
    fallback: Literal['sans', 'serif', 'mono', 'display'] = 'sans'
    low = family.lower()
    if 'serif' in low or 'song' in low:
        fallback = 'serif'
    elif 'mono' in low:
        fallback = 'mono'
    elif 'display' in low or 'impact' in low:
        fallback = 'display'
    return [FontMetadata(family=family, weight=weight, italic=bool(getattr(font, 'italic', False)), fallback=fallback)]


def _find_poster_file(folder: Path) -> tuple[str, bytes] | None:
    for subdir in (folder / 'preview', folder):
        for name in ('poster.webp', 'poster.png', 'poster.jpg'):
            candidate = subdir / name
            if candidate.is_file():
                raw = candidate.read_bytes()
                if 0 < len(raw) <= MAX_POSTER_BYTES:
                    return name, raw
    return None


def is_style_pack_archive(archive_bytes: bytes) -> bool:
    """Return True when the zip contains a declarative ``style-pack.json`` manifest."""
    if not archive_bytes or len(archive_bytes) > MAX_STYLE_PACK_BYTES:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes), 'r') as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                parts = [p for p in Path(info.filename).parts if p not in ('', '.')]
                if not parts or any(p.startswith('__MACOSX') for p in parts):
                    continue
                if parts[-1] == STYLE_PACK_MANIFEST_NAME and len(parts) <= 2:
                    return True
    except zipfile.BadZipFile:
        return False
    return False


def _fallback_style_document(loaded: registry.LoadedTemplate) -> StyleDocument:
    """Build a canonical declarative StyleDocument v2 for built-in or legacy templates without style-source.json."""
    bp = cloner.StyleBlueprint(
        name_zh=(loaded.spec.name.zh or loaded.spec.id)[:40],
        name_en=(loaded.spec.name.en or loaded.spec.id)[:40],
    )
    return StyleDocument.from_blueprint(bp)


def export_style_pack(template_id: str, *, user_root: Path | None = None) -> tuple[str, bytes]:
    """Export an installed or built-in template as a declarative ``.autoclip-style.zip`` pack."""
    if not is_valid_template_slug(template_id):
        raise StylePackError(f'无效的模板 ID: {template_id}')
    loaded = registry.get_loaded(template_id, user_root=user_root)
    if loaded is None:
        raise StylePackError(f'未找到模板: {template_id}')
    source_path = loaded.root / SOURCE_FILE
    if source_path.is_file():
        try:
            doc = StyleDocument.model_validate_json(source_path.read_bytes())
        except ValidationError as exc:
            raise StylePackError(f'风格源文档损坏，无法导出: {exc}') from exc
    else:
        doc = _fallback_style_document(loaded)

    poster = _find_poster_file(loaded.root)
    manifest = StylePackManifest(
        format=STYLE_PACK_FORMAT,
        format_version=STYLE_PACK_VERSION,
        template_id=loaded.spec.id,
        name_zh=doc.settings.name_zh or loaded.spec.name.zh,
        name_en=doc.settings.name_en or loaded.spec.name.en,
        fonts=_extract_fonts_metadata(doc),
        poster_file=poster[0] if poster else None,  # type: ignore[arg-type]
        style_document=doc,
    )
    manifest_bytes = manifest.model_dump_json(indent=2).encode('utf-8')

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo(STYLE_PACK_MANIFEST_NAME, date_time=(2026, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, manifest_bytes)
        if poster:
            p_name, p_bytes = poster
            p_zi = zipfile.ZipInfo(p_name, date_time=(2026, 1, 1, 0, 0, 0))
            p_zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(p_zi, p_bytes)

    return f'{loaded.spec.id}{STYLE_PACK_EXTENSION}', buf.getvalue()


def _read_style_pack_members(archive_bytes: bytes) -> dict[str, bytes]:
    """Safely inspect and read allowlisted members from a ``.autoclip-style.zip`` archive."""
    if not archive_bytes:
        raise StylePackError('请上传有效的风格包文件')
    if len(archive_bytes) > MAX_STYLE_PACK_BYTES:
        raise StylePackError('风格包体积超过 5MB 上限')
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes), 'r')
    except zipfile.BadZipFile as exc:
        raise StylePackError('风格包不是有效的 ZIP 文件') from exc

    files: dict[str, bytes] = {}
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_STYLE_PACK_MEMBERS:
            raise StylePackError('风格包内文件数量超过安全上限')

        total_uncompressed = 0
        for info in infos:
            if catalog._is_symlink(info):
                raise StylePackError('风格包不允许包含符号链接')
            raw_name = info.filename
            if '\\' in raw_name or raw_name.startswith('/') or raw_name.startswith('\\'):
                raise StylePackError('风格包包含非法路径')
            rel = Path(raw_name)
            if rel.is_absolute() or '..' in rel.parts:
                raise StylePackError('风格包包含非法路径穿越')
            if any(part.startswith('__MACOSX') for part in rel.parts):
                continue
            if info.is_dir():
                continue

            parts = [p for p in rel.parts if p not in ('', '.')]
            if not parts or len(parts) > 2:
                raise StylePackError(f'风格包包含不允许的嵌套路径: {raw_name}')
            basename = parts[-1]
            if basename not in ALLOWED_PACK_FILES:
                raise StylePackError(f'风格包包含不允许的文件类型: {basename}')

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_STYLE_PACK_EXTRACTED_BYTES:
                raise StylePackError('风格包解压后超过 10MB 安全上限')

            with zf.open(info, 'r') as src:
                chunk = src.read(MAX_STYLE_PACK_EXTRACTED_BYTES + 1)
            if len(chunk) > MAX_STYLE_PACK_EXTRACTED_BYTES:
                raise StylePackError('风格包解压后超过 10MB 安全上限')
            if basename in files:
                raise StylePackError(f'风格包包含重复文件: {basename}')
            files[basename] = chunk

    return files


def _resolve_target_slug(declared_id: str, user_root: Path) -> str:
    """Never overwrite built-in templates; suffix colliding IDs safely."""
    if declared_id not in BUILTIN_TEMPLATE_IDS:
        return declared_id
    base = declared_id[:24]
    candidate = f'{base}_pack'
    idx = 2
    while (user_root / candidate).exists() or candidate in BUILTIN_TEMPLATE_IDS:
        candidate = f'{base}_pack{idx}'
        idx += 1
    return candidate


def import_style_pack(
    archive_bytes: bytes,
    *,
    source_url: str = 'style-pack-import',
    user_root: Path | None = None,
) -> registry.LoadedTemplate:
    """Validate a declarative ``.autoclip-style.zip`` pack, synthesize locally, and install atomically."""
    files = _read_style_pack_members(archive_bytes)
    manifest_raw = files.get(STYLE_PACK_MANIFEST_NAME)
    if not manifest_raw:
        raise StylePackError('风格包缺少 style-pack.json 清单')

    try:
        parsed = json.loads(manifest_raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StylePackError('风格包 JSON 格式无效') from exc

    if not isinstance(parsed, dict):
        raise StylePackError('风格包清单格式无效')

    _assert_no_xss_or_ssrf(parsed)

    try:
        manifest = StylePackManifest.model_validate(parsed)
    except ValidationError as exc:
        raise StylePackError(f'风格包未通过 Schema 安全校验: {exc.errors()[0].get("msg", "invalid")}') from exc

    poster_name = manifest.poster_file
    poster_bytes: bytes | None = None
    if poster_name:
        poster_bytes = files.get(poster_name)
        if poster_bytes is None:
            poster_name = None
        else:
            _validate_poster_bytes(poster_name, poster_bytes)
    else:
        for candidate in ('poster.webp', 'poster.png', 'poster.jpg'):
            if candidate in files:
                _validate_poster_bytes(candidate, files[candidate])
                poster_name = candidate
                poster_bytes = files[candidate]
                break

    base = user_root if user_root is not None else registry.user_templates_root()
    base.mkdir(parents=True, exist_ok=True)
    target_id = _resolve_target_slug(manifest.template_id, base)
    digest = hashlib.sha256(archive_bytes).hexdigest()

    # Sync manifest display names into StyleDocument settings so synthesized template.yaml matches.
    updated_settings = manifest.style_document.settings.model_copy(
        update={'name_zh': manifest.name_zh, 'name_en': manifest.name_en},
    )
    doc = manifest.style_document.model_copy(update={'settings': updated_settings})

    with tempfile.TemporaryDirectory(prefix='.stage-pack-', dir=str(base)) as tmp:
        staged_dir = Path(tmp) / target_id
        cloner.synthesize_template_dir(target_id, doc, staged_dir)
        if poster_name and poster_bytes:
            preview_dir = staged_dir / 'preview'
            preview_dir.mkdir(parents=True, exist_ok=True)
            (preview_dir / poster_name).write_bytes(poster_bytes)

        try:
            spec = registry.load_folder(staged_dir)
        except registry.TemplateRegistryError as exc:
            raise StylePackError(f'风格包合成后未通过模板安全契约校验: {exc}') from exc

        installed_meta = {
            'id': spec.id,
            'version': spec.effective_meta().package_version,
            'sha256': digest,
            'source_url': source_url,
            'format': STYLE_PACK_FORMAT,
            'fonts': [f.model_dump() for f in manifest.fonts],
            'installed_at': datetime.now(timezone.utc).isoformat(),
        }
        (staged_dir / '.installed.json').write_text(
            json.dumps(installed_meta, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )

        target = base / spec.id
        backup: Path | None = None
        if target.exists():
            backup = base / f'.backup-{spec.id}-{uuid.uuid4().hex[:8]}'
            catalog._retry_file_op(lambda: target.rename(backup))
        try:
            catalog._retry_file_op(lambda: shutil.move(str(staged_dir), str(target)))
        except Exception:
            if backup and backup.exists() and not target.exists():
                try:
                    catalog._retry_file_op(lambda: backup.rename(target), attempts=2, base_delay=0.1)
                except catalog.TemplateCatalogLockedError:
                    pass
            raise
        else:
            if backup and backup.exists():
                shutil.rmtree(backup, ignore_errors=True)

    loaded = registry.get_loaded(spec.id, user_root=base)
    if loaded is None:
        raise StylePackError('风格包安装后加载失败')
    return loaded
