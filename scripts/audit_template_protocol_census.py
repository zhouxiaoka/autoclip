#!/usr/bin/env python3
"""Read-only census of AutoClip template composition-protocol support.

Scans:
1. Built-in templates under ``backend/assets/templates/`` (excluding ``_shared``).
2. Shared template runtimes under ``backend/assets/templates/_shared/``.
3. Style Clone synthesizer (``cloner_parts/synthesis_and_preview.py`` + ``layer_renderer.js``).
4. Optional local / remote-cache template directories and ``.catalog-cache.json``
   when ``--include-remote-cache`` is passed (or custom ``--extra-dir`` paths).

Outputs a structured Markdown report (and optional JSON via ``--json-out``).
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent
BUILTIN_TEMPLATES_DIR = REPO_ROOT / "backend" / "assets" / "templates"
SHARED_DIR = BUILTIN_TEMPLATES_DIR / "_shared"
CLONER_DIR = REPO_ROOT / "backend" / "services" / "studio" / "templates" / "cloner_parts"

RE_EXPOSES_OCCUPIED = re.compile(r"\boccupiedRects\b")
RE_HARDCODED_EMPTY_OCCUPIED = re.compile(
    r"window\.occupiedRects\s*=\s*function\s*\(\s*\)\s*\{\s*return\s*\[\s*\]\s*;?\s*\}",
    re.MULTILINE,
)
RE_WH_SCHEMA = re.compile(
    r"(?:occupiedRects|layerRects|lastBackRects|registerRect|rects\.push)[\s\S]{0,400}?['\"]?w['\"]?\s*:[\s\S]{0,80}?['\"]?h['\"]?\s*:"
)
RE_WIDTH_HEIGHT_SCHEMA = re.compile(
    r"(?:occupiedRects|layerRects|lastBackRects|registerRect|rects\.push)[\s\S]{0,400}?['\"]?width['\"]?\s*:[\s\S]{0,80}?['\"]?height['\"]?\s*:"
)
RE_PROTECTED_AWARE = re.compile(
    r"\b(protected_regions|protectedY|safe_region|safeTop|safeBottom|caption_region|face_boxes|avoidRegions)\b"
)
RE_SDK_USAGE = re.compile(r"ac-template-sdk\.js|ACTemplate")
RE_MOTION_KIT_USAGE = re.compile(r"ac-motion-kit\.js|ACMotion")


@dataclass
class TemplateCensusRow:
    source: str  # builtin | shared_runtime | style_clone | local_installed | remote_catalog
    template_id: str
    path: str
    exposes_occupied_rects: bool
    occupied_rects_impl: str  # computed | hardcoded_empty | missing | unknown_remote
    rect_schema: str  # slot_xywh | id_xy_width_height | mixed | unknown
    coord_space: str  # px | normalized | unknown
    protected_region_aware: bool
    uses_sdk: bool
    uses_motion_kit: bool
    status: str  # protocol_ready | needs_adapter | spoof_empty | unsupported | remote_metadata_only
    notes: str = ""


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _detect_schema(js_text: str) -> str:
    has_wh = bool(RE_WH_SCHEMA.search(js_text))
    has_width_height = bool(RE_WIDTH_HEIGHT_SCHEMA.search(js_text))
    if has_wh and has_width_height:
        return "mixed"
    if has_wh:
        return "slot_xywh"
    if has_width_height:
        return "id_xy_width_height"
    return "unknown"


def _audit_js_bundle(
    *,
    source: str,
    template_id: str,
    path_label: str,
    files: list[Path],
    extra_notes: str = "",
) -> TemplateCensusRow:
    js_texts = [_read_text_safe(f) for f in files if f.suffix.lower() in {".js", ".mjs", ".py"}]
    html_texts = [_read_text_safe(f) for f in files if f.suffix.lower() in {".html", ".htm"}]
    combined_js = "\n".join(js_texts)
    combined_all = combined_js + "\n" + "\n".join(html_texts)

    exposes = bool(RE_EXPOSES_OCCUPIED.search(combined_js))
    hardcoded_empty = bool(RE_HARDCODED_EMPTY_OCCUPIED.search(combined_js))
    uses_sdk = bool(RE_SDK_USAGE.search(combined_all))
    uses_motion = bool(RE_MOTION_KIT_USAGE.search(combined_all))
    protected_aware = bool(RE_PROTECTED_AWARE.search(combined_js))

    if hardcoded_empty:
        impl = "hardcoded_empty"
    elif exposes:
        impl = "computed"
    else:
        impl = "missing"

    schema = _detect_schema(combined_js) if exposes else "unknown"
    coord_space = "px" if (exposes and impl == "computed") else "unknown"

    if impl == "hardcoded_empty":
        status = "spoof_empty"
    elif impl == "missing":
        status = "unsupported"
    elif schema == "id_xy_width_height" or schema == "mixed":
        status = "needs_adapter"
    else:
        status = "protocol_ready"

    notes_parts = []
    if extra_notes:
        notes_parts.append(extra_notes)
    if impl == "computed" and schema == "id_xy_width_height":
        notes_parts.append("uses {width,height}; normalized via composition_protocol.normalize_occupied_rects")
    if impl == "computed" and schema == "mixed":
        notes_parts.append("mixed {w,h} and {width,height}; normalized via composition_protocol.normalize_occupied_rects")
    if impl == "missing":
        notes_parts.append("no occupiedRects hook found")

    return TemplateCensusRow(
        source=source,
        template_id=template_id,
        path=path_label,
        exposes_occupied_rects=exposes,
        occupied_rects_impl=impl,
        rect_schema=schema,
        coord_space=coord_space,
        protected_region_aware=protected_aware,
        uses_sdk=uses_sdk,
        uses_motion_kit=uses_motion,
        status=status,
        notes="; ".join(notes_parts),
    )


def scan_builtin_templates() -> list[TemplateCensusRow]:
    rows: list[TemplateCensusRow] = []
    if not BUILTIN_TEMPLATES_DIR.is_dir():
        return rows
    for entry in sorted(BUILTIN_TEMPLATES_DIR.iterdir()):
        if not entry.is_dir() or entry.name.startswith("_") or entry.name.startswith("."):
            continue
        files = [p for p in sorted(entry.rglob("*")) if p.is_file()]
        rows.append(
            _audit_js_bundle(
                source="builtin",
                template_id=entry.name,
                path_label=str(entry.relative_to(REPO_ROOT)),
                files=files,
            )
        )
    return rows


def scan_shared_runtimes() -> list[TemplateCensusRow]:
    rows: list[TemplateCensusRow] = []
    if not SHARED_DIR.is_dir():
        return rows
    for js_file in sorted(SHARED_DIR.glob("*.js")):
        rows.append(
            _audit_js_bundle(
                source="shared_runtime",
                template_id=js_file.stem,
                path_label=str(js_file.relative_to(REPO_ROOT)),
                files=[js_file],
            )
        )
    return rows


def scan_style_clone() -> list[TemplateCensusRow]:
    synth = CLONER_DIR / "synthesis_and_preview.py"
    layer_js = CLONER_DIR / "assets" / "layer_renderer.js"
    caption_js = CLONER_DIR / "assets" / "caption_renderer.js"
    files = [p for p in (synth, layer_js, caption_js) if p.is_file()]
    if not files:
        return []
    return [
        _audit_js_bundle(
            source="style_clone",
            template_id="style_clone_synthesizer",
            path_label=str(CLONER_DIR.relative_to(REPO_ROOT)),
            files=files,
            extra_notes="synthesizes template.js & back.js with layerRects / lastBackRects",
        )
    ]


def _default_remote_cache_dirs() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "Library" / "Application Support" / "AutoClip" / "templates",
        home / ".autoclip" / "templates",
        REPO_ROOT / "data" / "templates",
    ]
    return [p for p in candidates if p.is_dir()]


def scan_remote_cache(extra_dirs: list[Path]) -> list[TemplateCensusRow]:
    rows: list[TemplateCensusRow] = []
    seen_dirs: set[Path] = set()
    dirs = _default_remote_cache_dirs() + [p for p in extra_dirs if p.is_dir()]

    for cache_dir in dirs:
        resolved = cache_dir.resolve()
        if resolved in seen_dirs:
            continue
        seen_dirs.add(resolved)

        # 1. Locally installed template subdirectories
        for entry in sorted(cache_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith(".") or entry.name.startswith("_"):
                continue
            files = [p for p in sorted(entry.rglob("*")) if p.is_file()]
            rows.append(
                _audit_js_bundle(
                    source="local_installed",
                    template_id=entry.name,
                    path_label=str(entry),
                    files=files,
                )
            )

        # 2. Cached remote catalog metadata (.catalog-cache.json)
        catalog_file = cache_dir / ".catalog-cache.json"
        if catalog_file.is_file():
            try:
                payload = json.loads(_read_text_safe(catalog_file))
            except json.JSONDecodeError:
                payload = None
            items: list[dict[str, Any]] = []
            if isinstance(payload, list):
                items = [x for x in payload if isinstance(x, dict)]
            elif isinstance(payload, dict):
                manifest = payload.get("manifest") if isinstance(payload.get("manifest"), dict) else {}
                raw_items = (
                    manifest.get("templates")
                    or payload.get("templates")
                    or payload.get("items")
                    or []
                )
                if isinstance(raw_items, list):
                    items = [x for x in raw_items if isinstance(x, dict)]
            installed_ids = {r.template_id for r in rows if r.source == "local_installed"}
            for item in items:
                tid = str(item.get("id") or item.get("slug") or item.get("name") or "").strip()
                if not tid or tid in installed_ids:
                    continue
                version = str(item.get("version") or "")
                note = f"catalog cache metadata only (version={version})" if version else "catalog cache metadata only"
                rows.append(
                    TemplateCensusRow(
                        source="remote_catalog",
                        template_id=tid,
                        path=str(catalog_file),
                        exposes_occupied_rects=False,
                        occupied_rects_impl="unknown_remote",
                        rect_schema="unknown",
                        coord_space="unknown",
                        protected_region_aware=False,
                        uses_sdk=False,
                        uses_motion_kit=False,
                        status="remote_metadata_only",
                        notes=note,
                    )
                )

    return rows


def build_summary(rows: list[TemplateCensusRow]) -> dict[str, Any]:
    by_source: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_schema: dict[str, int] = {}
    for r in rows:
        by_source[r.source] = by_source.get(r.source, 0) + 1
        by_status[r.status] = by_status.get(r.status, 0) + 1
        by_schema[r.rect_schema] = by_schema.get(r.rect_schema, 0) + 1
    return {
        "total": len(rows),
        "by_source": by_source,
        "by_status": by_status,
        "by_schema": by_schema,
    }


def render_markdown(rows: list[TemplateCensusRow], summary: dict[str, Any]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        "# v1.8.2 Template Composition Protocol Census",
        "",
        f"- Generated: `{now}`",
        f"- Total entries audited: **{summary['total']}**",
        f"- By source: `{json.dumps(summary['by_source'], ensure_ascii=False)}`",
        f"- By status: `{json.dumps(summary['by_status'], ensure_ascii=False)}`",
        f"- By rect schema: `{json.dumps(summary['by_schema'], ensure_ascii=False)}`",
        "",
        "## Summary Buckets",
        "",
        "| Status | Meaning | Count |",
        "| --- | --- | ---: |",
        f"| `protocol_ready` | Exposes computed `occupiedRects` in canonical `{{slot,x,y,w,h}}` px schema | {summary['by_status'].get('protocol_ready', 0)} |",
        f"| `needs_adapter` | Exposes computed `occupiedRects` in `{{id,x,y,width,height}}` or mixed schema (normalized by `composition_protocol.normalize_occupied_rects`) | {summary['by_status'].get('needs_adapter', 0)} |",
        f"| `spoof_empty` | Hardcoded `window.occupiedRects = () => []` (blocked by anti-spoofing contract) | {summary['by_status'].get('spoof_empty', 0)} |",
        f"| `unsupported` | Does not expose `occupiedRects` | {summary['by_status'].get('unsupported', 0)} |",
        f"| `remote_metadata_only` | Listed in local `.catalog-cache.json` without downloaded JS bundle | {summary['by_status'].get('remote_metadata_only', 0)} |",
        "",
        "## Detailed Audit Table",
        "",
        "| Source | Template / Runtime | `occupiedRects` Impl | Schema | Protected-Aware | SDK / MotionKit | Status | Notes |",
        "| --- | --- | --- | --- | :---: | :---: | --- | --- |",
    ]
    for r in rows:
        sdk_flags = []
        if r.uses_sdk:
            sdk_flags.append("SDK")
        if r.uses_motion_kit:
            sdk_flags.append("MotionKit")
        sdk_str = "+".join(sdk_flags) if sdk_flags else "-"
        lines.append(
            f"| `{r.source}` | `{r.template_id}` | `{r.occupied_rects_impl}` | `{r.rect_schema}` | "
            f"{'yes' if r.protected_region_aware else 'no'} | {sdk_str} | `{r.status}` | {r.notes} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit template composition protocol support.")
    parser.add_argument("--include-remote-cache", action="store_true", help="Also scan local template caches and .catalog-cache.json")
    parser.add_argument("--extra-dir", action="append", default=[], help="Additional local template directory to scan")
    parser.add_argument("--out", type=Path, default=None, help="Write Markdown report to this path")
    parser.add_argument("--json-out", type=Path, default=None, help="Write JSON report to this path")
    args = parser.parse_args()

    rows: list[TemplateCensusRow] = []
    rows.extend(scan_builtin_templates())
    rows.extend(scan_shared_runtimes())
    rows.extend(scan_style_clone())
    if args.include_remote_cache or args.extra_dir:
        rows.extend(scan_remote_cache([Path(d) for d in args.extra_dir]))

    summary = build_summary(rows)
    md = render_markdown(rows, summary)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    else:
        print(md)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps({"summary": summary, "rows": [asdict(r) for r in rows]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(f"Census complete: total={summary['total']} by_status={summary['by_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
