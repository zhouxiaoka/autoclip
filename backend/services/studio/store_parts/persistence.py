"""State read/write, telemetry/attribution attachment, and draft CRUD for Studio store."""
import errno
import hashlib
import json
import logging
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend.core.failure_attribution import (
    ATTRIBUTION_FIELDS,
    FAILURE_FIELDS,
    IDENTITY_FIELDS,
    SNAPSHOT_FIELDS,
    export_attribution,
    has_snapshot,
    is_failed_terminal,
    project_attribution,
    write_attribution,
)
from backend.services.studio.failure_identity import (
    IDENTITY_KEYS as ATTEMPT_IDENTITY_KEYS,
)
from backend.services.studio.store_parts.locking import (
    _sanitize_project_id,
    _serialized,
)

logger = logging.getLogger('backend.services.studio.store')


def _write_temp_state(tmp: Path, payload: str, s) -> None:
    """Write temporary project-state JSON with bounded Windows sharing-lock retry."""
    delays = (.05, .2, .5, 1.0)
    for attempt in range(len(delays) + 1):
        try:
            tmp.write_text(payload, encoding='utf-8')
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == len(delays):
                raise
            s.sleep(delays[attempt])


def _store():
    from backend.services.studio import store

    return store


class ConflictError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def directory(project_id: str) -> Path:
    return _store().get_projects_directory() / _sanitize_project_id(project_id)


def _parse_studio_snapshot(contents: str) -> dict:
    data = json.loads(contents)
    from backend.services.studio.template_choice import restore_manual_draft_templates
    restore_manual_draft_templates(data)
    data.setdefault('schema_version', 1)
    data.setdefault('drafts', [])
    data.setdefault('events', [])
    # Early AutoMotion exports kept these fields only in the immutable snapshot.
    # Normalize both fast polling and locked reads without rewriting the file.
    for job in data.setdefault('jobs', []) or []:
        if not isinstance(job, dict) or not job.get('automotion_beta') or job.get('status') != 'completed':
            continue
        if 'title' in job and 'revision' in job:
            continue
        snapshot = job.get('snapshot') or {}
        job.setdefault('title', (job.get('result') or {}).get('title') or snapshot.get('title') or '')
        job.setdefault('revision', snapshot.get('revision', 1))
    data.setdefault('output_variants', [])
    for name in ('analysis', 'generation'):
        project_attribution(data.get(name))
    for row in data.get('analysis_history') or []:
        if isinstance(row, dict):
            project_attribution(row.get('analysis'))
    return data


def read_unlocked_snapshot(project_id: str) -> dict | None:
    """Lock-free read-only snapshot of ``studio.json`` for fast-path workspace polling (Sentry B3).

    ``studio.json`` is always published via atomic ``os.replace``, so reading without the project
    write lock yields a consistent JSON document. Returns ``None`` when the file does not exist or
    cannot be parsed cleanly, letting the caller fall back to serialized ``recover()``.
    """
    s = _store()
    path = s.directory(project_id) / 'metadata' / 'studio.json'
    if not path.is_file():
        return None
    try:
        contents = path.read_text(encoding='utf-8')
        return _parse_studio_snapshot(contents)
    except (OSError, ValueError):
        return None


@_serialized
def read(project_id: str):
    s = _store()
    path = s.directory(project_id) / 'metadata' / 'studio.json'
    if not path.exists():
        s._io_failures.pop(path, None)
        s._drop_receipts(path, s._receipts(path))
        s._pending_links.pop(path, None)
        return {'schema_version': 2, 'drafts': [], 'events': [], 'jobs': [], 'analysis': None, 'output_variants': []}
    try:
        contents = path.read_text(encoding='utf-8')
    except PermissionError as error:
        scope = s._worker.get()
        if scope and scope[0] == path:
            scope[1]['denied'] = True
            scope[1]['read_error'] = error
        raise
    return _parse_studio_snapshot(contents)


@_serialized
def write(project_id, data, *, restore=False):
    """``restore=True`` ``data`` is a state read earlier, written back as is to undo a
    reservation nobody accepted (a rejected dispatch). It is not a state transition: no attribution
    snapshot is stamped and every record keeps the attribution group it carries."""
    s = _store()
    from backend.core.project_cancellation import checkpoint
    checkpoint(project_id)
    root = s.directory(project_id)
    if not root.is_dir():
        raise FileNotFoundError('项目目录不存在')
    path = root / 'metadata' / 'studio.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve content-free execution receipts in the same atomic write as business state.
    # Re-screening must not destroy an unobserved production terminal.
    previous = s.read(project_id) if path.exists() else {}
    s._apply_read_receipts(path, data)
    s._ensure_failure_identity(data)
    usage_checkpoint = _attach_run_telemetry(data, project_id, previous, restore=restore)
    analysis = data.get('analysis') or {}
    prior = previous.get('analysis') or {}
    if analysis.get('status') in ('awaiting_confirmation', 'completed', 'failed') and not analysis.get('run_id') and prior.get('run_id'):
        analysis['run_id'] = prior['run_id']
        analysis.setdefault('phase', prior.get('phase'))
    # settle only after the terminal identity (run_id/phase) and the run telemetry are complete - the
    # worker's terminal write inherits run_id/phase above. The one place a receipt settles (same atomic write).
    from backend.services.studio import attempts
    attempts.reconcile(data, s.now())
    pending = s.settle_attempt(data, kind='seal', previous=previous) if not restore else []
    if pending:
        from backend.services.obs.billing import is_obs
        obs_origin = (
            is_obs(project_id)
            or data.get('material_origin') == 'obs'
            or ((data.get('plan') or {}).get('overrides') or {}).get('replay_source') == 'obs'
        )
        if obs_origin:
            for event in pending:
                event['properties']['material_origin'] = 'obs'
    history = list(previous.get('analysis_history', []))
    for terminal, state in ((prior, previous), (analysis, data)):
        if terminal.get('run_id') and terminal.get('status') in ('awaiting_confirmation', 'completed', 'failed'):
            key = terminal['run_id']
            if not any(row['run_id'] == key for row in history):
                plan = state.get('plan') or {}
                summary = {k: terminal[k] for k in ('status', 'phase', 'outcome', 'duration_ms', 'error_code', 'requested_goals', 'succeeded_goals', 'failed_goals', 'result_count', 'run_id', 'screening_identity', 'shutdown_kind', 'secondary_error_codes', 'secondary_upstream_error_types', 'secondary_failure_stages') if k in terminal}
                summary.update(export_attribution(terminal))  # / THE serializer (stage/status/upstream)
                plan_summary = {k: plan[k] for k in ('id', 'mode', 'confirmed_analysis', 'recommended_analysis', 'degrade_reason') if k in plan}
                subtitle_status = (plan.get('local_evidence') or {}).get('subtitle_status')
                if subtitle_status:
                    plan_summary['local_evidence'] = {'subtitle_status': subtitle_status}
                history.append({'run_id': key, 'finished_at': s.now(), 'plan': plan_summary, 'analysis': summary})
    data['analysis_history'] = history[-100:]
    tmp = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    refs = None
    try:
        _write_temp_state(tmp, payload, s)
        s._fsync_file(tmp)
        refs = s._write_refs(path, data, previous if path.exists() else None)
        s._replace_state(tmp, path)
        if s._fsync_dir(path.parent):
            s.commit_refs(refs)  # release only after studio.json is durable
        else:
            # replaced but durability unknown -> keep the union until a durable write.
            logger.warning('Project state directory durability unknown; reference ledger kept')
        if usage_checkpoint is not None:
            usage_checkpoint[0].update(usage_checkpoint[1])
        s._observe_worker_write(path, previous, data)
        s._io_failures.pop(path, None)
        s._defer_terminals(pending)  # send after the outermost lock release, never while this write holds it
        try:
            from backend.services.diagnostics.observe import schedule_new_failures
            schedule_new_failures(project_id, previous, data)
        except Exception:
            logger.warning('diagnostics schedule failed')
    except OSError as os_err:
        if refs is not None:
            s.rollback_refs(refs)  # the surviving studio.json keeps its references protected
        s._remember_io_failure(path, previous, data)
        if getattr(os_err, 'errno', None) == errno.ENOSPC or getattr(os_err, 'winerror', None) == 112:
            from backend.core.failure_codes import UserFacingError
            raise UserFacingError('磁盘空间不足，无法保存项目状态，请清理空间后重试', code='disk') from None
        raise
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            logger.warning('Could not remove interrupted project-state temporary file')


def _ensure_failure_identity(data):
    """failed/partial records always carry a known error_code and failure_stage."""
    from backend.core.failure_codes import stored_codes
    from backend.core.llm_telemetry import FAILURE_STAGES, normalize_failure_stage
    valid = stored_codes() | {'cancelled'}
    generation = data.get('generation') if isinstance(data.get('generation'), dict) else None
    analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else None
    hint = None
    if analysis:
        hint = normalize_failure_stage(analysis.get('failure_stage') or analysis.get('phase'))
    if not hint and generation:
        hint = normalize_failure_stage(generation.get('failure_stage') or generation.get('status'))
    default = hint or 'production'

    def fill(record):
        if not isinstance(record, dict) or record.get('status') not in ('failed', 'partial'):
            return
        code = record.get('error_code')
        if not (isinstance(code, str) and code in valid):
            record['error_code'] = 'unexpected'
        if record.get('failure_stage') not in FAILURE_STAGES:
            record['failure_stage'] = normalize_failure_stage(
                record.get('failure_stage') or record.get('phase') or default
            ) or default

    fill(generation)
    fill(analysis)


def _paired(record):
    return all(isinstance(record.get(k), str) and record[k] for k in ATTEMPT_IDENTITY_KEYS)


def _apply_attribution(record, failed, newly_failed, prior=None):
    """the store only writes the snapshot it is given, replaced whole; it never infers
    "the same failure" from run_id/error_code or any other field value. a snapshot is stamped
    only on a record that became failed IN THIS WRITE (``newly_failed``: the state transition, see
    ``_attach_run_telemetry``); an error in hand during an unrelated write never touches it.

    - newly failed, with an error in hand: the snapshot of THAT error replaces the group (an error that
      carries a boundary snapshot gets it back unchanged; otherwise THE factory builds it from the error,
      the phase identity, the job's own failure stage and, for local, the attempt's start identity);
    - newly failed with no error in hand (a receipt that already wrote its own snapshot): the group the
      record carries stays exactly as it is;
    - failed before this write and still the same attempt the STORED group (``prior``) is
      carried forward whole, even when the writer rebuilt the record dict (no inference: copied as is);
    - not failed: failure fields go; the identity recorded at attempt start stays, else the phase one."""
    from backend.core.llm_emit import attribution_snapshot, failure_now
    if failed:
        if not newly_failed:
            if has_snapshot(prior):
                for key in SNAPSHOT_FIELDS:
                    record.pop(key, None)
                record.update({k: prior[k] for k in SNAPSHOT_FIELDS if k in prior})
            return
        if failure_now() is None:
            return
        snap = attribution_snapshot(start_identity=record)  # the job's own stage rides on the record
        if snap is not None:
            write_attribution(record, snap)
        return
    for key in FAILURE_FIELDS:
        record.pop(key, None)
    if _paired(record):
        return
    for key in IDENTITY_FIELDS:
        record.pop(key, None)
    snap = attribution_snapshot()
    if snap is not None and snap.provider:
        record.update({k: v for k, v in export_attribution(snap).items() if k in IDENTITY_FIELDS})
        record['attribution_source'] = snap.attribution_source


def _attach_run_telemetry(data, project_id, previous, *, restore=False):
    try:
        from backend.core.llm_emit import run_usage_checkpoint
        from backend.core.llm_telemetry import run_snapshot
        snapshot = run_snapshot(project_id)
        checkpoint = run_usage_checkpoint()
    except Exception:  # noqa: BLE001 - telemetry cannot block a state write
        return
    if not snapshot:
        return
    usage_keys = {'llm_calls', 'prompt_tokens', 'completion_tokens', 'reasoning_tokens', 'degrade_count', 'retry_count'}
    persisted = {}
    for name in ('generation', 'analysis'):
        record = data.get(name)
        if not isinstance(record, dict):
            continue
        prior = previous.get(name) or {}
        identity_key = 'created_at' if name == 'generation' else 'run_id'
        identity = record.get(identity_key)
        if name == 'generation' and not identity:
            identity = (data.get('analysis') or {}).get('run_id')
            prior_identity = (previous.get('analysis') or {}).get('run_id')
        else:
            prior_identity = prior.get(identity_key)
        usage_id = (project_id, name, identity)
        counted = checkpoint.get(usage_id, {}) if checkpoint is not None else {}
        failed = bool(is_failed_terminal(record))
        # the transition, judged inside this one serialized write against the record as stored
        # non-failed -> failed, or a failed record of ANOTHER attempt (run identity changed). Status and
        # identity only; never error_code (no "same failure" inference, ).
        newly_failed = failed and not (is_failed_terminal(prior) and prior_identity == identity)
        if not restore:  # a rollback write is not a transition; its records keep their groups
            _apply_attribution(record, failed, newly_failed, prior)
        for key, value in snapshot.items():
            if value is None or key in ATTRIBUTION_FIELDS or key == 'attribution_source':
                continue
            if key == 'billable_calls_before_failure':
                if failed and record.get(key) in (None, ''):
                    record[key] = value
                continue
            if key in usage_keys and checkpoint is not None and identity:
                base = (prior.get(key) or 0) if prior_identity == identity else 0
                record[key] = base + value - counted.get(key, 0)
            elif key == 'retry_count' and not snapshot.get('llm_calls') and prior_identity == identity:
                record[key] = prior.get(key) or value
            else:
                record[key] = value
        if not failed:
            record.pop('billable_calls_before_failure', None)
        persisted[usage_id] = {key: snapshot[key] for key in usage_keys if key in snapshot}
    return (checkpoint, persisted) if checkpoint is not None else None


def change(project_id, mutate):
    s = _store()
    from backend.core.project_cancellation import checkpoint
    checkpoint(project_id)  # deleted mid-run: stop before mutating a state that no longer exists
    with s.project_lock(project_id):
        data = s.recover(project_id)  # repair at the explicit write, not during read
        result = mutate(data)
        s.write(project_id, data)
        return result


def _shot_states_match_scene(shot_states, duration: float) -> bool:
    """Return True iff `shot_states` is monotonic, non-empty, and matches `duration`."""
    if not isinstance(shot_states, list) or not shot_states or duration <= 0:
        return False
    last = 0.0
    for row in shot_states:
        if not isinstance(row, dict):
            return False
        try:
            lo = float(row['shot_start'])
            hi = float(row['shot_end'])
        except (KeyError, TypeError, ValueError):
            return False
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return False
        if lo < last - 1e-6 or hi <= lo or hi > duration + 1e-3:
            return False
        last = hi
    return True


def _clear_stale_scene_framing_metadata(value: dict, existing: dict | None) -> None:
    """Clear stale `shot_states` / `crop_track` when a scene's time range changes."""
    scenes = value.get('scenes')
    if not isinstance(scenes, list):
        return
    prev_by_id = {
        sc.get('id'): sc
        for sc in ((existing or {}).get('scenes') or [])
        if isinstance(sc, dict) and sc.get('id') is not None
    }
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        try:
            start = float(sc['start'])
            end = float(sc['end'])
        except (KeyError, TypeError, ValueError):
            continue
        duration = max(0.0, end - start)
        prev = prev_by_id.get(sc.get('id'))
        start_changed = False
        end_changed = False
        if prev is not None:
            try:
                start_changed = abs(start - float(prev['start'])) > 1e-3
                end_changed = abs(end - float(prev['end'])) > 1e-3
            except (KeyError, TypeError, ValueError):
                start_changed = True
                end_changed = True
        bounds_changed = start_changed or end_changed
        if sc.get('shot_states'):
            if (
                (bounds_changed and prev is not None and sc.get('shot_states') == prev.get('shot_states'))
                or not _shot_states_match_scene(sc.get('shot_states'), duration)
            ):
                sc['shot_states'] = None
        if sc.get('crop_track'):
            # Source-start changes shift scene-relative coordinates, invalidating an unchanged
            # multi-point or non-zero-origin crop_track, and disjoint source replacements always
            # invalidate an unchanged track. However, a single-point start=0 track (e.g. a
            # constant `fit` full-frame track) rebases to itself on a head trim within the same
            # source window, and tail-only edits keep existing points valid while within [0, duration].
            crop_stale = False
            if start_changed and prev is not None and sc.get('crop_track') == prev.get('crop_track'):
                try:
                    prev_start = float(prev['start'])
                    prev_end = float(prev['end'])
                    overlaps_prev = start < prev_end and end > prev_start
                except (KeyError, TypeError, ValueError):
                    overlaps_prev = False
                track = sc['crop_track']
                is_single_origin_point = (
                    isinstance(track, list)
                    and len(track) == 1
                    and isinstance(track[0], dict)
                    and abs(float(track[0].get('start', -1.0))) <= 1e-3
                )
                if not (overlaps_prev and is_single_origin_point):
                    crop_stale = True
            if not crop_stale and isinstance(sc.get('crop_track'), list):
                for pt in sc['crop_track']:
                    if not isinstance(pt, dict):
                        continue
                    try:
                        pt_start = float(pt['start'])
                    except (KeyError, TypeError, ValueError):
                        crop_stale = True
                        break
                    if not math.isfinite(pt_start) or pt_start < -0.05 or pt_start > duration + 0.05:
                        crop_stale = True
                        break
            if crop_stale:
                sc['crop_track'] = None


def save_draft(project_id, draft, *, create=False):
    s = _store()

    def mutate(data):
        existing = next((d for d in data['drafts'] if d['id'] == draft.id), None)
        if create and existing:
            raise ConflictError('草稿已存在')
        if not create and not existing:
            raise FileNotFoundError('草稿不存在')
        if existing and existing['revision'] != draft.revision:
            raise ConflictError('草稿已在另一窗口修改，请重新加载后再保存')
        value = draft.model_dump()
        _clear_stale_scene_framing_metadata(value, existing)
        if 'html_template' not in draft.model_fields_set:
            from backend.services.studio.template_choice import manual_draft_template
            value['html_template'] = existing.get('html_template') if existing else manual_draft_template(data, aspect=draft.aspect)
        if existing and 'strip_caption_punctuation' not in draft.model_fields_set:
            value['strip_caption_punctuation'] = existing.get('strip_caption_punctuation', False)
        if existing and 'subtitle_mode' not in draft.model_fields_set:
            value['subtitle_mode'] = existing.get('subtitle_mode', 'single')
        if existing and 'caption_appearance' not in draft.model_fields_set and existing.get('caption_appearance'):
            value['caption_appearance'] = existing['caption_appearance']
        value.update(revision=existing['revision'] + 1 if existing else 1, updated_at=s.now())
        data['drafts'] = [d for d in data['drafts'] if d['id'] != draft.id] + [value]
        return value

    return s.change(project_id, mutate)


_MAX_COPY_RETRIES = 64


def _copy_request_key(request):
    # Keep omission distinct from explicitly clearing an inherited option, even
    # when the Draft serializer omits its default (e.g. single-language captions).
    inherited = {'html_template', 'strip_caption_punctuation', 'subtitle_mode', 'caption_appearance'}
    omitted = sorted(inherited - request.draft.model_fields_set)
    submitted = request.model_dump(mode='json', exclude={'draft': {'revision', 'updated_at'}})
    return hashlib.sha256(json.dumps([submitted, omitted], sort_keys=True).encode()).hexdigest()


def duplicate_draft(project_id, request):
    """Fork the submitted editing snapshot without changing its saved parent or jobs."""
    s = _store()
    from backend.services.studio.models import Draft

    def mutate(data):
        parent = next((d for d in data['drafts'] if d['id'] == request.draft.id), None)
        if parent is None:
            raise FileNotFoundError('来源草稿不存在')
        if request.draft.revision > parent['revision']:
            raise ConflictError('来源版本无效，请重新加载后再试')
        value = request.draft.model_dump()
        if 'html_template' not in request.draft.model_fields_set:
            value['html_template'] = parent.get('html_template')
        if 'strip_caption_punctuation' not in request.draft.model_fields_set:
            value['strip_caption_punctuation'] = parent.get('strip_caption_punctuation', False)
        if 'subtitle_mode' not in request.draft.model_fields_set:
            value['subtitle_mode'] = parent.get('subtitle_mode', 'single')
        if 'caption_appearance' not in request.draft.model_fields_set and parent.get('caption_appearance'):
            value['caption_appearance'] = parent['caption_appearance']
        value.update(title=request.title, language=request.language, revision=1, updated_at=s.now(),
                     origin=parent.get('origin', 'manual'), parent_draft_id=parent['id'],
                     parent_revision=request.draft.revision)
        copy = Draft.model_validate(value)
        # Fingerprint the effective edit after inheritance. Autosave may fill in
        # defaults, while explicitly resetting an inherited option changes the copy.
        if request.copy_session:
            edit = copy.model_dump(mode='json', exclude={'id', 'updated_at', 'parent_revision'})
            snapshot = json.dumps([request.copy_session, edit], sort_keys=True).encode()
            effective_id = hashlib.sha256(snapshot).hexdigest()[:32]
            # Bind this request to its first result in the same locked write.
            # Another editor can change what the parent would supply on retry.
            retries = data.setdefault('copy_retries', {})
            req_key = _copy_request_key(request)
            copy.id = retries.setdefault(req_key, effective_id)
            if len(retries) > _MAX_COPY_RETRIES:
                excess = len(retries) - _MAX_COPY_RETRIES
                for stale_key in list(retries.keys())[:excess]:
                    if stale_key != req_key:
                        retries.pop(stale_key, None)
            existing = next((d for d in data['drafts'] if d['id'] == copy.id), None)
            if existing is not None:
                return existing
        else:
            copy.id = uuid.uuid4().hex
        result = copy.model_dump()
        data['drafts'].append(result)
        return result

    return s.change(project_id, mutate)


def open_legacy_editor(project_id, draft, source_key, *, reuse_existing):
    """Resume the linked edit atomically; explicit new drafts never replace that link."""
    s = _store()

    def mutate(data):
        links = data.get('legacy_editors', {})
        if reuse_existing:
            linked = next((d for d in data['drafts'] if d['id'] == links.get(source_key)), None)
            if linked is not None:
                return linked
        from backend.services.studio.template_choice import manual_draft_template
        result = draft.model_dump()
        result['html_template'] = manual_draft_template(data, aspect=draft.aspect)
        result.update(revision=1, updated_at=s.now())
        data['drafts'].append(result)
        if reuse_existing:
            data.setdefault('legacy_editors', {})[source_key] = result['id']
        return result

    return s.change(project_id, mutate)


def apply_caption_style_to_project(
    project_id,
    *,
    source_draft_id: str | None = None,
    caption_appearance=None,
    subtitle_mode: str | None = None,
    subtitles: bool | None = None,
    strip_caption_punctuation: bool | None = None,
    draft_ids: list[str] | None = None,
):
    """Apply caption appearance and/or subtitle toggles across matching drafts in one atomic save."""
    s = _store()
    from backend.services.studio.caption_appearance import CaptionAppearance

    target_ids = set(draft_ids) if draft_ids else None
    appearance_dump: dict | None = None
    has_appearance = caption_appearance is not None
    if has_appearance:
        model = (
            caption_appearance
            if isinstance(caption_appearance, CaptionAppearance)
            else CaptionAppearance.model_validate(caption_appearance)
        )
        appearance_dump = None if model.is_default() else model.model_dump()

    def mutate(data):
        updated_ids: list[str] = []
        updated_drafts: list[dict] = []
        now_ts = s.now()
        for draft in data.get('drafts', []):
            did = draft.get('id')
            if source_draft_id and did == source_draft_id:
                continue
            if target_ids is not None and did not in target_ids:
                continue
            changed = False
            if has_appearance:
                prev = draft.get('caption_appearance')
                if appearance_dump is None:
                    if prev is not None:
                        draft.pop('caption_appearance', None)
                        changed = True
                elif prev != appearance_dump:
                    draft['caption_appearance'] = dict(appearance_dump)
                    changed = True
            if subtitle_mode is not None:
                prev_mode = draft.get('subtitle_mode', 'single')
                if prev_mode != subtitle_mode:
                    if subtitle_mode == 'single':
                        draft.pop('subtitle_mode', None)
                    else:
                        draft['subtitle_mode'] = subtitle_mode
                    changed = True
            if subtitles is not None:
                desired_subtitles = bool(subtitles)
                pkg = draft.get('packaging')
                if isinstance(pkg, dict):
                    if bool(pkg.get('captions_enabled', True)) != desired_subtitles:
                        pkg['captions_enabled'] = desired_subtitles
                        changed = True
                if bool(draft.get('subtitles', True)) != desired_subtitles:
                    draft['subtitles'] = desired_subtitles
                    changed = True
            if strip_caption_punctuation is not None and bool(draft.get('strip_caption_punctuation', False)) != bool(strip_caption_punctuation):
                draft['strip_caption_punctuation'] = bool(strip_caption_punctuation)
                changed = True
            if changed:
                draft['revision'] = int(draft.get('revision', 1)) + 1
                draft['updated_at'] = now_ts
                updated_ids.append(did)
                updated_drafts.append(dict(draft))
        return {
            'updated_count': len(updated_ids),
            'updated_draft_ids': updated_ids,
            'drafts': updated_drafts,
        }

    return s.change(project_id, mutate)
