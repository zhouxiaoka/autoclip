# Shared macOS Developer ID code signing, Hardened Runtime, notarization, and
# stapling helpers sourced by scripts/build_macos_arm.sh.
#
# Local fallback: when APPLE_SIGNING_IDENTITY is unset/empty, falls back to
# ad-hoc signing so local developers without Apple certificates are unaffected.
#
# Developer ID mode (APPLE_SIGNING_IDENTITY set):
# - Never uses `codesign --deep` for signing; signs bottom-up (shared libs ->
#   bundled executables -> nested wheel binaries -> Contents/MacOS binaries ->
#   .app bundle).
# - Notarizes and staples both the .app bundle (before updater tarball & DMG
#   creation) and the signed .dmg.
# - Never echoes secret values, passwords, or .p8 contents.

_macos_is_macho_file() {
    local target="$1"
    local desc
    desc="$(file -b "$target" 2>/dev/null || true)"
    [[ "$desc" == *"Mach-O"* ]]
}

_macos_validate_notarization_config() {
    if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then
        return 2
    fi

    local has_p8=0 has_id=0 has_issuer=0
    [ -n "${APPLE_API_KEY_P8_PATH:-}" ] && has_p8=1
    [ -n "${APPLE_API_KEY_ID:-}" ] && has_id=1
    [ -n "${APPLE_API_ISSUER_ID:-}" ] && has_issuer=1

    local count=$((has_p8 + has_id + has_issuer))
    if [ "$count" -eq 3 ]; then
        if [ ! -f "$APPLE_API_KEY_P8_PATH" ]; then
            echo "ERROR: APPLE_API_KEY_P8_PATH does not point to an existing file" >&2
            return 1
        fi
        return 0
    fi

    if [ "$count" -gt 0 ]; then
        echo "ERROR: Partial Apple notarization credentials detected; set APPLE_API_KEY_P8_PATH, APPLE_API_KEY_ID, and APPLE_API_ISSUER_ID together" >&2
        return 1
    fi

    if [ -n "${CI:-}" ]; then
        echo "ERROR: APPLE_SIGNING_IDENTITY is set in CI but notarization credentials (APPLE_API_KEY_P8_PATH, APPLE_API_KEY_ID, APPLE_API_ISSUER_ID) are missing" >&2
        return 1
    fi

    return 2
}

macos_notarization_enabled() {
    local rc=0
    _macos_validate_notarization_config || rc=$?
    if [ "$rc" -eq 0 ]; then
        return 0
    elif [ "$rc" -eq 2 ]; then
        return 1
    else
        exit 1
    fi
}

sign_macos_app() {
    local app_path="$1"
    local entitlements_plist="${2:-$PROJECT_ROOT/src-tauri/entitlements.plist}"

    if [ ! -d "$app_path" ]; then
        echo "ERROR: app bundle not found: $app_path" >&2
        return 1
    fi

    if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then
        echo "==> Re-signing app (ad-hoc fallback; APPLE_SIGNING_IDENTITY unset)"
        codesign --force --deep --sign - "$app_path"
        echo "OK"
        return 0
    fi

    if [ ! -f "$entitlements_plist" ]; then
        echo "ERROR: entitlements plist not found: $entitlements_plist" >&2
        return 1
    fi

    echo "==> Signing app with Developer ID (bottom-up + Hardened Runtime)"
    xattr -cr "$app_path"

    local search_roots=()
    if [ -d "$app_path/Contents/Resources/resources" ]; then
        search_roots+=("$app_path/Contents/Resources/resources")
    fi
    if [ -d "$app_path/Contents/Frameworks" ]; then
        search_roots+=("$app_path/Contents/Frameworks")
    fi

    local shared_libs=()
    local resource_bins=()
    local root f
    if [ "${#search_roots[@]}" -gt 0 ]; then
        for root in "${search_roots[@]}"; do
            while IFS= read -r -d '' f; do
                if _macos_is_macho_file "$f"; then
                    case "$f" in
                        *.dylib|*.so|*.so.*)
                            shared_libs+=("$f")
                            ;;
                        *)
                            resource_bins+=("$f")
                            ;;
                    esac
                fi
            done < <(find "$root" -type f -print0)
        done
    fi

    echo "    Signing ${#shared_libs[@]} shared libraries (.dylib/.so)..."
    if [ "${#shared_libs[@]}" -gt 0 ]; then
        for f in "${shared_libs[@]}"; do
            codesign --force --timestamp --options runtime --sign "$APPLE_SIGNING_IDENTITY" "$f"
        done
    fi

    echo "    Signing ${#resource_bins[@]} bundled Mach-O executables..."
    if [ "${#resource_bins[@]}" -gt 0 ]; then
        for f in "${resource_bins[@]}"; do
            codesign --force --timestamp --options runtime \
                --entitlements "$entitlements_plist" \
                --sign "$APPLE_SIGNING_IDENTITY" "$f"
        done
    fi

    if [ -d "$app_path/Contents/Resources" ]; then
        echo "    Signing nested Mach-O binaries inside bundled .whl archives..."
        local wheel_py="${PYTHON_BIN:-python3}"
        local wheel_signer="${PROJECT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}/scripts/sign_macos_wheels.py"
        APPLE_SIGNING_IDENTITY="$APPLE_SIGNING_IDENTITY" \
            "$wheel_py" "$wheel_signer" --root "$app_path/Contents/Resources"
    fi

    local macos_bins=()
    if [ -d "$app_path/Contents/MacOS" ]; then
        while IFS= read -r -d '' f; do
            if _macos_is_macho_file "$f"; then
                macos_bins+=("$f")
            fi
        done < <(find "$app_path/Contents/MacOS" -type f -print0)
    fi

    echo "    Signing ${#macos_bins[@]} Contents/MacOS binaries..."
    if [ "${#macos_bins[@]}" -gt 0 ]; then
        for f in "${macos_bins[@]}"; do
            codesign --force --timestamp --options runtime \
                --entitlements "$entitlements_plist" \
                --sign "$APPLE_SIGNING_IDENTITY" "$f"
        done
    fi

    echo "    Signing app bundle..."
    codesign --force --timestamp --options runtime \
        --entitlements "$entitlements_plist" \
        --sign "$APPLE_SIGNING_IDENTITY" "$app_path"

    echo "==> Verifying app signature"
    codesign --verify --deep --strict --verbose=2 "$app_path"
    echo "OK"
}

notarize_macos_artifact() {
    local artifact_path="$1"
    if [ ! -e "$artifact_path" ]; then
        echo "ERROR: notarization target not found: $artifact_path" >&2
        return 1
    fi

    if ! macos_notarization_enabled; then
        echo "NOTE: Apple notarization credentials unset — skipping notarization for $(basename "$artifact_path")"
        return 0
    fi

    local submit_path="$artifact_path"
    local tmp_dir=""
    if [ -d "$artifact_path" ]; then
        tmp_dir="$(mktemp -d)"
        submit_path="$tmp_dir/$(basename "$artifact_path").zip"
        echo "==> Archiving $(basename "$artifact_path") for notarization"
        if ! ditto -c -k --keepParent "$artifact_path" "$submit_path"; then
            rm -rf "$tmp_dir"
            return 1
        fi
    fi

    echo "==> Submitting $(basename "$artifact_path") to Apple notarization service (--no-wait + resilient polling)"
    local submit_output=""
    local submit_rc=0
    local parsed_id=""
    local parsed_status=""
    local submit_attempt=1
    local max_submit_attempts="${APPLE_NOTARIZE_SUBMIT_RETRIES:-3}"
    while [ "$submit_attempt" -le "$max_submit_attempts" ]; do
        set +e
        submit_output="$(xcrun notarytool submit "$submit_path" \
            --key "$APPLE_API_KEY_P8_PATH" \
            --key-id "$APPLE_API_KEY_ID" \
            --issuer "$APPLE_API_ISSUER_ID" \
            --no-wait \
            --output-format json 2>&1)"
        submit_rc=$?
        set -e

        local parsed_fields=""
        parsed_fields="$(python3 -c '
import json, sys
raw = sys.stdin.read()
start = raw.find("{")
end = raw.rfind("}")
if start == -1 or end == -1 or end < start:
    sys.exit(0)
try:
    data = json.loads(raw[start:end + 1])
except Exception:
    sys.exit(0)
print(data.get("id", ""))
print(data.get("status", ""))
' <<< "$submit_output" || true)"
        parsed_id="$(printf '%s\n' "$parsed_fields" | sed -n '1p')"
        parsed_status="$(printf '%s\n' "$parsed_fields" | sed -n '2p')"

        if [ "$submit_rc" -eq 0 ] && [ -n "$parsed_id" ]; then
            break
        fi
        if [ "$submit_attempt" -lt "$max_submit_attempts" ]; then
            echo "WARN: notarytool submit attempt $submit_attempt/$max_submit_attempts failed (rc=$submit_rc); retrying in 15s..." >&2
            sleep 15
        fi
        submit_attempt=$((submit_attempt + 1))
    done

    if [ -n "$tmp_dir" ]; then
        rm -rf "$tmp_dir"
    fi

    if [ "$submit_rc" -ne 0 ] || [ -z "$parsed_id" ]; then
        echo "ERROR: Apple notarization submit failed for $(basename "$artifact_path") (rc=$submit_rc)" >&2
        echo "$submit_output" >&2
        return 1
    fi

    echo "==> Submission $parsed_id accepted for processing; polling Apple notary status"
    local timeout_sec="${APPLE_NOTARIZE_TIMEOUT_SEC:-3600}"
    local poll_interval="${APPLE_NOTARIZE_POLL_INTERVAL_SEC:-20}"
    local deadline=$(( $(date +%s) + timeout_sec ))
    local info_output=""
    local info_rc=0

    while [ "$parsed_status" != "Accepted" ]; do
        if [ "$parsed_status" = "Invalid" ] || [ "$parsed_status" = "Rejected" ]; then
            break
        fi
        if [ "$(date +%s)" -ge "$deadline" ]; then
            echo "ERROR: Apple notarization timed out after ${timeout_sec}s for $(basename "$artifact_path") (submission $parsed_id, last status=${parsed_status:-unknown})" >&2
            break
        fi
        sleep "$poll_interval"
        set +e
        info_output="$(xcrun notarytool info "$parsed_id" \
            --key "$APPLE_API_KEY_P8_PATH" \
            --key-id "$APPLE_API_KEY_ID" \
            --issuer "$APPLE_API_ISSUER_ID" \
            --output-format json 2>&1)"
        info_rc=$?
        set -e
        if [ "$info_rc" -ne 0 ]; then
            echo "WARN: Transient notarytool info error for $parsed_id (rc=$info_rc); continuing poll..." >&2
            continue
        fi
        local next_status=""
        next_status="$(python3 -c '
import json, sys
raw = sys.stdin.read()
start = raw.find("{")
end = raw.rfind("}")
if start == -1 or end == -1 or end < start:
    sys.exit(0)
try:
    data = json.loads(raw[start:end + 1])
except Exception:
    sys.exit(0)
print(data.get("status", ""))
' <<< "$info_output" || true)"
        if [ -n "$next_status" ]; then
            parsed_status="$next_status"
            echo "    [$(date +%H:%M:%S)] submission $parsed_id status: $parsed_status"
        fi
    done

    if [ "$parsed_status" != "Accepted" ]; then
        echo "ERROR: Apple notarization failed for $(basename "$artifact_path") (status=${parsed_status:-unknown}, submission $parsed_id)" >&2
        [ -n "$info_output" ] && echo "$info_output" >&2
        echo "==> Fetching Apple notarization log for submission $parsed_id" >&2
        xcrun notarytool log "$parsed_id" \
            --key "$APPLE_API_KEY_P8_PATH" \
            --key-id "$APPLE_API_KEY_ID" \
            --issuer "$APPLE_API_ISSUER_ID" >&2 || true
        return 1
    fi

    echo "OK (notarized $(basename "$artifact_path"), submission $parsed_id)"
}

staple_and_verify_macos_app() {
    local app_path="$1"
    echo "==> Stapling and verifying $(basename "$app_path")"
    xcrun stapler staple -v "$app_path"
    xcrun stapler validate -v "$app_path"
    spctl -a -vvv -t exec "$app_path"
    echo "OK"
}

sign_macos_dmg() {
    local dmg_path="$1"
    if [ -z "${APPLE_SIGNING_IDENTITY:-}" ]; then
        return 0
    fi
    if [ ! -f "$dmg_path" ]; then
        echo "ERROR: DMG not found for signing: $dmg_path" >&2
        return 1
    fi
    echo "==> Signing DMG with Developer ID"
    codesign --force --timestamp --sign "$APPLE_SIGNING_IDENTITY" "$dmg_path"
    codesign --verify --strict --verbose=2 "$dmg_path"
    echo "OK"
}

staple_and_verify_macos_dmg() {
    local dmg_path="$1"
    echo "==> Stapling and verifying $(basename "$dmg_path")"
    xcrun stapler staple -v "$dmg_path"
    xcrun stapler validate -v "$dmg_path"
    spctl -a -vvv -t open --context context:primary-signature "$dmg_path"
    echo "OK"
}
