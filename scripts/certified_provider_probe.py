#!/usr/bin/env python3
"""Nightly Certified Setup & Sponsor Live E2E Probe (Axe 3C).

Validates every configured Certified Setup and Partner Sponsor provider against AutoClip's
real validation + structured JSON probe path without leaking any secrets or response bodies.

- Providers with unset API keys are skipped (`status = 'skipped_no_key'`).
- Any configured provider failing structured JSON validation or exceeding the latency SLA
  causes a non-zero exit code so nightly CI immediately surfaces regressions.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.provider_presets import get_provider
from backend.services import ai_model_settings as ai
from backend.services import provider_validation as pv


@dataclass(frozen=True)
class ProbeTarget:
    provider_id: str
    tier: str  # 'certified' | 'sponsor'
    api_key_env: str
    model_env: str
    fallback_model: str
    max_latency_sec: float = 20.0


TARGETS: tuple[ProbeTarget, ...] = (
    ProbeTarget('deepseek', 'certified', 'DEEPSEEK_API_KEY', 'DEEPSEEK_MODEL', 'deepseek-chat'),
    ProbeTarget('dashscope', 'certified', 'DASHSCOPE_API_KEY', 'DASHSCOPE_MODEL', 'qwen-plus'),
    ProbeTarget('seed', 'certified', 'SEED_API_KEY', 'SEED_MODEL', 'doubao-1-5-pro-32k-250115'),
    ProbeTarget('apimart', 'certified', 'APIMART_API_KEY', 'APIMART_MODEL', 'qwen3.8-flash'),
    ProbeTarget('api88', 'sponsor', 'API88_API_KEY', 'API88_MODEL', 'deepseek-v4-flash'),
    ProbeTarget('infistar', 'sponsor', 'INFISTAR_API_KEY', 'INFISTAR_MODEL', 'qwen3.8-flash'),
    ProbeTarget('cometapi', 'sponsor', 'COMETAPI_API_KEY', 'COMETAPI_MODEL', 'deepseek-chat'),
    ProbeTarget('poyo', 'sponsor', 'POYO_API_KEY', 'POYO_MODEL', 'deepseek-chat'),
)


@dataclass
class ProbeOutcome:
    provider_id: str
    tier: str
    model: str
    status: str  # 'passed' | 'failed' | 'skipped_no_key'
    latency_sec: float
    validated_model: str | None = None
    error_code: str | None = None
    error_type: str | None = None
    http_status: int | None = None


def resolve_target_model(target: ProbeTarget, env: dict[str, str]) -> str:
    override = (env.get(target.model_env) or '').strip()
    if override:
        return override
    preset = get_provider(target.provider_id)
    if preset is not None:
        if preset.default_model:
            return preset.default_model
        analysis_candidates = (preset.candidates or {}).get('analysis') or ()
        if analysis_candidates:
            return analysis_candidates[0]
    return target.fallback_model


def probe_one(target: ProbeTarget, env: dict[str, str], *, validator=pv.validate_connection) -> ProbeOutcome:
    api_key = (env.get(target.api_key_env) or '').strip()
    model = resolve_target_model(target, env)
    if not api_key:
        return ProbeOutcome(
            provider_id=target.provider_id,
            tier=target.tier,
            model=model,
            status='skipped_no_key',
            latency_sec=0.0,
        )
    preset = get_provider(target.provider_id)
    conn = ai.Connection(
        id=f'probe-{target.provider_id}',
        name=(preset.display_name if preset else target.provider_id),
        provider=target.provider_id,
        base_url=(preset.base_url if preset else ''),
        api_key=api_key,
    )
    started = time.monotonic()
    result = validator(conn, model)
    elapsed = round(time.monotonic() - started, 3)
    ok = bool(result.ok) and elapsed <= target.max_latency_sec
    api_payload = result.as_api() if hasattr(result, 'as_api') else {}
    error_code = getattr(result, 'error_code', None) or api_payload.get('error_code')
    if bool(result.ok) and elapsed > target.max_latency_sec:
        error_code = 'timeout'
    return ProbeOutcome(
        provider_id=target.provider_id,
        tier=target.tier,
        model=model,
        status='passed' if ok else 'failed',
        latency_sec=elapsed,
        validated_model=getattr(result, 'validated_model', None) or api_payload.get('validated_model'),
        error_code=error_code,
        error_type=getattr(result, 'error_type', None) or api_payload.get('error_type'),
        http_status=getattr(result, 'http_status', None) or api_payload.get('http_status'),
    )


def render_markdown(outcomes: list[ProbeOutcome]) -> str:
    lines = [
        '## Certified Setup & Sponsor Nightly Probe',
        '',
        '| Provider | Tier | Model | Validated Model | Status | Latency (s) | Error |',
        '| --- | --- | --- | --- | --- | ---: | --- |',
    ]
    for item in outcomes:
        err = ' / '.join(str(x) for x in (item.error_code, item.error_type, item.http_status) if x)
        lines.append(
            f'| `{item.provider_id}` | {item.tier} | `{item.model}` | '
            f'`{item.validated_model or "-"}` | **{item.status}** | {item.latency_sec:.2f} | {err or "-"} |'
        )
    return '\n'.join(lines) + '\n'


def run_probe(
    *,
    env: dict[str, str] | None = None,
    only_providers: set[str] | None = None,
    out_dir: Path | None = None,
    validator=pv.validate_connection,
) -> tuple[int, list[ProbeOutcome]]:
    source_env = dict(os.environ) if env is None else env
    selected = [t for t in TARGETS if not only_providers or t.provider_id in only_providers]
    outcomes = [probe_one(target, source_env, validator=validator) for target in selected]
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            'passed': sum(o.status == 'passed' for o in outcomes),
            'failed': sum(o.status == 'failed' for o in outcomes),
            'skipped': sum(o.status == 'skipped_no_key' for o in outcomes),
            'outcomes': [asdict(o) for o in outcomes],
        }
        (out_dir / 'report.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        (out_dir / 'report.md').write_text(render_markdown(outcomes), encoding='utf-8')
    failed = any(o.status == 'failed' for o in outcomes)
    return (1 if failed else 0), outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Certified Setup & Sponsor Nightly Live Probe')
    parser.add_argument('--providers', default='', help='Comma-separated provider IDs to probe (default: all)')
    parser.add_argument('--out', type=Path, default=None, help='Output directory for report.json / report.md')
    args = parser.parse_args(argv)
    only = {p.strip().lower() for p in args.providers.split(',') if p.strip()} or None
    code, outcomes = run_probe(only_providers=only, out_dir=args.out)
    print(render_markdown(outcomes))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
