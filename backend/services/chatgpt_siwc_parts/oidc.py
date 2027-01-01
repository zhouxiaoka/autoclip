"""OIDC discovery, JWKS verification, PKCE generation, and token exchange for SIWC."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from backend.core.failure_logging import failure_logger

logger = failure_logger("backend.services.chatgpt_siwc")


def _siwc():
    from backend.services import chatgpt_siwc

    return chatgpt_siwc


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


def discover(cfg: Any = None) -> dict[str, Any]:
    """Fetch and validate the OIDC discovery document."""
    s = _siwc()
    cfg = cfg or s.get_config()
    now = time.monotonic()
    with s._discovery_lock:
        cached = s._discovery_cache.get(cfg.issuer)
        if cached and now - cached[0] < s.DISCOVERY_TTL_SEC:
            return cached[1]

    url = f"{cfg.issuer}/.well-known/openid-configuration"
    try:
        resp = s._http_request("GET", url, headers={"Accept": "application/json"}, timeout=12.0)
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("SIWC OIDC discovery failed: %s", type(exc).__name__)
        raise s.SIWCError(
            "discovery_failed",
            "Unable to reach ChatGPT sign-in configuration. Check your network connection and retry.",
            retryable=True,
        ) from None

    if resp.status_code != 200 or not isinstance(body, dict) or str(body.get("issuer", "")).rstrip("/") != cfg.issuer:
        raise s.SIWCError(
            "discovery_failed",
            "ChatGPT sign-in configuration could not be verified.",
            retryable=True,
            http_status=resp.status_code,
        )

    expected_origin = _origin(cfg.issuer)
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = body.get(field)
        if not isinstance(value, str) or _origin(value) != expected_origin:
            raise s.SIWCError(
                "discovery_failed",
                f"ChatGPT sign-in endpoint '{field}' failed origin verification.",
                retryable=True,
            )
    revocation = body.get("revocation_endpoint")
    if revocation is not None and (not isinstance(revocation, str) or _origin(revocation) != expected_origin):
        raise s.SIWCError(
            "discovery_failed",
            "ChatGPT sign-in revocation endpoint failed origin verification.",
            retryable=True,
        )

    with s._discovery_lock:
        s._discovery_cache[cfg.issuer] = (now, body)
    return body


def _fetch_jwks(jwks_uri: str, *, force_refresh: bool = False) -> dict[str, Any]:
    s = _siwc()
    now = time.monotonic()
    if not force_refresh:
        with s._discovery_lock:
            cached = s._jwks_cache.get(jwks_uri)
            if cached and now - cached[0] < s.JWKS_TTL_SEC:
                return cached[1]
    try:
        resp = s._http_request("GET", jwks_uri, headers={"Accept": "application/json"}, timeout=12.0)
        body = resp.json()
    except Exception:  # noqa: BLE001
        raise s.SIWCError(
            "identity_verification_unavailable",
            "ChatGPT identity verification keys are temporarily unavailable. Please retry shortly.",
            retryable=True,
        ) from None
    if resp.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("keys"), list):
        raise s.SIWCError(
            "identity_verification_unavailable",
            "ChatGPT identity verification keys returned an invalid response.",
            retryable=True,
            http_status=resp.status_code,
        )
    with s._discovery_lock:
        s._jwks_cache[jwks_uri] = (now, body)
    return body


def _select_jwk(jwks: dict[str, Any], kid: Optional[str]) -> Optional[dict[str, Any]]:
    keys = jwks.get("keys") or []
    if kid:
        for item in keys:
            if isinstance(item, dict) and item.get("kid") == kid:
                return item
    if len(keys) == 1 and isinstance(keys[0], dict):
        return keys[0]
    return None


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _decode_jwt_header(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed_jwt")
    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("malformed_jwt_header")
    return header


def _verify_rs256_jwt(
    token: str,
    jwk: dict[str, Any],
    *,
    audience: str,
    issuer: str,
) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed_jwt")
    h_b64, p_b64, s_b64 = parts
    header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
    if not isinstance(header, dict) or header.get("alg") != "RS256":
        raise ValueError("unsupported_alg")
    if jwk.get("kty") != "RSA" or not isinstance(jwk.get("n"), str) or not isinstance(jwk.get("e"), str):
        raise ValueError("invalid_jwk")
    n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    public_key = rsa.RSAPublicNumbers(e, n).public_key()
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    signature = _b64url_decode(s_b64)
    public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())

    payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("invalid_payload")
    now = time.time()
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or now >= float(exp):
        raise ValueError("token_expired")
    nbf = payload.get("nbf")
    if nbf is not None and (not isinstance(nbf, (int, float)) or now < float(nbf)):
        raise ValueError("token_not_yet_valid")
    if payload.get("iss") != issuer:
        raise ValueError("issuer_mismatch")
    aud = payload.get("aud")
    if isinstance(aud, str):
        if aud != audience:
            raise ValueError("audience_mismatch")
    elif isinstance(aud, list):
        if audience not in aud:
            raise ValueError("audience_mismatch")
    else:
        raise ValueError("audience_missing")
    return payload


def verify_id_token(
    id_token: str,
    client_id: str,
    *,
    nonce: Optional[str] = None,
    cfg: Any = None,
) -> dict[str, str]:
    """Verify RS256 OIDC id_token against issuer JWKS and return {subject, account_label}."""
    s = _siwc()
    cfg = cfg or s.get_config()
    doc = s.discover(cfg)
    jwks_uri = doc["jwks_uri"]
    jwks = _fetch_jwks(jwks_uri)

    try:
        header = _decode_jwt_header(id_token)
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise s.SIWCError("invalid_id_token", "ChatGPT identity token is malformed.") from None

    kid = header.get("kid")
    key = _select_jwk(jwks, kid)
    if key is None:
        jwks = _fetch_jwks(jwks_uri, force_refresh=True)
        key = _select_jwk(jwks, kid)
    if key is None:
        raise s.SIWCError(
            "identity_verification_unavailable",
            "Signing key for ChatGPT identity token was not found. Please try again.",
            retryable=True,
        )

    try:
        payload = _verify_rs256_jwt(
            id_token,
            key,
            audience=client_id,
            issuer=doc["issuer"],
        )
    except (InvalidSignature, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise s.SIWCError("invalid_id_token", "ChatGPT identity could not be verified. Please sign in again.") from None

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise s.SIWCError("invalid_id_token", "ChatGPT identity is missing a valid subject claim.")
    if nonce is not None and payload.get("nonce") != nonce:
        raise s.SIWCError("invalid_id_token", "ChatGPT sign-in nonce mismatch. Please sign in again.")
    aud = payload.get("aud")
    azp = payload.get("azp")
    if azp is not None and azp != client_id:
        raise s.SIWCError("invalid_id_token", "ChatGPT identity authorized party mismatch.")
    if isinstance(aud, list) and len(aud) > 1 and azp != client_id:
        raise s.SIWCError("invalid_id_token", "ChatGPT identity audience mismatch.")

    return {
        "subject": sub,
        "account_label": s.mask_account_label(
            payload.get("email") if isinstance(payload.get("email"), str) else None,
            payload.get("name") if isinstance(payload.get("name"), str) else None,
        ),
    }


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _token_exchange(token_endpoint: str, form: dict[str, str]) -> dict[str, Any]:
    s = _siwc()
    try:
        resp = s._http_request(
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
        raise s.SIWCError(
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
        grant_type = str(form.get("grant_type") or "").strip().lower()
        err_code = str(body.get("error") or "").strip().lower()
        oauth_error = err_code if err_code in s.OAUTH_ERROR_ENUM else ("other" if err_code else None)
        logger.warning(
            "SIWC token exchange failed: grant_type=%s http_status=%s oauth_error=%s",
            grant_type or "unknown",
            resp.status_code,
            oauth_error or "none",
        )
        if grant_type == "refresh_token":
            if err_code == "invalid_grant" or resp.status_code == 401:
                raise s.SIWCError(
                    "subscription_reconnect",
                    "Your ChatGPT session expired or was revoked. Please sign in again.",
                    retryable=False,
                    http_status=resp.status_code,
                    oauth_error=oauth_error,
                )
            if err_code == "access_denied" or resp.status_code == 403:
                raise s.SIWCError(
                    "access_denied",
                    "ChatGPT authorization was denied or your plan is not eligible for direct usage.",
                    retryable=False,
                    http_status=resp.status_code,
                    oauth_error=oauth_error,
                )
            raise s.SIWCError(
                "token_exchange_failed",
                f"ChatGPT authentication failed (HTTP {resp.status_code}). Please try again.",
                retryable=resp.status_code >= 500 or resp.status_code == 429,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )

        # Initial authorization_code exchange must never be conflated with session-expiry
        # `subscription_reconnect`; emit exact RFC 6749 reason codes for diagnostics & UI guidance.
        if err_code == "invalid_grant":
            raise s.SIWCError(
                "oauth_code_invalid_grant",
                "ChatGPT authorization code was rejected or expired. Please try signing in again, or verify your ChatGPT Plus/Pro/Team plan eligibility.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        if err_code == "invalid_client":
            raise s.SIWCError(
                "oauth_invalid_client",
                "ChatGPT sign-in client registration was rejected. Please try signing in again.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        if err_code == "unauthorized_client":
            raise s.SIWCError(
                "oauth_unauthorized_client",
                "ChatGPT sign-in is not authorized for this client or account.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        if err_code == "invalid_scope":
            raise s.SIWCError(
                "oauth_invalid_scope",
                "Your ChatGPT account does not support the required direct-access scope.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        if err_code == "access_denied" or resp.status_code == 403:
            raise s.SIWCError(
                "access_denied",
                "ChatGPT authorization was denied or your plan is not eligible for direct usage.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        if resp.status_code == 401:
            raise s.SIWCError(
                "oauth_http_401",
                "ChatGPT rejected the sign-in request (HTTP 401). Please ensure you are signed in with an eligible ChatGPT Plus/Pro/Team account and try again.",
                retryable=False,
                http_status=resp.status_code,
                oauth_error=oauth_error,
            )
        raise s.SIWCError(
            "token_exchange_failed",
            f"ChatGPT authentication failed (HTTP {resp.status_code}). Please try again.",
            retryable=resp.status_code >= 500 or resp.status_code == 429,
            http_status=resp.status_code,
            oauth_error=oauth_error,
        )

    if not isinstance(body.get("access_token"), str) or not body["access_token"].strip():
        raise s.SIWCError(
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
