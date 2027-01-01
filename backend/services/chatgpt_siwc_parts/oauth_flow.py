"""Loopback OAuth callback server and PKCE sign-in lifecycle for SIWC."""
from __future__ import annotations

import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlsplit


def _siwc():
    from backend.services import chatgpt_siwc

    return chatgpt_siwc


def _emit_siwc_event(event: str, properties: dict[str, Any]) -> None:
    """Emit a pure-enum/numeric SIWC OAuth telemetry event asynchronously (zero PII)."""
    try:
        from backend.core import llm_emit
        from backend.core.event_catalog import validate_event

        payload = {k: v for k, v in properties.items() if v is not None}
        if validate_event(event, payload):
            return
        llm_emit._submit_event(event, payload)
    except Exception:  # noqa: BLE001 - telemetry must never affect OAuth sign-in
        pass


_VALID_OAUTH_SURFACES = frozenset({"home_setup", "settings"})
_VALID_OAUTH_STAGES = frozenset({"token_exchange", "refresh", "callback", "discovery"})


def _emit_siwc_finished(
    flow: dict[str, Any],
    outcome: str,
    *,
    reason: str | None = None,
    http_status: int | None = None,
    oauth_error: str | None = None,
    stage: str | None = None,
) -> None:
    s = _siwc()
    with flow["lock"]:
        if flow.get("telemetry_finished"):
            return
        flow["telemetry_finished"] = True
        started_at = flow.get("started_at")
        callback_received = bool(flow.get("callback_received") or flow.get("callback_arrived"))
        has_callback_client_id = bool(flow.get("callback_client_id")) if flow.get("callback_received") else None
    duration_ms = max(0, int(round((time.monotonic() - started_at) * 1000))) if isinstance(started_at, (int, float)) else 0
    props: dict[str, Any] = {
        "outcome": outcome,
        "duration_ms": duration_ms,
        "callback_received": callback_received,
    }
    if has_callback_client_id is not None:
        props["has_callback_client_id"] = has_callback_client_id
    if isinstance(http_status, int) and 100 <= http_status <= 599:
        props["http_status"] = http_status
    if isinstance(oauth_error, str) and oauth_error in s.OAUTH_ERROR_ENUM:
        props["oauth_error"] = oauth_error
    if isinstance(stage, str) and stage in _VALID_OAUTH_STAGES:
        props["stage"] = stage
    if reason:
        # Transport secret guard rejects payloads containing the substring "authorization".
        safe_code = "oauth_callback_failed" if "authorization" in str(reason).lower() else str(reason)
        props["error_code"] = safe_code[:64]
    _emit_siwc_event("chatgpt_oauth_finished", props)


def _start_loopback_callback(flow: dict[str, Any], port: int) -> str:
    s = _siwc()
    callback_path = s.CALLBACK_PATH

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log OAuth authorization codes or state parameters.

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path != callback_path:
                self.send_error(404)
                return
            with flow["lock"]:
                flow["callback_arrived"] = True
            params = parse_qs(parsed.query)
            state_vals = params.get("state", [""])
            if not secrets.compare_digest(state_vals[0].encode("utf-8"), flow["state"].encode("utf-8")):
                self.send_error(400)
                return
            err = params.get("error", [""])[0].strip()
            code = params.get("code", [""])[0].strip()
            cb_client_id = params.get("client_id", [""])[0].strip()
            with flow["lock"]:
                if not flow["cancel"].is_set() and not flow.get("callback_received"):
                    flow["callback_received"] = True
                    flow["error"] = err
                    flow["error_description"] = params.get("error_description", [""])[0].strip()
                    flow["code"] = code
                    if cb_client_id:
                        flow["callback_client_id"] = cb_client_id
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if err:
                html = (
                    "<!doctype html><html><body style='font-family:system-ui;padding:32px;text-align:center'>"
                    "<h3>Sign-in was not completed</h3>"
                    "<p>You can close this tab and return to AutoClip.</p></body></html>"
                )
            else:
                html = (
                    "<!doctype html><html><body style='font-family:system-ui;padding:32px;text-align:center'>"
                    "<h3>Signed in to AutoClip</h3>"
                    "<p>Authorization received. You can close this tab and return to AutoClip.</p></body></html>"
                )
            self.wfile.write(html.encode("utf-8"))

    class LoopbackServer(HTTPServer):
        allow_reuse_address = True

        def get_request(self):
            sock, addr = super().get_request()
            sock.settimeout(3.0)
            return sock, addr

    try:
        server = LoopbackServer(("127.0.0.1", port), Handler)
    except OSError:
        raise s.SIWCError(
            "callback_port_unavailable",
            "Local sign-in callback port is unavailable. Close other copies of AutoClip and retry.",
            retryable=True,
        ) from None
    server.timeout = 0.25

    def serve():
        with server:
            while (
                not flow["cancel"].is_set()
                and not flow.get("callback_received")
                and time.monotonic() < flow["deadline"]
            ):
                server.handle_request()

    thread = threading.Thread(target=serve, daemon=True, name="siwc-loopback-callback")
    thread.start()
    flow["server_port"] = server.server_port
    return f"http://127.0.0.1:{server.server_port}{callback_path}"


def _prune_attempts(now: Optional[float] = None) -> None:
    """Drop stale completed or timed-out sign-in attempts."""
    s = _siwc()
    ts = time.monotonic() if now is None else now
    expired_flows: list[dict[str, Any]] = []
    with s._attempts_lock:
        for aid, flow in list(s._attempts.items()):
            with flow["lock"]:
                completed_at = flow.get("completed_at")
                if flow.get("completed") and completed_at is not None and ts - completed_at >= s.COMPLETED_ATTEMPT_GRACE_SEC:
                    s._attempts.pop(aid, None)
                    continue
                if not flow.get("completed") and not flow.get("exchanging") and not flow.get("callback_received") and ts >= flow["deadline"]:
                    flow["cancel"].set()
                    s._attempts.pop(aid, None)
                    expired_flows.append(flow)
    for flow in expired_flows:
        _emit_siwc_finished(flow, "expired", reason="attempt_expired")


def begin_sign_in(connection_id: str = "chatgpt_subscription", *, surface: str = "settings") -> dict[str, Any]:
    """Start a local PKCE + loopback OAuth sign-in flow and return {attempt_id, auth_url, expires_in}."""
    s = _siwc()
    started_at = time.monotonic()
    norm_surface = surface if surface in _VALID_OAUTH_SURFACES else "settings"
    _emit_siwc_event("chatgpt_oauth_started", {"surface": norm_surface})
    try:
        if not s.keychain_available():
            raise s.SIWCError(
                "keychain_unavailable",
                "ChatGPT subscription sign-in requires the desktop OS credential store (macOS Keychain or Windows Credential Manager).",
            )
        cfg = s.get_config()
        doc = s.discover(cfg)
    except s.SIWCError as exc:
        _emit_siwc_event(
            "chatgpt_oauth_finished",
            {
                "outcome": "error",
                "error_code": exc.code,
                "duration_ms": max(0, int(round((time.monotonic() - started_at) * 1000))),
                "callback_received": False,
                "stage": "discovery",
                **({"http_status": exc.http_status} if isinstance(exc.http_status, int) and 100 <= exc.http_status <= 599 else {}),
            },
        )
        raise

    with s._conn_lock(connection_id):
        existing = None
        try:
            existing = s._read_record(connection_id)
        except s.SIWCError:
            existing = None

        _prune_attempts()
        # Cancel any prior pending attempt for this connection; retain completed attempts for the grace window.
        superseded: list[dict[str, Any]] = []
        with s._attempts_lock:
            for aid, prev in list(s._attempts.items()):
                if prev.get("connection_id") == connection_id:
                    with prev["lock"]:
                        if not prev.get("completed"):
                            prev["cancel"].set()
                            s._attempts.pop(aid, None)
                            superseded.append(prev)
        for prev in superseded:
            _emit_siwc_finished(prev, "cancelled", reason="superseded")

        attempt_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier, challenge = s._pkce_pair()

        flow: dict[str, Any] = {
            "id": attempt_id,
            "connection_id": connection_id,
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "cancel": threading.Event(),
            "lock": threading.Lock(),
            "started_at": started_at,
            "deadline": time.monotonic() + s.ATTEMPT_TTL_SEC,
            "callback_received": False,
            "callback_arrived": False,
            "exchanging": False,
            "completed": False,
            "completed_at": None,
            "result": None,
            "telemetry_finished": False,
            "previous_client_id": (
                existing.get("client_id")
                if isinstance(existing, dict) and existing.get("status") in ("connected", "needs_reauth")
                else None
            ) or cfg.client_id_override,
            "previous_subject": (existing or {}).get("subject"),
        }
        try:
            redirect_uri = s._start_loopback_callback(flow, cfg.callback_port)
        except s.SIWCError as exc:
            _emit_siwc_finished(flow, "error", reason=exc.code, stage="callback")
            raise
        flow["redirect_uri"] = redirect_uri

        requested_client_id = flow["previous_client_id"] or s.DEFAULT_CLIENT_ID
        params: dict[str, str] = {
            "client_id": requested_client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": s.SCOPES,
            "resource": cfg.resource,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        if not flow["previous_client_id"]:
            params["agent_name_hint"] = s.APP_NAME_HINT

        auth_url = f"{doc['authorization_endpoint']}?{urlencode(params)}"
        with s._attempts_lock:
            s._attempts[attempt_id] = flow

        return {
            "attempt_id": attempt_id,
            "auth_url": auth_url,
            "expires_in": int(s.ATTEMPT_TTL_SEC),
        }


def cancel_sign_in(attempt_id: str) -> dict[str, Any]:
    """Cancel an active sign-in attempt immediately; late callbacks are ignored."""
    s = _siwc()
    with s._attempts_lock:
        flow = s._attempts.pop(attempt_id, None)
    if flow:
        flow["cancel"].set()
        with flow["lock"]:
            can_emit_cancel = not flow.get("exchanging") and not flow.get("completed")
        if can_emit_cancel:
            _emit_siwc_finished(flow, "cancelled", reason="cancelled")
    return {"cancelled": True}


def poll_sign_in(attempt_id: str) -> dict[str, Any]:
    """Check sign-in status and finish token exchange + ID verification once callback arrives."""
    s = _siwc()
    _prune_attempts()
    with s._attempts_lock:
        flow = s._attempts.get(attempt_id)
    if not flow:
        return {"status": "expired", "reason": "attempt_expired", "message": "Sign-in attempt expired or was cancelled."}

    should_pop = False
    early_result: Optional[dict[str, Any]] = None
    with flow["lock"]:
        if flow.get("completed") and flow.get("result") is not None:
            return dict(flow["result"])
        if flow["cancel"].is_set():
            should_pop = True
            early_result = {"status": "cancelled", "reason": "cancelled", "message": "Sign-in was cancelled."}
        elif not flow.get("callback_received"):
            if time.monotonic() >= flow["deadline"]:
                flow["cancel"].set()
                should_pop = True
                early_result = {"status": "expired", "reason": "attempt_expired", "message": "Sign-in timed out. Please try again."}
            else:
                return {"status": "pending"}
        elif flow.get("exchanging"):
            return {"status": "pending"}
        else:
            err = flow.get("error") or ""
            code = flow.get("code") or ""
            callback_client_id = flow.get("callback_client_id") or ""
            flow["exchanging"] = True

    if early_result is not None:
        if should_pop:
            with s._attempts_lock:
                s._attempts.pop(attempt_id, None)
        early_status = str(early_result.get("status") or "error")
        _emit_siwc_finished(
            flow,
            early_status if early_status in ("cancelled", "expired") else "error",
            reason=str(early_result.get("reason") or early_status),
        )
        return early_result

    def _finish_flow(
        result: dict[str, Any],
        *,
        http_status: int | None = None,
        oauth_error: str | None = None,
        stage: str | None = None,
    ) -> dict[str, Any]:
        with flow["lock"]:
            flow["result"] = result
            flow["completed"] = True
            flow["completed_at"] = time.monotonic()
            flow["exchanging"] = False
        st = str(result.get("status") or "error")
        if st == "connected":
            _emit_siwc_finished(flow, "success", stage=stage or "token_exchange")
        elif st == "cancelled":
            _emit_siwc_finished(flow, "cancelled", reason="cancelled", stage=stage)
        else:
            _emit_siwc_finished(
                flow,
                "error",
                reason=str(result.get("reason") or "unknown"),
                http_status=http_status,
                oauth_error=oauth_error,
                stage=stage,
            )
        return dict(result)

    connection_id = flow["connection_id"]
    try:
        if err or not code:
            reason = "access_denied" if err == "access_denied" else "authorization_failed"
            return _finish_flow(
                {
                    "status": "error",
                    "reason": reason,
                    "message": "ChatGPT sign-in was cancelled or denied in the browser." if err == "access_denied" else "ChatGPT sign-in did not complete.",
                },
                stage="callback",
            )

        cfg = s.get_config()
        doc = s.discover(cfg)
        effective_client_id = callback_client_id or flow.get("previous_client_id") or cfg.client_id_override or s.DEFAULT_CLIENT_ID

        with s._conn_lock(connection_id):
            if flow["cancel"].is_set():
                return _finish_flow({"status": "cancelled", "reason": "cancelled", "message": "Sign-in was cancelled."})

            # Persist the issued dynamic client_id before exchanging the one-time code so
            # crash-recovery on a previously connected account preserves its registration.
            # On initial sign-in, if token exchange fails we clean up the unactivated
            # `pending` draft so retries never stay locked to a dead/rejected client_id.
            existing = None
            try:
                existing = s._read_record(connection_id)
            except s.SIWCError:
                existing = None
            had_active_record = bool(
                isinstance(existing, dict) and existing.get("status") in ("connected", "needs_reauth")
            )
            wrote_pending_draft = False
            if effective_client_id != s.DEFAULT_CLIENT_ID:
                draft = dict(existing or {})
                draft["client_id"] = effective_client_id
                draft.setdefault("status", "pending")
                s._write_record(connection_id, draft)
                wrote_pending_draft = not had_active_record

            try:
                token_body = s._token_exchange(
                    doc["token_endpoint"],
                    {
                        "grant_type": "authorization_code",
                        "client_id": effective_client_id,
                        "code": code,
                        "code_verifier": flow["verifier"],
                        "redirect_uri": flow["redirect_uri"],
                        "resource": cfg.resource,
                    },
                )
            except s.SIWCError as exc:
                if wrote_pending_draft or (
                    exc.code == "oauth_invalid_client"
                    and isinstance(existing, dict)
                    and existing.get("status") == "pending"
                ):
                    s._delete_record(connection_id)
                return _finish_flow(
                    {"status": "error", "reason": exc.code, "message": exc.message},
                    http_status=exc.http_status,
                    oauth_error=exc.oauth_error,
                    stage="token_exchange",
                )

            try:
                id_token = token_body.get("id_token")
                if not isinstance(id_token, str) or not id_token.strip():
                    raise s.SIWCError("invalid_id_token", "ChatGPT did not return a verifiable identity token.")
                identity = s.verify_id_token(id_token, effective_client_id, nonce=flow["nonce"], cfg=cfg)
            except s.SIWCError as exc:
                if wrote_pending_draft:
                    s._delete_record(connection_id)
                return _finish_flow(
                    {"status": "error", "reason": exc.code, "message": exc.message},
                )

            if flow["cancel"].is_set():
                return _finish_flow({"status": "cancelled", "reason": "cancelled", "message": "Sign-in was cancelled."})

            tokens = s._parse_token_fields(token_body)
            record = {
                "version": 1,
                "issuer": cfg.issuer,
                "client_id": effective_client_id,
                "subject": identity["subject"],
                "account_label": identity["account_label"],
                "status": "connected",
                "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                **tokens,
            }
            s._write_record(connection_id, record)

        # Fetch models + optional 1x1 vision probe without blocking sign-in on transient errors.
        models: list[dict[str, str]] = []
        supports_vision: Optional[bool] = None
        try:
            models = s.list_models(connection_id)
        except s.SIWCError:
            models = []
        if models:
            try:
                from backend.core.openai_responses_transport import probe_vision_support

                supports_vision = probe_vision_support(
                    access_token=record["access_token"],
                    model=models[0]["id"],
                    api_base=cfg.api_base,
                )
            except Exception:  # noqa: BLE001
                supports_vision = None

        return _finish_flow(
            {
                "status": "connected",
                "connection_id": connection_id,
                "account_label": record["account_label"],
                "models": models,
                "supports_vision": supports_vision,
            }
        )
    except Exception as exc:
        _emit_siwc_finished(
            flow,
            "error",
            reason=str(getattr(exc, "code", None) or type(exc).__name__),
        )
        raise
    finally:
        needs_cleanup = False
        with flow["lock"]:
            if not flow.get("completed"):
                flow["exchanging"] = False
                needs_cleanup = True
        if needs_cleanup:
            with s._attempts_lock:
                s._attempts.pop(attempt_id, None)
