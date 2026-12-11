"""OS-encrypted credential storage (macOS Keychain & Windows DPAPI) and label masking for SIWC."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from backend.core.failure_logging import failure_logger

logger = failure_logger("backend.services.chatgpt_siwc")


def _siwc():
    from backend.services import chatgpt_siwc

    return chatgpt_siwc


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
        return _siwc().get_data_directory() / ".siwc-vault" / f"{key}.bin"

    def _protect(self, data: bytes) -> bytes:
        ct = _siwc().ctypes
        crypt32 = ct.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ct.windll.kernel32  # type: ignore[attr-defined]
        buf = ct.create_string_buffer(data, len(data))
        blob_in = self._DataBlob(len(data), buf)
        blob_out = self._DataBlob()
        if not crypt32.CryptProtectData(
            ct.byref(blob_in), None, None, None, None, self._CRYPTPROTECT_UI_FORBIDDEN, ct.byref(blob_out)
        ):
            raise RuntimeError("win_dpapi_protect_failed")
        try:
            return ct.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)

    def _unprotect(self, data: bytes) -> bytes:
        ct = _siwc().ctypes
        crypt32 = ct.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ct.windll.kernel32  # type: ignore[attr-defined]
        buf = ct.create_string_buffer(data, len(data))
        blob_in = self._DataBlob(len(data), buf)
        blob_out = self._DataBlob()
        if not crypt32.CryptUnprotectData(
            ct.byref(blob_in), None, None, None, None, self._CRYPTPROTECT_UI_FORBIDDEN, ct.byref(blob_out)
        ):
            raise RuntimeError("win_dpapi_unprotect_failed")
        try:
            return ct.string_at(blob_out.pbData, blob_out.cbData)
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
    s = _siwc()
    if s._test_store_override is not None or s.sys.platform != "win32":
        return None
    try:
        from backend.services.obs.settings import keychain

        return keychain()
    except Exception:  # noqa: BLE001
        return None


def _get_store():
    s = _siwc()
    if s._test_store_override is not None:
        return s._test_store_override
    # Windows generic credentials (WinVaultKeyring / CredWrite) enforce a 2560-byte UTF-16LE
    # blob cap (~1280 ASCII chars), which real OpenAI OIDC SIWC records routinely exceed (#760).
    # Use OS-native per-user DPAPI file encryption as the primary Windows store instead.
    if s.sys.platform == "win32":
        if hasattr(s.ctypes, "windll") and hasattr(s.ctypes.windll, "crypt32"):  # type: ignore[attr-defined]
            return _WindowsDpapiStore()
    try:
        from backend.services.obs.settings import keychain

        return keychain()
    except Exception:  # noqa: BLE001
        pass
    if s.sys.platform == "darwin":
        security_bin = shutil.which("security") or ("/usr/bin/security" if os.path.isfile("/usr/bin/security") else None)
        if security_bin:
            return _MacOSKeychainStore(security_bin)
    raise RuntimeError("credential_store")


def keychain_available() -> bool:
    """True when an OS-encrypted credential store (macOS Keychain / Windows Vault) is available."""
    s = _siwc()
    if s._test_store_override is not None:
        return True
    if s.sys.platform not in ("darwin", "win32"):
        return False
    try:
        s._get_store()
        return True
    except Exception:  # noqa: BLE001
        return False


def _credential_account() -> str:
    from backend.services.obs.settings import credential_id

    return credential_id()


def _service_name(connection_id: str) -> str:
    clean = (connection_id or "chatgpt_subscription").strip() or "chatgpt_subscription"
    return f"AutoClip siwc {clean}"


def _connected_marker(connection_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in connection_id)
    return _siwc().get_data_directory() / f".siwc-connected-{safe}"


def _read_record(connection_id: str) -> Optional[dict[str, Any]]:
    s = _siwc()
    try:
        store = s._get_store()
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
    except s.SIWCError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to read SIWC credentials from OS keychain: %s", type(exc).__name__)
        raise s.SIWCError(
            "keychain_unavailable",
            "Unable to access the system credential store for ChatGPT sign-in.",
            retryable=False,
        ) from None


def _write_record(connection_id: str, record: dict[str, Any]) -> None:
    s = _siwc()
    try:
        store = s._get_store()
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
        raise s.SIWCError(
            "keychain_unavailable",
            "Unable to save ChatGPT sign-in credentials to the system credential store.",
            retryable=False,
        ) from None


def _delete_record(connection_id: str) -> None:
    service = _service_name(connection_id)
    account = _credential_account()
    store = None
    try:
        store = _siwc()._get_store()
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
