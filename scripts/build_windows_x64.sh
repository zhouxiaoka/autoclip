#!/bin/bash
# AutoClip Desktop Windows x64 build
#
# Same python-build-standalone route as build_macos_arm.sh: portable Python +
# backend source + static ffmpeg/ffprobe, packaged by Tauri into an NSIS
# installer. Run from Git Bash (or the `bash` shell on a GitHub windows-*
# runner); the shared steps in scripts/lib/desktop_build_common.sh are written
# to work without rsync / unzip / ditto.
#
# Unlike macOS, the runtime resources are declared in
# src-tauri/tauri.windows.conf.json (bundle.resources) so the installer carries
# them; an .exe installer can't have files injected after the fact. Tauri only
# merges that file when building on Windows, so macOS builds are unaffected.
#
# Prerequisites on the build machine:
#   - Node.js 18+, Rust (stable-x86_64-pc-windows-msvc), cargo-tauri
#   - Visual Studio Build Tools (C++ workload) — required by Tauri on Windows
#   - Git Bash (provides bash, curl, tar)

set -e

echo "==> AutoClip Desktop build (Windows x64)"

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) ;;
    *) echo "ERROR: this script must run on Windows (Git Bash / MSYS). Detected: $(uname -s)"; exit 1 ;;
esac

PBS_TRIPLE="x86_64-pc-windows-msvc"
PORTABLE_PY_REL="python.exe"
# shellcheck source=lib/desktop_build_common.sh
source "$PROJECT_ROOT/scripts/lib/desktop_build_common.sh"
# shellcheck source=lib/sign_updater.sh
source "$PROJECT_ROOT/scripts/lib/sign_updater.sh"
# shellcheck source=lib/ffmpeg_pin.sh
source "$PROJECT_ROOT/scripts/lib/ffmpeg_pin.sh"

check_build_tools
prepare_portable_python
# Python wheels use a dynamic C++ runtime even though the Rust GUI is static.
# Ship a complete signed Microsoft release set locally before importing wheels.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/prepare_windows_python_crt.ps1 \
    -PythonDir "$PYTHON_DIR"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/tests/test_prepare_windows_python_crt.ps1 \
    -OfficialDll "$PYTHON_DIR/concrt140.dll" -Report build/python-crt-signature-tests.json
"$PORTABLE_PY" -B scripts/windows_python_crt.py --python-dir "$PYTHON_DIR" \
    --report build/python-crt.json
install_backend_deps
copy_backend_source
prepare_optional_runtime_wheels
verify_backend_deps
verify_playwright_bundled

# ---- ffmpeg ----
# Pinned gyan.dev essentials build; version, URL and sha256 live only in
# scripts/ffmpeg-win64.env (the Windows CI action reads the same file). The
# zip holds ffmpeg-<version>-essentials_build/bin/{ffmpeg,ffprobe}.exe, static
# with no external DLL deps. One URL, no mirrors: a download or sha256 failure
# stops the build.
echo "==> Bundling static ffmpeg + ffprobe (win64)"
read_ffmpeg_pin "$PROJECT_ROOT/scripts/ffmpeg-win64.env" FFMPEG_VERSION FFMPEG_URL FFMPEG_SHA256
mkdir -p "$RESOURCES_DIR/ffmpeg"
FFMPEG_CACHE="build/ffmpeg-cache"
FFMPEG_ZIP="$FFMPEG_CACHE/ffmpeg-$FFMPEG_VERSION-essentials_build.zip"
fetch_pinned "$FFMPEG_ZIP" "$FFMPEG_URL" "$FFMPEG_SHA256"
for name in ffmpeg ffprobe; do
    extract_from_zip "$FFMPEG_ZIP" "$name.exe" "$RESOURCES_DIR/ffmpeg/$name.exe"
done
"$RESOURCES_DIR/ffmpeg/ffmpeg.exe" -version | head -1
echo "OK (ffmpeg $(ls -lh "$RESOURCES_DIR/ffmpeg/ffmpeg.exe" | awk '{print $5}'), ffprobe $(ls -lh "$RESOURCES_DIR/ffmpeg/ffprobe.exe" | awk '{print $5}'))"

# ---- smoke test the portable runtime before spending minutes in cargo ----
echo "==> Smoke-testing portable runtime imports"
(cd "$RESOURCES_DIR" && "$PORTABLE_PY" -c "import backend.app_factory, backend.desktop_main; print('OK (backend imports under portable python)')")

build_frontend

# ---- Tauri build ----
# Tauri merges tauri.windows.conf.json on top of tauri.conf.json here, which
# declares resources/{python,backend,ffmpeg} and restricts targets to nsis.
echo "==> Building Tauri application (this takes a few minutes)"
clean_shipped_bundles
if [ "${AUTOCLIP_WINDOWS_SKIP_BUNDLE:-0}" = "1" ]; then
    (cd src-tauri && cargo tauri build --no-bundle)
else
    (cd src-tauri && cargo tauri build --bundles nsis)
fi

# CI has Visual C++ installed; inspect the actual exe before it can hide missing DLLs.
"$PORTABLE_PY" -B scripts/windows_desktop_crt.py --exe src-tauri/target/release/autoclip-desktop.exe \
    --report src-tauri/target/release/desktop-crt.json

if [ "${AUTOCLIP_WINDOWS_SKIP_BUNDLE:-0}" = "1" ]; then
    echo ""
    echo "==> Binary build complete (NSIS bundle deferred for external Authenticode signing)"
    echo "    Binary: src-tauri/target/release/autoclip-desktop.exe"
    exit 0
fi

APP_VERSION="$(app_version)"
NSIS_DIR="src-tauri/target/release/bundle/nsis"
INSTALLER="$(ls "$NSIS_DIR"/*.exe 2>/dev/null | head -1)"
if [ -z "$INSTALLER" ]; then
    echo "ERROR: NSIS installer not found under $NSIS_DIR"; exit 1
fi

sign_updater_artifact "$INSTALLER"

# ---- summary ----
echo ""
echo "==> Build complete"
echo "    Version:   $APP_VERSION"
echo "    Installer: $INSTALLER ($(du -sh "$INSTALLER" | awk '{print $1}'))"
