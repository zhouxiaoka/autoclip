"""Idempotent legacy Clip/Collection -> Studio Draft & zero-copy Job projector."""
from __future__ import annotations

import hashlib
import math
from typing import Any

from sqlalchemy.orm import Session

from backend.services.studio.models import Draft, PostCopy, Preferences, Scene

from .media_paths import _collection_candidate_names, _sanitize_tags, _source_key


def _mig():
    from backend.services.studio import legacy_migration

    return legacy_migration


def ensure_legacy_migrated(
    project_id: str,
    db: Session | None = None,
    *,
    force_backfill: bool = False,
) -> dict[str, Any]:
    """Ensure legacy Clip/Collection records for ``project_id`` are projected into ``studio.json``."""
    m = _mig()
    store = m.store

    fast_data = store.read_unlocked_snapshot(project_id)
    if fast_data is not None:
        fast_pending = set(fast_data.get("legacy_media_pending") or [])
        already_ready = (
            (bool(fast_data.get("legacy_migrated_at")) and not fast_pending)
            or (not force_backfill and not fast_pending and m._has_native_studio_state(fast_data))
        )
        if already_ready and not m._needs_store_recovery(project_id, fast_data):
            return fast_data

    data = store.recover(project_id)
    pending_media = set(data.get("legacy_media_pending") or [])
    if data.get("legacy_migrated_at") and not pending_media:
        return data
    if not force_backfill and not pending_media and m._has_native_studio_state(data):
        return data

    project_dir = store.directory(project_id)
    if not project_dir.is_dir():
        return data
    config, raw_clips, raw_collections = m._snapshot_legacy_records(project_id, project_dir, db)
    if not raw_clips and not raw_collections:
        return data

    source_video = m._find_existing_source_video(project_dir)

    source_info = m._probe_optional(source_video)
    source_duration = float(source_info.get("duration") or 0.0)
    default_w = int(source_info.get("width") or 1920)
    default_h = int(source_info.get("height") or 1080)

    allowed_roots = (
        project_dir.resolve(),
        (m.get_data_directory() / "output").resolve(),
    )

    try:
        prefs = Preferences.model_validate(config.get("creative") or {})
    except Exception:  # noqa: BLE001
        prefs = Preferences()
    aspect = prefs.aspect
    layout = "blur" if aspect == "portrait" else "fit"
    language = prefs.language

    valid_clips: list[dict[str, Any]] = []
    clips_by_id: dict[str, dict[str, Any]] = {}
    for item in raw_clips:
        start_raw = float(item["start"])
        end_raw = float(item["end"])
        if source_duration > 0 and end_raw > source_duration:
            end_raw = source_duration
        if not (math.isfinite(start_raw) and math.isfinite(end_raw)) or start_raw < 0:
            continue
        start = round(start_raw, 3)
        end = round(end_raw, 3)
        if end - start < 0.1:
            continue
        prefixes = tuple(dict.fromkeys(p for p in (item["id"], item.get("meta_id") or "") if p))
        mp4 = m._resolve_legacy_video(
            item.get("video_path"),
            project_id=project_id,
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="clips",
            prefixes=prefixes,
        )
        media_info = m._probe_optional(mp4) if mp4 is not None else {}
        probed_dur = float(media_info.get("duration") or 0.0)
        enriched = {
            **item,
            "start": start,
            "end": end,
            "mp4": mp4,
            "width": int(media_info.get("width") or default_w),
            "height": int(media_info.get("height") or default_h),
            "delivered_duration": round(probed_dur, 3)
            if math.isfinite(probed_dur) and probed_dur > 0
            else round(end - start, 3),
        }
        valid_clips.append(enriched)
        clips_by_id[item["id"]] = enriched
        if item.get("meta_id"):
            clips_by_id.setdefault(str(item["meta_id"]), enriched)

    ordered_clips = sorted(valid_clips, key=lambda c: (-c["score"], c["start"], c["id"]))

    prepared_collections: list[dict[str, Any]] = []
    for col in raw_collections:
        member_clips = [clips_by_id[cid] for cid in col["clip_ids"] if cid in clips_by_id][:30]
        if not member_clips:
            continue
        mp4 = m._resolve_legacy_video(
            col.get("video_path"),
            project_id=project_id,
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="collections",
            prefixes=tuple(dict.fromkeys(p for p in (col["id"], col.get("orig_id") or "") if p)),
            explicit_names=_collection_candidate_names(col),
        )
        media_info = m._probe_optional(mp4) if mp4 is not None else {}
        probed_dur = float(media_info.get("duration") or 0.0)
        scene_dur = round(sum(cm["end"] - cm["start"] for cm in member_clips), 3)
        prepared_collections.append(
            {
                **col,
                "members": member_clips,
                "mp4": mp4,
                "width": int(media_info.get("width") or default_w),
                "height": int(media_info.get("height") or default_h),
                "delivered_duration": round(probed_dur, 3)
                if math.isfinite(probed_dur) and probed_dur > 0
                else scene_dur,
            }
        )

    with store.project_lock(project_id):
        from backend.core.project_cancellation import is_cancelled

        data = store.recover(project_id)
        if is_cancelled(project_id) or not project_dir.is_dir():
            return data
        pending_media = set(data.get("legacy_media_pending") or [])
        if data.get("legacy_migrated_at") and not pending_media:
            return data
        if not force_backfill and not pending_media and m._has_native_studio_state(data):
            return data

        stamp = store.now()
        existing_drafts: list[dict[str, Any]] = list(data.get("drafts") or [])
        drafts_by_id: dict[str, dict[str, Any]] = {
            str(d.get("id")): d for d in existing_drafts if isinstance(d, dict) and d.get("id")
        }
        existing_jobs: list[dict[str, Any]] = list(data.get("jobs") or [])
        existing_job_ids = {j.get("job_id") for j in existing_jobs if isinstance(j, dict)}
        legacy_links: dict[str, str] = dict(data.get("legacy_editors") or {})
        migrated_records: set[str] = set(data.get("legacy_migrated_records") or [])

        new_drafts: list[dict[str, Any]] = []
        new_jobs: list[dict[str, Any]] = []
        still_pending_media: list[str] = []
        expected_job_for_key: dict[str, str] = {}
        expected_draft_for_key: dict[str, str] = {}

        for col in prepared_collections:
            col_id = col["id"]
            record_key = f"col:{col_id}"
            member_ids = [cm["id"] for cm in col["members"]]
            skey = _source_key(member_ids)
            det_draft_id = (
                "legacy-col-" + hashlib.sha1(f"{project_id}:{col_id}".encode("utf-8")).hexdigest()[:16]
            )
            job_id = hashlib.md5(f"legacy-col-job:{project_id}:{col_id}".encode("utf-8")).hexdigest()
            expected_job_for_key[record_key] = job_id
            created_at = col["created_at"] or stamp
            title = (col["name"] or "历史合集")[:200]
            scenes = [
                Scene(
                    id="sc-" + hashlib.sha1(f"{col_id}:{idx}:{cm['id']}".encode("utf-8")).hexdigest()[:12],
                    label=(cm["title"] or cm["raw_title"] or f"片段 {idx + 1}")[:120],
                    start=cm["start"],
                    end=cm["end"],
                    evidence=cm["description"][:1000],
                )
                for idx, cm in enumerate(col["members"])
            ]
            canonical_draft = Draft(
                id=det_draft_id,
                title=title,
                hook=col["description"][:120],
                scenes=scenes,
                language=language,
                aspect=aspect,
                layout=layout,
                subtitles=True,
                revision=1,
                updated_at=created_at,
                origin="legacy-collection",
            ).model_dump()

            draft_dict = drafts_by_id.get(det_draft_id)
            if draft_dict is None and record_key not in migrated_records:
                draft_dict = canonical_draft
                new_drafts.append(draft_dict)
                drafts_by_id[det_draft_id] = draft_dict
            migrated_records.add(record_key)
            legacy_links.setdefault(skey, det_draft_id)
            if draft_dict is not None:
                expected_draft_for_key[record_key] = str(draft_dict["id"])

            if col["mp4"] is not None and draft_dict is not None:
                if job_id not in existing_job_ids:
                    if m._materialize_studio_video(col["mp4"], project_dir, f"{job_id}.mp4"):
                        post = PostCopy(
                            title=title[:100],
                            description=col["description"][:2000],
                            tags=_sanitize_tags(col.get("tags")),
                        ).model_dump()
                        draft_rev = int(draft_dict.get("revision") or 1)
                        is_edited = draft_rev != 1 or draft_dict.get("scenes") != canonical_draft["scenes"]
                        job_rev = 0 if is_edited else 1
                        job_snap = (
                            {**canonical_draft, "id": draft_dict["id"], "revision": 0}
                            if is_edited
                            else draft_dict
                        )
                        new_jobs.append(
                            {
                                "job_id": job_id,
                                "draft_id": draft_dict["id"],
                                "title": title if is_edited else draft_dict["title"],
                                "revision": job_rev,
                                "status": "completed",
                                "percent": 100,
                                "brand_outro": False,
                                "template": "classic",
                                "requested_template": "classic",
                                "created_at": created_at,
                                "finished_at": created_at,
                                "post": post,
                                "snapshot": job_snap,
                                "result": {
                                    "width": col["width"],
                                    "height": col["height"],
                                    "duration": col["delivered_duration"],
                                    "warnings": [],
                                },
                            }
                        )
                        existing_job_ids.add(job_id)
                    else:
                        still_pending_media.append(record_key)

        for clip in ordered_clips:
            clip_id = clip["id"]
            record_key = f"clip:{clip_id}"
            skey = _source_key([clip_id])
            det_draft_id = (
                "legacy-clip-" + hashlib.sha1(f"{project_id}:{clip_id}".encode("utf-8")).hexdigest()[:16]
            )
            job_id = hashlib.md5(f"legacy-clip-job:{project_id}:{clip_id}".encode("utf-8")).hexdigest()
            expected_job_for_key[record_key] = job_id
            created_at = clip["created_at"] or stamp
            title = (clip["title"] or clip["raw_title"] or "历史切片")[:200]
            scene = Scene(
                id="sc-" + hashlib.sha1(f"{project_id}:scene:{clip_id}".encode("utf-8")).hexdigest()[:12],
                label=title[:120],
                start=clip["start"],
                end=clip["end"],
                evidence=clip["description"][:1000],
            )
            canonical_draft = Draft(
                id=det_draft_id,
                title=title,
                hook="",
                scenes=[scene],
                language=language,
                aspect=aspect,
                layout=layout,
                subtitles=True,
                revision=1,
                updated_at=created_at,
                origin="legacy",
            ).model_dump()

            linked_id = legacy_links.get(skey)
            pre_edited = (
                drafts_by_id.get(linked_id)
                if linked_id
                and linked_id != det_draft_id
                and not linked_id.startswith("legacy-col-")
                and linked_id in drafts_by_id
                else None
            )
            draft_dict = pre_edited or drafts_by_id.get(det_draft_id)
            if draft_dict is None and record_key not in migrated_records:
                draft_dict = canonical_draft
                new_drafts.append(draft_dict)
                drafts_by_id[det_draft_id] = draft_dict
            migrated_records.add(record_key)
            if draft_dict is not None:
                expected_draft_for_key[record_key] = str(draft_dict["id"])
                if skey not in legacy_links or legacy_links[skey].startswith("legacy-col-"):
                    legacy_links[skey] = draft_dict["id"]

            if clip["mp4"] is not None and draft_dict is not None:
                if job_id not in existing_job_ids:
                    if m._materialize_studio_video(clip["mp4"], project_dir, f"{job_id}.mp4"):
                        post = PostCopy(
                            title=title[:100],
                            description=clip["description"][:2000],
                            tags=_sanitize_tags(clip.get("tags")),
                        ).model_dump()
                        draft_rev = int(draft_dict.get("revision") or 1)
                        is_edited = (
                            pre_edited is not None
                            or draft_rev != 1
                            or draft_dict.get("scenes") != canonical_draft["scenes"]
                        )
                        job_rev = 0 if is_edited else 1
                        job_snap = (
                            {**canonical_draft, "id": draft_dict["id"], "revision": 0}
                            if is_edited
                            else draft_dict
                        )
                        new_jobs.append(
                            {
                                "job_id": job_id,
                                "draft_id": draft_dict["id"],
                                "title": title if is_edited else draft_dict["title"],
                                "revision": job_rev,
                                "status": "completed",
                                "percent": 100,
                                "brand_outro": False,
                                "template": "classic",
                                "requested_template": "classic",
                                "created_at": created_at,
                                "finished_at": created_at,
                                "post": post,
                                "snapshot": job_snap,
                                "result": {
                                    "width": clip["width"],
                                    "height": clip["height"],
                                    "duration": clip["delivered_duration"],
                                    "warnings": [],
                                },
                            }
                        )
                        existing_job_ids.add(job_id)
                    else:
                        still_pending_media.append(record_key)

        for pkey in sorted(pending_media):
            if pkey in still_pending_media:
                continue
            p_job = expected_job_for_key.get(pkey)
            if p_job and p_job in existing_job_ids:
                continue
            p_draft = expected_draft_for_key.get(pkey)
            if pkey in migrated_records and not p_draft:
                continue
            if p_draft and p_draft not in drafts_by_id:
                continue
            still_pending_media.append(pkey)

        data["drafts"] = existing_drafts + new_drafts
        data["jobs"] = existing_jobs + new_jobs
        if legacy_links:
            data["legacy_editors"] = legacy_links
        data["legacy_migrated_records"] = sorted(migrated_records)
        if still_pending_media:
            data["legacy_media_pending"] = still_pending_media
        else:
            data.pop("legacy_media_pending", None)
            data["legacy_migrated_at"] = data.get("legacy_migrated_at") or stamp
        store.write(project_id, data)
        return store.read(project_id)
