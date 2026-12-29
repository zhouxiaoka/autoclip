#!/usr/bin/env python3
"""Offline V3 batch audit for the 434-template catalog (30 flagship + 404 long-tail).

Scans a local directory of template packages (with optional `catalog.json` to
prioritize `featured=true` flagship entries), runs `verify_template_render` (A1-A6),
and emits a triage report classifying every template as `keep` | `migrate_v3` | `retire`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.template_verify_render import VerifyRenderReport, verify_template_render


def classify_triage(report: VerifyRenderReport, *, featured: bool) -> str:
    if report.passed:
        return 'keep'
    codes = {v.code for v in report.violations}
    if featured:
        return 'migrate_v3'
    # Non-featured long-tail templates with severe occlusion/clipping or hardcoded hacks -> retire
    if 'A4' in codes or 'A5' in codes or 'A6' in codes:
        return 'retire'
    return 'migrate_v3'


def audit_template_directory(
    templates_dir: Path,
    *,
    featured_ids: set[str] | None = None,
    static_only: bool = True,
) -> dict[str, Any]:
    featured_set = set(featured_ids or ())
    folders = sorted(
        p for p in Path(templates_dir).iterdir()
        if p.is_dir() and (p / 'template.yaml').is_file()
    )
    # Audit featured flagship templates first, then remaining catalog entries
    folders.sort(key=lambda p: (p.name not in featured_set, p.name))

    results: list[dict[str, Any]] = []
    counts = {'keep': 0, 'migrate_v3': 0, 'retire': 0, 'error': 0}
    found_ids = {folder.name for folder in folders}
    for missing_id in sorted(featured_set - found_ids):
        counts['error'] += 1
        results.append({
            'template_id': missing_id,
            'folder': str(Path(templates_dir) / missing_id),
            'featured': True,
            'passed': False,
            'triage': 'migrate_v3',
            'error': 'Missing local template folder or template.yaml',
            'violations': [],
        })
    for folder in folders:
        is_featured = folder.name in featured_set
        try:
            rep = verify_template_render(folder, static_only=static_only)
            action = classify_triage(rep, featured=is_featured)
            counts[action] += 1
            results.append({**rep.to_dict(), 'featured': is_featured, 'triage': action})
        except Exception as exc:  # noqa: BLE001
            counts['error'] += 1
            results.append({
                'template_id': folder.name,
                'folder': str(folder),
                'featured': is_featured,
                'passed': False,
                'triage': 'migrate_v3',
                'error': f'{type(exc).__name__}: {exc}',
                'violations': [],
            })
    return {
        'total': len(results),
        'summary': counts,
        'templates': results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Batch audit template directory with V3 verify-render (A1-A6)')
    parser.add_argument('templates_dir', help='Directory containing template folders (with template.yaml)')
    parser.add_argument('--catalog', default='', help='Optional catalog.json to identify featured=true flagship templates')
    parser.add_argument('--out-json', default='', help='Optional JSON output report path')
    parser.add_argument('--static-only', action='store_true', default=True)
    args = parser.parse_args(argv)

    featured_ids: set[str] = set()
    if args.catalog:
        raw = json.loads(Path(args.catalog).read_text(encoding='utf-8'))
        for entry in (raw.get('templates') or []):
            if isinstance(entry, dict) and entry.get('featured') and entry.get('id'):
                featured_ids.add(str(entry['id']))

    report = audit_template_directory(Path(args.templates_dir), featured_ids=featured_ids, static_only=args.static_only)
    if args.out_json:
        out_p = Path(args.out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report['summary'], ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
