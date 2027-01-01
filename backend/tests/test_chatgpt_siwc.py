"""End-to-end tests for Sign in with ChatGPT (SIWC) OAuth, Responses transport, and wiring.

Uses an in-process loopback OIDC + RS256 JWKS + /v1/models + /v1/responses SSE
server with isolated data directories and an in-memory keychain store.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from backend.core.log_redaction import redact_text
from backend.core.openai_responses_transport import (
    ResponsesModalityUnsupportedError,
    ResponsesTransportError,
    build_responses_payload,
    call_responses_stream,
    probe_vision_support,
)
from backend.services import ai_model_settings as ai_models
from backend.services import chatgpt_siwc
from backend.services.provider_validation import fetch_list_for_connection, validate_connection
from backend.services.studio import readiness


class _MemoryKeyring:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str):
        return self.items.get((service, account))

    def set_password(self, service: str, account: str, value: str):
        self.items[(service, account)] = value

    def delete_password(self, service: str, account: str):
        self.items.pop((service, account), None)


def _b64uint(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _generate_rsa_jwk(kid: str = "test-kid-1"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_nums = private_key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _b64uint(pub_nums.n),
        "e": _b64uint(pub_nums.e),
    }
    return private_key, jwk


@pytest.fixture()
def siwc_env(tmp_path, monkeypatch):
    """Spin up an isolated loopback OIDC + /v1/models + /v1/responses test server."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    store = _MemoryKeyring()
    chatgpt_siwc.set_credential_store_for_tests(store)
    chatgpt_siwc.clear_caches_for_tests()

    priv_key, pub_jwk = _generate_rsa_jwk()
    state: dict[str, object] = {
        "issued_client_id": "oaiapp_dyn_12345",
        "access_token": "siwc-access-v1",
        "refresh_token": "siwc-refresh-v1",
        "refresh_count": 0,
        "fail_refresh_invalid_grant": False,
        "responses_520_remaining": 0,
        "responses_401_once": False,
        "reject_images": False,
        "responses_429": False,
        "last_responses_payload": None,
        "last_nonce": None,
        "revoked_tokens": [],
    }

    def sign_id_token(client_id: str, nonce: str | None = None, sub: str = "user-sub-1", email: str = "alice@example.com"):
        now = int(time.time())
        claims = {
            "iss": state["issuer"],
            "aud": client_id,
            "sub": sub,
            "email": email,
            "iat": now,
            "exp": now + 3600,
        }
        if nonce:
            claims["nonce"] = nonce
        h_b64 = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "typ": "JWT", "kid": pub_jwk["kid"]}).encode("utf-8")).rstrip(b"=").decode("ascii")
        p_b64 = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).rstrip(b"=").decode("ascii")
        sig = priv_key.sign(f"{h_b64}.{p_b64}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        s_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
        return f"{h_b64}.{p_b64}.{s_b64}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, status: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path == "/.well-known/openid-configuration":
                issuer = state["issuer"]
                self._json(
                    200,
                    {
                        "issuer": issuer,
                        "authorization_endpoint": f"{issuer}/authorize",
                        "token_endpoint": f"{issuer}/oauth/token",
                        "jwks_uri": f"{issuer}/jwks.json",
                        "revocation_endpoint": f"{issuer}/oauth/revoke",
                    },
                )
                return
            if parsed.path == "/jwks.json":
                self._json(200, {"keys": [pub_jwk]})
                return
            if parsed.path == "/v1/models":
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {state['access_token']}":
                    self._json(401, {"error": {"code": "invalid_token", "message": "expired"}})
                    return
                self._json(
                    200,
                    {
                        "models": [
                            {"slug": "gpt-5", "display_name": "GPT-5", "visibility": "list"},
                            {"slug": "gpt-5-mini", "display_name": "GPT-5 Mini", "visibility": "list"},
                            {"slug": "internal-hidden", "display_name": "Hidden", "visibility": "hide"},
                        ]
                    },
                )
                return
            self.send_error(404)

        def do_POST(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length).decode("utf-8", errors="replace")

            if parsed.path == "/oauth/token":
                form = {k: v[0] for k, v in parse_qs(body).items()}
                grant = form.get("grant_type")
                if grant == "authorization_code":
                    cid = form.get("client_id", "")
                    token = sign_id_token(cid, nonce=state["last_nonce"])
                    self._json(
                        200,
                        {
                            "access_token": state["access_token"],
                            "refresh_token": state["refresh_token"],
                            "expires_in": 3600,
                            "id_token": token,
                            "scope": chatgpt_siwc.SCOPES,
                        },
                    )
                    return
                if grant == "refresh_token":
                    if state["fail_refresh_invalid_grant"]:
                        self._json(400, {"error": "invalid_grant"})
                        return
                    state["refresh_count"] = int(state["refresh_count"]) + 1
                    new_access = f"siwc-access-v{state['refresh_count'] + 1}"
                    new_refresh = f"siwc-refresh-v{state['refresh_count'] + 1}"
                    state["access_token"] = new_access
                    state["refresh_token"] = new_refresh
                    token = sign_id_token(form.get("client_id", ""))
                    self._json(
                        200,
                        {
                            "access_token": new_access,
                            "refresh_token": new_refresh,
                            "expires_in": 3600,
                            "id_token": token,
                        },
                    )
                    return
                self._json(400, {"error": "unsupported_grant_type"})
                return

            if parsed.path == "/oauth/revoke":
                form = {k: v[0] for k, v in parse_qs(body).items()}
                state["revoked_tokens"].append(form.get("token"))
                self._json(200, {"revoked": True})
                return

            if parsed.path == "/v1/responses":
                auth = self.headers.get("Authorization", "")
                if state["responses_401_once"]:
                    state["responses_401_once"] = False
                    self._json(401, {"error": {"code": "token_expired", "message": "expired"}})
                    return
                if auth != f"Bearer {state['access_token']}":
                    self._json(401, {"error": {"code": "invalid_token", "message": "bad token"}})
                    return
                if int(state["responses_520_remaining"]) > 0:
                    state["responses_520_remaining"] = int(state["responses_520_remaining"]) - 1
                    self._json(520, {"error": {"message": "cloudflare transient"}})
                    return
                if state["responses_429"]:
                    self._json(429, {"error": {"code": "usage_limit_reached", "message": "plan limit"}})
                    return

                req_json = json.loads(body)
                state["last_responses_payload"] = req_json
                has_img = any(
                    isinstance(m.get("content"), list)
                    and any(p.get("type") == "input_image" for p in m["content"] if isinstance(p, dict))
                    for m in req_json.get("input") or []
                )
                if has_img and state["reject_images"]:
                    self._json(400, {"error": {"code": "unsupported_modality", "message": "input_image is unsupported"}})
                    return

                wants_json = any(
                    isinstance(m.get("content"), str) and "JSON" in m["content"]
                    for m in req_json.get("input") or []
                )
                if wants_json:
                    sse = (
                        'data: {"type":"response.output_text.delta","delta":"{\\"ok\\":true}"}\n\n'
                        'data: {"type":"response.completed","response":{"model":"gpt-5","usage":{"input_tokens":10,"output_tokens":4}}}\n\n'
                    ).encode("utf-8")
                else:
                    sse = (
                        'data: {"type":"response.output_text.delta","delta":"Hello "}\n\n'
                        'data: {"type":"response.output_text.delta","delta":"OK"}\n\n'
                        'data: {"type":"response.completed","response":{"model":"gpt-5","usage":{"input_tokens":10,"output_tokens":2}}}\n\n'
                    ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(sse)))
                self.end_headers()
                self.wfile.write(sse)
                return

            self.send_error(404)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_port
    issuer = f"http://127.0.0.1:{port}"
    state["issuer"] = issuer
    monkeypatch.setenv("AUTOCLIP_SIWC_ALLOW_LOOPBACK", "1")
    monkeypatch.setenv("AUTOCLIP_SIWC_ISSUER", issuer)
    monkeypatch.setenv("AUTOCLIP_SIWC_API_BASE", f"{issuer}/v1")

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {"store": store, "state": state, "issuer": issuer, "api_base": f"{issuer}/v1", "tmp_path": tmp_path}
    finally:
        server.shutdown()
        server.server_close()
        chatgpt_siwc.clear_caches_for_tests()
        chatgpt_siwc.set_credential_store_for_tests(None)


def _complete_browser_sign_in(siwc_env, connection_id: str = "chatgpt_subscription") -> dict:
    started = chatgpt_siwc.begin_sign_in(connection_id)
    auth_qs = {k: v[0] for k, v in parse_qs(urlsplit(started["auth_url"]).query).items()}
    siwc_env["state"]["last_nonce"] = auth_qs["nonce"]
    cb_url = (
        f"{auth_qs['redirect_uri']}?"
        + urlencode(
            {
                "state": auth_qs["state"],
                "code": "auth-code-xyz",
                "client_id": siwc_env["state"]["issued_client_id"],
            }
        )
    )
    resp = requests.get(cb_url, timeout=5)
    assert resp.status_code == 200
    result = chatgpt_siwc.poll_sign_in(started["attempt_id"])
    return result


def test_siwc_sign_in_keychain_isolation_and_model_list(siwc_env):
    result = _complete_browser_sign_in(siwc_env)
    assert result["status"] == "connected"
    assert result["account_label"] == "a***e@example.com"
    assert [m["id"] for m in result["models"]] == ["gpt-5", "gpt-5-mini"]
    assert result["supports_vision"] is True

    # Verify status exposes only masked account label, never raw tokens or email.
    status = chatgpt_siwc.get_status("chatgpt_subscription")
    assert status["connected"] is True
    assert status["account_label"] == "a***e@example.com"
    assert "alice@example.com" not in json.dumps(status)
    assert "siwc-access-v1" not in json.dumps(status)

    # Save settings and confirm ai-model-settings.json contains zero OAuth secrets.
    doc = ai_models.ModelSettings(
        connections=[
            ai_models.Connection(
                id="chatgpt_subscription",
                name="ChatGPT",
                provider="chatgpt_subscription",
                base_url=siwc_env["api_base"],
                api_key="should-be-stripped",
                supports_vision=True,
            )
        ],
        analysis=ai_models.Assignment(connection_id="chatgpt_subscription", model="gpt-5"),
    )
    ai_models.save(doc)
    raw_file = ai_models.path().read_text(encoding="utf-8")
    assert "should-be-stripped" not in raw_file
    assert "siwc-access-v1" not in raw_file
    assert "siwc-refresh-v1" not in raw_file

    # Readiness treats connected SIWC connection as ready without api_key.
    loaded = ai_models.load()
    assert loaded is not None
    assert readiness._connection_ready(loaded.connections[0]) is True


def test_siwc_cancel_ignores_late_callback(siwc_env):
    started = chatgpt_siwc.begin_sign_in("chatgpt_subscription")
    cancelled = chatgpt_siwc.cancel_sign_in(started["attempt_id"])
    assert cancelled["cancelled"] is True
    polled = chatgpt_siwc.poll_sign_in(started["attempt_id"])
    assert polled["status"] == "expired"
    assert chatgpt_siwc.get_status("chatgpt_subscription")["connected"] is False


def test_siwc_refresh_on_401_and_invalid_grant_marks_reauth(siwc_env):
    _complete_browser_sign_in(siwc_env)
    siwc_env["state"]["responses_401_once"] = True

    res = call_responses_stream(
        api_base=siwc_env["api_base"],
        model="gpt-5",
        input_messages=[{"role": "user", "content": "Say hi"}],
        token_provider=lambda force: chatgpt_siwc.ensure_access_token("chatgpt_subscription", force_refresh=force),
        extra_kwargs={"temperature": 0.9, "max_tokens": 500},
    )
    assert res.content == "Hello OK"
    assert siwc_env["state"]["refresh_count"] == 1
    # Stripped params must never reach /v1/responses; store=False and stream=True are mandatory.
    sent = siwc_env["state"]["last_responses_payload"]
    assert sent["store"] is False
    assert sent["stream"] is True
    assert "temperature" not in sent
    assert "max_tokens" not in sent

    # Now simulate invalid_grant during refresh -> marks needs_reauth while retaining client_id.
    siwc_env["state"]["fail_refresh_invalid_grant"] = True
    with pytest.raises(chatgpt_siwc.SIWCError) as exc_info:
        chatgpt_siwc.ensure_access_token("chatgpt_subscription", force_refresh=True)
    assert exc_info.value.code == "subscription_reconnect"
    status = chatgpt_siwc.get_status("chatgpt_subscription")
    assert status["connected"] is False
    assert status["needs_reauth"] is True
    # Subsequent sign-in must reuse previously registered client_id.
    restarted = chatgpt_siwc.begin_sign_in("chatgpt_subscription")
    qs = {k: v[0] for k, v in parse_qs(urlsplit(restarted["auth_url"]).query).items()}
    assert qs["client_id"] == "oaiapp_dyn_12345"
    chatgpt_siwc.cancel_sign_in(restarted["attempt_id"])


def test_responses_transport_retries_cloudflare_520_and_classifies_429_and_vision_reject(siwc_env):
    _complete_browser_sign_in(siwc_env)

    # 1. Transient HTTP 520 recovers cleanly via bounded retry.
    siwc_env["state"]["responses_520_remaining"] = 1
    res = call_responses_stream(
        api_base=siwc_env["api_base"],
        model="gpt-5",
        input_messages=[{"role": "user", "content": "test"}],
        token_provider=lambda force: chatgpt_siwc.ensure_access_token("chatgpt_subscription", force_refresh=force),
    )
    assert res.content == "Hello OK"

    # 2. Image modality rejection triggers clean ResponsesModalityUnsupportedError & non-blocking probe False.
    siwc_env["state"]["reject_images"] = True
    probe = probe_vision_support(
        access_token=str(siwc_env["state"]["access_token"]),
        model="gpt-5",
        api_base=siwc_env["api_base"],
    )
    assert probe is False
    with pytest.raises(ResponsesModalityUnsupportedError):
        call_responses_stream(
            api_base=siwc_env["api_base"],
            model="gpt-5",
            input_messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}],
            token_provider=lambda force: chatgpt_siwc.ensure_access_token("chatgpt_subscription", force_refresh=force),
        )

    # 3. 429 maps to subscription_quota.
    siwc_env["state"]["reject_images"] = False
    siwc_env["state"]["responses_429"] = True
    with pytest.raises(ResponsesTransportError) as exc_info:
        call_responses_stream(
            api_base=siwc_env["api_base"],
            model="gpt-5",
            input_messages=[{"role": "user", "content": "quota"}],
            token_provider=lambda force: chatgpt_siwc.ensure_access_token("chatgpt_subscription", force_refresh=force),
        )
    assert exc_info.value.code == "subscription_quota"


def test_save_blocks_chatgpt_subscription_for_cover_and_cloud_asr(siwc_env):
    _complete_browser_sign_in(siwc_env)
    conn = ai_models.Connection(id="chatgpt_subscription", name="ChatGPT", provider="chatgpt_subscription")

    with pytest.raises(ValueError, match="AI 生图封面"):
        ai_models.save(
            ai_models.ModelSettings(
                connections=[conn],
                analysis=ai_models.Assignment(connection_id="chatgpt_subscription", model="gpt-5"),
                cover=ai_models.Assignment(connection_id="chatgpt_subscription", model="gpt-5"),
                cover_enabled=True,
            )
        )

    with pytest.raises(ValueError, match="云端语音转写"):
        ai_models.save(
            ai_models.ModelSettings(
                connections=[conn],
                analysis=ai_models.Assignment(connection_id="chatgpt_subscription", model="gpt-5"),
                transcription=ai_models.Transcription(provider="cloud", model="whisper-1", connection_id="chatgpt_subscription"),
            )
        )


def test_validation_and_fetch_list_for_chatgpt_subscription(siwc_env):
    _complete_browser_sign_in(siwc_env)
    conn = ai_models.Connection(id="chatgpt_subscription", name="ChatGPT", provider="chatgpt_subscription")

    fetched = fetch_list_for_connection(conn)
    assert fetched.ok is True
    assert fetched.models == ["gpt-5", "gpt-5-mini"]

    val_ok = validate_connection(conn, "gpt-5", purpose="analysis")
    assert val_ok.ok is True
    assert val_ok.empty_key is False

    val_cover = validate_connection(conn, "gpt-5", purpose="cover")
    assert val_cover.ok is False

    # Disconnect revokes refresh token and clears keychain.
    chatgpt_siwc.disconnect("chatgpt_subscription")
    assert chatgpt_siwc.get_status("chatgpt_subscription")["connected"] is False
    assert "siwc-refresh-v1" in siwc_env["state"]["revoked_tokens"]


def test_log_redaction_strips_oauth_tokens_and_jwts():
    sample = (
        'refresh_token="rt_secret_12345" id_token="eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlMTIzNDU2" '
        'code_verifier=verif_secret_99999'
    )
    cleaned = redact_text(sample)
    assert "rt_secret_12345" not in cleaned
    assert "eyJhbGciOiJSUzI1NiJ9" not in cleaned
    assert "verif_secret_99999" not in cleaned
    assert build_responses_payload(model="gpt-5", input_messages=[{"role": "user", "content": "hi"}])["store"] is False


def test_start_sign_in_endpoint_respects_kill_switch_flag(monkeypatch):
    from fastapi import HTTPException
    from backend.api.v1 import settings as settings_api

    monkeypatch.setenv("AUTOCLIP_FLAGS", "chatgpt_subscription_v1=off")
    with pytest.raises(HTTPException) as exc_info:
        settings_api.start_chatgpt_subscription_sign_in()
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail["code"] == "disabled"


def test_windows_siwc_large_record_uses_dpapi_not_2560_byte_credwrite(tmp_path, monkeypatch):
    """Regression for #760: Windows CredWrite caps generic credentials at 2560 UTF-16LE bytes."""
    from types import SimpleNamespace
    from backend.services.obs import settings as obs_settings

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(chatgpt_siwc, "_test_store_override", None)
    monkeypatch.setattr(chatgpt_siwc.sys, "platform", "win32")

    class _CappedWinVaultKeyring(_MemoryKeyring):
        def set_password(self, service: str, account: str, value: str):
            # WinVaultKeyring encodes password as UTF-16LE and Win32 CredWrite enforces 2560 bytes.
            if len(value.encode("utf-16-le")) > 2560:
                raise RuntimeError("(1783, 'CredWrite', 'The stub received bad data')")
            super().set_password(service, account, value)

    capped_vault = _CappedWinVaultKeyring()
    monkeypatch.setattr(obs_settings, "keychain", lambda: capped_vault)
    monkeypatch.setattr(chatgpt_siwc.ctypes, "windll", SimpleNamespace(crypt32=object()), raising=False)
    monkeypatch.setattr(chatgpt_siwc._WindowsDpapiStore, "_protect", lambda self, data: b"DPAPI:" + data)
    monkeypatch.setattr(
        chatgpt_siwc._WindowsDpapiStore,
        "_unprotect",
        lambda self, data: data[len(b"DPAPI:") :] if data.startswith(b"DPAPI:") else (_ for _ in ()).throw(RuntimeError("bad")),
    )

    large_record = {
        "client_id": "oaiapp_dyn_win_760",
        "access_token": "eyJ" + ("A" * 1600),
        "refresh_token": "rt_" + ("B" * 400),
        "id_token": "eyJ" + ("C" * 1800),
        "expires_at": int(time.time()) + 3600,
        "account_label": "u***@example.com",
    }
    assert len(json.dumps(large_record).encode("utf-16-le")) > 2560

    chatgpt_siwc._write_record("chatgpt_subscription", large_record)
    loaded = chatgpt_siwc._read_record("chatgpt_subscription")
    assert loaded == large_record
    assert capped_vault.items == {}

    chatgpt_siwc._delete_record("chatgpt_subscription")
    assert chatgpt_siwc._read_record("chatgpt_subscription") is None


def test_windows_siwc_migrates_legacy_winvault_record_to_dpapi_and_cleans_up(tmp_path, monkeypatch):
    """Existing small records saved in Windows Credential Manager migrate cleanly into DPAPI."""
    from types import SimpleNamespace
    from backend.services.obs import settings as obs_settings

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(chatgpt_siwc, "_test_store_override", None)
    monkeypatch.setattr(chatgpt_siwc.sys, "platform", "win32")

    legacy_vault = _MemoryKeyring()
    monkeypatch.setattr(obs_settings, "keychain", lambda: legacy_vault)
    monkeypatch.setattr(chatgpt_siwc.ctypes, "windll", SimpleNamespace(crypt32=object()), raising=False)
    monkeypatch.setattr(chatgpt_siwc._WindowsDpapiStore, "_protect", lambda self, data: b"DPAPI:" + data)
    monkeypatch.setattr(
        chatgpt_siwc._WindowsDpapiStore,
        "_unprotect",
        lambda self, data: data[len(b"DPAPI:") :] if data.startswith(b"DPAPI:") else (_ for _ in ()).throw(RuntimeError("bad")),
    )

    legacy_record = {
        "client_id": "oaiapp_legacy",
        "access_token": "small-token",
        "refresh_token": "small-refresh",
    }
    service = chatgpt_siwc._service_name("chatgpt_subscription")
    account = chatgpt_siwc._credential_account()
    legacy_vault.set_password(service, account, json.dumps(legacy_record))

    # Reading migrates from legacy WinVaultKeyring into DPAPI store and removes the old entry.
    loaded = chatgpt_siwc._read_record("chatgpt_subscription")
    assert loaded == legacy_record
    assert legacy_vault.get_password(service, account) is None

    # Deleting removes both DPAPI and any re-seeded legacy entry.
    legacy_vault.set_password(service, account, json.dumps(legacy_record))
    chatgpt_siwc._delete_record("chatgpt_subscription")
    assert chatgpt_siwc._read_record("chatgpt_subscription") is None
    assert legacy_vault.get_password(service, account) is None


def test_responses_sse_handles_missing_content_type_and_utf8_without_charset(monkeypatch):
    """Regression for #771 / #759: missing Content-Type caused TypeError in iter_lines(decode_unicode=True),
    and text/event-stream without charset caused ISO-8859-1 mojibake on UTF-8 Chinese text.
    """
    import io
    from backend.core import openai_responses_transport as ort

    def _make_resp(content_type: str, body: bytes) -> requests.Response:
        resp = requests.Response()
        resp.status_code = 200
        if content_type is not None:
            resp.headers["content-type"] = content_type
        resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)
        resp.raw = io.BytesIO(body)
        resp.raw.decode_content = True
        resp._content = False
        return resp

    # 1. Missing Content-Type -> encoding=None; must not raise TypeError on bytes.rstrip("\r").
    sse_ok = (
        b'data: {"type":"response.output_text.delta","delta":"OK"}\n\n'
        b'data: {"type":"response.completed","response":{"id":"r1","model":"gpt-6.2-sol","output_text":"OK"}}\n\n'
    )
    monkeypatch.setattr(ort.requests, "post", lambda *a, **kw: _make_resp("", sse_ok))
    res = call_responses_stream(
        api_base="https://api.openai.com/v1",
        model="gpt-6.2-sol",
        input_messages=[{"role": "user", "content": "Reply OK."}],
        token_provider=lambda _force: "tok-test",
    )
    assert res.content == "OK"
    assert res.model == "gpt-6.2-sol"

    # 2. text/event-stream without charset -> must decode as UTF-8, not ISO-8859-1 mojibake.
    sse_zh = (
        'data: {"type":"response.output_text.delta","delta":"精彩片段分析完成"}\n\n'
        'data: {"type":"response.completed","response":{"id":"r2","model":"gpt-6.2-sol"}}\n\n'
    ).encode("utf-8")
    monkeypatch.setattr(ort.requests, "post", lambda *a, **kw: _make_resp("text/event-stream", sse_zh))
    res_zh = call_responses_stream(
        api_base="https://api.openai.com/v1",
        model="gpt-6.2-sol",
        input_messages=[{"role": "user", "content": "你好"}],
        token_provider=lambda _force: "tok-test",
    )
    assert res_zh.content == "精彩片段分析完成"

    # 3. Variant event shapes: response.done + object delta + output_text.done fallback.
    sse_variant = (
        b'data: {"type":"response.output_text.delta","delta":{"text":"Hi "}}\n\n'
        b'data: {"type":"response.output_text.done","text":"Hi there"}\n\n'
        b'data: {"type":"response.done","response":{"id":"r3","model":"gpt-6.2-sol","status":"completed"}}\n\n'
    )
    monkeypatch.setattr(ort.requests, "post", lambda *a, **kw: _make_resp("text/event-stream; charset=utf-8", sse_variant))
    res_var = call_responses_stream(
        api_base="https://api.openai.com/v1",
        model="gpt-6.2-sol",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _force: "tok-test",
    )
    assert res_var.content == "Hi "


def test_siwc_validation_and_provider_classify_http_and_sse_errors_accurately(siwc_env, monkeypatch):
    """Regression for #771: HTTP 404/403/400 and SSE response.failed must preserve real error classification."""
    import io
    from backend.core import openai_responses_transport as ort
    from backend.core.llm_providers import ChatGPTSubscriptionProvider
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception

    _complete_browser_sign_in(siwc_env)
    conn = ai_models.Connection(id="chatgpt_subscription", name="ChatGPT", provider="chatgpt_subscription")

    def _json_resp(status: int, payload: dict) -> requests.Response:
        resp = requests.Response()
        resp.status_code = status
        resp.headers["content-type"] = "application/json"
        resp.encoding = "utf-8"
        resp._content = json.dumps(payload).encode("utf-8")
        return resp

    # 1. HTTP 404 model_not_found must classify as model_not_found (not connection).
    monkeypatch.setattr(
        ort.requests,
        "post",
        lambda *a, **kw: _json_resp(404, {"error": {"code": "model_not_found", "message": "The model does not exist"}}),
    )
    val_404 = validate_connection(conn, "gpt-6.2-sol", purpose="analysis")
    assert val_404.ok is False
    assert val_404.error_type == "model_not_found"
    assert val_404.http_status == 404

    # 2. ChatGPTSubscriptionProvider.call preserves model_not_found on SSE response.failed instead of unknown.
    sse_failed = (
        b'data: {"type":"response.failed","response":{"error":{"code":"model_not_found","message":"The model gpt-6.2-sol does not exist"}}}\n\n'
    )

    def _sse_failed_resp(*a, **kw) -> requests.Response:
        resp = requests.Response()
        resp.status_code = 200
        resp.headers["content-type"] = "text/event-stream; charset=utf-8"
        resp.encoding = "utf-8"
        resp.raw = io.BytesIO(sse_failed)
        resp.raw.decode_content = True
        resp._content = False
        return resp

    monkeypatch.setattr(ort.requests, "post", _sse_failed_resp)
    prov = ChatGPTSubscriptionProvider(model_name="gpt-6.2-sol", connection_id="chatgpt_subscription")
    with pytest.raises(Exception) as exc_info:
        prov.call("hello")
    assert classify_exception(exc_info.value).error_type is UpstreamErrorType.MODEL_NOT_FOUND

    # 3. network_error classifies as CONNECTION instead of collapsing to unknown.
    monkeypatch.setattr(
        ort,
        "call_responses_stream",
        lambda **kw: (_ for _ in ()).throw(ResponsesTransportError("network_error", "Could not reach ChatGPT.", retryable=True)),
    )
    with pytest.raises(Exception) as net_exc:
        prov.call("hello")
    assert classify_exception(net_exc.value).error_type is UpstreamErrorType.CONNECTION


def test_model_registry_discover_uses_live_siwc_models_when_connected(siwc_env, monkeypatch):
    """Regression for #771 Part 2: /ai-models/discover must return live account models for connected SIWC."""
    import asyncio
    from backend.core import model_registry as registry

    async def _no_remote_metadata():
        return None

    monkeypatch.setattr(registry, "_ensure_metadata", _no_remote_metadata)
    # Override mock server models to newer GPT-6.x slugs absent from static provider_presets.json.
    monkeypatch.setattr(
        chatgpt_siwc,
        "list_models",
        lambda _cid="chatgpt_subscription": [
            {"id": "gpt-6.2-sol", "display_name": "GPT-6.2 Sol"},
            {"id": "gpt-6.2-astra", "display_name": "GPT-6.2 Astra"},
            {"id": "gpt-6.1-terra", "display_name": "GPT-6.1 Terra"},
        ],
    )
    conn = ai_models.Connection(
        id="chatgpt_subscription",
        name="ChatGPT",
        provider="chatgpt_subscription",
        base_url=siwc_env["api_base"],
    )

    # Disconnected -> preview catalog fallback.
    disconnected = asyncio.run(registry.discover(conn, refresh=True))
    assert disconnected["source"] == "catalog"
    assert disconnected.get("preview") is True

    # Connected -> live account models with analysis=True and kind='language'.
    _complete_browser_sign_in(siwc_env)
    live = asyncio.run(registry.discover(conn, refresh=True))
    assert live["source"] == "live"
    assert not live.get("preview")
    ids = [m["id"] for m in live["models"]]
    assert ids == ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra"]
    assert all(m["analysis"] is True and m["kind"] == "language" for m in live["models"])


@pytest.mark.parametrize("exc_cls_name", ["JobStopped", "ProjectDeleted", "ServiceRestarted"])
def test_responses_stream_propagates_cancellation_exceptions_unchanged(siwc_env, monkeypatch, exc_cls_name):
    """Regression: cancellation raised during SSE parsing must not be wrapped as ResponsesTransportError."""
    import io
    import requests
    from backend.core import openai_responses_transport as ort
    from backend.core import project_cancellation

    _complete_browser_sign_in(siwc_env)
    exc_cls = getattr(project_cancellation, exc_cls_name)

    def _sse_resp(*a, **kw) -> requests.Response:
        resp = requests.Response()
        resp.status_code = 200
        resp.headers["content-type"] = "text/event-stream; charset=utf-8"
        resp.encoding = "utf-8"
        resp.raw = io.BytesIO(b'data: {"type":"response.output_text.delta","delta":"hi"}\n\n')
        resp.raw.decode_content = True
        resp._content = False
        return resp

    monkeypatch.setattr(ort.requests, "post", _sse_resp)
    monkeypatch.setattr(
        project_cancellation,
        "checkpoint",
        lambda *_a, **_kw: (_ for _ in ()).throw(exc_cls() if exc_cls_name == "ServiceRestarted" else exc_cls("stopped")),
    )
    with pytest.raises(exc_cls):
        ort.call_responses_stream(
            api_base=siwc_env["api_base"],
            model="gpt-5.4-mini",
            input_messages=[{"role": "user", "content": "hi"}],
            token_provider=lambda _force: "tok-test",
        )


def test_siwc_ai_models_test_with_vision_uses_oauth_responses_transport(siwc_env, monkeypatch):
    """Regression for #870: /ai-models/test with vision=True must preserve oauth_siwc auth instead of hitting /chat/completions with an empty key."""
    import urllib.error
    import urllib.request
    from backend.api.v1.settings import ConnectionTestRequest, test_connection_assignment
    from backend.core import openai_responses_transport as ort

    _complete_browser_sign_in(siwc_env)
    conn = ai_models.Connection(
        id="chatgpt_subscription",
        name="ChatGPT",
        provider="chatgpt_subscription",
        base_url=siwc_env["api_base"],
    )

    # Any accidental call to urllib /chat/completions with an empty Bearer token simulates real OpenAI HTTP 401.
    def _fail_401(req, *args, **kwargs):
        raise urllib.error.HTTPError(
            req.full_url,
            401,
            "Unauthorized",
            {},
            io.BytesIO(b'{"error":{"code":"invalid_api_key","message":"Incorrect API key provided"}}'),
        )

    import io
    monkeypatch.setattr(urllib.request, "urlopen", _fail_401)

    seen_calls: list[dict] = []

    def _fake_responses_stream(*, api_base, model, input_messages, token_provider, **kwargs):
        tok = token_provider(False)
        assert tok, "SIWC bearer token must be resolved via token_provider"
        seen_calls.append({"api_base": api_base, "model": model, "input_messages": input_messages})
        # Vision color test asks for JSON with {"color":"red"}
        content_str = json.dumps(input_messages)
        if "dominant color" in content_str:
            return ort.ResponsesResult(content='{"color":"red"}', model=model)
        return ort.ResponsesResult(content='{"ok": true}', model=model)

    monkeypatch.setattr(ort, "call_responses_stream", _fake_responses_stream)

    body = ConnectionTestRequest(
        connection=conn,
        model="gpt-5",
        purpose="analysis",
        vision=True,
    )
    payload = test_connection_assignment(body)
    assert payload["ok"] is True, payload
    assert payload["success"] is True, payload
    assert any("dominant color" in json.dumps(c["input_messages"]) for c in seen_calls)

    # When the SIWC channel rejects multimodal images, return vision_unsupported (never invalid_key).
    def _reject_vision(*, api_base, model, input_messages, token_provider, **kwargs):
        if "dominant color" in json.dumps(input_messages):
            raise ort.ResponsesModalityUnsupportedError("image input not supported", http_status=400)
        return ort.ResponsesResult(content='{"ok": true}', model=model)

    monkeypatch.setattr(ort, "call_responses_stream", _reject_vision)
    rejected = test_connection_assignment(body)
    assert rejected["ok"] is False
    assert rejected["error_type"] == "vision_unsupported"


def test_siwc_poll_sign_in_concurrent_and_repeat_polls_do_not_return_expired(siwc_env, monkeypatch):
    """Regression for #870: overlapping poll during token exchange or a trailing poll must never report attempt_expired."""
    started = chatgpt_siwc.begin_sign_in("chatgpt_subscription")
    attempt_id = started["attempt_id"]
    auth_qs = {k: v[0] for k, v in parse_qs(urlsplit(started["auth_url"]).query).items()}
    siwc_env["state"]["last_nonce"] = auth_qs["nonce"]
    callback_url = (
        f"{auth_qs['redirect_uri']}?"
        + urlencode(
            {
                "code": "auth-code-race",
                "state": auth_qs["state"],
                "client_id": siwc_env["state"]["issued_client_id"],
            }
        )
    )
    cb = requests.get(callback_url, timeout=5)
    assert cb.status_code == 200

    entered = threading.Event()
    release = threading.Event()
    real_exchange = chatgpt_siwc._token_exchange

    def _slow_exchange(url, payload):
        entered.set()
        assert release.wait(timeout=5)
        return real_exchange(url, payload)

    monkeypatch.setattr(chatgpt_siwc, "_token_exchange", _slow_exchange)

    first_result: dict = {}

    def _run_first():
        first_result.update(chatgpt_siwc.poll_sign_in(attempt_id))

    t1 = threading.Thread(target=_run_first)
    t1.start()
    assert entered.wait(timeout=5)

    # Concurrent poll while token exchange is in flight must return pending, NOT expired.
    concurrent = chatgpt_siwc.poll_sign_in(attempt_id)
    assert concurrent == {"status": "pending"}

    release.set()
    t1.join(timeout=10)
    assert first_result.get("status") == "connected"

    # A trailing poll shortly after completion must replay the connected result, NOT attempt_expired.
    repeat = chatgpt_siwc.poll_sign_in(attempt_id)
    assert repeat.get("status") == "connected"
    assert repeat.get("connection_id") == "chatgpt_subscription"


@pytest.mark.parametrize(
    ("http_status", "oauth_error", "expected_code", "expected_oauth_error"),
    [
        (400, "invalid_grant", "oauth_code_invalid_grant", "invalid_grant"),
        (401, "invalid_client", "oauth_invalid_client", "invalid_client"),
        (401, "unauthorized_client", "oauth_unauthorized_client", "unauthorized_client"),
        (400, "invalid_scope", "oauth_invalid_scope", "invalid_scope"),
        (401, "", "oauth_http_401", None),
        (403, "access_denied", "access_denied", "access_denied"),
        (400, "unknown_vendor_code", "token_exchange_failed", "other"),
    ],
)
def test_siwc_authorization_code_errors_never_report_subscription_reconnect(
    siwc_env,
    monkeypatch,
    http_status,
    oauth_error,
    expected_code,
    expected_oauth_error,
):
    """v1.8.6 PR-1: initial authorization_code failures emit exact RFC 6749 codes, never subscription_reconnect."""
    from types import SimpleNamespace

    from backend.core import llm_emit
    from backend.core.event_catalog import validate_event

    emitted: list[tuple[str, dict]] = []
    monkeypatch.setattr(llm_emit, "_submit_event", lambda ev, props: emitted.append((ev, dict(props))))

    started = chatgpt_siwc.begin_sign_in("chatgpt_subscription", surface="home_setup")
    attempt_id = started["attempt_id"]
    auth_qs = {k: v[0] for k, v in parse_qs(urlsplit(started["auth_url"]).query).items()}
    callback_url = (
        f"{auth_qs['redirect_uri']}?"
        + urlencode(
            {
                "code": "auth-code-err",
                "state": auth_qs["state"],
                "client_id": "oaiapp_pending_broken",
            }
        )
    )
    assert requests.get(callback_url, timeout=5).status_code == 200

    real_http = chatgpt_siwc._http_request

    def _fake_http(method, url, **kwargs):
        if method == "POST" and url.endswith("/oauth/token"):
            payload = {"error": oauth_error} if oauth_error else {}
            return SimpleNamespace(status_code=http_status, json=lambda: payload)
        return real_http(method, url, **kwargs)

    monkeypatch.setattr(chatgpt_siwc, "_http_request", _fake_http)

    polled = chatgpt_siwc.poll_sign_in(attempt_id)
    assert polled["status"] == "error"
    assert polled["reason"] == expected_code
    assert polled["reason"] != "subscription_reconnect"

    # Dirty unactivated pending client_id draft must be cleaned up so next retry starts fresh.
    assert chatgpt_siwc._read_record("chatgpt_subscription") is None
    restarted = chatgpt_siwc.begin_sign_in("chatgpt_subscription")
    restarted_qs = {k: v[0] for k, v in parse_qs(urlsplit(restarted["auth_url"]).query).items()}
    assert restarted_qs["client_id"] == chatgpt_siwc.DEFAULT_CLIENT_ID
    assert restarted_qs.get("agent_name_hint") == chatgpt_siwc.APP_NAME_HINT
    chatgpt_siwc.cancel_sign_in(restarted["attempt_id"])

    started_events = [props for ev, props in emitted if ev == "chatgpt_oauth_started"]
    assert started_events and started_events[0]["surface"] == "home_setup"
    assert validate_event("chatgpt_oauth_started", started_events[0]) == []

    finished_events = [props for ev, props in emitted if ev == "chatgpt_oauth_finished" and props.get("outcome") == "error"]
    assert finished_events
    ev_props = finished_events[-1]
    assert validate_event("chatgpt_oauth_finished", ev_props) == []
    assert ev_props["error_code"] == expected_code
    assert ev_props["callback_received"] is True
    assert ev_props["has_callback_client_id"] is True
    assert ev_props["http_status"] == http_status
    assert ev_props["stage"] == "token_exchange"
    if expected_oauth_error is not None:
        assert ev_props["oauth_error"] == expected_oauth_error
    else:
        assert "oauth_error" not in ev_props


def test_siwc_pending_draft_ignored_by_begin_sign_in_while_connected_record_preserved(siwc_env):
    """A stale status='pending' draft must not hijack begin_sign_in, whereas connected/needs_reauth preserves client_id."""
    chatgpt_siwc._write_record("chatgpt_subscription", {"client_id": "oaiapp_stale_pending", "status": "pending"})
    started = chatgpt_siwc.begin_sign_in("chatgpt_subscription")
    qs = {k: v[0] for k, v in parse_qs(urlsplit(started["auth_url"]).query).items()}
    assert qs["client_id"] == chatgpt_siwc.DEFAULT_CLIENT_ID
    assert qs.get("agent_name_hint") == chatgpt_siwc.APP_NAME_HINT
    chatgpt_siwc.cancel_sign_in(started["attempt_id"])


