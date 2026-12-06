# Persistent desktop batch import queue

The desktop app keeps local multi-file imports in a durable, single-lane queue. This replaces the
old window-only queue, whose pending `File` objects disappeared when the WebView restarted.

## Storage

- Metadata: `<data dir>/studio-import-queue.sqlite3`
- Managed media: `<data dir>/studio-import-queue/<item-id>/`
- Project data and the main AutoClip database are not migrated.

A batch manifest is committed before source upload starts. Each video is written to a temporary
file, flushed, hashed, and atomically renamed to a content-addressed name in its item directory.
Ownership is checked again in the same SQLite write transaction, so a concurrent upload or worker
claim cannot publish bytes that do not match the accepted ledger row. Once that succeeds, moving,
renaming, or deleting the originally selected file does not affect the queue. If an upload did not
finish, the item remains `needs_source` and the UI can bind a replacement file. Uploads require the
expected source size plus 2 GB of free disk space and leave at least 2 GB after writing.

## Scheduling

The desktop backend has one queue coordinator. It selects the earliest staged item across all
batches, creates its project with a deterministic project id, and waits for the complete Studio
generation to reach `completed`, `partial`, or `failed` before selecting the next item.

- A definite item failure is recorded and the next ready item continues.
- An unknown submission or a global readiness failure pauses the queue.
- Pause stops new items from starting but does not interrupt the active video.
- Unknown results are never replayed automatically.
- A new batch only starts an otherwise empty/idle queue. It never resumes a different paused
  backlog; the operator must use **Continue queue** explicitly.

The coordinator stores its instance id on the claimed item. Before project recovery releases the
shutdown marker, startup reconciliation reads it:

- unexpected crash: continue a queue the user had started;
- intentional quit, update, or unknown shutdown: keep the queue paused and require Continue;
- already-created projects are re-bound by deterministic id rather than imported again.

Batch-owned projects are excluded from the general bounded auto-resume path so two coordinators
cannot run them concurrently.

## Retention

Completed, partial, failed, and cancelled records remain until the user chooses **Clear finished**.
Clearing removes queue metadata and any files still owned by the queue. It does not delete the
project, drafts, source copied into the project, or rendered outputs.

## API

The feature is desktop-only and advertised by `GET /api/v1/studio/readiness` as
`persistent_batch_import: true`.

- `GET /api/v1/studio/import-queue`
- `POST /api/v1/studio/import-queue/batches`
- `PUT /api/v1/studio/import-queue/items/{id}/source`
- `PUT /api/v1/studio/import-queue/items/{id}/subtitle`
- `PATCH /api/v1/studio/import-queue/items/{id}`
- `POST /api/v1/studio/import-queue/control`
- `POST /api/v1/studio/import-queue/items/{id}/retry`
- `DELETE /api/v1/studio/import-queue/items/{id}`
- `DELETE /api/v1/studio/import-queue/terminal`

Web/Docker mode keeps the previous per-window behavior because its data directory can be shared by
multiple users and has no desktop-local queue identity.
