"""Native NLE project export (Facade; implementation split into nle_export_parts/).

Pure Python standard-library implementation (zero third-party dependencies):
1. Builds a single deterministic `NleTimelineIR` from a Studio `Draft` + probed source media + subtitles.
2. Renders all 5 target formats from that exact IR so cut points, re-timed captions, framing transforms,
   and audio mute state stay 100% aligned with Studio Workbench playback and FFmpeg renders.
3. Supports both portable `.zip` downloads (all platforms) and safe desktop writes into a fresh UUID
   subdirectory inside local JianyingPro / CapCut draft folders without touching existing user drafts.
"""
from __future__ import annotations

from .nle_export_parts.ir import (
    NLE_FORMATS,
    FrameRateSpec,
    NleCueItem,
    NleFormat,
    NleSceneItem,
    NleTimelineIR,
    _ARTIFACT_ID_RE,
    _SAFE_FILENAME_RE,
    _STANDARD_FPS,
    _crop_transform_metrics,
    _effective_canvas,
    _format_edl_frames,
    _format_edl_tc,
    _format_srt_tc,
    _path_to_fcp7_url,
    _pretty_xml,
    _sec_to_frames,
    _sec_to_us,
    build_nle_ir,
    render_clip_srt,
    resolve_frame_rate,
    sanitize_filename,
)
from .nle_export_parts.jianying import render_jianying_draft
from .nle_export_parts.packaging import (
    _candidate_draft_roots,
    _import_guide_text,
    _safe_is_dir,
    detect_local_nle_draft_dirs,
    package_nle_archive,
    validate_artifact_id,
    write_local_jianying_draft,
)
from .nle_export_parts.xml_edl import (
    render_edl,
    render_fcpxml,
    render_premiere_xml,
)

__all__ = [
    "FrameRateSpec",
    "NLE_FORMATS",
    "NleCueItem",
    "NleFormat",
    "NleSceneItem",
    "NleTimelineIR",
    "_ARTIFACT_ID_RE",
    "_SAFE_FILENAME_RE",
    "_STANDARD_FPS",
    "_candidate_draft_roots",
    "_crop_transform_metrics",
    "_effective_canvas",
    "_format_edl_frames",
    "_format_edl_tc",
    "_format_srt_tc",
    "_import_guide_text",
    "_path_to_fcp7_url",
    "_pretty_xml",
    "_safe_is_dir",
    "_sec_to_frames",
    "_sec_to_us",
    "build_nle_ir",
    "detect_local_nle_draft_dirs",
    "package_nle_archive",
    "render_clip_srt",
    "render_edl",
    "render_fcpxml",
    "render_jianying_draft",
    "render_premiere_xml",
    "resolve_frame_rate",
    "sanitize_filename",
    "validate_artifact_id",
    "write_local_jianying_draft",
]
