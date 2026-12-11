"""Contract tests for macOS Developer ID signing, Hardened Runtime, and notarization."""
from __future__ import annotations

import base64
import csv
import hashlib
import importlib.util
import io
import os
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENTITLEMENTS_PATH = ROOT / "src-tauri" / "entitlements.plist"
SIGN_HELPER_PATH = ROOT / "scripts" / "lib" / "macos_sign_notarize.sh"
BUILD_SCRIPT_PATH = ROOT / "scripts" / "build_macos_arm.sh"
WHEEL_SIGNER_PATH = ROOT / "scripts" / "sign_macos_wheels.py"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "desktop-build.yml"


def _load_wheel_signer_module():
    spec = importlib.util.spec_from_file_location("sign_macos_wheels", WHEEL_SIGNER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pep427_hash(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _build_synthetic_wheel(
    wheel_path: Path,
    entries: list[tuple[str, bytes, int]],
    dist_info_dir: str = "demo-1.0.0.dist-info",
) -> None:
    record_rel = f"{dist_info_dir}/RECORD"
    record_buf = io.StringIO()
    writer = csv.writer(record_buf, lineterminator="\n")
    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content, mode in entries:
            info = zipfile.ZipInfo(rel_path)
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, content)
            writer.writerow([rel_path, _pep427_hash(content), str(len(content))])
        writer.writerow([record_rel, "", ""])
        rec_info = zipfile.ZipInfo(record_rel)
        rec_info.external_attr = (0o100000 | 0o644) << 16
        rec_info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(rec_info, record_buf.getvalue().encode("utf-8"))


class MacOSSigningContractTests(unittest.TestCase):
    def test_entitlements_plist_minimal_hardened_runtime(self):
        self.assertTrue(ENTITLEMENTS_PATH.is_file(), f"Missing {ENTITLEMENTS_PATH}")
        with ENTITLEMENTS_PATH.open("rb") as fh:
            data = plistlib.load(fh)

        self.assertIsInstance(data, dict)
        self.assertIs(data.get("com.apple.security.cs.allow-jit"), True)
        self.assertIs(data.get("com.apple.security.cs.allow-unsigned-executable-memory"), True)
        self.assertIs(data.get("com.apple.security.cs.disable-library-validation"), True)
        self.assertNotIn("com.apple.security.app-sandbox", data)

    def test_shell_scripts_pass_bash_syntax_check(self):
        for script in (SIGN_HELPER_PATH, BUILD_SCRIPT_PATH):
            self.assertTrue(script.is_file(), f"Missing {script}")
            result = subprocess.run(
                ["bash", "-n", str(script)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"bash -n failed for {script.relative_to(ROOT)}:\n{result.stderr}",
            )

    def test_developer_id_signing_path_never_uses_codesign_deep(self):
        text = SIGN_HELPER_PATH.read_text(encoding="utf-8")

        # Extract sign_macos_app() body and split at the ad-hoc fallback return.
        match = re.search(r"sign_macos_app\(\)\s*\{(.*?)^\}", text, re.S | re.M)
        self.assertIsNotNone(match, "sign_macos_app() not found")
        fn_body = match.group(1)

        fallback_marker = 'if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then'
        self.assertIn(fallback_marker, fn_body)
        after_fallback = fn_body.split(fallback_marker, 1)[1]
        self.assertIn("return 0\n    fi", after_fallback)
        dev_id_path = after_fallback.split("return 0\n    fi", 1)[1]

        # Inspect every codesign invocation in the Developer ID path:
        # --verify --deep is allowed for verification, but signing must never pass --deep.
        # Join backslash-newline continuations so each codesign command is checked whole.
        logical_text = re.sub(r"\\\n\s*", " ", dev_id_path)
        for line in logical_text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or "codesign " not in stripped:
                continue
            if "--verify" in stripped:
                continue
            self.assertNotIn(
                "--deep",
                stripped,
                f"Developer ID signing must not use --deep: {stripped}",
            )

        # Also verify sign_macos_dmg never uses --deep.
        dmg_match = re.search(r"sign_macos_dmg\(\)\s*\{(.*?)^\}", text, re.S | re.M)
        self.assertIsNotNone(dmg_match, "sign_macos_dmg() not found")
        self.assertNotIn("--deep", dmg_match.group(1))

    def test_build_script_artifact_order(self):
        text = BUILD_SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertIn('source "$PROJECT_ROOT/scripts/lib/macos_sign_notarize.sh"', text)
        ordered_markers = (
            'cp -R "$RESOURCES_DIR/ffmpeg" "$APP_RESOURCES/"',
            'sign_macos_app "$APP_PATH"',
            'notarize_macos_artifact "$APP_PATH"',
            'staple_and_verify_macos_app "$APP_PATH"',
            'sign_updater_artifact "$TAR_PATH"',
            'scripts/make_macos_dmg.py',
            'sign_macos_dmg "$DMG_PATH"',
            'notarize_macos_artifact "$DMG_PATH"',
            'staple_and_verify_macos_dmg "$DMG_PATH"',
        )
        positions = [text.index(marker) for marker in ordered_markers]
        self.assertEqual(positions, sorted(positions), "macOS build/sign/notarize order is wrong")

    def test_workflow_wires_all_apple_secrets_and_cleanup(self):
        text = WORKFLOW_PATH.read_text(encoding="utf-8")
        macos_job = text.split("\n  build-macos-arm64:\n", 1)[1].split("\n  build-windows-x64:\n", 1)[0]

        required_secrets = (
            "secrets.APPLE_SIGNING_IDENTITY",
            "secrets.APPLE_CERTIFICATE_P12_BASE64",
            "secrets.APPLE_CERTIFICATE_PASSWORD",
            "secrets.APPLE_API_KEY_P8_BASE64",
            "secrets.APPLE_API_KEY_ID",
            "secrets.APPLE_API_ISSUER_ID",
        )
        for secret in required_secrets:
            self.assertIn(secret, macos_job, f"Missing {secret} in build-macos-arm64")

        # Cleanup step must run with if: always() and remove keychain, p12, and p8.
        cleanup_match = re.search(
            r"- name: Clean up ephemeral Apple signing credentials\n(.*?)(?:\n      - name:|\Z)",
            macos_job,
            re.S,
        )
        self.assertIsNotNone(cleanup_match, "Missing Apple signing cleanup step in build-macos-arm64")
        cleanup_block = cleanup_match.group(1)
        self.assertIn("if: always()", cleanup_block)
        self.assertIn("autoclip-signing.keychain-db", cleanup_block)
        self.assertIn("apple_cert.p12", cleanup_block)
        self.assertIn("apple_api_key.p8", cleanup_block)

        # Runtime verification must re-check spctl after verify_macos_bundle.py & verify_sensevoice.py.
        verify_idx = macos_job.index("verify_sensevoice.py")
        spctl_idx = macos_job.index('spctl -a -vvv -t exec "$APP"')
        self.assertLess(verify_idx, spctl_idx)

    def test_sign_macos_app_invokes_wheel_signer_before_outer_signing(self):
        text = SIGN_HELPER_PATH.read_text(encoding="utf-8")
        match = re.search(r"sign_macos_app\(\)\s*\{(.*?)^\}", text, re.S | re.M)
        self.assertIsNotNone(match, "sign_macos_app() not found")
        fn_body = match.group(1)

        wheel_idx = fn_body.index("sign_macos_wheels.py")
        macos_bins_idx = fn_body.index('$app_path/Contents/MacOS')
        outer_sign_idx = fn_body.index('echo "    Signing app bundle..."')
        self.assertLess(wheel_idx, macos_bins_idx)
        self.assertLess(macos_bins_idx, outer_sign_idx)


class MacOSWheelSigningTests(unittest.TestCase):
    def test_is_macho_header_detects_all_architectures_and_rejects_non_macho(self):
        mod = _load_wheel_signer_module()

        for header in (
            b"\xfe\xed\xfa\xce\x00\x00\x00\x00",  # MH_MAGIC
            b"\xce\xfa\xed\xfe\x00\x00\x00\x00",  # MH_CIGAM
            b"\xfe\xed\xfa\xcf\x00\x00\x00\x00",  # MH_MAGIC_64
            b"\xcf\xfa\xed\xfe\x00\x00\x00\x00",  # MH_CIGAM_64
            b"\xca\xfe\xba\xbe\x00\x00\x00\x02",  # FAT_MAGIC (2 arches)
            b"\xbe\xba\xfe\xca\x02\x00\x00\x00",  # FAT_CIGAM (2 arches)
        ):
            self.assertTrue(mod.is_macho_header(header), f"Should detect Mach-O: {header!r}")

        for non_macho in (
            b"",
            b"\xcf\xfa\xed",  # truncated
            b"#!/usr/bin/env python3\n",
            b"\x7fELF\x02\x01\x01\x00",  # Linux ELF
            b"\xca\xfe\xba\xbe\x00\x00\x00\x3d",  # Java class file (version 61)
        ):
            self.assertFalse(mod.is_macho_header(non_macho), f"Should reject non-Mach-O: {non_macho!r}")

    def test_sign_wheel_signs_only_macho_and_updates_pep427_record(self):
        mod = _load_wheel_signer_module()
        orig_so = b"\xcf\xfa\xed\xfe" + b"\x00" * 64 + b"FAKE_MACHO_PAYLOAD"
        signature_blob = b"__MOCK_DEVELOPER_ID_SIGNATURE_TIMESTAMP__"
        orig_py = b"def distance(a, b):\n    return 0\n"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            whl_dir = root / "resources" / "backend" / "services" / "runtime_wheels"
            whl_dir.mkdir(parents=True)
            wheel_path = whl_dir / "editdistance-0.8.1-cp313-cp313-macosx_11_0_arm64.whl"

            so_rel = "editdistance/bycython.cpython-313-darwin.so"
            py_rel = "editdistance/__init__.py"
            dist_info = "editdistance-0.8.1.dist-info"
            record_rel = f"{dist_info}/RECORD"

            _build_synthetic_wheel(
                wheel_path,
                entries=[
                    (so_rel, orig_so, 0o755),
                    (py_rel, orig_py, 0o644),
                ],
                dist_info_dir=dist_info,
            )

            captured_cmds: list[list[str]] = []

            def fake_subprocess_run(cmd, check=False, **kwargs):
                captured_cmds.append(list(cmd))
                target = Path(cmd[-1])
                target.write_bytes(target.read_bytes() + signature_blob)
                return subprocess.CompletedProcess(cmd, 0)

            identity = "Developer ID Application: Test Identity (TEAMID1234)"
            with mock.patch.object(mod.subprocess, "run", side_effect=fake_subprocess_run):
                wheels_modified, binaries_signed = mod.sign_wheels_under(root, identity=identity)

            self.assertEqual(wheels_modified, 1)
            self.assertEqual(binaries_signed, 1)

            # Verify ONLY the Mach-O .so was passed to codesign with exact flags.
            self.assertEqual(len(captured_cmds), 1)
            cmd = captured_cmds[0]
            self.assertEqual(
                cmd[:-1],
                [
                    "codesign",
                    "--force",
                    "--timestamp",
                    "--options",
                    "runtime",
                    "--sign",
                    identity,
                ],
            )
            self.assertTrue(cmd[-1].endswith(so_rel))

            # Inspect repacked wheel structure, bytes, permissions, compression, and RECORD.
            expected_signed_so = orig_so + signature_blob
            with zipfile.ZipFile(wheel_path, "r") as zf:
                self.assertIsNone(zf.testzip(), "Repacked wheel failed CRC check")
                self.assertEqual(zf.read(so_rel), expected_signed_so)
                self.assertEqual(zf.read(py_rel), orig_py)

                so_info = zf.getinfo(so_rel)
                py_info = zf.getinfo(py_rel)
                self.assertEqual((so_info.external_attr >> 16) & 0o777, 0o755)
                self.assertEqual((py_info.external_attr >> 16) & 0o777, 0o644)
                self.assertEqual(so_info.compress_type, zipfile.ZIP_DEFLATED)
                self.assertEqual(py_info.compress_type, zipfile.ZIP_DEFLATED)

                record_rows = {
                    row[0]: (row[1], row[2])
                    for row in csv.reader(io.StringIO(zf.read(record_rel).decode("utf-8")))
                    if row
                }
                self.assertEqual(
                    record_rows[so_rel],
                    (_pep427_hash(expected_signed_so), str(len(expected_signed_so))),
                )
                self.assertEqual(
                    record_rows[py_rel],
                    (_pep427_hash(orig_py), str(len(orig_py))),
                )
                self.assertEqual(record_rows[record_rel], ("", ""))

    def test_pure_python_wheel_is_skipped_untouched(self):
        mod = _load_wheel_signer_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wheel_path = root / "purepkg-1.0.0-py3-none-any.whl"
            _build_synthetic_wheel(
                wheel_path,
                entries=[("purepkg/__init__.py", b"VALUE = 42\n", 0o644)],
                dist_info_dir="purepkg-1.0.0.dist-info",
            )
            before_bytes = wheel_path.read_bytes()

            with mock.patch.object(mod.subprocess, "run") as mock_run:
                wheels_modified, binaries_signed = mod.sign_wheels_under(
                    root,
                    identity="Developer ID Application: Test Identity (TEAMID1234)",
                )

            self.assertEqual(wheels_modified, 0)
            self.assertEqual(binaries_signed, 0)
            mock_run.assert_not_called()
            self.assertEqual(wheel_path.read_bytes(), before_bytes)

    def test_cli_with_mock_signer_never_leaks_identity(self):
        orig_so = b"\xcf\xfa\xed\xfe" + b"BINARY"
        sig = b"SIGNED!"
        secret_identity = "SUPER_SECRET_IDENTITY_DO_NOT_LOG"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wheel_path = root / "native-0.1-cp313-cp313-macosx_11_0_arm64.whl"
            so_rel = "native/_ext.so"
            _build_synthetic_wheel(
                wheel_path,
                entries=[(so_rel, orig_so, 0o755)],
                dist_info_dir="native-0.1.dist-info",
            )
            mock_signer = root / "mock_signer.py"
            mock_signer.write_text(
                "import sys\n"
                "from pathlib import Path\n"
                "p = Path(sys.argv[-1])\n"
                f"p.write_bytes(p.read_bytes() + {sig!r})\n",
                encoding="utf-8",
            )

            env = dict(os.environ)
            env["APPLE_SIGNING_IDENTITY"] = secret_identity
            result = subprocess.run(
                [
                    sys.executable,
                    str(WHEEL_SIGNER_PATH),
                    "--root",
                    str(root),
                    "--signer",
                    shlex.join([sys.executable, str(mock_signer)]),
                ],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertNotIn(secret_identity, result.stdout)
            self.assertNotIn(secret_identity, result.stderr)
            self.assertIn(wheel_path.name, result.stdout)

            with zipfile.ZipFile(wheel_path, "r") as zf:
                self.assertEqual(zf.read(so_rel), orig_so + sig)

    def test_notarization_and_macos_job_timeouts_cover_cold_start_queue(self):
        helper_text = SIGN_HELPER_PATH.read_text(encoding="utf-8")
        self.assertIn("--no-wait", helper_text)
        self.assertIn("xcrun notarytool info", helper_text)
        self.assertIn("${APPLE_NOTARIZE_TIMEOUT_SEC:-3600}", helper_text)
        self.assertNotIn("--timeout 20m", helper_text)

        wf_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        macos_job = wf_text.split("\n  build-macos-arm64:\n", 1)[1].split("\n  build-windows-x64:\n", 1)[0]
        match = re.search(r"^\s*timeout-minutes:\s*(\d+)\s*$", macos_job, re.M)
        self.assertIsNotNone(match, "build-macos-arm64 must set explicit timeout-minutes")
        self.assertGreaterEqual(int(match.group(1)), 150)


if __name__ == "__main__":
    unittest.main()
