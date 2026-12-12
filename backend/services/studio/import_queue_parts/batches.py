"""Batch/item CRUD, source & subtitle commits, and queue control state transitions."""
from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def _iq():
    from backend.services.studio import import_queue as m
    return m


def public_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "batch_id": row["batch_id"],
        "name": row["name"],
        "status": row["status"],
        "issue": row["issue"] or "",
        "project_id": row["project_id"],
        "duration": row["duration"],
        "source_window": row["source_window"],
        "has_managed_source": bool(row.get("source_rel")),
        "has_subtitle": bool(row.get("subtitle_rel")),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def read_queue(*, include_terminal: bool = True) -> dict[str, Any]:
    iq = _iq()
    conn = iq.connect()
    try:
        control = dict(conn.execute("SELECT * FROM control WHERE singleton=1").fetchone())
        batches = [dict(row) for row in conn.execute("SELECT * FROM batches ORDER BY created_at,id").fetchall()]
        items = [dict(row) for row in conn.execute("SELECT * FROM items ORDER BY position,created_at").fetchall()]
    finally:
        conn.close()
    by_batch: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if not include_terminal and item["status"] in iq._TERMINAL:
            continue
        by_batch.setdefault(item["batch_id"], []).append(iq.public_item(item))
    public_batches = [
        {
            "id": batch["id"],
            "name": batch["name"],
            "options": json.loads(batch["options"]),
            "created_at": batch["created_at"],
            "items": by_batch.get(batch["id"], []),
        }
        for batch in batches
        if by_batch.get(batch["id"])
    ]
    return {
        "desired_state": control["desired_state"],
        "last_error": control["last_error"],
        "updated_at": control["updated_at"],
        "coordinator": "running" if iq._coordinator_alive() else "unavailable",
        "batches": public_batches,
        "counts": {
            status: sum(1 for item in items if item["status"] == status)
            for status in (
                "needs_source",
                "uploading",
                "ready",
                "importing",
                "processing",
                "completed",
                "partial",
                "failed",
                "blocked",
                "unknown",
                "cancelled",
            )
        },
    }


def create_batch(
    *,
    batch_key: str,
    name: str,
    options: dict[str, Any],
    features: dict[str, Any] | None = None,
    items: Iterable[dict[str, Any]],
    start_immediately: bool = False,
) -> dict[str, Any]:
    """Persist all item metadata before any source upload begins.

    Repeating the same ``batch_key`` with the same payload returns the existing
    batch. A changed payload is a conflict rather than an implicit append.
    """
    iq = _iq()
    if not isinstance(batch_key, str) or not batch_key or len(batch_key) > 128:
        raise iq.QueueInvalid("batch_key is invalid")
    if not name or len(name) > 200:
        raise iq.QueueInvalid("batch name is invalid")
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(items):
        item_id = raw.get("id")
        client_name = str(raw.get("name") or "").strip()
        extension = str(raw.get("extension") or "").lower()
        window = raw.get("source_window") or "review"
        duration = raw.get("duration")
        expected_size = raw.get("size")
        if not isinstance(item_id, str) or not iq._ITEM_ID_PATTERN.fullmatch(item_id):
            raise iq.QueueInvalid("item id is invalid")
        if not client_name or len(client_name) > 255 or extension not in iq._VIDEO_EXTENSIONS:
            raise iq.QueueInvalid("item file metadata is invalid")
        if window not in {"review", "first", "full"}:
            raise iq.QueueInvalid("item source window is invalid")
        if duration is not None and (not isinstance(duration, (int, float)) or duration < 0):
            raise iq.QueueInvalid("item duration is invalid")
        if expected_size is not None and (not isinstance(expected_size, int) or expected_size <= 0):
            raise iq.QueueInvalid("item size is invalid")
        rows.append(
            {
                "id": item_id,
                "position": index,
                "name": client_name,
                "extension": extension,
                "expected_size": expected_size,
                "duration": duration,
                "source_window": window,
            }
        )
    if not rows:
        raise iq.QueueInvalid("batch is empty")
    features = features if isinstance(features, dict) else {}
    payload_hash = hashlib.sha256(
        iq._json({"name": name, "options": options, "features": features, "items": rows}).encode()
    ).hexdigest()
    batch_id = uuid.uuid4().hex
    now = iq._now()
    with iq._transaction() as conn:
        existing = conn.execute(
            "SELECT id,payload_hash FROM batches WHERE batch_key=?", (batch_key,)
        ).fetchone()
        if existing:
            if existing["payload_hash"] != payload_hash:
                raise iq.QueueConflict("batch_key was already used with different data")
            batch_id = existing["id"]
        else:
            has_backlog = conn.execute(
                """
                SELECT 1 FROM items
                WHERE status NOT IN ('completed','partial','failed','cancelled')
                LIMIT 1
                """
            ).fetchone() is not None
            conn.execute(
                "INSERT INTO batches(id,batch_key,name,options,features,payload_hash,created_at) VALUES (?,?,?,?,?,?,?)",
                (batch_id, batch_key, name, iq._json(options), iq._json(features), payload_hash, now),
            )
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO items(
                        id,batch_id,position,name,extension,expected_size,duration,source_window,
                        status,created_at,updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        row["id"],
                        batch_id,
                        row["position"],
                        row["name"],
                        row["extension"],
                        row["expected_size"],
                        row["duration"],
                        row["source_window"],
                        "needs_source",
                        now,
                        now,
                    ),
                )
            if start_immediately and not has_backlog:
                from backend.services.studio import store

                conn.execute(
                    "UPDATE control SET desired_state='running',last_error='',last_instance=?,updated_at=? WHERE singleton=1",
                    (store.INSTANCE, now),
                )
    if start_immediately:
        iq.wake()
    return iq.get_batch(batch_id)


def get_batch(batch_id: str) -> dict[str, Any]:
    iq = _iq()
    conn = iq.connect()
    try:
        batch = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if batch is None:
            raise FileNotFoundError("queue batch not found")
        items = conn.execute(
            "SELECT * FROM items WHERE batch_id=? ORDER BY position,created_at", (batch_id,)
        ).fetchall()
    finally:
        conn.close()
    return {
        "id": batch["id"],
        "name": batch["name"],
        "options": json.loads(batch["options"]),
        "created_at": batch["created_at"],
        "items": [iq.public_item(dict(row)) for row in items],
    }


def get_item(item_id: str) -> dict[str, Any]:
    iq = _iq()
    conn = iq.connect()
    try:
        row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise FileNotFoundError("queue item not found")
    return dict(row)


def _batch_options(item: dict[str, Any]) -> dict[str, Any]:
    iq = _iq()
    conn = iq.connect()
    try:
        row = conn.execute("SELECT options FROM batches WHERE id=?", (item["batch_id"],)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise iq.QueueCorrupt("queue item lost its batch")
    return json.loads(row["options"])


def _batch_features(item: dict[str, Any]) -> dict[str, Any]:
    iq = _iq()
    conn = iq.connect()
    try:
        row = conn.execute("SELECT features FROM batches WHERE id=?", (item["batch_id"],)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise iq.QueueCorrupt("queue item lost its batch")
    value = json.loads(row["features"])
    return value if isinstance(value, dict) else {}


def commit_source(
    item_id: str,
    temporary_video: Path,
    extension: str,
    size: int,
    sha256: str,
    subtitle_bytes: bytes | None = None,
    *,
    expected_batch_id: str | None = None,
) -> dict[str, Any]:
    iq = _iq()
    if size <= 0 or not temporary_video.is_file():
        raise iq.QueueInvalid("uploaded video is empty")
    item = iq.get_item(item_id)
    if item["status"] not in iq._UPLOADABLE:
        raise iq.QueueConflict("queue item is no longer uploadable")
    expected_batch_id = expected_batch_id or item["batch_id"]
    if item["batch_id"] != expected_batch_id:
        raise iq.QueueConflict("queue item belongs to a different batch")
    directory = iq.item_directory(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"source-{sha256[:16]}{extension}"
    subtitle_digest = hashlib.sha256(subtitle_bytes).hexdigest()[:16] if subtitle_bytes else ""
    subtitle_target = directory / f"subtitle-{subtitle_digest}.srt"
    subtitle_temp: Path | None = None
    old_source = old_subtitle = None
    created_target = created_subtitle = False
    try:
        if subtitle_bytes is not None:
            if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
                raise iq.QueueInvalid("subtitle is empty or too large")
            subtitle_temp = directory / f".subtitle-{uuid.uuid4().hex}.part"
            subtitle_temp.write_bytes(subtitle_bytes)
            with subtitle_temp.open("rb+") as handle:
                iq.os.fsync(handle.fileno())
        if target.exists():
            temporary_video.unlink(missing_ok=True)
        else:
            iq.os.replace(temporary_video, target)
            created_target = True
        if subtitle_temp is not None:
            if subtitle_target.exists():
                subtitle_temp.unlink(missing_ok=True)
            else:
                iq.os.replace(subtitle_temp, subtitle_target)
                created_subtitle = True
        try:
            now = iq._now()
            with iq._transaction() as conn:
                current = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if (
                    current is None
                    or current["batch_id"] != expected_batch_id
                    or current["status"] not in iq._UPLOADABLE
                ):
                    raise iq.QueueConflict("queue item changed during upload")
                old_source, old_subtitle = current["source_rel"], current["subtitle_rel"]
                updated = conn.execute(
                    """
                    UPDATE items SET status='ready',issue='',source_rel=?,subtitle_rel=?,
                        source_size=?,source_sha256=?,retry_requested=CASE
                            WHEN project_id IS NULL THEN retry_requested ELSE 1 END,
                        updated_at=?
                    WHERE id=? AND batch_id=? AND status IN ('needs_source','blocked','failed')
                    """,
                    (
                        target.name,
                        subtitle_target.name if subtitle_temp is not None else None,
                        size,
                        sha256,
                        now,
                        item_id,
                        expected_batch_id,
                    ),
                ).rowcount
                if updated != 1:
                    raise iq.QueueConflict("queue item changed during upload")
        except BaseException:
            if created_target:
                target.unlink(missing_ok=True)
            if created_subtitle:
                subtitle_target.unlink(missing_ok=True)
            raise
    except BaseException:
        temporary_video.unlink(missing_ok=True)
        if subtitle_temp is not None:
            subtitle_temp.unlink(missing_ok=True)
        raise
    if old_source and old_source != target.name:
        (directory / old_source).unlink(missing_ok=True)
    if old_subtitle and old_subtitle != subtitle_target.name:
        (directory / old_subtitle).unlink(missing_ok=True)
    iq.wake()
    return iq.get_item(item_id)


def commit_subtitle(
    item_id: str,
    subtitle_bytes: bytes,
    *,
    expected_batch_id: str | None = None,
) -> dict[str, Any]:
    iq = _iq()
    item = iq.get_item(item_id)
    expected_batch_id = expected_batch_id or item["batch_id"]
    if item["batch_id"] != expected_batch_id:
        raise iq.QueueConflict("queue item belongs to a different batch")
    if item["status"] not in iq._EDITABLE:
        raise iq.QueueConflict("queue item is not editable")
    if not item.get("source_rel"):
        raise iq.QueueConflict("upload the video before its subtitle")
    if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
        raise iq.QueueInvalid("subtitle is empty or too large")
    directory = iq.item_directory(item_id)
    digest = hashlib.sha256(subtitle_bytes).hexdigest()[:16]
    temp = directory / f".subtitle-{uuid.uuid4().hex}.part"
    target = directory / f"subtitle-{digest}.srt"
    created = False
    old_subtitle = None
    try:
        temp.write_bytes(subtitle_bytes)
        with temp.open("rb+") as handle:
            iq.os.fsync(handle.fileno())
        if target.exists():
            temp.unlink(missing_ok=True)
        else:
            iq.os.replace(temp, target)
            created = True
        try:
            with iq._transaction() as conn:
                current = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if (
                    current is None
                    or current["batch_id"] != expected_batch_id
                    or current["status"] not in iq._EDITABLE
                    or not current["source_rel"]
                ):
                    raise iq.QueueConflict("queue item changed during subtitle upload")
                old_subtitle = current["subtitle_rel"]
                updated = conn.execute(
                    """
                    UPDATE items SET subtitle_rel=?,issue='',retry_requested=CASE
                        WHEN project_id IS NULL THEN retry_requested ELSE 1 END,
                        updated_at=? WHERE id=? AND batch_id=?
                            AND status IN ('needs_source','uploading','ready','blocked','failed')
                    """,
                    (target.name, iq._now(), item_id, expected_batch_id),
                ).rowcount
                if updated != 1:
                    raise iq.QueueConflict("queue item changed during subtitle upload")
        except BaseException:
            if created:
                target.unlink(missing_ok=True)
            raise
    finally:
        temp.unlink(missing_ok=True)
    if old_subtitle and old_subtitle != target.name:
        (directory / old_subtitle).unlink(missing_ok=True)
    iq.wake()
    return iq.get_item(item_id)


def patch_item(item_id: str, *, source_window: str | None = None, name: str | None = None) -> dict[str, Any]:
    iq = _iq()
    item = iq.get_item(item_id)
    if item["status"] not in iq._EDITABLE:
        raise iq.QueueConflict("queue item is not editable")
    updates: list[str] = []
    values: list[Any] = []
    if source_window is not None:
        if source_window not in {"review", "first", "full"}:
            raise iq.QueueInvalid("invalid source window")
        updates.append("source_window=?")
        values.append(source_window)
    if name is not None:
        safe_name = name.strip()
        if not safe_name or len(safe_name) > 255:
            raise iq.QueueInvalid("invalid item name")
        updates.append("name=?")
        values.append(safe_name)
    if not updates:
        return item
    updates.append("updated_at=?")
    values.append(iq._now())
    values.append(item_id)
    with iq._transaction() as conn:
        updated = conn.execute(
            f"UPDATE items SET {','.join(updates)} "
            "WHERE id=? AND status IN ('needs_source','uploading','ready','blocked','failed')",
            values,
        ).rowcount
        if updated != 1:
            raise iq.QueueConflict("queue item changed during the edit")
    iq.wake()
    return iq.get_item(item_id)


def ensure_coordinator() -> None:
    """Restore the queue worker before any API path requests dispatch."""
    iq = _iq()
    if iq._coordinator_alive():
        return
    try:
        # Runtime recovery must not unlink an upload that an API request is
        # currently writing. Full temporary-file cleanup stays at process startup.
        iq.reconcile_startup(cleanup_uploads=False)
        iq.start_background()
    except iq.QueueError:
        raise
    except Exception as error:
        raise iq.QueueUnavailable("批量队列调度器无法启动；队列文件已保留") from error
    if not iq._coordinator_alive():
        raise iq.QueueUnavailable("批量队列调度器无法启动；队列文件已保留")


def control(action: str, reason: str = "", *, ensure_worker: bool = False) -> dict[str, Any]:
    iq = _iq()
    if action not in {"start", "pause", "recover"}:
        raise iq.QueueInvalid("invalid queue action")
    if action == "recover":
        iq.ensure_coordinator()
        return iq.read_queue()
    if action == "start" and ensure_worker:
        iq.ensure_coordinator()
    desired = "running" if action == "start" else "paused"
    from backend.services.studio import store

    with iq._transaction() as conn:
        conn.execute(
            "UPDATE control SET desired_state=?,last_error=?,last_instance=?,updated_at=? WHERE singleton=1",
            (desired, reason[:500], store.INSTANCE if desired == "running" else None, iq._now()),
        )
    if desired == "running":
        iq.wake()
    return iq.read_queue()


def _set_paused(reason: str) -> None:
    iq = _iq()
    with iq._transaction() as conn:
        conn.execute(
            "UPDATE control SET desired_state='paused',last_error=?,updated_at=? WHERE singleton=1",
            (reason[:500], iq._now()),
        )


def _mark_item_and_pause(item_id: str, status: str, issue: str, reason: str) -> None:
    """Commit an item attention state and the queue pause as one transition."""
    iq = _iq()
    with iq._transaction() as conn:
        conn.execute(
            """
            UPDATE items SET status=?,issue=?,claim_instance=NULL,updated_at=?
            WHERE id=?
            """,
            (status, issue[:1000], iq._now(), item_id),
        )
        conn.execute(
            "UPDATE control SET desired_state='paused',last_error=?,updated_at=? WHERE singleton=1",
            (reason[:500], iq._now()),
        )


def _update_item(item_id: str, **changes: Any) -> None:
    iq = _iq()
    allowed = {
        "status",
        "issue",
        "project_id",
        "claim_instance",
        "recoveries",
        "retry_requested",
    }
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"unsupported queue item fields: {sorted(unknown)}")
    if not changes:
        return
    changes["updated_at"] = iq._now()
    assignments = ",".join(f"{key}=?" for key in changes)
    values = [*changes.values(), item_id]
    with iq._transaction() as conn:
        conn.execute(f"UPDATE items SET {assignments} WHERE id=?", values)


def retry_item(item_id: str) -> dict[str, Any]:
    iq = _iq()
    with iq._transaction() as conn:
        updated = conn.execute(
            """
            UPDATE items SET status='ready',issue='',claim_instance=NULL,retry_requested=1,updated_at=?
            WHERE id=? AND status IN ('failed','partial','blocked')
            """,
            (iq._now(), item_id),
        ).rowcount
        if updated != 1:
            row = conn.execute("SELECT status FROM items WHERE id=?", (item_id,)).fetchone()
            if row is None:
                raise FileNotFoundError("queue item not found")
            raise iq.QueueConflict("only a stopped item can be retried")
    iq.wake()
    return iq.get_item(item_id)


def delete_item(item_id: str) -> None:
    iq = _iq()
    with iq._transaction() as conn:
        row = conn.execute("SELECT status FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise FileNotFoundError("queue item not found")
        if row["status"] in {"importing", "processing"}:
            raise iq.QueueConflict("active queue item cannot be removed")
        deleted = conn.execute(
            "DELETE FROM items WHERE id=? AND status NOT IN ('importing','processing')",
            (item_id,),
        ).rowcount
        if deleted != 1:
            raise iq.QueueConflict("queue item changed before removal")
    directory = iq.item_directory(item_id)
    if directory.is_dir():
        iq.shutil.rmtree(directory, ignore_errors=False)


def clear_terminal() -> int:
    iq = _iq()
    with iq._transaction() as conn:
        rows = conn.execute(
            "SELECT id FROM items WHERE status IN ('completed','partial','failed','cancelled')"
        ).fetchall()
        ids = [row["id"] for row in rows]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        deleted = conn.execute(
            f"DELETE FROM items WHERE id IN ({placeholders}) "
            "AND status IN ('completed','partial','failed','cancelled')",
            ids,
        ).rowcount
        if deleted != len(ids):
            raise iq.QueueConflict("queue item changed while clearing finished history")
    for item_id in ids:
        directory = iq.item_directory(item_id)
        if directory.is_dir():
            iq.shutil.rmtree(directory, ignore_errors=True)
    return len(ids)
