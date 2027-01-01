"""Sign in with ChatGPT (SIWC) desktop OAuth 2.0 + OIDC facade; composes `chatgpt_siwc_parts/`.

Independent clean-room Python implementation of the public OIDC / OAuth 2.0 PKCE
protocol for local desktop apps. Never copies third-party noncommercial SDK code
and never writes OAuth access/refresh/ID tokens to plaintext settings files.
"""
from __future__ import annotations

import ctypes  # noqa: F401 - monkeypatched by Windows DPAPI tests
import os
import sys  # noqa: F401 - monkeypatched by platform tests
import threading
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from backend.core.failure_logging import failure_logger
from backend.core.path_utils import get_data_directory  # noqa: F401
from backend.services.chatgpt_siwc_parts.keychain import (  # noqa: F401
    _connected_marker,
    _credential_account,
    _delete_record,
    _get_store,
    _legacy_windows_keychain,
    _MacOSKeychainStore,
    _read_record,
    _service_name,
    _WindowsDpapiStore,
    _write_record,
    keychain_available,
    mask_account_label,
)
from backend.services.chatgpt_siwc_parts.oauth_flow import (  # noqa: F401
    _prune_attempts,
    _start_loopback_callback,
    begin_sign_in,
    cancel_sign_in,
    poll_sign_in,
)
from backend.services.chatgpt_siwc_parts.oidc import (  # noqa: F401
    _fetch_jwks,
    _http_request,
    _origin,
    _parse_token_fields,
    _pkce_pair,
    _select_jwk,
    _token_exchange,
    discover,
    verify_id_token,
)
from backend.services.chatgpt_siwc_parts.session import (  # noqa: F401
    _mark_needs_reauth,
    disconnect,
    ensure_access_token,
    get_status,
    list_models,
)

logger = failure_logger(__name__)

DEFAULT_ISSUER = "https://auth.openai.com"
DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_RESOURCE = "https://api.openai.com/v1"
DEFAULT_CLIENT_ID = "dynamic_agent_client"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
CALLBACK_PATH = "/auth/callback"
ATTEMPT_TTL_SEC = 300.0
COMPLETED_ATTEMPT_GRACE_SEC = 60.0
TOKEN_EXPIRY_SKEW_SEC = 60.0
DISCOVERY_TTL_SEC = 3600.0
JWKS_TTL_SEC = 1800.0
APP_NAME_HINT = "AutoClip"
OAUTH_ERROR_ENUM = frozenset(
    {
        "invalid_grant",
        "invalid_client",
        "access_denied",
        "unauthorized_client",
        "invalid_scope",
        "invalid_request",
        "server_error",
        "temporarily_unavailable",
        "other",
    }
)

_discovery_lock = threading.RLock()
_discovery_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks_cache: dict[str, tuple[float, dict[str, Any]]] = {}

_attempts_lock = threading.RLock()
_attempts: dict[str, dict[str, Any]] = {}

_conn_locks_guard = threading.Lock()
_conn_locks: dict[str, threading.RLock] = {}

_test_store_override: Any = None


class SIWCError(RuntimeError):
    """Typed SIWC OAuth/token error with stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        http_status: Optional[int] = None,
        oauth_error: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.http_status = http_status
        self.oauth_error = oauth_error


@dataclass(frozen=True)
class SIWCConfig:
    issuer: str
    api_base: str
    resource: str
    client_id_override: Optional[str]
    callback_port: int
    allow_loopback: bool


def get_config() -> SIWCConfig:
    """Resolve SIWC endpoints. Loopback overrides require explicit opt-in for QA/tests."""
    allow_loopback = os.getenv("AUTOCLIP_SIWC_ALLOW_LOOPBACK", "").strip() == "1"
    issuer = (os.getenv("AUTOCLIP_SIWC_ISSUER") or DEFAULT_ISSUER).strip().rstrip("/")
    api_base = (os.getenv("AUTOCLIP_SIWC_API_BASE") or DEFAULT_API_BASE).strip().rstrip("/")
    resource = (os.getenv("AUTOCLIP_SIWC_RESOURCE") or DEFAULT_RESOURCE).strip().rstrip("/")
    client_id_override = (os.getenv("AUTOCLIP_SIWC_CLIENT_ID") or "").strip() or None
    raw_port = (os.getenv("AUTOCLIP_SIWC_CALLBACK_PORT") or "0").strip()
    try:
        callback_port = max(0, min(65535, int(raw_port)))
    except ValueError:
        callback_port = 0

    for label, value in (("issuer", issuer), ("api_base", api_base)):
        parsed = urlsplit(value)
        is_loopback = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if parsed.scheme != "https" and not (allow_loopback and parsed.scheme == "http" and is_loopback):
            raise SIWCError("siwc_config_invalid", f"Invalid SIWC {label} URL.")

    return SIWCConfig(
        issuer=issuer,
        api_base=api_base,
        resource=resource,
        client_id_override=client_id_override,
        callback_port=callback_port,
        allow_loopback=allow_loopback,
    )


def _conn_lock(connection_id: str) -> threading.RLock:
    with _conn_locks_guard:
        lock = _conn_locks.get(connection_id)
        if lock is None:
            lock = threading.RLock()
            _conn_locks[connection_id] = lock
        return lock


def set_credential_store_for_tests(store: Any) -> None:
    """Test hook: inject an in-memory keyring-like store with get/set/delete_password."""
    global _test_store_override
    _test_store_override = store


def clear_caches_for_tests() -> None:
    """Test hook: clear cached discovery, JWKS, and pending OAuth attempts."""
    with _discovery_lock:
        _discovery_cache.clear()
        _jwks_cache.clear()
    with _attempts_lock:
        for flow in list(_attempts.values()):
            flow["cancel"].set()
        _attempts.clear()
