#!/usr/bin/env python3
"""Sign nested Mach-O binaries inside bundled .whl archives for macOS notarization.

Apple's notarization service recursively inspects ZIP archives (including Python
wheels under Contents/Resources) and rejects unsigned Mach-O binaries inside
them. This helper scans a directory tree for ``*.whl`` files, signs any nested
Mach-O binaries with Developer ID + Hardened Runtime + secure timestamp, updates
the wheel's ``*.dist-info/RECORD`` hashes/sizes per PEP 427, and atomically
repacks the wheel.

Stdlib-only. Never prints signing identities or other secret values.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Sequence

_SINGLE_ARCH_MACHO_MAGICS = frozenset(
    {
        b"\xfe\xed\xfa\xce",  # MH_MAGIC (32-bit big-endian)
        b"\xce\xfa\xed\xfe",  # MH_CIGAM (32-bit little-endian)
        b"\xfe\xed\xfa\xcf",  # MH_MAGIC_64 (64-bit big-endian)
        b"\xcf\xfa\xed\xfe",  # MH_CIGAM_64 (64-bit little-endian)
    }
)
_FAT_MACHO_MAGICS_BE = frozenset(
    {
        b"\xca\xfe\xba\xbe",  # FAT_MAGIC (big-endian; also Java .class)
        b"\xca\xfe\xba\xbf",  # FAT_MAGIC_64 (big-endian)
    }
)
_FAT_MACHO_MAGICS_LE = frozenset(
    {
        b"\xbe\xba\xfe\xca",  # FAT_CIGAM (little-endian)
        b"\xbf\xba\xfe\xca",  # FAT_CIGAM_64 (little-endian)
    }
)


def is_macho_header(header: bytes) -> bool:
    """Return True if *header* begins with a Mach-O or Mach-O Fat magic number."""
    if len(header) < 4:
        return False
    magic = header[:4]
    if magic in _SINGLE_ARCH_MACHO_MAGICS:
        return True
    if magic in _FAT_MACHO_MAGICS_BE:
        # Distinguish Mach-O fat binaries (small nfat_arch, typically 1..32)
        # from Java .class files (0xCAFEBABE followed by minor/major version >= 45).
        if len(header) < 8:
            return True
        nfat_arch = int.from_bytes(header[4:8], "big")
        return 1 <= nfat_arch <= 32
    if magic in _FAT_MACHO_MAGICS_LE:
        if len(header) < 8:
            return True
        nfat_arch = int.from_bytes(header[4:8], "little")
        return 1 <= nfat_arch <= 32
    return False


def pep427_hash_and_size(data: bytes) -> tuple[str, str]:
    """Return ``('sha256=<urlsafe_b64_nopad>', '<byte_len>')`` per PEP 427."""
    digest = hashlib.sha256(data).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}", str(len(data))


def update_record_csv(
    record_text: str,
    record_rel_path: str,
    updated_files: dict[str, bytes],
) -> str:
    """Update PEP 427 ``RECORD`` CSV entries for *updated_files*.

    - Preserves untouched entries verbatim.
    - Updates ``hash`` and ``size`` for every path in *updated_files*.
    - Keeps the self-referencing ``RECORD,,`` entry hash and size empty.
    - Appends any updated path missing from the original ``RECORD`` before the
      ``RECORD,,`` line (or at the end if absent).
    """
    rows = list(csv.reader(io.StringIO(record_text)))
    seen: set[str] = set()
    new_rows: list[list[str]] = []
    record_self_row: list[str] | None = None

    for row in rows:
        if not row:
            continue
        rel_path = row[0]
        if rel_path == record_rel_path:
            record_self_row = [rel_path, "", ""]
            continue
        if rel_path in updated_files:
            h, sz = pep427_hash_and_size(updated_files[rel_path])
            new_rows.append([rel_path, h, sz])
            seen.add(rel_path)
        else:
            new_rows.append(row)

    for rel_path, data in updated_files.items():
        if rel_path not in seen:
            h, sz = pep427_hash_and_size(data)
            new_rows.append([rel_path, h, sz])

    if record_self_row is not None:
        new_rows.append(record_self_row)

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerows(new_rows)
    return out.getvalue()


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _safe_extract_path(base_dir: Path, member_name: str) -> Path:
    dest = (base_dir / member_name).resolve()
    base_resolved = base_dir.resolve()
    if dest != base_resolved and base_resolved not in dest.parents:
        raise ValueError(f"Unsafe zip member path: {member_name!r}")
    return dest


def _find_record_member(infos: Sequence[zipfile.ZipInfo]) -> str | None:
    for info in infos:
        parts = info.filename.split("/")
        if len(parts) == 2 and parts[0].endswith(".dist-info") and parts[1] == "RECORD":
            return info.filename
    return None


def sign_wheel(
    wheel_path: Path,
    identity: str,
    signer_cmd: Sequence[str] | None = None,
) -> int:
    """Sign all nested Mach-O binaries inside *wheel_path*.

    Returns the number of Mach-O binaries signed (0 if the wheel contained no
    Mach-O binaries and was left untouched).
    """
    with zipfile.ZipFile(wheel_path, "r") as zf:
        infos = zf.infolist()
        macho_members: list[str] = []
        for info in infos:
            if info.is_dir() or _is_symlink_info(info):
                continue
            with zf.open(info, "r") as member_fh:
                header = member_fh.read(8)
            if is_macho_header(header):
                macho_members.append(info.filename)

        if not macho_members:
            return 0

        record_member = _find_record_member(infos)

        with tempfile.TemporaryDirectory(prefix="autoclip-whl-sign-") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)

            # Extract all entries preserving Unix permissions.
            for info in infos:
                dest = _safe_extract_path(tmp_dir, info.filename)
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if _is_symlink_info(info):
                    target = zf.read(info).decode("utf-8")
                    os.symlink(target, dest)
                    continue
                with zf.open(info, "r") as src, dest.open("wb") as dst:
                    dst.write(src.read())
                mode = (info.external_attr >> 16) & 0o7777
                if mode:
                    os.chmod(dest, mode)

            # Sign each Mach-O binary.
            base_cmd = (
                list(signer_cmd)
                if signer_cmd is not None
                else [
                    "codesign",
                    "--force",
                    "--timestamp",
                    "--options",
                    "runtime",
                    "--sign",
                    identity,
                ]
            )
            updated_files: dict[str, bytes] = {}
            for member in macho_members:
                target_path = _safe_extract_path(tmp_dir, member)
                orig_mode = target_path.stat().st_mode
                if not (orig_mode & stat.S_IWUSR):
                    os.chmod(target_path, orig_mode | stat.S_IWUSR)
                try:
                    subprocess.run(
                        [*base_cmd, str(target_path)],
                        check=True,
                    )
                except subprocess.CalledProcessError as exc:
                    raise RuntimeError(
                        f"Failed to sign nested Mach-O binary {member} in {wheel_path.name} "
                        f"(exit code {exc.returncode})"
                    ) from None
                updated_files[member] = target_path.read_bytes()

            # Update *.dist-info/RECORD per PEP 427.
            updated_record_bytes: bytes | None = None
            if record_member is not None:
                record_path = _safe_extract_path(tmp_dir, record_member)
                record_text = record_path.read_text(encoding="utf-8")
                new_record_text = update_record_csv(
                    record_text,
                    record_member,
                    updated_files,
                )
                updated_record_bytes = new_record_text.encode("utf-8")

            # Repack into a sibling temp file and atomically replace wheel_path.
            orig_stat = wheel_path.stat()
            fd, tmp_whl_str = tempfile.mkstemp(
                dir=str(wheel_path.parent),
                prefix=f".{wheel_path.name}.",
                suffix=".tmp",
            )
            os.close(fd)
            tmp_whl = Path(tmp_whl_str)
            try:
                with zipfile.ZipFile(
                    tmp_whl,
                    "w",
                    compression=zipfile.ZIP_DEFLATED,
                ) as out_zf:
                    for info in infos:
                        new_info = zipfile.ZipInfo(
                            filename=info.filename,
                            date_time=info.date_time,
                        )
                        new_info.create_system = info.create_system
                        new_info.external_attr = info.external_attr
                        if info.is_dir():
                            new_info.compress_type = zipfile.ZIP_STORED
                            out_zf.writestr(new_info, b"")
                            continue
                        new_info.compress_type = zipfile.ZIP_DEFLATED
                        if _is_symlink_info(info):
                            out_zf.writestr(new_info, zf.read(info))
                        elif info.filename in updated_files:
                            out_zf.writestr(new_info, updated_files[info.filename])
                        elif (
                            record_member is not None
                            and info.filename == record_member
                            and updated_record_bytes is not None
                        ):
                            out_zf.writestr(new_info, updated_record_bytes)
                        else:
                            out_zf.writestr(new_info, zf.read(info))
                os.chmod(tmp_whl, orig_stat.st_mode & 0o7777)
                os.replace(tmp_whl, wheel_path)
            except BaseException:
                tmp_whl.unlink(missing_ok=True)
                raise

    return len(macho_members)


def sign_wheels_under(
    root: Path,
    identity: str,
    signer_cmd: Sequence[str] | None = None,
) -> tuple[int, int]:
    """Recursively find and sign nested Mach-O binaries in all ``*.whl`` under *root*.

    Returns ``(wheels_modified, binaries_signed)``.
    """
    wheels_modified = 0
    binaries_signed = 0
    for wheel_path in sorted(root.rglob("*.whl")):
        if not wheel_path.is_file():
            continue
        signed_count = sign_wheel(wheel_path, identity=identity, signer_cmd=signer_cmd)
        if signed_count > 0:
            wheels_modified += 1
            binaries_signed += signed_count
            noun = "binary" if signed_count == 1 else "binaries"
            print(f"    Signed {signed_count} nested Mach-O {noun} in {wheel_path.name}")
    return wheels_modified, binaries_signed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sign nested Mach-O binaries inside .whl archives for macOS notarization.",
    )
    parser.add_argument(
        "--root",
        required=True,
        type=Path,
        help="Root directory to search recursively for *.whl files.",
    )
    parser.add_argument(
        "--identity",
        default=None,
        help="Developer ID signing identity (defaults to APPLE_SIGNING_IDENTITY env var).",
    )
    parser.add_argument(
        "--signer",
        default=None,
        help="Optional custom signer command prefix (for testing instead of codesign).",
    )
    args = parser.parse_args(argv)

    root: Path = args.root
    if not root.is_dir():
        print(f"ERROR: wheel root directory not found: {root}", file=sys.stderr)
        return 1

    signer_cmd: list[str] | None = shlex.split(args.signer) if args.signer else None
    identity = args.identity if args.identity is not None else os.environ.get("APPLE_SIGNING_IDENTITY", "")
    if signer_cmd is None and not identity:
        print(
            "ERROR: signing identity required via --identity or APPLE_SIGNING_IDENTITY",
            file=sys.stderr,
        )
        return 1

    wheels_modified, binaries_signed = sign_wheels_under(
        root=root,
        identity=identity,
        signer_cmd=signer_cmd,
    )
    print(
        f"    Wheel signing complete: {binaries_signed} nested Mach-O "
        f"{'binary' if binaries_signed == 1 else 'binaries'} across {wheels_modified} "
        f"{'wheel' if wheels_modified == 1 else 'wheels'}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
