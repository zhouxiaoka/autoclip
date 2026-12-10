"""Atomic project-local JSON storage facade; composes domain modules from `store_parts/`."""
import logging
import os  # noqa: F401 - monkeypatched by recovery/durability tests
import threading
import uuid
from contextvars import ContextVar
from time import sleep  # noqa: F401 - monkeypatched by retry tests

from backend.core.failure_attribution import (  # noqa: F401
    ATTRIBUTION_FIELDS,
    FAILURE_FIELDS,
    IDENTITY_FIELDS,
    SNAPSHOT_FIELDS,
    build_attribution,
    export_attribution,
    has_snapshot,
    is_failed_terminal,
    project_attribution,
    write_attribution,
)
from backend.core.failure_codes import UserFacingError, sentence  # noqa: F401
from backend.core.file_lock import (  # noqa: F401
    LOCK_TIMEOUT_CODE,
    LOCK_TIMEOUT_MESSAGE,
    LockTimeout,
    ProcessLock,
)
from backend.core.launch_token import instance_id as _shell_instance_id
from backend.core.path_utils import get_projects_directory  # noqa: F401
from backend.services.studio.failure_identity import (  # noqa: F401
    IDENTITY_KEYS as ATTEMPT_IDENTITY_KEYS,
)
from backend.services.studio.failure_identity import (  # noqa: F401
    carry_screening,
)
from backend.services.studio.failure_identity import (  # noqa: F401
    frozen as attempt_identity,
)

# Shared process-level state kept on the facade so monkeypatches on `store.*`
# automatically propagate to every `store_parts/*` helper.
INSTANCE = _shell_instance_id() or uuid.uuid4().hex  # shell-assigned when launched by the desktop app
logger = logging.getLogger(__name__)
IO_FAILURE_MESSAGE = '无法保存项目状态，请检查磁盘空间和目录权限后重试；原素材与已有成片已保留'
# A worker owned by a previous process can never finish (RC156 Win QA #13). The project
# must end failed with a readable reason, retryable through the existing analyze path.
RESTART_MESSAGE = sentence('service_restarted')
RESTART_CODE = 'service_restarted'
# Content-free terminal patches, scoped to the exact project path. A worker
# must remain retryable even when persisting its failure is also denied.
_io_failures = {}
_read_failures = {}
_pending_links = {}
_worker: ContextVar = ContextVar('studio_metadata_worker', default=None)
_receipt_mutex = threading.Lock()
_active_project_ops = 0
_global_waiters = 0
_global_owner: int | None = None

from backend.services.studio.store_parts.ledger import (  # noqa: E402,F401
    REFS_NAME,
    LedgerPrepareError,
    _fsync_dir,
    _fsync_file,
    _instances_referenced,
    _ledger_content,
    _publish,
    _read_refs,
    _reference_index,
    _references_instance,
    _refs_path,
    _replace_state,
    _set_refs,
    _write_refs,
    commit_refs,
    index_protects,
    reference_index,
    rollback_refs,
)
from backend.services.studio.store_parts.locking import (  # noqa: E402,F401
    _MAX_PROJECT_LOCKS,
    _after_project_lock_release,
    _after_store_release,
    _barrier_cond,
    _defer_crash_recovery,
    _defer_terminals,
    _deferred_crash_recoveries,
    _deferred_terminals,
    _deliver_deferred_crash_recoveries,
    _deliver_deferred_terminals,
    _GlobalStoreLock,
    _lock_path,
    _post_deferred_terminals,
    _project_lock_path,
    _project_locks,
    _project_locks_guard,
    _ProjectProcessLock,
    _release_project_admission,
    _sanitize_project_id,
    _serialized,
    _thread_project_ops,
    lock,
    project_lock,
)
from backend.services.studio.store_parts.persistence import (  # noqa: E402,F401
    ConflictError,
    _apply_attribution,
    _attach_run_telemetry,
    _ensure_failure_identity,
    _paired,
    apply_caption_style_to_project,
    change,
    directory,
    duplicate_draft,
    now,
    open_legacy_editor,
    read,
    read_unlocked_snapshot,
    save_draft,
    write,
)
from backend.services.studio.store_parts.receipts import (  # noqa: E402,F401
    _append_receipt,
    _apply_finished_covers,
    _apply_io_failure,
    _apply_read_receipts,
    _apply_saved_render_links,
    _changed_active_ids,
    _drop_receipts,
    _observe_worker_write,
    _receipts,
    _reflect_render,
    _remember_io_failure,
    analysis_handoff_rejected,
    bind_render,
    claim_render,
    has_pending_receipts,
    mark_render_finished,
    mark_worker_error_reported,
    owned_read_error,
    raise_owned_read_error,
    read_error_needs_report,
    remember_render_link,
    remember_submission_rejection,
    variant_identity,
    worker_read_scope,
)
from backend.services.studio.store_parts.recovery import (  # noqa: E402,F401
    _record_restart_shutdown_kind,
    _recover_interrupted_run,
    _report_crash_recovery,
    _stale_analysis,
    interrupted_run,
    producer_alive,
    recover,
    settle_attempt,
    settle_generation,
)
