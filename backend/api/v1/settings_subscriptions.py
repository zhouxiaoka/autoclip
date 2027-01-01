"""Sign in with ChatGPT (SIWC) desktop subscription OAuth endpoints (mounted under /settings)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

def register_routes(router: APIRouter) -> None:
    router.get("/subscriptions/chatgpt/status")(get_chatgpt_subscription_status)
    router.post("/subscriptions/chatgpt/start")(start_chatgpt_subscription_sign_in)
    router.get("/subscriptions/chatgpt/status/{attempt_id}")(poll_chatgpt_subscription_sign_in)
    router.post("/subscriptions/chatgpt/cancel/{attempt_id}")(cancel_chatgpt_subscription_sign_in)
    router.post("/subscriptions/chatgpt/disconnect")(disconnect_chatgpt_subscription)


class SubscriptionStartRequest(BaseModel):
    connection_id: str = Field(default="chatgpt_subscription", min_length=1, max_length=100)
    surface: Optional[str] = Field(default=None, max_length=32)


class SubscriptionDisconnectRequest(BaseModel):
    connection_id: str = Field(default="chatgpt_subscription", min_length=1, max_length=100)


def _emit_subscription_auth_event(outcome: str, error_code: str = "") -> None:
    """Emit privacy-safe subscription auth telemetry (no email, sub, or token)."""
    try:
        from backend.services.studio.qa.telemetry import emit
        props: dict[str, Any] = {
            "provider": "chatgpt_subscription",
            "outcome": outcome,
        }
        if outcome == "error" and error_code:
            props["error_code"] = error_code[:64]
        emit("subscription_auth_finished", props)
    except Exception:  # noqa: BLE001
        pass


def get_chatgpt_subscription_status(connection_id: str = "chatgpt_subscription"):
    from backend.services import chatgpt_siwc
    return chatgpt_siwc.get_status(connection_id)


def start_chatgpt_subscription_sign_in(body: Optional[SubscriptionStartRequest] = None):
    from backend.services import chatgpt_siwc
    from backend.services.studio.features import flag_enabled, resolve_features
    if not flag_enabled(resolve_features(), "chatgpt_subscription_v1"):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "disabled",
                "message": "ChatGPT subscription sign-in is temporarily unavailable.",
            },
        )
    conn_id = (body.connection_id if body else "chatgpt_subscription").strip() or "chatgpt_subscription"
    raw_surface = (body.surface if body and isinstance(body.surface, str) else "").strip().lower()
    surface = raw_surface if raw_surface in ("home_setup", "settings") else "settings"
    try:
        return chatgpt_siwc.begin_sign_in(conn_id, surface=surface)
    except chatgpt_siwc.SIWCError as exc:
        _emit_subscription_auth_event("error", exc.code)
        status = 503 if exc.code in ("keychain_unavailable", "callback_port_unavailable", "discovery_failed") else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message}) from None


def poll_chatgpt_subscription_sign_in(attempt_id: str):
    from backend.services import chatgpt_siwc
    result = chatgpt_siwc.poll_sign_in(attempt_id)
    status = result.get("status")
    if status == "connected":
        _emit_subscription_auth_event("success")
    elif status == "cancelled":
        _emit_subscription_auth_event("cancelled")
    elif status in ("error", "expired"):
        _emit_subscription_auth_event("error", str(result.get("reason") or status))
    return result


def cancel_chatgpt_subscription_sign_in(attempt_id: str):
    from backend.services import chatgpt_siwc
    _emit_subscription_auth_event("cancelled")
    return chatgpt_siwc.cancel_sign_in(attempt_id)


def disconnect_chatgpt_subscription(body: Optional[SubscriptionDisconnectRequest] = None):
    from backend.services import chatgpt_siwc
    conn_id = (body.connection_id if body else "chatgpt_subscription").strip() or "chatgpt_subscription"
    return chatgpt_siwc.disconnect(conn_id)
