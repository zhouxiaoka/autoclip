"""CI contract tests ensuring all commercial sponsor & referral URLs carry valid attribution parameters."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[2]
README_EN = ROOT / 'README.md'
README_ZH = ROOT / 'docs' / 'i18n' / 'README-ZH.md'
PROVIDER_PRESETS = ROOT / 'backend' / 'presets' / 'provider_presets.json'

_HREF_RE = re.compile(r'href="([^"]+)"', re.IGNORECASE)
_MD_LINK_RE = re.compile(r'\[[^\]]+\]\((https?://[^)\s]+)\)')

_ATTRIBUTION_RE = re.compile(
    r'(?:[?&](?:from|ref|utm_source|invite|aff|affiliate|affiliate_code|code|usercode|s)=|'
    r'autoclip\.tv/go/|'
    r'[/?&-](?:invite|aff)(?:=|/)|'
    r'/[a-z0-9_-]*autoclip[a-z0-9_-]*(?:/|$|\?))',
    re.IGNORECASE,
)


def _has_valid_attribution(url: str) -> bool:
    cleaned = html.unescape((url or '').strip())
    parsed = urlparse(cleaned)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        return False
    return bool(_ATTRIBUTION_RE.search(cleaned))


def _extract_commercial_sponsor_urls(markdown_text: str, *, start_heading: str, end_heading: str) -> list[str]:
    start = markdown_text.find(start_heading)
    assert start != -1, f'Missing sponsor section heading: {start_heading}'
    end = markdown_text.find(end_heading, start)
    section = markdown_text[start:end] if end != -1 else markdown_text[start:]

    urls: list[str] = []
    for raw in _HREF_RE.findall(section) + _MD_LINK_RE.findall(section):
        url = html.unescape(raw.strip())
        if not url.startswith(('http://', 'https://')):
            continue
        urls.append(url)
    return urls


def test_attribution_validator_accepts_and_rejects_expected_urls():
    assert _has_valid_attribution('https://modelgo.ai/?utm_source=autoclip&utm_medium=sponsorship')
    assert _has_valid_attribution('https://cogfoundry.ai/?from=autoclip')
    assert _has_valid_attribution('https://www.cometapi.com/?ref=kris')
    assert _has_valid_attribution('https://www.aliyun.com/benefit?userCode=qmyj6jch')
    assert _has_valid_attribution('https://metaso.cn/minimax-h3/?s=autoclip')
    assert _has_valid_attribution('https://autoclip.tv/go/partner')
    assert _has_valid_attribution('https://go.apimart.ai/tw-autoclip')
    assert _has_valid_attribution('https://partner.example.com/register?invite=abc123')
    assert _has_valid_attribution('https://partner.example.com/signup?aff=autoclip')
    assert _has_valid_attribution('https://partner.example.com/join?code=AUTOCLIP')

    assert not _has_valid_attribution('https://example.com/')
    assert not _has_valid_attribution('https://partner.example.com/register')
    assert not _has_valid_attribution('javascript:alert(1)')
    assert not _has_valid_attribution('')


@pytest.mark.parametrize(
    ('path', 'start_heading', 'end_heading'),
    [
        (README_EN, '## Sponsor ❤️', '### Open-Source Infrastructure & Supporters'),
        (README_ZH, '## 特别感谢 ❤️', '### 开源基础设施与工具支持'),
    ],
)
def test_readme_sponsor_links_carry_attribution_params(path: Path, start_heading: str, end_heading: str):
    text = path.read_text(encoding='utf-8')
    urls = _extract_commercial_sponsor_urls(text, start_heading=start_heading, end_heading=end_heading)
    assert urls, f'Expected at least one commercial sponsor link in {path.relative_to(ROOT)}'

    missing = [u for u in urls if not _has_valid_attribution(u)]
    assert not missing, f'Sponsor links missing attribution params in {path.relative_to(ROOT)}: {missing}'


def test_provider_presets_sponsor_and_referral_links_carry_attribution_params():
    data = json.loads(PROVIDER_PRESETS.read_text(encoding='utf-8'))
    providers = data.get('providers') or {}
    assert providers, 'provider_presets.json must define providers'

    checked: list[tuple[str, str, str]] = []
    missing: list[tuple[str, str, str]] = []

    for provider_id, row in providers.items():
        if not isinstance(row, dict):
            continue
        candidates: list[tuple[str, str]] = []
        sponsor = row.get('sponsor')
        if isinstance(sponsor, dict):
            for field in ('register_url', 'referral_url', 'signup_url', 'topup_url'):
                val = sponsor.get(field)
                if isinstance(val, str) and val.strip():
                    candidates.append((f'sponsor.{field}', val.strip()))
        for field in ('referral', 'referral_url', 'referralUrl', 'signup_url', 'signupUrl'):
            val = row.get(field)
            if isinstance(val, str) and val.strip():
                candidates.append((field, val.strip()))

        for field, url in candidates:
            checked.append((provider_id, field, url))
            if not _has_valid_attribution(url):
                missing.append((provider_id, field, url))

    assert checked, 'Expected at least one sponsor/referral URL in provider_presets.json'
    assert not missing, f'Provider preset commercial URLs missing attribution params: {missing}'
