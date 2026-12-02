#!/usr/bin/env python3
"""Build a polished, Retina macOS DMG installer for AutoClip Desktop.

Uses ``dmgbuild`` (pure-Python .DS_Store + mac_alias) so the exact Finder window
geometry, Retina TIFF background, custom volume icon, and icon drop coordinates
work identically on local macOS and headless GitHub Actions macOS runners
without invoking AppleScript or Finder GUI permissions.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOW_WIDTH = 660
WINDOW_HEIGHT = 400
ICON_SIZE = 104
TEXT_SIZE = 13
# Coordinates match the two 198x202 cards in src-tauri/icons/dmg-background@2x.png
# (left card centered at x=185, right card centered at x=475, icon midline y=220).
APP_POS = (185, 220)
APPS_POS = (475, 220)


def _combine_retina_tiff(bg_1x: Path, bg_2x: Path, dest_tiff: Path) -> Path:
    """Pack 1x + 2x PNGs into a single HiDPI TIFF via macOS native tiffutil."""
    tiffutil = shutil.which("tiffutil")
    if tiffutil and bg_1x.is_file() and bg_2x.is_file():
        subprocess.run(
            [tiffutil, "-cathidpicheck", str(bg_1x), str(bg_2x), "-out", str(dest_tiff)],
            check=True,
            capture_output=True,
        )
        return dest_tiff
    if bg_2x.is_file():
        shutil.copy2(bg_2x, dest_tiff.with_suffix(".png"))
        return dest_tiff.with_suffix(".png")
    shutil.copy2(bg_1x, dest_tiff.with_suffix(".png"))
    return dest_tiff.with_suffix(".png")


def build_dmg(
    *,
    app_path: Path,
    dmg_path: Path,
    volname: str = "AutoClip Desktop",
    bg_1x: Path | None = None,
    bg_2x: Path | None = None,
    badge_icns: Path | None = None,
    dmg_format: str = "ULMO",
) -> Path:
    app_path = app_path.resolve()
    dmg_path = dmg_path.resolve()
    if not app_path.is_dir():
        raise FileNotFoundError(f"App bundle not found: {app_path}")
    app_name = app_path.name
    dmg_path.parent.mkdir(parents=True, exist_ok=True)
    if dmg_path.exists():
        dmg_path.unlink()

    try:
        import dmgbuild  # type: ignore
    except ImportError:
        dmgbuild = None

    with tempfile.TemporaryDirectory(prefix="autoclip-dmg-build-") as tmp:
        tmp_dir = Path(tmp)
        if dmgbuild is not None:
            background_file = None
            if bg_1x and bg_2x and (bg_1x.is_file() or bg_2x.is_file()):
                background_file = _combine_retina_tiff(bg_1x, bg_2x, tmp_dir / "background.tiff")

            settings: dict = {
                "filename": str(dmg_path),
                "volume_name": volname,
                "format": dmg_format,
                "files": [str(app_path)],
                "symlinks": {"Applications": "/Applications"},
                "icon_locations": {
                    app_name: APP_POS,
                    "Applications": APPS_POS,
                },
                "window_rect": ((220, 180), (WINDOW_WIDTH, WINDOW_HEIGHT)),
                "default_view": "icon-view",
                "show_status_bar": False,
                "show_tab_view": False,
                "show_toolbar": False,
                "show_pathbar": False,
                "show_sidebar": False,
                "sidebar_width": 0,
                "icon_size": ICON_SIZE,
                "text_size": TEXT_SIZE,
                "label_pos": "bottom",
                "arrange_by": None,
                "grid_offset": (0, 0),
                "grid_spacing": 100,
                "scroll_position": (0, 0),
                "show_icon_preview": False,
                "show_item_info": False,
            }
            if background_file is not None:
                settings["background"] = str(background_file)
            if badge_icns is not None and badge_icns.is_file():
                settings["icon"] = str(badge_icns.resolve())

            dmgbuild.build_dmg(str(dmg_path), volname, settings=settings)
            return dmg_path

        # Fallback if dmgbuild is unavailable: still include the Applications symlink cleanly.
        stage = tmp_dir / "stage"
        stage.mkdir()
        subprocess.run(["ditto", str(app_path), str(stage / app_name)], check=True)
        os.symlink("/Applications", stage / "Applications")
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                volname,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                dmg_format,
                str(dmg_path),
            ],
            check=True,
        )
        return dmg_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a styled Retina macOS DMG for AutoClip Desktop.")
    parser.add_argument("--app", required=True, type=Path, help="Path to AutoClip Desktop.app")
    parser.add_argument("--output", required=True, type=Path, help="Destination .dmg path")
    parser.add_argument("--volname", default="AutoClip Desktop", help="DMG volume name")
    parser.add_argument("--bg-1x", type=Path, default=None, help="1x background PNG (660x400)")
    parser.add_argument("--bg-2x", type=Path, default=None, help="2x Retina background PNG (1320x800)")
    parser.add_argument("--icon", type=Path, default=None, help="Volume icon .icns file")
    parser.add_argument("--format", default="ULMO", help="hdiutil DMG format (default: ULMO)")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    bg_1x = args.bg_1x or (repo_root / "src-tauri" / "icons" / "dmg-background.png")
    bg_2x = args.bg_2x or (repo_root / "src-tauri" / "icons" / "dmg-background@2x.png")
    icon = args.icon or (repo_root / "src-tauri" / "icons" / "icon.icns")

    out = build_dmg(
        app_path=args.app,
        dmg_path=args.output,
        volname=args.volname,
        bg_1x=bg_1x,
        bg_2x=bg_2x,
        badge_icns=icon,
        dmg_format=args.format,
    )
    print(f"Created DMG: {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
