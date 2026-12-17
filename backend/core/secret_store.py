"""OS-level encrypted secret storage for local API keys (Windows DPAPI / macOS Keychain / 0600 file).

Design principles:
- Zero third-party OS-binding dependencies (portable Python friendly):
  - Windows: stdlib ``ctypes`` calling ``crypt32.dll`` ``CryptProtectData`` / ``CryptUnprotectData`` (DPAPI).
  - macOS: macOS Keychain master wrapping key via ``/usr/bin/security`` + AES-256-GCM envelope
    (single Keychain entry avoids per-key authorization prompts across 17+ provider keys).
  - Linux / Docker / Headless / CI: graceful fallback to a ``0600`` data-dir keyfile + AES-256-GCM.
- Self-describing ciphertext envelopes (``enc:v1:<backend>:<b64>``):
  - Idempotent ``seal_secret`` (never double-encrypts).
  - Transparent legacy plaintext pass-through on ``unseal_secret``.
  - Corrupted/unreadable ciphertext returns ``""`` with a sanitized warning (never crashes startup).
- Test & environment isolation:
  - ``AUTOCLIP_SECRET_STORE_MODE`` supports ``auto`` (default), ``dpapi``, ``keychain``, ``file``, ``plain``.
  - In ``auto`` mode, pytest / CI environments automatically select ``file`` mode so tests never touch
    or prompt the host OS Keychain.
"""
from __future__ import annotations

import base64
import ctypes
import logging
import os
import secrets
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.core.path_utils import get_data_directory

logger = logging.getLogger(__name__)


class SecretStoreError(RuntimeError):
    """Raised when sealing a secret fails in a non-plain mode (never falls back to plaintext)."""


ENVELOPE_PREFIX = "enc:v1:"
DPAPI_PREFIX = "enc:v1:dpapi:"
KEYCHAIN_AES_PREFIX = "enc:v1:kc-aes:"
FILE_AES_PREFIX = "enc:v1:file:"

KEYCHAIN_SERVICE = "com.autoclip.secret-store"
KEYCHAIN_ACCOUNT = "master-key-v1"
KEYFILE_NAME = ".secret-store.key"

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_KEY_BYTES = 32
_NONCE_BYTES = 12

_lock = threading.RLock()
_cached_keychain_key: Optional[bytes] = None
_cached_file_keys: dict[str, bytes] = {}


def clear_cache() -> None:
    """Clear in-memory cached wrapping keys (useful for tests switching data directories)."""
    global _cached_keychain_key
    with _lock:
        _cached_keychain_key = None
        _cached_file_keys.clear()


def is_sealed(value: Optional[str]) -> bool:
    """Return True if ``value`` is already an ``enc:v1:...`` sealed envelope."""
    return isinstance(value, str) and value.startswith(ENVELOPE_PREFIX)


def _is_ci_or_test_env() -> bool:
    return bool(
        os.getenv("PYTEST_CURRENT_TEST")
        or os.getenv("CI", "").strip().lower() in {"1", "true", "yes"}
    )


def active_backend_mode() -> str:
    """Resolve the active sealing backend: ``dpapi`` | ``keychain`` | ``file`` | ``plain``."""
    raw = (os.getenv("AUTOCLIP_SECRET_STORE_MODE") or "auto").strip().lower()
    if raw in {"dpapi", "keychain", "file", "plain"}:
        return raw
    # auto mode
    if _is_ci_or_test_env():
        return "file"
    if sys.platform == "win32":
        return "dpapi"
    if sys.platform == "darwin":
        return "keychain"
    return "file"


# ---------------------------------------------------------------------------
# AES-256-GCM helper (shared by macOS Keychain master-key & 0600 file backend)
# ---------------------------------------------------------------------------

def _aes_seal(key: bytes, plaintext: str, *, aad: bytes) -> str:
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad)
    return base64.b64encode(nonce + ct).decode("ascii")


def _aes_unseal(key: bytes, token: str, *, aad: bytes) -> str:
    raw = base64.b64decode(token.encode("ascii"), validate=True)
    if len(raw) <= _NONCE_BYTES + 16:
        raise ValueError("ciphertext too short")
    nonce, ct = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    plain = AESGCM(key).decrypt(nonce, ct, aad)
    return plain.decode("utf-8")


# ---------------------------------------------------------------------------
# Backend 1: Windows DPAPI (ctypes -> crypt32.dll, zero third-party deps)
# ---------------------------------------------------------------------------

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is only available on Windows")
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    in_blob = _DATA_BLOB(len(data), buf)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "AutoClip API Key",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is only available on Windows")
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    in_blob = _DATA_BLOB(len(data), buf)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


# ---------------------------------------------------------------------------
# Backend 2: macOS Keychain master wrapping key (/usr/bin/security)
# ---------------------------------------------------------------------------

def _keychain_read_master_key() -> Optional[bytes]:
    proc = subprocess.run(
        [
            "/usr/bin/security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0:
        return None
    raw = (proc.stdout or "").strip()
    if not raw:
        return None
    decoded = base64.b64decode(raw.encode("ascii"), validate=True)
    if len(decoded) != _KEY_BYTES:
        raise ValueError("invalid keychain master key length")
    return decoded


def _keychain_write_master_key(key: bytes) -> None:
    encoded = base64.b64encode(key).decode("ascii")
    proc = subprocess.run(
        [
            "/usr/bin/security",
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            encoded,
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0:
        raise OSError(f"security add-generic-password failed (rc={proc.returncode})")


def _get_or_create_keychain_master_key() -> bytes:
    global _cached_keychain_key
    with _lock:
        if _cached_keychain_key is not None:
            return _cached_keychain_key
        existing = _keychain_read_master_key()
        if existing is not None:
            _cached_keychain_key = existing
            return existing
        fresh = secrets.token_bytes(_KEY_BYTES)
        _keychain_write_master_key(fresh)
        _cached_keychain_key = fresh
        return fresh


# ---------------------------------------------------------------------------
# Backend 3: 0600 data-dir keyfile (Linux / Docker / Headless / Fallback)
# ---------------------------------------------------------------------------

def _keyfile_path(data_dir: Optional[Path] = None) -> Path:
    base = data_dir if data_dir is not None else get_data_directory()
    return Path(base) / KEYFILE_NAME


def _get_or_create_file_master_key(data_dir: Optional[Path] = None) -> bytes:
    target = _keyfile_path(data_dir)
    cache_key = str(target.resolve())
    with _lock:
        if cache_key in _cached_file_keys:
            return _cached_file_keys[cache_key]
        if target.exists():
            raw = target.read_text(encoding="utf-8").strip()
            decoded = base64.b64decode(raw.encode("ascii"), validate=True)
            if len(decoded) == _KEY_BYTES:
                _cached_file_keys[cache_key] = decoded
                return decoded
        fresh = secrets.token_bytes(_KEY_BYTES)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(base64.b64encode(fresh).decode("ascii"))
            os.replace(temp, target)
            try:
                os.chmod(target, 0o600)
            except OSError:
                pass
        finally:
            temp.unlink(missing_ok=True)
        _cached_file_keys[cache_key] = fresh
        return fresh


# ---------------------------------------------------------------------------
# Public API: seal_secret / unseal_secret
# ---------------------------------------------------------------------------

def seal_secret(plaintext: Optional[str], *, data_dir: Optional[Path] = None) -> str:
    """Encrypt a plaintext API key into an ``enc:v1:...`` envelope.

    - Empty strings return ``""``.
    - Already-sealed envelopes are returned unchanged (idempotent).
    - If the preferred OS backend (DPAPI / Keychain) fails, gracefully falls back to
      the ``0600`` local file backend so saving settings never fails.
    """
    if not plaintext:
        return ""
    if is_sealed(plaintext):
        return plaintext

    mode = active_backend_mode()
    if mode == "plain":
        return plaintext

    if mode == "dpapi":
        try:
            protected = _dpapi_protect(plaintext.encode("utf-8"))
            return DPAPI_PREFIX + base64.b64encode(protected).decode("ascii")
        except Exception as exc:  # noqa: BLE001
            logger.warning("DPAPI seal unavailable (%s); falling back to 0600 file store", type(exc).__name__)

    if mode == "keychain":
        try:
            key = _get_or_create_keychain_master_key()
            return KEYCHAIN_AES_PREFIX + _aes_seal(key, plaintext, aad=b"autoclip:kc-aes:v1")
        except Exception as exc:  # noqa: BLE001
            logger.warning("macOS Keychain seal unavailable (%s); falling back to 0600 file store", type(exc).__name__)

    try:
        key = _get_or_create_file_master_key(data_dir=data_dir)
        return FILE_AES_PREFIX + _aes_seal(key, plaintext, aad=b"autoclip:file:v1")
    except Exception as exc:  # noqa: BLE001
        logger.error("0600 file seal failed (%s); refusing to fall back to plaintext", type(exc).__name__)
        raise SecretStoreError(f"Failed to seal secret ({type(exc).__name__})") from exc


def unseal_secret(value: Optional[str], *, data_dir: Optional[Path] = None) -> str:
    """Decrypt an ``enc:v1:...`` envelope back to plaintext.

    - Empty / None returns ``""``.
    - Legacy plaintext (no ``enc:v1:`` prefix) is returned as-is.
    - Corrupted, tampered, or undecryptable envelopes log a warning and return ``""``
      (never raises or crashes settings load).
    """
    if not value:
        return ""
    if not is_sealed(value):
        return value

    try:
        if value.startswith(DPAPI_PREFIX):
            raw = base64.b64decode(value[len(DPAPI_PREFIX):].encode("ascii"), validate=True)
            return _dpapi_unprotect(raw).decode("utf-8")
        if value.startswith(KEYCHAIN_AES_PREFIX):
            key = _cached_keychain_key or _keychain_read_master_key()
            if key is None:
                logger.warning("macOS Keychain master key missing; cannot unseal secret")
                return ""
            return _aes_unseal(key, value[len(KEYCHAIN_AES_PREFIX):], aad=b"autoclip:kc-aes:v1")
        if value.startswith(FILE_AES_PREFIX):
            target = _keyfile_path(data_dir)
            if not target.exists():
                logger.warning("Secret store keyfile missing; cannot unseal secret")
                return ""
            key = _get_or_create_file_master_key(data_dir=data_dir)
            return _aes_unseal(key, value[len(FILE_AES_PREFIX):], aad=b"autoclip:file:v1")
        logger.warning("Unknown secret envelope scheme; ignoring unreadable value")
        return ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to unseal stored secret (%s); treating as empty", type(exc).__name__)
        return ""


def _atomic_write_json_0600(target: Path, data: dict) -> None:
    import json

    temp = target.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def migrate_plaintext_secrets_on_startup(data_dir: Optional[Path] = None) -> dict[str, bool]:
    """One-time startup migration: seal any legacy plaintext API keys in settings.json and ai-model-settings.json.

    Read paths (``ai_model_settings.load()``, ``settings._load_raw_settings()``) remain strictly
    read-only; disk migration happens only here at startup or on explicit user saves.
    """
    import json

    outcome = {"settings_migrated": False, "ai_models_migrated": False}
    if active_backend_mode() == "plain":
        return outcome

    base = Path(data_dir) if data_dir is not None else get_data_directory()

    # 1. Migrate legacy plaintext api.api_keys in settings.json
    settings_file = base / "settings.json"
    if settings_file.exists():
        try:
            doc = json.loads(settings_file.read_text(encoding="utf-8"))
            api = doc.get("api") if isinstance(doc, dict) else None
            keys = api.get("api_keys") if isinstance(api, dict) else None
            if isinstance(keys, dict):
                changed = False
                sealed_keys = {}
                for field_name, val in keys.items():
                    if isinstance(val, str) and val and not is_sealed(val):
                        sealed = seal_secret(val, data_dir=base)
                        sealed_keys[field_name] = sealed
                        if sealed != val:
                            changed = True
                    else:
                        sealed_keys[field_name] = val
                if changed:
                    _atomic_write_json_0600(settings_file, {**doc, "api": {**api, "api_keys": sealed_keys}})
                    outcome["settings_migrated"] = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping settings.json startup secret migration (%s)", type(exc).__name__)

    # 2. Migrate legacy plaintext connections[*].api_key in ai-model-settings.json
    ai_file = base / "ai-model-settings.json"
    if ai_file.exists():
        try:
            doc = json.loads(ai_file.read_text(encoding="utf-8"))
            conns = doc.get("connections") if isinstance(doc, dict) else None
            if isinstance(conns, list):
                changed = False
                sealed_conns = []
                for conn in conns:
                    if isinstance(conn, dict) and isinstance(conn.get("api_key"), str) and conn["api_key"] and not is_sealed(conn["api_key"]):
                        sealed = seal_secret(conn["api_key"], data_dir=base)
                        sealed_conns.append({**conn, "api_key": sealed})
                        if sealed != conn["api_key"]:
                            changed = True
                    else:
                        sealed_conns.append(conn)
                if changed:
                    _atomic_write_json_0600(ai_file, {**doc, "connections": sealed_conns})
                    outcome["ai_models_migrated"] = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping ai-model-settings.json startup secret migration (%s)", type(exc).__name__)

    return outcome

