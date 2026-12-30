#!/bin/bash
# Shared steps for the AutoClip Desktop bundle (python-build-standalone route).
#
# Sourced by scripts/build_macos_arm.sh and scripts/build_windows_x64.sh. Every
# function here must work on macOS (BSD userland) AND on Git Bash / MSYS on
# Windows, so: no rsync, no unzip, no ditto, no `stat -f`-only calls. Anything
# non-trivial is delegated to the portable Python we just downloaded.
#
# Callers must `cd` to the project root and define these before sourcing:
#   PBS_TRIPLE          e.g. aarch64-apple-darwin / x86_64-pc-windows-msvc
#   PORTABLE_PY_REL     python executable relative to resources/python
#                       e.g. bin/python3 (unix) / python.exe (windows)

set -e

RESOURCES_DIR="src-tauri/resources"
PYTHON_DIR="$RESOURCES_DIR/python"
BACKEND_DEST="$RESOURCES_DIR/backend"

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
file_size() {
    # `wc -c` is the only size probe that behaves the same under BSD (macOS)
    # and GNU (Linux / Git Bash) userlands. GNU `stat -f %z` "succeeds" but
    # prints filesystem info, which is what the old stat-based fallback did.
    if [ -f "$1" ]; then
        wc -c < "$1" | tr -d '[:space:]'
    else
        echo 0
    fi
}

human_size() {
    du -h "$1" | awk '{print $1}'
}

# download_with_mirrors <dest> <min_bytes> <url>...
# Tries each URL in order; keeps the first download that is at least
# <min_bytes> (guards against truncated files / HTML error pages).
download_with_mirrors() {
    local dest="$1" min_bytes="$2"
    shift 2
    if [ -f "$dest" ]; then
        local cached_size
        cached_size=$(file_size "$dest")
        if [ "$cached_size" -lt "$min_bytes" ]; then
            echo "  Cached file too small ($cached_size bytes), redownloading"
            rm -f "$dest"
        fi
    fi
    if [ -f "$dest" ]; then
        echo "  Cached: $dest ($(human_size "$dest"))"
        return 0
    fi
    mkdir -p "$(dirname "$dest")"
    local url tmp_size
    for url in "$@"; do
        echo "  Trying: $url"
        if curl -L --fail --http1.1 --retry 2 --retry-all-errors --retry-delay 2 \
            --connect-timeout 15 --max-time 600 -o "$dest.tmp" "$url"; then
            tmp_size=$(file_size "$dest.tmp")
            if [ "$tmp_size" -ge "$min_bytes" ]; then
                mv "$dest.tmp" "$dest"
                echo "  Downloaded: $dest ($(human_size "$dest"))"
                return 0
            fi
            echo "  Download too small ($tmp_size bytes), trying next mirror..."
        else
            echo "  Failed, trying next mirror..."
        fi
        rm -f "$dest.tmp"
    done
    echo "ERROR: failed to download from all mirrors:"
    for url in "$@"; do echo "         $url"; done
    echo "       You can download it manually and place it at: $dest"
    return 1
}

# ---------------------------------------------------------------------------
# steps
# ---------------------------------------------------------------------------
clean_shipped_bundles() {
    # Drop installer/DMG bytes restored by the Rust target cache. Cargo still
    # reuses the compiled dependencies in target/; only the shipped bundle goes.
    rm -rf src-tauri/target/release/bundle
}

check_build_tools() {
    echo "==> Checking build environment"
    # shellcheck source=desktop_pins.sh
    source "$PROJECT_ROOT/scripts/lib/desktop_pins.sh"
    load_desktop_pins "$PROJECT_ROOT"
    local cmd output
    for cmd in node cargo curl tar; do
        if ! command -v "$cmd" &> /dev/null; then
            echo "ERROR: $cmd not installed"; exit 1
        fi
    done
    if command -v cargo-tauri >/dev/null 2>&1; then
        output="$(cargo-tauri --version 2>&1)"
    elif command -v tauri >/dev/null 2>&1; then
        output="$(tauri --version 2>&1)"
    elif output="$(cargo tauri --version 2>&1)"; then
        :
    else
        echo "ERROR: tauri-cli ${TAURI_CLI_VERSION} is not installed (CI uses scripts/install_tauri_cli.sh)" >&2
        exit 1
    fi
    assert_tauri_cli_output "$TAURI_CLI_VERSION" "$output"
    echo "OK (tauri-cli ${TAURI_CLI_VERSION})"
}

# Downloads the PBS "install_only" tarball for $PBS_TRIPLE (with CN-friendly
# mirrors first) and extracts it to src-tauri/resources/python. Sets PORTABLE_PY.
prepare_portable_python() {
    : "${PBS_TRIPLE:?PBS_TRIPLE must be set}"
    : "${PORTABLE_PY_REL:?PORTABLE_PY_REL must be set}"
    local requested_version="${PBS_VERSION-}"
    local requested_python="${PBS_PYTHON_VERSION-}"
    # shellcheck source=desktop_pins.sh
    source "$PROJECT_ROOT/scripts/lib/desktop_pins.sh"
    load_desktop_pins "$PROJECT_ROOT"
    if [ -n "$requested_version" ] && [ "$requested_version" != "$PBS_VERSION" ]; then
        echo "ERROR: PBS_VERSION=$requested_version does not match pinned $PBS_VERSION" >&2
        exit 1
    fi
    if [ -n "$requested_python" ] && [ "$requested_python" != "$PBS_PYTHON_VERSION" ]; then
        echo "ERROR: PBS_PYTHON_VERSION=$requested_python does not match pinned $PBS_PYTHON_VERSION" >&2
        exit 1
    fi
    local tarball="cpython-${PBS_PYTHON_VERSION}+${PBS_VERSION}-${PBS_TRIPLE}-install_only.tar.gz"
    local cache="build/pbs-cache/${tarball}"
    local release="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_VERSION}/${tarball}"
    local expected
    expected="$(pbs_sha256_for_triple "$PBS_TRIPLE")"

    echo "==> Preparing portable Python runtime (${PBS_TRIPLE})"
    if [ -f "$cache" ] && ! verify_sha256_file "$cache" "$expected"; then
        echo "  Cached portable Python failed sha256, redownloading"
    fi
    if [ ! -f "$cache" ]; then
        # install_only tarballs are 25-50MB; anything smaller is a partial download.
        download_with_mirrors "$cache" 20000000 \
            "https://ghproxy.com/${release}" \
            "https://mirror.ghproxy.com/${release}" \
            "${release}"
    fi
    if ! verify_sha256_file "$cache" "$expected"; then
        echo "ERROR: portable Python tarball failed sha256 for ${PBS_TRIPLE}" >&2
        exit 1
    fi

    rm -rf "$PYTHON_DIR"
    mkdir -p "$RESOURCES_DIR"
    tar -xzf "$cache" -C "$RESOURCES_DIR"   # extracts into ./python
    # Absolute so callers can `cd` (subshells into src-tauri/resources etc.) and still use it.
    PORTABLE_PY="$(pwd)/$PYTHON_DIR/$PORTABLE_PY_REL"
    if [ ! -f "$PORTABLE_PY" ]; then
        echo "ERROR: portable python not found at $PORTABLE_PY after extraction"; exit 1
    fi
    "$PORTABLE_PY" -V
    echo "OK"
}

install_backend_deps() {
    echo "==> Installing backend Python dependencies into portable runtime"
    local pip_index="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
    "$PORTABLE_PY" -m pip install --upgrade pip --quiet --index-url "$pip_index"
    "$PORTABLE_PY" -m pip install -r requirements.txt --quiet --index-url "$pip_index"
    # W157-F7: playwright Python package ships in the desktop bundle (no browsers;
    # rendering uses the system Chrome / Edge). Kept out of requirements.txt so
    # Docker/server installs stay lean. Must match packaging_runtime.PACKAGES.
    "$PORTABLE_PY" -m pip install -r packaging/requirements/requirements-desktop.txt --quiet --index-url "$pip_index"
    echo "OK"
}

# W157-F7: fail the build if playwright did not land in the bundle, or if it
# pulled browser binaries in (we render with the system Chrome / Edge).
verify_playwright_bundled() {
    echo "==> Verifying playwright is bundled (without browsers)"
    PLAYWRIGHT_BROWSERS_PATH="" "$PORTABLE_PY" -B "$PROJECT_ROOT/scripts/verify_playwright_bundle.py" --python-dir "$PYTHON_DIR"
}

# Copies backend/ into the bundle, dropping caches, tests and runtime data.
# Uses Python's shutil so the exclude list behaves identically on every OS.
copy_backend_source() {
    echo "==> Copying backend source"
    rm -rf "$BACKEND_DEST"
    "$PORTABLE_PY" - backend "$BACKEND_DEST" <<'PY'
import json, os, shutil, sys
src, dest = sys.argv[1], sys.argv[2]
IGNORED_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "tests", "data", "logs", "temp"}
IGNORED_SUFFIXES = (".pyc", ".log", ".pid", ".rdb")

def ignore(_dir, names):
    return {n for n in names if n in IGNORED_DIRS or n.endswith(IGNORED_SUFFIXES) or n == "replay-oauth.json"}

shutil.copytree(src, dest, ignore=ignore)
# The docs registry is the source of truth; both desktop platforms ship the
# generated copy inside backend, without relying on a repository docs folder.
shutil.copyfile('docs/analytics/event_catalog.json', dest + '/core/event_catalog.json')
# Bundle only public/native application registration fields, never a user's grant.
apps = {}
if client := os.environ.get('AUTOCLIP_TWITCH_CLIENT_ID'):
    apps['twitch'] = {'client_id': client}
if client := os.environ.get('AUTOCLIP_YOUTUBE_CLIENT_ID'):
    apps['youtube'] = {'client_id': client, 'client_secret': os.environ.get('AUTOCLIP_YOUTUBE_CLIENT_SECRET', '')}
if apps:
    with open(dest + '/presets/replay-oauth.json', 'w', encoding='utf-8') as output:
        json.dump(apps, output)
PY
    echo "OK"
}

# Build native optional dependencies on the release machine, not on end users'
# desktops. CPython 3.13 has no upstream editdistance wheel (required by FunASR).
# Keep it next to the backend so both desktop packaging routes include it.
prepare_optional_runtime_wheels() {
    echo "==> Building optional runtime wheels for the portable interpreter"
    local wheels="$BACKEND_DEST/services/runtime_wheels"
    local pip_index="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
    mkdir -p "$wheels"
    export PBS_TRIPLE
"$PORTABLE_PY" - "$wheels" "$pip_index" <<'PY'
import os, re, subprocess, sys, tempfile, zipfile
from pathlib import Path
wheel_dir = Path(sys.argv[1]).resolve()
build_env = os.environ.copy()
build_options = []
if sys.platform == 'darwin':
    build_env['MACOSX_DEPLOYMENT_TARGET'] = '11.0'
    # PDM derives its wheel tag from the host, independently of the compiler target.
    # PBS_TRIPLE selects arm64 vs x86_64 so Intel Mac builds do not ship an arm64 wheel.
    plat = 'macosx_11_0_x86_64' if os.environ.get('PBS_TRIPLE','').startswith('x86_64') else 'macosx_11_0_arm64'
    build_options = [f'--config-settings=--plat-name={plat}']
# Don't reuse a wheel built on a newer macOS release under the same CPython ABI.
subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--no-cache-dir', '--no-deps',
                '--wheel-dir', str(wheel_dir), '--index-url', sys.argv[2],
                *build_options, 'editdistance==0.8.1'],
               check=True, env=build_env)
if sys.platform == 'darwin':
    plat = 'macosx_11_0_x86_64' if os.environ.get('PBS_TRIPLE','').startswith('x86_64') else 'macosx_11_0_arm64'
    arch = 'x86_64' if plat.endswith('x86_64') else 'arm64'
    compatible = list(wheel_dir.glob(f'editdistance-0.8.1-*-{plat}.whl'))
    assert len(compatible) == 1, f'macOS 11-compatible {plat} wheel required'
    # Check the compiled binary too: changing a tag alone cannot lower its OS requirement.
    with tempfile.TemporaryDirectory(prefix='autoclip-wheel-macho-check-') as target:
        with zipfile.ZipFile(compatible[0]) as archive:
            extensions = [name for name in archive.namelist() if name.endswith('.so')]
            assert extensions, 'native extension missing'
            for name in extensions:
                binary = Path(target) / Path(name).name
                binary.write_bytes(archive.read(name))
                headers = subprocess.check_output(['otool', '-arch', arch, '-l', str(binary)], text=True)
                minimum = re.findall(r'cmd LC_(?:BUILD_VERSION|VERSION_MIN_MACOSX).*?(?:minos|version)\s+(\d+(?:\.\d+)*)', headers, re.S)
                assert minimum and all(tuple(map(int, value.split('.'))) <= (11, 0, 0) for value in minimum), 'native extension requires newer macOS'
with tempfile.TemporaryDirectory(prefix='autoclip-runtime-wheel-check-') as target:
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index', '--no-deps',
                    '--only-binary', ':all:', '--find-links', str(wheel_dir),
                    '--target', target, 'editdistance==0.8.1'], check=True)
    # A fresh process loads the actual wheel under the exact portable ABI.
    subprocess.run([sys.executable, '-S', '-c',
                    "import sys; sys.path.insert(0,sys.argv[1]); import editdistance; "
                    "assert editdistance.eval('banana','bahama')==2; "
                    "assert editdistance.eval(['a','b'],['a','c'])==1", target],
                   check=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
PY
    echo "OK (optional native wheel resolves and loads without compiler access)"
}

# Guard against the classic "works in dev, broken in the bundle" trap: the dev
# venv accumulates packages that requirements.txt never listed, so the portable
# runtime ships without them and the backend 500s at runtime (e.g. pytz, the
# LLM SDKs). Statically scan the copied backend for third-party imports and
# assert every one resolves in the portable runtime. Fail the build if not.
verify_backend_deps() {
    echo "==> Verifying backend dependencies are present in portable runtime"
    "$PORTABLE_PY" - "$BACKEND_DEST" <<'PY'
import ast, os, sys, importlib.util
backend_dir = sys.argv[1]
# Make the bundle's own packages resolvable (both `import backend.x` and `from core import x` styles).
sys.path.insert(0, os.path.dirname(backend_dir))  # parent → resolves `backend`
sys.path.insert(0, backend_dir)                   # backend → resolves `core`, `app`, ...
stdlib = set(sys.stdlib_module_names)
# Modules that are installed AT RUNTIME by the user (Whisper feature), not
# bundled. They are imported lazily inside functions and must NOT fail the
# build. Keep this list tight.
# cv2: speaker framing (backend/services/studio/framing.py), installed on demand like Whisper.
# numpy: imported only after loading Whisper, for the PyAV decoding fallback;
# faster-whisper's runtime installation provides it through its dependencies.
# playwright is bundled since 1.5.7 (packaging/requirements/requirements-desktop.txt) and checked by verify_playwright_bundled.
runtime_optional = {"faster_whisper", "ctranslate2", "huggingface_hub", "cv2", "numpy", "funasr", "torch", "modelscope"}
mods = set()
for root, _, files in os.walk(backend_dir):
    if '__pycache__' in root:
        continue
    for f in files:
        if not f.endswith('.py'):
            continue
        try:
            tree = ast.parse(open(os.path.join(root, f), encoding='utf-8').read())
        except Exception:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    mods.add(a.name.split('.')[0])
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                mods.add(n.module.split('.')[0])
missing = sorted(
    m for m in mods
    if m and not m.startswith('_') and m not in stdlib
    and m not in runtime_optional
    and importlib.util.find_spec(m) is None
)
if missing:
    print("ERROR: backend imports modules missing from the portable runtime:")
    for m in missing:
        print("  -", m)
    print("Add them to requirements.txt so the bundle installs them.")
    sys.exit(1)
print("OK (all backend imports resolve)")
PY
}

# extract_from_zip <zip> <member-basename> <dest-file>
# Pulls a single file (matched by basename, first hit wins) out of a zip.
# Git Bash has no `unzip`, so use Python's zipfile.
extract_from_zip() {
    "$PORTABLE_PY" - "$1" "$2" "$3" <<'PY'
import os, shutil, sys, zipfile
zip_path, wanted, dest = sys.argv[1:4]
with zipfile.ZipFile(zip_path) as zf:
    for info in zf.infolist():
        if not info.is_dir() and os.path.basename(info.filename) == wanted:
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            print(f"  extracted {info.filename} -> {dest}")
            break
    else:
        print(f"ERROR: {wanted} not found inside {zip_path}")
        sys.exit(1)
PY
}

build_frontend() {
    echo "==> Building frontend"
    local ver
    ver=$(app_version)
    (cd frontend && VITE_APP_VERSION="$ver" npm ci --silent && NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--max-old-space-size=4096" VITE_APP_VERSION="$ver" npm run build)
    echo "OK"
}

# Reads the version from tauri.conf.json so artifact names never drift from the app version.
app_version() {
    local v
    v=$(grep '"version"' src-tauri/tauri.conf.json | head -1 | sed -E 's/.*"version"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/')
    echo "${v:-1.1.0}"
}
