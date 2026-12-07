"""Sign in with ChatGPT (SIWC) desktop OAuth 2.0 + OIDC service.

Independent clean-room Python implementation of the public OIDC / OAuth 2.0 PKCE
protocol for local desktop apps. Never copies third-party noncommercial SDK code
and never writes OAuth access/refresh/ID tokens to plaintext settings files.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlencode, urlsplit

import requests
from jose import JOSEError, JWTError, jwt as jose_jwt

from backend.core.failure_logging import failure_logger
from backend.core.path_utils import get_data_directory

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
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.http_status = http_status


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


class _MacOSKeychainStore:
    """Zero-dependency macOS Keychain store using `/usr/bin/security -i` (secrets stay off argv)."""

    def __init__(self, binary: str) -> None:
        self._bin = binary

    @staticmethod
    def _quote(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def get_password(self, service: str, account: str) -> Optional[str]:
        res = subprocess.run(
            [self._bin, "find-generic-password", "-s", service, "-a", account, "-w"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode != 0:
            return None
        raw = res.stdout.strip()
        if not raw:
            return None
        # `security -i add-generic-password -X <hex>` stores UTF-8 bytes; security -w prints
        # either plain UTF-8 or hex when non-ASCII/long. Decode gracefully.
        try:
            json.loads(raw)
            return raw
        except ValueError:
            try:
                decoded = bytes.fromhex(raw).decode("utf-8")
                json.loads(decoded)
                return decoded
            except Exception:  # noqa: BLE001
                return raw

    def set_password(self, service: str, account: str, value: str) -> None:
        hex_secret = value.encode("utf-8").hex()
        cmd_line = (
            f"add-generic-password -U -s {self._quote(service)} "
            f"-a {self._quote(account)} -X {hex_secret}\n"
        )
        res = subprocess.run(
            [self._bin, "-i"],
            input=cmd_line,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode != 0:
            raise RuntimeError("macos_keychain_write_failed")

    def delete_password(self, service: str, account: str) -> None:
        subprocess.run(
            [self._bin, "delete-generic-password", "-s", service, "-a", account],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )


class _WindowsDpapiStore:
    """Zero-dependency Windows OS-encrypted credential store using DPAPI (CryptProtectData)."""

    _CRYPTPROTECT_UI_FORBIDDEN = 0x1

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _vault_file(self, service: str, account: str) -> Path:
        key = hashlib.sha256(f"{service}\0{account}".encode("utf-8")).hexdigest()
        return get_data_directory() / ".siwc-vault" / f"{key}.bin"

    def _protect(self, data: bytes) -> bytes:
        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = self._DataBlob(len(data), buf)
        blob_out = self._DataBlob()
        if not crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, self._CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)
        ):
            raise RuntimeError("win_dpapi_protect_failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)

    def _unprotect(self, data: bytes) -> bytes:
        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = self._DataBlob(len(data), buf)
        blob_out = self._DataBlob()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, self._CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)
        ):
            raise RuntimeError("win_dpapi_unprotect_failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)

    def get_password(self, service: str, account: str) -> Optional[str]:
        path = self._vault_file(service, account)
        if not path.is_file():
            return None
        try:
            return self._unprotect(path.read_bytes()).decode("utf-8")
        except Exception:  # noqa: BLE001
            return None

    def set_password(self, service: str, account: str, value: str) -> None:
        path = self._vault_file(service, account)
        path.parent.mkdir(parents=True, exist_ok=True)
        encrypted = self._protect(value.encode("utf-8"))
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_bytes(encrypted)
            os.replace(tmp, path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def delete_password(self, service: str, account: str) -> None:
        try:
            self._vault_file(service, account).unlink(missing_ok=True)
        except OSError:
            pass


def _legacy_windows_keychain():
    """Best-effort handle to keyring's WinVaultKeyring for migrating/cleaning pre-#760 Windows records."""
    if _test_store_override is not None or sys.platform != "win32":
        return None
    try:
        from backend.services.obs.settings import keychain

        return keychain()
    except Exception:  # noqa: BLE001
        return None


def _get_store():
    if _test_store_override is not None:
        return _test_store_override
    # Windows generic credentials (WinVaultKeyring / CredWrite) enforce a 2560-byte UTF-16LE
    # blob cap (~1280 ASCII chars), which real OpenAI OIDC SIWC records routinely exceed (#760).
    # Use OS-native per-user DPAPI file encryption as the primary Windows store instead.
    if sys.platform == "win32":
        if hasattr(ctypes, "windll") and hasattr(ctypes.windll, "crypt32"):  # type: ignore[attr-defined]
            return _WindowsDpapiStore()
    try:
        from backend.services.obs.settings import keychain

        return keychain()
    except Exception:  # noqa: BLE001
        pass
    if sys.platform == "darwin":
        security_bin = shutil.which("security") or ("/usr/bin/security" if os.path.isfile("/usr/bin/security") else None)
        if security_bin:
            return _MacOSKeychainStore(security_bin)
    raise RuntimeError("credential_store")


def keychain_available() -> bool:
    """True when an OS-encrypted credential store (macOS Keychain / Windows Vault) is available."""
    if _test_store_override is not None:
        return True
    if sys.platform not in ("darwin", "win32"):
        return False
    try:
        _get_store()
        return True
    except Exception:  # noqa: BLE001
        return False


def _credential_account() -> str:
    from backend.services.obs.settings import credential_id

    return credential_id()


def _service_name(connection_id: str) -> str:
    clean = (connection_id or "chatgpt_subscription").strip() or "chatgpt_subscription"
    return f"AutoClip siwc {clean}"


def _connected_marker(connection_id: str):
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in connection_id)
    return get_data_directory() / f".siwc-connected-{safe}"


def _read_record(connection_id: str) -> Optional[dict[str, Any]]:
    try:
        store = _get_store()
        service = _service_name(connection_id)
        account = _credential_account()
        raw = store.get_password(service, account)
        if not raw and isinstance(store, _WindowsDpapiStore):
            legacy = _legacy_windows_keychain()
            if legacy is not None:
                try:
                    legacy_raw = legacy.get_password(service, account)
                except Exception:  # noqa: BLE001
                    legacy_raw = None
                if legacy_raw:
                    raw = legacy_raw
                    try:
                        store.set_password(service, account, legacy_raw)
                        legacy.delete_password(service, account)
                    except Exception:  # noqa: BLE001
                        pass
        if not raw:
            return None
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except SIWCError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to read SIWC credentials from OS keychain: %s", type(exc).__name__)
        raise SIWCError(
            "keychain_unavailable",
            "Unable to access the system credential store for ChatGPT sign-in.",
            retryable=False,
        ) from None


def _write_record(connection_id: str, record: dict[str, Any]) -> None:
    try:
        store = _get_store()
        store.set_password(
            _service_name(connection_id),
            _credential_account(),
            json.dumps(record, ensure_ascii=True, separators=(",", ":")),
        )
        marker = _connected_marker(connection_id)
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("1", encoding="utf-8")
        except OSError:
            pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to write SIWC credentials to OS keychain: %s", type(exc).__name__)
        raise SIWCError(
            "keychain_unavailable",
            "Unable to save ChatGPT sign-in credentials to the system credential store.",
            retryable=False,
        ) from None


def _delete_record(connection_id: str) -> None:
    service = _service_name(connection_id)
    account = _credential_account()
    store = None
    try:
        store = _get_store()
        if store.get_password(service, account):
            store.delete_password(service, account)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to delete SIWC credentials from OS keychain: %s", type(exc).__name__)
    if isinstance(store, _WindowsDpapiStore):
        legacy = _legacy_windows_keychain()
        if legacy is not None:
            try:
                if legacy.get_password(service, account):
                    legacy.delete_password(service, account)
            except Exception:  # noqa: BLE001
                pass
    try:
        _connected_marker(connection_id).unlink(missing_ok=True)
    except OSError:
        pass


def mask_account_label(email: Optional[str], name: Optional[str] = None) -> str:
    """Return a privacy-safe display label (e.g. a***@example.com) for UI/settings storage."""
    raw_email = (email or "").strip()
    if raw_email and "@" in raw_email:
        local, domain = raw_email.split("@", 1)
        if len(local) <= 1:
            masked = "*"
        elif len(local) == 2:
            masked = local[0] + "*"
        else:
            masked = local[0] + "***" + local[-1]
        return f"{masked}@{domain}"
    raw_name = (name or "").strip()
    if raw_name:
        return raw_name[:2] + "***" if len(raw_name) > 2 else raw_name[0] + "*"
    return "ChatGPT"


def _http_request(
    method: str,
    url: str,
    *,
    headers: Optional[dict[str, str]] = None,
    data: Any = None,
    timeout: float = 15.0,
) -> requests.Response:
    """Issue a non-redirecting HTTP request with broken-system-proxy direct fallback."""
    kwargs: dict[str, Any] = {
        "headers": headers or {},
        "timeout": timeout,
        "allow_redirects": False,
    }
    if data is not None:
        kwargs["data"] = data
    try:
        return requests.request(method, url, **kwargs)
    except (requests.exceptions.ProxyError, requests.exceptions.ConnectionError):
        session = requests.Session()
        session.trust_env = False
        try:
            return session.request(method, url, **kwargs)
        finally:
            session.close()


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def discover(cfg: Optional[SIWCConfig] = None) -> dict[str, Any]:
    """Fetch and validate the OIDC discovery document."""
    cfg = cfg or get_config()
    now = time.monotonic()
    with _discovery_lock:
        cached = _discovery_cache.get(cfg.issuer)
        if cached and now - cached[0] < DISCOVERY_TTL_SEC:
            return cached[1]

    url = f"{cfg.issuer}/.well-known/openid-configuration"
    try:
        resp = _http_request("GET", url, headers={"Accept": "application/json"}, timeout=12.0)
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("SIWC OIDC discovery failed: %s", type(exc).__name__)
        raise SIWCError(
            "discovery_failed",
            "Unable to reach ChatGPT sign-in configuration. Check your network connection and retry.",
            retryable=True,
        ) from None

    if resp.status_code != 200 or not isinstance(body, dict) or str(body.get("issuer", "")).rstrip("/") != cfg.issuer:
        raise SIWCError(
            "discovery_failed",
            "ChatGPT sign-in configuration could not be verified.",
            retryable=True,
            http_status=resp.status_code,
        )

    expected_origin = _origin(cfg.issuer)
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = body.get(field)
        if not isinstance(value, str) or _origin(value) != expected_origin:
            raise SIWCError(
                "discovery_failed",
                f"ChatGPT sign-in endpoint '{field}' failed origin verification.",
                retryable=True,
            )
    revocation = body.get("revocation_endpoint")
    if revocation is not None and (not isinstance(revocation, str) or _origin(revocation) != expected_origin):
        raise SIWCError(
            "discovery_failed",
            "ChatGPT sign-in revocation endpoint failed origin verification.",
            retryable=True,
        )

    with _discovery_lock:
        _discovery_cache[cfg.issuer] = (now, body)
    return body


def _fetch_jwks(jwks_uri: str, *, force_refresh: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    if not force_refresh:
        with _discovery_lock:
            cached = _jwks_cache.get(jwks_uri)
            if cached and now - cached[0] < JWKS_TTL_SEC:
                return cached[1]
    try:
        resp = _http_request("GET", jwks_uri, headers={"Accept": "application/json"}, timeout=12.0)
        body = resp.json()
    except Exception:  # noqa: BLE001
        raise SIWCError(
            "identity_verification_unavailable",
            "ChatGPT identity verification keys are temporarily unavailable. Please retry shortly.",
            retryable=True,
        ) from None
    if resp.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("keys"), list):
        raise SIWCError(
            "identity_verification_unavailable",
            "ChatGPT identity verification keys returned an invalid response.",
            retryable=True,
            http_status=resp.status_code,
        )
    with _discovery_lock:
        _jwks_cache[jwks_uri] = (now, body)
    return body


def verify_id_token(
    id_token: str,
    client_id: str,
    *,
    nonce: Optional[str] = None,
    cfg: Optional[SIWCConfig] = None,
) -> dict[str, str]:
    """Verify RS256 OIDC id_token against issuer JWKS and return {subject, account_label}."""
    cfg = cfg or get_config()
    doc = discover(cfg)
    jwks_uri = doc["jwks_uri"]
    jwks = _fetch_jwks(jwks_uri)

    try:
        header = jose_jwt.get_unverified_header(id_token)
    except JOSEError:
        raise SIWCError("invalid_id_token", "ChatGPT identity token is malformed.") from None

    kid = header.get("kid")
    key = _select_jwk(jwks, kid)
    if key is None:
        jwks = _fetch_jwks(jwks_uri, force_refresh=True)
        key = _select_jwk(jwks, kid)
    if key is None:
        raise SIWCError(
            "identity_verification_unavailable",
            "Signing key for ChatGPT identity token was not found. Please try again.",
            retryable=True,
        )

    try:
        payload = jose_jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=doc["issuer"],
            options={"verify_at_hash": False},
        )
    except JOSEError:
        raise SIWCError("invalid_id_token", "ChatGPT identity could not be verified. Please sign in again.") from None

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise SIWCError("invalid_id_token", "ChatGPT identity is missing a valid subject claim.")
    if nonce is not None and payload.get("nonce") != nonce:
        raise SIWCError("invalid_id_token", "ChatGPT sign-in nonce mismatch. Please sign in again.")
    aud = payload.get("aud")
    azp = payload.get("azp")
    if azp is not None and azp != client_id:
        raise SIWCError("invalid_id_token", "ChatGPT identity authorized party mismatch.")
    if isinstance(aud, list) and len(aud) > 1 and azp != client_id:
        raise SIWCError("invalid_id_token", "ChatGPT identity audience mismatch.")

    return {
        "subject": sub,
        "account_label": mask_account_label(
            payload.get("email") if isinstance(payload.get("email"), str) else None,
            payload.get("name") if isinstance(payload.get("name"), str) else None,
        ),
    }


def _select_jwk(jwks: dict[str, Any], kid: Optional[str]) -> Optional[dict[str, Any]]:
    keys = jwks.get("keys") or []
    if kid:
        for item in keys:
            if isinstance(item, dict) and item.get("kid") == kid:
                return item
    if len(keys) == 1 and isinstance(keys[0], dict):
        return keys[0]
    return None


def _start_loopback_callback(flow: dict[str, Any], port: int) -> str:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log OAuth authorization codes or state parameters.

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path != CALLBACK_PATH:
                self.send_error(404)
                return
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
        raise SIWCError(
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
    return f"http://127.0.0.1:{server.server_port}{CALLBACK_PATH}"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _token_exchange(token_endpoint: str, form: dict[str, str]) -> dict[str, Any]:
    try:
        resp = _http_request(
            "POST",
            token_endpoint,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data=urlencode(form),
            timeout=20.0,
        )
    except Exception:  # noqa: BLE001
        raise SIWCError(
            "network_error",
            "Could not reach ChatGPT authentication server. Check your network and try again.",
            retryable=True,
        ) from None

    try:
        body = resp.json()
    except ValueError:
        body = {}

    if not isinstance(body, dict):
        body = {}

    if resp.status_code < 200 or resp.status_code >= 300:
        err_code = str(body.get("error") or "").strip().lower()
        if err_code == "invalid_grant" or resp.status_code == 401:
            raise SIWCError(
                "subscription_reconnect",
                "Your ChatGPT session expired or was revoked. Please sign in again.",
                retryable=False,
                http_status=resp.status_code,
            )
        if err_code == "access_denied" or resp.status_code == 403:
            raise SIWCError(
                "access_denied",
                "ChatGPT authorization was denied or your plan is not eligible for direct usage.",
                retryable=False,
                http_status=resp.status_code,
            )
        raise SIWCError(
            "token_exchange_failed",
            f"ChatGPT authentication failed (HTTP {resp.status_code}). Please try again.",
            retryable=resp.status_code >= 500 or resp.status_code == 429,
            http_status=resp.status_code,
        )

    if not isinstance(body.get("access_token"), str) or not body["access_token"].strip():
        raise SIWCError(
            "token_exchange_failed",
            "ChatGPT authentication response did not include an access token.",
            retryable=True,
        )
    return body


def _parse_token_fields(body: dict[str, Any], previous_refresh: Optional[str] = None) -> dict[str, Any]:
    expires_in = body.get("expires_in", 3600)
    try:
        ttl = max(60, int(expires_in))
    except (TypeError, ValueError):
        ttl = 3600
    refresh_token = body.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        refresh_token = previous_refresh or ""
    raw_scope = body.get("scope")
    scopes = [s for s in str(raw_scope).split() if s] if isinstance(raw_scope, str) else []
    return {
        "access_token": body["access_token"].strip(),
        "refresh_token": refresh_token.strip(),
        "expires_at": time.time() + ttl,
        "scopes": scopes,
    }


def _prune_attempts(now: Optional[float] = None) -> None:
    """Drop stale completed or timed-out sign-in attempts."""
    ts = time.monotonic() if now is None else now
    with _attempts_lock:
        for aid, flow in list(_attempts.items()):
            with flow["lock"]:
                completed_at = flow.get("completed_at")
                if flow.get("completed") and completed_at is not None and ts - completed_at >= COMPLETED_ATTEMPT_GRACE_SEC:
                    _attempts.pop(aid, None)
                    continue
                if not flow.get("completed") and not flow.get("exchanging") and not flow.get("callback_received") and ts >= flow["deadline"]:
                    flow["cancel"].set()
                    _attempts.pop(aid, None)


def begin_sign_in(connection_id: str = "chatgpt_subscription") -> dict[str, Any]:
    """Start a local PKCE + loopback OAuth sign-in flow and return {attempt_id, auth_url, expires_in}."""
    if not keychain_available():
        raise SIWCError(
            "keychain_unavailable",
            "ChatGPT subscription sign-in requires the desktop OS credential store (macOS Keychain or Windows Credential Manager).",
        )
    cfg = get_config()
    doc = discover(cfg)

    with _conn_lock(connection_id):
        existing = None
        try:
            existing = _read_record(connection_id)
        except SIWCError:
            existing = None

        _prune_attempts()
        # Cancel any prior pending attempt for this connection; retain completed attempts for the grace window.
        with _attempts_lock:
            for aid, prev in list(_attempts.items()):
                if prev.get("connection_id") == connection_id:
                    with prev["lock"]:
                        if not prev.get("completed"):
                            prev["cancel"].set()
                            _attempts.pop(aid, None)

        attempt_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier, challenge = _pkce_pair()

        flow: dict[str, Any] = {
            "id": attempt_id,
            "connection_id": connection_id,
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "cancel": threading.Event(),
            "lock": threading.Lock(),
            "deadline": time.monotonic() + ATTEMPT_TTL_SEC,
            "callback_received": False,
            "exchanging": False,
            "completed": False,
            "completed_at": None,
            "result": None,
            "previous_client_id": (existing or {}).get("client_id") or cfg.client_id_override,
            "previous_subject": (existing or {}).get("subject"),
        }
        redirect_uri = _start_loopback_callback(flow, cfg.callback_port)
        flow["redirect_uri"] = redirect_uri

        requested_client_id = flow["previous_client_id"] or DEFAULT_CLIENT_ID
        params: dict[str, str] = {
            "client_id": requested_client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "resource": cfg.resource,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        if not flow["previous_client_id"]:
            params["agent_name_hint"] = APP_NAME_HINT

        auth_url = f"{doc['authorization_endpoint']}?{urlencode(params)}"
        with _attempts_lock:
            _attempts[attempt_id] = flow

        return {
            "attempt_id": attempt_id,
            "auth_url": auth_url,
            "expires_in": int(ATTEMPT_TTL_SEC),
        }


def cancel_sign_in(attempt_id: str) -> dict[str, Any]:
    """Cancel an active sign-in attempt immediately; late callbacks are ignored."""
    with _attempts_lock:
        flow = _attempts.pop(attempt_id, None)
    if flow:
        flow["cancel"].set()
    return {"cancelled": True}


def poll_sign_in(attempt_id: str) -> dict[str, Any]:
    """Check sign-in status and finish token exchange + ID verification once callback arrives."""
    _prune_attempts()
    with _attempts_lock:
        flow = _attempts.get(attempt_id)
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
            with _attempts_lock:
                _attempts.pop(attempt_id, None)
        return early_result

    def _finish_flow(result: dict[str, Any]) -> dict[str, Any]:
        with flow["lock"]:
            flow["result"] = result
            flow["completed"] = True
            flow["completed_at"] = time.monotonic()
            flow["exchanging"] = False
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
                }
            )

        cfg = get_config()
        doc = discover(cfg)
        effective_client_id = callback_client_id or flow.get("previous_client_id") or cfg.client_id_override or DEFAULT_CLIENT_ID

        with _conn_lock(connection_id):
            if flow["cancel"].is_set():
                return _finish_flow({"status": "cancelled", "reason": "cancelled", "message": "Sign-in was cancelled."})

            # Persist the issued dynamic client_id before exchanging the one-time code so retries
            # reuse the same registration rather than accumulating duplicate ChatGPT app entries.
            existing = None
            try:
                existing = _read_record(connection_id)
            except SIWCError:
                existing = None
            if effective_client_id != DEFAULT_CLIENT_ID:
                draft = dict(existing or {})
                draft["client_id"] = effective_client_id
                draft.setdefault("status", "pending")
                _write_record(connection_id, draft)

            try:
                token_body = _token_exchange(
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
                id_token = token_body.get("id_token")
                if not isinstance(id_token, str) or not id_token.strip():
                    raise SIWCError("invalid_id_token", "ChatGPT did not return a verifiable identity token.")
                identity = verify_id_token(id_token, effective_client_id, nonce=flow["nonce"], cfg=cfg)
            except SIWCError as exc:
                return _finish_flow({"status": "error", "reason": exc.code, "message": exc.message})

            if flow["cancel"].is_set():
                return _finish_flow({"status": "cancelled", "reason": "cancelled", "message": "Sign-in was cancelled."})

            tokens = _parse_token_fields(token_body)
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
            _write_record(connection_id, record)

        # Fetch models + optional 1x1 vision probe without blocking sign-in on transient errors.
        models: list[dict[str, str]] = []
        supports_vision: Optional[bool] = None
        try:
            models = list_models(connection_id)
        except SIWCError:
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
    finally:
        needs_cleanup = False
        with flow["lock"]:
            if not flow.get("completed"):
                flow["exchanging"] = False
                needs_cleanup = True
        if needs_cleanup:
            with _attempts_lock:
                _attempts.pop(attempt_id, None)


def get_status(connection_id: str = "chatgpt_subscription") -> dict[str, Any]:
    """Return non-secret connection status for UI and settings hydration."""
    if not keychain_available():
        return {
            "supported": False,
            "connected": False,
            "status": "unsupported",
            "account_label": "",
            "needs_reauth": False,
        }
    try:
        record = _read_record(connection_id)
    except SIWCError:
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


def ensure_access_token(
    connection_id: str = "chatgpt_subscription",
    *,
    force_refresh: bool = False,
) -> str:
    """Return a valid bearer token, performing single-flight crash-safe refresh when needed."""
    cfg = get_config()
    with _conn_lock(connection_id):
        record = _read_record(connection_id)
        if not record or record.get("status") not in ("connected", "needs_reauth"):
            raise SIWCError(
                "subscription_reconnect",
                "ChatGPT subscription is not connected. Please sign in from Settings.",
            )

        # Resume pending_refresh identity verification if the process crashed after rotating tokens.
        pending_refresh = record.get("pending_refresh")
        if isinstance(pending_refresh, dict):
            id_token = pending_refresh.get("id_token")
            if isinstance(id_token, str) and id_token:
                identity = verify_id_token(id_token, record["client_id"], cfg=cfg)
                if record.get("subject") and identity["subject"] != record["subject"]:
                    raise SIWCError("account_mismatch", "Refreshed ChatGPT identity did not match the connected account.")
                record["account_label"] = identity["account_label"]
            record.update(
                access_token=pending_refresh["access_token"],
                refresh_token=pending_refresh["refresh_token"],
                expires_at=pending_refresh["expires_at"],
                scopes=pending_refresh.get("scopes") or record.get("scopes") or [],
                status="connected",
            )
            record.pop("pending_refresh", None)
            _write_record(connection_id, record)

        access_token = str(record.get("access_token") or "")
        expires_at = float(record.get("expires_at") or 0)
        if not force_refresh and record.get("status") == "connected" and access_token and expires_at > time.time() + TOKEN_EXPIRY_SKEW_SEC:
            return access_token

        refresh_token = str(record.get("refresh_token") or "")
        client_id = str(record.get("client_id") or "")
        if not refresh_token or not client_id:
            _mark_needs_reauth(connection_id, record)
            raise SIWCError(
                "subscription_reconnect",
                "Your ChatGPT session has expired. Please sign in again.",
            )

        doc = discover(cfg)
        try:
            body = _token_exchange(
                doc["token_endpoint"],
                {
                    "grant_type": "refresh_token",
                    "client_id": client_id,
                    "refresh_token": refresh_token,
                    "resource": cfg.resource,
                },
            )
        except SIWCError as exc:
            if exc.code in ("subscription_reconnect", "access_denied"):
                _mark_needs_reauth(connection_id, record)
            raise

        tokens = _parse_token_fields(body, previous_refresh=refresh_token)
        id_token = body.get("id_token")
        # Persist rotated tokens BEFORE id_token JWKS verification so a transient outage or crash
        # never loses a one-time refresh token.
        record["pending_refresh"] = {
            **tokens,
            **({"id_token": id_token} if isinstance(id_token, str) and id_token else {}),
        }
        _write_record(connection_id, record)

        if isinstance(id_token, str) and id_token:
            try:
                identity = verify_id_token(id_token, client_id, cfg=cfg)
            except SIWCError as exc:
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
                    raise SIWCError("account_mismatch", "Refreshed ChatGPT identity did not match the connected account.")
                record["account_label"] = identity["account_label"]

        record.update(**tokens, status="connected")
        record.pop("pending_refresh", None)
        _write_record(connection_id, record)
        return record["access_token"]


def _mark_needs_reauth(connection_id: str, record: dict[str, Any]) -> None:
    updated = {
        "version": 1,
        "issuer": record.get("issuer") or DEFAULT_ISSUER,
        "client_id": record.get("client_id") or "",
        "subject": record.get("subject") or "",
        "account_label": record.get("account_label") or "ChatGPT",
        "status": "needs_reauth",
        "access_token": "",
        "refresh_token": "",
        "expires_at": 0,
    }
    try:
        _write_record(connection_id, updated)
    except SIWCError:
        pass


def disconnect(connection_id: str = "chatgpt_subscription") -> dict[str, Any]:
    """Delete local keychain credentials and best-effort revoke the refresh token remotely."""
    with _conn_lock(connection_id):
        record = None
        try:
            record = _read_record(connection_id)
        except SIWCError:
            record = None
        _delete_record(connection_id)

    # Best-effort remote revocation never blocks local sign-out.
    if record and record.get("refresh_token") and record.get("client_id"):
        try:
            cfg = get_config()
            doc = discover(cfg)
            revocation_url = doc.get("revocation_endpoint")
            if isinstance(revocation_url, str) and revocation_url:
                _http_request(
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
    cfg = get_config()

    def fetch(token: str) -> requests.Response:
        return _http_request(
            "GET",
            f"{cfg.api_base}/models",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=15.0,
        )

    token = ensure_access_token(connection_id)
    try:
        resp = fetch(token)
    except Exception:  # noqa: BLE001
        raise SIWCError("network_error", "Unable to reach ChatGPT models endpoint.", retryable=True) from None

    if resp.status_code == 401:
        token = ensure_access_token(connection_id, force_refresh=True)
        try:
            resp = fetch(token)
        except Exception:  # noqa: BLE001
            raise SIWCError("network_error", "Unable to reach ChatGPT models endpoint.", retryable=True) from None

    if resp.status_code == 401:
        raise SIWCError("subscription_reconnect", "ChatGPT authorization expired. Please sign in again.")
    if resp.status_code == 429:
        raise SIWCError("subscription_quota", "ChatGPT plan rate limit reached. Please retry later.", retryable=True, http_status=429)
    if resp.status_code != 200:
        raise SIWCError(
            "invalid_model_catalog",
            f"Unable to fetch ChatGPT models (HTTP {resp.status_code}).",
            retryable=resp.status_code >= 500,
            http_status=resp.status_code,
        )

    try:
        body = resp.json()
    except ValueError:
        raise SIWCError("invalid_model_catalog", "ChatGPT returned an unreadable model catalog.", retryable=True) from None

    if not isinstance(body, dict):
        raise SIWCError("invalid_model_catalog", "ChatGPT returned an unexpected model catalog.", retryable=True)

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

    raise SIWCError("invalid_model_catalog", "ChatGPT returned an unexpected model catalog.", retryable=True)
