"""Idempotent, non-destructive bridge projecting legacy Clip/Collection projects into Studio
(Facade; implementation split into legacy_migration_parts/).
"""
from __future__ import annotations

import logging

from backend.core.path_utils import get_data_directory
from backend.services.studio import store
from backend.services.studio.legacy_migration_parts.media_paths import (
    _collection_candidate_names,
    _confined_studio_output_dir,
    _find_existing_source_video,
    _finite_score,
    _is_confined_mp4,
    _iso_or_now,
    _materialize_studio_video,
    _parse_seconds,
    _probe_optional,
    _resolve_legacy_video,
    _sanitize_tags,
    _source_key,
)
from backend.services.studio.legacy_migration_parts.projector import ensure_legacy_migrated
from backend.services.studio.legacy_migration_parts.snapshot import (
    _has_native_studio_state,
    _needs_store_recovery,
    _read_deleted_collection_ids,
    _read_filesystem_manifest_list,
    _snapshot_legacy_records,
)

logger = logging.getLogger(__name__)

__all__ = [
    "_collection_candidate_names",
    "_confined_studio_output_dir",
    "_find_existing_source_video",
    "_finite_score",
    "_has_native_studio_state",
    "_is_confined_mp4",
    "_iso_or_now",
    "_materialize_studio_video",
    "_needs_store_recovery",
    "_parse_seconds",
    "_probe_optional",
    "_read_deleted_collection_ids",
    "_read_filesystem_manifest_list",
    "_resolve_legacy_video",
    "_sanitize_tags",
    "_snapshot_legacy_records",
    "_source_key",
    "ensure_legacy_migrated",
    "get_data_directory",
    "logger",
    "store",
]
