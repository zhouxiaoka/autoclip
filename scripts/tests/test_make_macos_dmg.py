"""Contract tests for the styled Retina macOS DMG builder."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


class MakeMacosDmgTests(unittest.TestCase):
    def test_dmg_background_assets_exist_with_expected_retina_dimensions(self):
        bg_1x = REPO / "src-tauri" / "icons" / "dmg-background.png"
        bg_2x = REPO / "src-tauri" / "icons" / "dmg-background@2x.png"
        self.assertTrue(bg_1x.is_file(), "1x DMG background PNG missing")
        self.assertTrue(bg_2x.is_file(), "2x Retina DMG background PNG missing")
        # Read PNG IHDR width/height directly (bytes 16..24) with zero external deps.
        for path, expected in ((bg_1x, (660, 400)), (bg_2x, (1320, 800))):
            header = path.read_bytes()[:24]
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
            width = int.from_bytes(header[16:20], "big")
            height = int.from_bytes(header[20:24], "big")
            self.assertEqual((width, height), expected)

    def test_macos_build_scripts_invoke_make_macos_dmg_with_retina_assets(self):
        for script_name in ("build_macos_arm.sh", "build_macos_intel.sh"):
            text = (REPO / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertIn("make_macos_dmg.py", text)
            self.assertIn("dmg-background.png", text)
            self.assertIn("dmg-background@2x.png", text)
            self.assertIn("dmgbuild==2.0.0", text)

    def test_build_dmg_passes_applications_symlink_and_aligned_icon_coords(self):
        import importlib.util
        import tempfile

        spec = importlib.util.spec_from_file_location("make_macos_dmg", REPO / "scripts" / "make_macos_dmg.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        captured = {}

        class _FakeDmgBuild:
            @staticmethod
            def build_dmg(filename, volname, settings):
                captured["filename"] = filename
                captured["volname"] = volname
                captured["settings"] = settings
                Path(filename).write_bytes(b"dmg")

        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "AutoClip Desktop.app"
            app.mkdir()
            out = Path(tmp) / "AutoClip.dmg"
            with mock.patch.dict("sys.modules", {"dmgbuild": _FakeDmgBuild}):
                mod.build_dmg(
                    app_path=app,
                    dmg_path=out,
                    bg_1x=REPO / "src-tauri" / "icons" / "dmg-background.png",
                    bg_2x=REPO / "src-tauri" / "icons" / "dmg-background@2x.png",
                    badge_icns=REPO / "src-tauri" / "icons" / "icon.icns",
                )
        s = captured["settings"]
        self.assertEqual(s["symlinks"], {"Applications": "/Applications"})
        self.assertEqual(s["icon_locations"]["AutoClip Desktop.app"], mod.APP_POS)
        self.assertEqual(s["icon_locations"]["Applications"], mod.APPS_POS)
        self.assertEqual(s["window_rect"][1], (mod.WINDOW_WIDTH, mod.WINDOW_HEIGHT))
        self.assertTrue(s.get("background"))
        self.assertTrue(s.get("icon"))


if __name__ == "__main__":
    unittest.main()
