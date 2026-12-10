#!/bin/bash
# AutoClip Desktop macOS Apple Silicon build
# Bundles a portable python-build-standalone Python runtime + backend source
# so end users can double-click to run without installing Python.
#
# Platform-neutral steps (portable Python, pip, backend copy, dependency check,
# frontend) live in scripts/lib/desktop_build_common.sh and are shared with
# scripts/build_windows_x64.sh. Only the macOS-specific parts are here.

set -e

echo "==> AutoClip Desktop build (macOS arm64)"

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

PBS_TRIPLE="aarch64-apple-darwin"
PORTABLE_PY_REL="bin/python3"
# shellcheck source=lib/desktop_build_common.sh
source "$PROJECT_ROOT/scripts/lib/desktop_build_common.sh"
# shellcheck source=lib/sign_updater.sh
source "$PROJECT_ROOT/scripts/lib/sign_updater.sh"
# shellcheck source=lib/macos_sign_notarize.sh
source "$PROJECT_ROOT/scripts/lib/macos_sign_notarize.sh"
# shellcheck source=lib/ffmpeg_pin.sh
source "$PROJECT_ROOT/scripts/lib/ffmpeg_pin.sh"

check_build_tools
prepare_portable_python
install_backend_deps
copy_backend_source
prepare_optional_runtime_wheels
verify_backend_deps
verify_playwright_bundled

# ---- ffmpeg ----
# We bundle STATIC, self-contained ffmpeg + ffprobe (arm64). Do NOT copy the
# homebrew binary from PATH: it is dynamically linked against ~57 dylibs under
# /opt/homebrew and is unusable on any machine without homebrew installed.
echo "==> Bundling static ffmpeg + ffprobe (arm64)"
# Pinned static arm64 release builds from ffmpeg.martin-riedl.de; version,
# URLs and sha256 live only in scripts/ffmpeg-macos-arm64.env. Each zip holds
# one static binary. One URL per file, no mirrors: a download or sha256
# failure stops the build.
read_ffmpeg_pin "$PROJECT_ROOT/scripts/ffmpeg-macos-arm64.env" \
    FFMPEG_VERSION FFMPEG_URL FFMPEG_SHA256 FFPROBE_URL FFPROBE_SHA256
mkdir -p "$RESOURCES_DIR/ffmpeg"
FFMPEG_CACHE="build/ffmpeg-cache"
declare -a FF_NAMES=("ffmpeg" "ffprobe")
declare -a FF_URLS=("$FFMPEG_URL" "$FFPROBE_URL")
declare -a FF_SHAS=("$FFMPEG_SHA256" "$FFPROBE_SHA256")
for i in 0 1; do
    name="${FF_NAMES[$i]}"
    zip_cache="$FFMPEG_CACHE/${name}-${FFMPEG_VERSION}-macos-arm64.zip"
    fetch_pinned "$zip_cache" "${FF_URLS[$i]}" "${FF_SHAS[$i]}"
    # Extract just the binary, then ditto it into place (ditto strips xattrs that trip Tauri's scanner)
    tmp_bin="$FFMPEG_CACHE/extract-$name/$name"
    rm -rf "$FFMPEG_CACHE/extract-$name"
    extract_from_zip "$zip_cache" "$name" "$tmp_bin"
    ditto --noacl --noextattr "$tmp_bin" "$RESOURCES_DIR/ffmpeg/$name"
    chmod 755 "$RESOURCES_DIR/ffmpeg/$name"
    rm -rf "$FFMPEG_CACHE/extract-$name"
done
# Sanity: bundled binaries must have no homebrew dylib deps
for name in ffmpeg ffprobe; do
    hb=$(otool -L "$RESOURCES_DIR/ffmpeg/$name" 2>/dev/null | grep -c homebrew || true)
    if [ "$hb" -ne 0 ]; then
        echo "ERROR: bundled $name still has $hb homebrew dylib deps — not self-contained"; exit 1
    fi
done
echo "OK (ffmpeg $(ls -lh "$RESOURCES_DIR/ffmpeg/ffmpeg" | awk '{print $5}'), ffprobe $(ls -lh "$RESOURCES_DIR/ffmpeg/ffprobe" | awk '{print $5}'))"

build_frontend

# ---- Tauri build ----
echo "==> Building Tauri application (this takes a few minutes)"
clean_shipped_bundles
cd src-tauri
# Skip the bundler-driven dmg step (it's flaky on macOS 26); we'll create the dmg ourselves
cargo tauri build --bundles app
cd ..

APP_PATH="src-tauri/target/release/bundle/macos/AutoClip Desktop.app"
if [ ! -d "$APP_PATH" ]; then
    echo "ERROR: app bundle not built at $APP_PATH"; exit 1
fi
echo "OK"

# ---- inject resources into .app ----
# We don't declare resources in tauri.conf.json because Tauri's resource
# scanner trips on extended attributes / large binaries on macOS 26.
# Copying them in post-build is reliable. (Windows declares them in
# tauri.windows.conf.json instead, since an installer can't be patched after
# the fact.)
echo "==> Injecting runtime resources into app bundle"
APP_RESOURCES="$APP_PATH/Contents/Resources/resources"
rm -rf "$APP_RESOURCES"
mkdir -p "$APP_RESOURCES"
cp -R "$RESOURCES_DIR/python" "$APP_RESOURCES/"
cp -R "$RESOURCES_DIR/backend" "$APP_RESOURCES/"
cp -R "$RESOURCES_DIR/ffmpeg" "$APP_RESOURCES/"
echo "OK"

# ---- sign .app (Developer ID bottom-up + Hardened Runtime, or ad-hoc fallback) ----
sign_macos_app "$APP_PATH" "$PROJECT_ROOT/src-tauri/entitlements.plist"

# ---- notarize + staple .app before creating updater tarball & DMG ----
if macos_notarization_enabled; then
    notarize_macos_artifact "$APP_PATH"
    staple_and_verify_macos_app "$APP_PATH"
fi

APP_VERSION="$(app_version)"

# ---- updater tarball（签名并公证装订后再打，用户手装仍用下面的 DMG）----
echo "==> Creating updater tarball"
TAR_PATH="src-tauri/target/release/bundle/macos/AutoClip.Desktop_${APP_VERSION}_aarch64.app.tar.gz"
rm -f "$TAR_PATH" "${TAR_PATH}.sig"
tar -czf "$TAR_PATH" -C "$(dirname "$APP_PATH")" "$(basename "$APP_PATH")"
sign_updater_artifact "$TAR_PATH"
echo "OK ($TAR_PATH)"

# ---- create DMG manually from the signed+stapled .app ----
echo "==> Creating DMG"
DMG_PATH="src-tauri/target/release/bundle/macos/AutoClip Desktop_${APP_VERSION}_aarch64.dmg"
rm -f "$DMG_PATH"
# Use a dedicated ephemeral build venv for dmgbuild so the bundled portable Python stays untouched.
DMG_VENV="build/dmgbuild-venv"
if [ ! -x "$DMG_VENV/bin/python" ]; then
    python3 -m venv "$DMG_VENV"
    "$DMG_VENV/bin/pip" install --quiet --disable-pip-version-check "dmgbuild==2.0.0"
fi
# ULMO uses LZMA (native on macOS 10.15+, including all Apple Silicon Macs) and cuts DMG size ~40-50%.
"$DMG_VENV/bin/python" "$PROJECT_ROOT/scripts/make_macos_dmg.py" \
    --app "$APP_PATH" \
    --output "$DMG_PATH" \
    --volname "AutoClip Desktop" \
    --bg-1x "$PROJECT_ROOT/src-tauri/icons/dmg-background.png" \
    --bg-2x "$PROJECT_ROOT/src-tauri/icons/dmg-background@2x.png" \
    --icon "$PROJECT_ROOT/src-tauri/icons/icon.icns" \
    --format ULMO
echo "OK"

# ---- sign, notarize, and staple DMG ----
if [ -n "${APPLE_SIGNING_IDENTITY:-}" ]; then
    sign_macos_dmg "$DMG_PATH"
fi
if macos_notarization_enabled; then
    notarize_macos_artifact "$DMG_PATH"
    staple_and_verify_macos_dmg "$DMG_PATH"
fi

# ---- summary ----
APP_SIZE=$(du -sh "$APP_PATH" | awk '{print $1}')
DMG_SIZE=$(du -sh "$DMG_PATH" | awk '{print $1}')
TAR_SIZE=$(du -sh "$TAR_PATH" | awk '{print $1}')
echo ""
echo "==> Build complete"
echo "    App:  $APP_PATH ($APP_SIZE)"
echo "    DMG:  $DMG_PATH ($DMG_SIZE)"
echo "    Update tarball: $TAR_PATH ($TAR_SIZE)"
