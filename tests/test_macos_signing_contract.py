"""Contract tests for macOS Developer ID signing, Hardened Runtime, and notarization."""
from __future__ import annotations

import plistlib
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTITLEMENTS_PATH = ROOT / "src-tauri" / "entitlements.plist"
SIGN_HELPER_PATH = ROOT / "scripts" / "lib" / "macos_sign_notarize.sh"
BUILD_SCRIPT_PATH = ROOT / "scripts" / "build_macos_arm.sh"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "desktop-build.yml"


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


if __name__ == "__main__":
    unittest.main()
