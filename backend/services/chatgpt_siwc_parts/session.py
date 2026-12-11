"""SIWC session status, single-flight token refresh, disconnect/revocation, and model listing."""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode

import requests

from backend.core.failure_logging import failure_logger

logger = failure_logger("backend.services.chatgpt_siwc")


def _siwc():
    from backend.services import chatgpt_siwc

    return chatgpt_siwc


def get_status(connection_id: str = "chatgpt_subscription") -> dict[str, Any]:
    """Return non-secret connection status for UI and settings hydration."""
    s = _siwc()
    if not s.keychain_available():
        return {
            "supported": False,
            "connected": False,
            "status": "unsupported",
            "account_label": "",
            "needs_reauth": False,
        }
    try:
        record = s._read_record(connection_id)
    except s.SIWCError:
        return {
            "supported": False,
            "connected": False,
            "status": "keychain_unavailable",
            "account_label": "",
            "needs_reauth": False,
        }
    if not record or record.get("status") not in ("connected", "needs_reauth"):
        return {
            "supported": True,
            "connected": False,
            "status": "disconnected",
            "account_label": "",
            "needs_reauth": False,
        }
    needs_reauth = record.get("status") == "needs_reauth" or not record.get("access_token")
    return {
        "supported": True,
        "connected": not needs_reauth,
        "status": "needs_reauth" if needs_reauth else "connected",
        "account_label": str(record.get("account_label") or "ChatGPT"),
        "needs_reauth": needs_reauth,
        "saved_at": record.get("saved_at"),
    }


def _mark_needs_reauth(connection_id: str, record: dict[str, Any]) -> None:
    s = _siwc()
    updated = {
        "version": 1,
        "issuer": record.get("issuer") or s.DEFAULT_ISSUER,
        "client_id": record.get("client_id") or "",
        "subject": record.get("subject") or "",
        "account_label": record.get("account_label") or "ChatGPT",
        "status": "needs_reauth",
        "access_token": "",
        "refresh_token": "",
        "expires_at": 0,
    }
    try:
        s._write_record(connection_id, updated)
    except s.SIWCError:
        pass


def ensure_access_token(
    connection_id: str = "chatgpt_subscription",
    *,
    force_refresh: bool = False,
) -> str:
    """Return a valid bearer token, performing single-flight crash-safe refresh when needed."""
    s = _siwc()
    cfg = s.get_config()
    with s._conn_lock(connection_id):
        record = s._read_record(connection_id)
        if not record or record.get("status") not in ("connected", "needs_reauth"):
            raise s.SIWCError(
                "subscription_reconnect",
                "ChatGPT subscription is not connected. Please sign in from Settings.",
            )

        # Resume pending_refresh identity verification if the process crashed after rotating tokens.
        pending_refresh = record.get("pending_refresh")
        if isinstance(pending_refresh, dict):
            id_token = pending_refresh.get("id_token")
            if isinstance(id_token, str) and id_token:
                identity = s.verify_id_token(id_token, record["client_id"], cfg=cfg)
                if record.get("subject") and identity["subject"] != record["subject"]:
                    raise s.SIWCError("account_mismatch", "Refreshed ChatGPT identity did not match the connected account.")
                record["account_label"] = identity["account_label"]
            record.update(
                access_token=pending_refresh["access_token"],
                refresh_token=pending_refresh["refresh_token"],
                expires_at=pending_refresh["expires_at"],
                scopes=pending_refresh.get("scopes") or record.get("scopes") or [],
                status="connected",
            )
            record.pop("pending_refresh", None)
            s._write_record(connection_id, record)

        access_token = str(record.get("access_token") or "")
        expires_at = float(record.get("expires_at") or 0)
        if not force_refresh and record.get("status") == "connected" and access_token and expires_at > time.time() + s.TOKEN_EXPIRY_SKEW_SEC:
            return access_token

        refresh_token = str(record.get("refresh_token") or "")
        client_id = str(record.get("client_id") or "")
        if not refresh_token or not client_id:
            _mark_needs_reauth(connection_id, record)
            raise s.SIWCError(
                "subscription_reconnect",
                "Your ChatGPT session has expired. Please sign in again.",
            )

        doc = s.discover(cfg)
        try:
            body = s._token_exchange(
                doc["token_endpoint"],
                {
                    "grant_type": "refresh_token",
                    "client_id": client_id,
                    "refresh_token": refresh_token,
                    "resource": cfg.resource,
                },
            )
        except s.SIWCError as exc:
            if exc.code in ("subscription_reconnect", "access_denied"):
                _mark_needs_reauth(connection_id, record)
            raise

        tokens = s._parse_token_fields(body, previous_refresh=refresh_token)
        id_token = body.get("id_token")
        # Persist rotated tokens BEFORE id_token JWKS verification so a transient outage or crash
        # never loses a one-time refresh token.
        record["pending_refresh"] = {
            **tokens,
            **({"id_token": id_token} if isinstance(id_token, str) and id_token else {}),
        }
        s._write_record(connection_id, record)

        if isinstance(id_token, str) and id_token:
            try:
                identity = s.verify_id_token(id_token, client_id, cfg=cfg)
            except s.SIWCError as exc:
                if exc.retryable or exc.code in ("identity_verification_unavailable", "discovery_failed"):
                    logger.warning(
                        "SIWC JWKS verification temporarily unavailable during token refresh (%s); using freshly issued access token",
                        exc.code,
                    )
                    identity = None
                else:
                    raise
            if identity is not None:
                if record.get("subject") and identity["subject"] != record["subject"]:
                    record.pop("pending_refresh", None)
                    _mark_needs_reauth(connection_id, record)
                    raise s.SIWCError("account_mismatch", "Refreshed ChatGPT identity did not match the connected account.")
                record["account_label"] = identity["account_label"]

        record.update(**tokens, status="connected")
        record.pop("pending_refresh", None)
        s._write_record(connection_id, record)
        return record["access_token"]


def disconnect(connection_id: str = "chatgpt_subscription") -> dict[str, Any]:
    """Delete local keychain credentials and best-effort revoke the refresh token remotely."""
    s = _siwc()
    with s._conn_lock(connection_id):
        record = None
        try:
            record = s._read_record(connection_id)
        except s.SIWCError:
            record = None
        s._delete_record(connection_id)

    # Best-effort remote revocation never blocks local sign-out.
    if record and record.get("refresh_token") and record.get("client_id"):
        try:
            cfg = s.get_config()
            doc = s.discover(cfg)
            revocation_url = doc.get("revocation_endpoint")
            if isinstance(revocation_url, str) and revocation_url:
                s._http_request(
                    "POST",
                    revocation_url,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    data=urlencode(
                        {
                            "token": record["refresh_token"],
                            "token_type_hint": "refresh_token",
                            "client_id": record["client_id"],
                        }
                    ),
                    timeout=6.0,
                )
        except Exception:  # noqa: BLE001
            pass

    return {"disconnected": True}


def list_models(connection_id: str = "chatgpt_subscription") -> list[dict[str, str]]:
    """Fetch eligible ChatGPT plan models from GET /v1/models (filtered by visibility == 'list')."""
    s = _siwc()
    cfg = s.get_config()

    def fetch(token: str) -> requests.Response:
        return s._http_request(
            "GET",
            f"{cfg.api_base}/models",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=15.0,
        )

    token = s.ensure_access_token(connection_id)
    try:
        resp = fetch(token)
    except Exception:  # noqa: BLE001
        raise s.SIWCError("network_error", "Unable to reach ChatGPT models endpoint.", retryable=True) from None

    if resp.status_code == 401:
        token = s.ensure_access_token(connection_id, force_refresh=True)
        try:
            resp = fetch(token)
        except Exception:  # noqa: BLE001
            raise s.SIWCError("network_error", "Unable to reach ChatGPT models endpoint.", retryable=True) from None

    if resp.status_code == 401:
        raise s.SIWCError("subscription_reconnect", "ChatGPT authorization expired. Please sign in again.")
    if resp.status_code == 429:
        raise s.SIWCError("subscription_quota", "ChatGPT plan rate limit reached. Please retry later.", retryable=True, http_status=429)
    if resp.status_code != 200:
        raise s.SIWCError(
            "invalid_model_catalog",
            f"Unable to fetch ChatGPT models (HTTP {resp.status_code}).",
            retryable=resp.status_code >= 500,
            http_status=resp.status_code,
        )

    try:
        body = resp.json()
    except ValueError:
        raise s.SIWCError("invalid_model_catalog", "ChatGPT returned an unreadable model catalog.", retryable=True) from None

    if not isinstance(body, dict):
        raise s.SIWCError("invalid_model_catalog", "ChatGPT returned an unexpected model catalog.", retryable=True)

    raw_items = body.get("models")
    if isinstance(raw_items, list):
        models: list[dict[str, str]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            if item.get("visibility") != "list":
                continue
            slug = str(item.get("slug") or "").strip()
            display = str(item.get("display_name") or slug).strip()
            if slug and len(slug) <= 200:
                models.append({"id": slug, "display_name": display[:200]})
        return models

    # Fallback if endpoint returns standard OpenAI { data: [{ id }] } shape.
    raw_data = body.get("data")
    if isinstance(raw_data, list):
        models = []
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if mid and len(mid) <= 200:
                models.append({"id": mid, "display_name": str(item.get("display_name") or mid)[:200]})
        return models

    raise s.SIWCError("invalid_model_catalog", "ChatGPT returned an unexpected model catalog.", retryable=True)
