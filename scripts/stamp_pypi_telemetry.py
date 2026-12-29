#!/usr/bin/env python3
"""Stamp public write-only PostHog defaults into `backend/core/_telemetry_config.py` for PyPI builds.

Mirrors `.github/workflows/desktop-build.yml`: keeps the public `phc_` client key out of
git source while allowing standalone `pip`/`uvx install autoclip-mcp` distributions to
emit anonymous MCP/CLI telemetry (subject to `privacy.json`, `DO_NOT_TRACK`,
`AUTOCLIP_ANALYTICS`, and `AUTOCLIP_DISABLE_TELEMETRY`).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

DEFAULT_TARGET = Path(__file__).resolve().parents[1] / 'backend' / 'core' / '_telemetry_config.py'


def stamp_telemetry_config(
    target: Path = DEFAULT_TARGET,
    *,
    posthog_key: str | None = None,
    posthog_host: str | None = None,
    build_target: str | None = None,
    install_channel: str = 'pypi',
) -> None:
    raw_key = (posthog_key if posthog_key is not None else os.environ.get('VITE_PUBLIC_POSTHOG_KEY', '')).strip()
    # Only accept public PostHog project tokens (`phc_...`); never write personal API keys (`phx_...`).
    safe_key = raw_key if raw_key.startswith('phc_') else ''
    raw_host = (
        posthog_host
        if posthog_host is not None
        else os.environ.get('VITE_PUBLIC_POSTHOG_HOST', 'https://us.i.posthog.com')
    ).strip().rstrip('/') or 'https://us.i.posthog.com'
    raw_target = (build_target if build_target is not None else os.environ.get('BUILD_TARGET', '')).strip().lower()
    env_name = 'production' if raw_target == 'pypi' else ('validation' if raw_target == 'testpypi' else '')
    channel = install_channel if install_channel in {'pypi', 'desktop', 'source'} else 'source'

    content = (
        '"""Build-time injected anonymous telemetry defaults for standalone PyPI distributions."""\n'
        'from __future__ import annotations\n\n'
        f'BUNDLED_POSTHOG_KEY: str = {safe_key!r}\n'
        f'BUNDLED_POSTHOG_HOST: str = {raw_host!r}\n'
        f'BUNDLED_BUILD_ENVIRONMENT: str = {env_name!r}\n'
        f'INSTALL_CHANNEL: str = {channel!r}\n'
    )
    target.write_text(content, encoding='utf-8')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Stamp build-time PyPI telemetry defaults.')
    parser.add_argument('--target', type=Path, default=DEFAULT_TARGET)
    args = parser.parse_args(argv)
    stamp_telemetry_config(args.target)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
