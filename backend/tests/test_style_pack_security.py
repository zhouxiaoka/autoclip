"""Regression & security tests for declarative .autoclip-style.zip Style Packs."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from backend.services.studio.templates import cloner, registry, style_pack
from backend.services.studio.templates.cloner_parts.style_document import SOURCE_FILE, StyleDocument


MINIMAL_WEBP = b'RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x000\x01\x00\x9d\x01*\x01\x00\x01\x00\x02\x004%\xa4\x00\x03p\x00\xfe\xfb\x94\x00\x00'


def _build_zip(entries: list[tuple[str, bytes, int | None]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data, ext_attr in entries:
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            if ext_attr is not None:
                zi.external_attr = ext_attr
            zf.writestr(zi, data)
    return buf.getvalue()


def _valid_manifest_dict(template_id: str = 'founder_hook') -> dict:
    doc = StyleDocument.from_blueprint(
        cloner.StyleBlueprint(name_zh='黄黑强钩子', name_en='Yellow Hook'),
    )
    return {
        'format': style_pack.STYLE_PACK_FORMAT,
        'format_version': style_pack.STYLE_PACK_VERSION,
        'template_id': template_id,
        'name_zh': '黄黑强钩子',
        'name_en': 'Yellow Hook',
        'fonts': [{'family': 'Noto Sans SC', 'weight': 700, 'italic': False, 'fallback': 'sans'}],
        'poster_file': 'poster.webp',
        'style_document': doc.model_dump(),
    }


def test_style_pack_round_trip_export_and_import(tmp_path: Path):
    src_root = tmp_path / 'src_templates'
    dst_root = tmp_path / 'dst_templates'
    doc = StyleDocument.from_blueprint(
        cloner.StyleBlueprint(name_zh='暗黑播客风', name_en='Dark Podcast'),
    )
    dest = src_root / 'dark_podcast'
    cloner.synthesize_template_dir('dark_podcast', doc, dest)
    (dest / 'preview').mkdir(parents=True, exist_ok=True)
    (dest / 'preview' / 'poster.webp').write_bytes(MINIMAL_WEBP)

    filename, payload = style_pack.export_style_pack('dark_podcast', user_root=src_root)
    assert filename == 'dark_podcast.autoclip-style.zip'
    assert style_pack.is_style_pack_archive(payload) is True

    installed = style_pack.import_style_pack(payload, user_root=dst_root)
    assert installed.spec.id == 'dark_podcast'
    assert installed.spec.name.zh == '暗黑播客风'
    assert (dst_root / 'dark_podcast' / SOURCE_FILE).is_file()
    assert (dst_root / 'dark_podcast' / 'preview' / 'poster.webp').read_bytes() == MINIMAL_WEBP
    meta = json.loads((dst_root / 'dark_podcast' / '.installed.json').read_text(encoding='utf-8'))
    assert meta['format'] == style_pack.STYLE_PACK_FORMAT
    assert meta['fonts'][0]['family']


def test_style_pack_does_not_overwrite_builtin_template_id(tmp_path: Path):
    manifest = _valid_manifest_dict(template_id='editorial')
    payload = _build_zip([
        ('style-pack.json', json.dumps(manifest).encode('utf-8'), None),
        ('poster.webp', MINIMAL_WEBP, None),
    ])
    installed = style_pack.import_style_pack(payload, user_root=tmp_path)
    assert installed.spec.id == 'editorial_pack'
    assert (tmp_path / 'editorial_pack' / 'template.yaml').is_file()
    assert not (tmp_path / 'editorial').exists()


@pytest.mark.parametrize(
    'bad_path',
    ['../style-pack.json', '/etc/passwd', 'a/../../style-pack.json', 'sub\\..\\style-pack.json'],
)
def test_style_pack_rejects_path_traversal(tmp_path: Path, bad_path: str):
    payload = _build_zip([(bad_path, b'{}', None)])
    with pytest.raises(style_pack.StylePackError):
        style_pack.import_style_pack(payload, user_root=tmp_path)


def test_style_pack_rejects_symlinks(tmp_path: Path):
    payload = _build_zip([
        ('style-pack.json', b'/etc/passwd', (0o120777 << 16)),
    ])
    with pytest.raises(style_pack.StylePackError, match='符号链接'):
        style_pack.import_style_pack(payload, user_root=tmp_path)


@pytest.mark.parametrize('bad_file', ['index.html', 'payload.js', 'evil.svg', 'run.sh', 'hook.py'])
def test_style_pack_rejects_executable_or_html_files(tmp_path: Path, bad_file: str):
    manifest = _valid_manifest_dict()
    payload = _build_zip([
        ('style-pack.json', json.dumps(manifest).encode('utf-8'), None),
        (bad_file, b'<script>alert(1)</script>', None),
    ])
    with pytest.raises(style_pack.StylePackError, match='不允许的文件类型'):
        style_pack.import_style_pack(payload, user_root=tmp_path)


@pytest.mark.parametrize(
    'evil_value',
    [
        '<script>alert(1)</script>',
        'javascript:alert(1)',
        'https://evil.example/leak',
        'http://169.254.169.254/latest/meta-data/',
        'file:///etc/passwd',
        'data:text/html,<svg/onload=alert(1)>',
        'url(https://evil.example/a.woff2)',
    ],
)
def test_style_pack_rejects_xss_and_ssrf_strings(tmp_path: Path, evil_value: str):
    manifest = _valid_manifest_dict()
    manifest['name_en'] = evil_value[:40]
    payload = _build_zip([
        ('style-pack.json', json.dumps(manifest).encode('utf-8'), None),
    ])
    with pytest.raises(style_pack.StylePackError):
        style_pack.import_style_pack(payload, user_root=tmp_path)


def test_style_pack_rejects_forged_poster_magic_bytes(tmp_path: Path):
    manifest = _valid_manifest_dict()
    payload = _build_zip([
        ('style-pack.json', json.dumps(manifest).encode('utf-8'), None),
        ('poster.webp', b'<html><script>alert(1)</script></html>', None),
    ])
    with pytest.raises(style_pack.StylePackError, match='WebP'):
        style_pack.import_style_pack(payload, user_root=tmp_path)


def test_style_pack_rejects_oversized_archive(tmp_path: Path):
    huge = b'0' * (style_pack.MAX_STYLE_PACK_BYTES + 1)
    with pytest.raises(style_pack.StylePackError, match='5MB'):
        style_pack.import_style_pack(huge, user_root=tmp_path)
