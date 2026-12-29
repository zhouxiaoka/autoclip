"""Build-time injected anonymous telemetry defaults for standalone PyPI distributions.

In git source (and local development), `BUNDLED_POSTHOG_KEY` is intentionally empty
so no project key is hardcoded in the repository. Official PyPI wheel builds
(`.github/workflows/publish-pypi.yml`) stamp the public write-only PostHog project
key from repository Secrets (`VITE_PUBLIC_POSTHOG_KEY`) into this module before
running `python -m build`, matching the Tauri desktop build contract.
"""
from __future__ import annotations

BUNDLED_POSTHOG_KEY: str = ''
BUNDLED_POSTHOG_HOST: str = 'https://us.i.posthog.com'
BUNDLED_BUILD_ENVIRONMENT: str = ''
INSTALL_CHANNEL: str = 'source'
