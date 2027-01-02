import type { UnifiedPublishRecord } from './publishRecordsApi'

// Mirrors backend/services/publish_records.py::_TERMINAL_SYNC_STATUSES so the calendar's
// automatic sync gate agrees with the backend selector on which records are still running.
export const TERMINAL_PUBLISH_STATUSES = [
  'completed',
  'partial',
  'failed',
  'interrupted',
  'cancelled',
  'not_found',
] as const

/**
 * Whether a record still needs a remote status refresh.
 * - `scheduled`: only once its scheduled time has passed.
 * - Any other non-terminal status (e.g. `submitted`, `pending`, `processing`, or a provider
 *   specific in-progress name) stays eligible until it reaches a terminal status.
 */
export function recordNeedsSync(
  rec: Pick<UnifiedPublishRecord, 'status' | 'scheduled_at'>,
  nowMs: number = Date.now(),
): boolean {
  const status = String(rec.status || '').trim().toLowerCase()
  if (status === 'scheduled') {
    if (!rec.scheduled_at) return false
    const ms = Date.parse(rec.scheduled_at)
    return !Number.isNaN(ms) && ms <= nowMs
  }
  return status !== '' && !(TERMINAL_PUBLISH_STATUSES as readonly string[]).includes(status)
}
