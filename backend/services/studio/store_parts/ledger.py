"""Atomic file publication and instance reference ledger for Studio store."""
import json
import logging
import uuid

logger = logging.getLogger('backend.services.studio.store')
REFS_NAME = 'instance_refs.json'


def _store():
    from backend.services.studio import store

    return store


_WIN_LOCK_ERRORS = (5, 32, 33)
_WIN_LOCK_DELAYS = (.05, .2, .5, 1.0)


def _is_win_transient_lock(error: OSError) -> bool:
    return isinstance(error, PermissionError) or getattr(error, 'winerror', None) in _WIN_LOCK_ERRORS


def _replace_state(temporary, destination):
    # Windows readers (including external observers/virus scanners) can briefly
    # deny atomic replacement. Retry the same complete snapshot, never mutate twice.
    s = _store()
    for attempt in range(len(_WIN_LOCK_DELAYS) + 1):
        try:
            s.os.replace(temporary, destination)
            return
        except OSError as error:
            if not _is_win_transient_lock(error) or attempt == len(_WIN_LOCK_DELAYS):
                raise
            s.sleep(_WIN_LOCK_DELAYS[attempt])


def _instances_referenced(data):
    """Dead instances whose shutdown record this project's unrecovered state still needs."""
    out = set()
    analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
    if analysis.get('status') == 'running' and analysis.get('instance'):
        out.add(analysis['instance'])
    for job in data.get('jobs') or []:
        if isinstance(job, dict) and job.get('status') in ('queued', 'running') and job.get('instance'):
            out.add(job['instance'])
    for variant in data.get('output_variants') or []:
        if not isinstance(variant, dict):
            continue
        if variant.get('status') == 'preparing' and variant.get('instance'):
            out.add(variant['instance'])
        if variant.get('status') == 'queued' and variant.get('render_dispatch_instance'):
            out.add(variant['render_dispatch_instance'])
    return out


def _references_instance(data, instance):
    return instance in _instances_referenced(data)


def _refs_path(project_id):
    return _store().directory(project_id) / 'metadata' / REFS_NAME


def _fsync_file(path):
    """the bytes of a file we are about to publish are on disk. Windows fsync
    (_commit) needs a writable descriptor, so open it read-write."""
    s = _store()
    os_mod = s.os
    for attempt in range(len(_WIN_LOCK_DELAYS) + 1):
        try:
            fd = os_mod.open(path, os_mod.O_RDWR | getattr(os_mod, 'O_BINARY', 0))
            try:
                os_mod.fsync(fd)
            finally:
                os_mod.close(fd)
            return
        except OSError as error:
            if not _is_win_transient_lock(error) or attempt == len(_WIN_LOCK_DELAYS):
                raise
            s.sleep(_WIN_LOCK_DELAYS[attempt])


def _fsync_dir(directory):
    """/ a rename inside ``directory`` survives power loss (POSIX; Windows has no
    directory fsync). Returns False when durability is unknown; callers must not shrink protection."""
    os_mod = _store().os
    if os_mod.name == 'nt':
        return True
    try:
        fd = os_mod.open(directory, os_mod.O_RDONLY)
    except OSError:
        return False
    try:
        os_mod.fsync(fd)
        return True
    except OSError:
        return False
    finally:
        os_mod.close(fd)


def _publish(path, text, encoding):
    """Write ``text`` to a temporary sibling, fsync it, atomically replace ``path``, fsync the dir."""
    s = _store()
    tmp = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(text, encoding=encoding)
        s._fsync_file(tmp)
        s._replace_state(tmp, path)
        if not s._fsync_dir(path.parent):
            logger.warning('Ledger directory durability unknown')
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _ledger_content(path):
    try:
        return _read_refs(path)
    except (OSError, ValueError):
        return None


def _set_refs(path, refs):
    """Make the ledger hold exactly ``refs``. Skips only when the ledger on disk ALREADY holds them
    (compare the ledger's real content, never 'references unchanged'). Never deletes it."""
    refs = set(refs)
    if _ledger_content(path) == refs:
        return True
    try:
        _store()._publish(path, json.dumps(sorted(refs)), 'ascii')
        return True
    except OSError:
        logger.warning('Could not update the instance reference ledger')
        return False


def _write_refs(state_path, data, previous):
    """/ the project -> instance reference ledger next to studio.json, written as a
    two-step commit around the studio.json replace:

    1. before: ledger := old ledger ∪ refs(previous) ∪ refs(new) - every reference either version of
       studio.json can hold is protected while the replace is in flight;
    2. after: ``commit_refs`` shrinks it to refs(new) once studio.json is durable; on failure
       ``rollback_refs`` sets it back to what the surviving studio.json needs.

    Returns the context ``commit_refs`` / ``rollback_refs`` take."""
    path = state_path.with_name(REFS_NAME)
    old = _ledger_content(path) or set()
    before = _instances_referenced(previous) if isinstance(previous, dict) else set()
    after = _instances_referenced(data)
    if not _set_refs(path, old | before | after):
        # prepare failed -> studio.json must not be committed (it could reference an
        # instance the ledger does not protect).
        raise LedgerPrepareError('instance reference ledger prepare failed')
    return path, old | before, after


class LedgerPrepareError(OSError):
    """the reference ledger could not be widened before a studio.json replace."""


def commit_refs(context):
    path, _surviving, after = context
    _set_refs(path, after)


def rollback_refs(context):
    path, surviving, _after = context
    _set_refs(path, surviving)


def _read_refs(path):
    value = json.loads(path.read_text(encoding='ascii'))
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError('invalid ledger')
    return set(value)


def reference_index():
    """See ``_reference_index``. the scan holds ``store.lock`` (every writer holds it too)."""
    s = _store()
    with s.lock:
        return s._reference_index()


def _reference_index():
    """/#198: ONE scan of every project -> the set of dead instances still referenced.

    A project contributes the references in its studio.json AND in its ledger (``instance_refs.json``).
    A project whose studio.json and ledger both cannot be read cannot be recovered either, so it
    protects nothing: a long-broken file never pins records, and pruning stays bounded at ``_KEEP``."""
    referenced = set()
    for path in _store().get_projects_directory().glob('*/metadata/studio.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                referenced |= _instances_referenced(data)
        except (OSError, ValueError):
            pass
        try:
            referenced |= _read_refs(path.with_name(REFS_NAME))
        except (OSError, ValueError):
            pass
    return frozenset(referenced)


def index_protects(index, instance):
    """True when ``instance`` (or its ``.hb`` / ``.fault`` sidecar name) is still referenced."""
    if not instance:
        return False
    name = str(instance)
    if name in index:
        return True
    # B7: protect heartbeat / fault sidecars of a referenced marker before recovery reads them.
    for suffix in ('.hb', '.fault'):
        if name.endswith(suffix) and name[: -len(suffix)] in index:
            return True
    return False
