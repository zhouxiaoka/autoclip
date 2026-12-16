#!/usr/bin/env python3
"""Generate local AutoClip Cask and WinGet manifests from a published stable release."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "zhouxiaoka/autoclip"
ROOT = Path(__file__).resolve().parents[1]
ID = "zhouxiaoka.AutoClip"
FILES = ("homebrew/autoclip.rb", *(f"winget/{ID}{suffix}.yaml" for suffix in
          ("", ".installer", ".locale.en-US", ".locale.zh-CN")))


def version_number(value):
    if not re.fullmatch(r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value):
        raise ValueError("expected a stable version such as 1.7.3 or v1.7.3")
    return value.removeprefix("v")


def names(version):
    return [f"AutoClip.Desktop_{version}_aarch64.dmg", f"AutoClip.Desktop_{version}_x64-setup.exe"]


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def asset(release, name):
    found = [a for a in release["assets"] if a["name"] == name]
    if len(found) != 1 or found[0]["state"] != "uploaded" or found[0]["size"] <= 0:
        raise ValueError(f"missing, ambiguous or incomplete asset: {name}")
    a = found[0]
    url = f"https://github.com/{REPO}/releases/download/{release['tag_name']}/{name}"
    if a["browser_download_url"] != url:
        raise ValueError(f"unexpected download URL for {name}")
    return a


def verify(version, release, raw, commit, asset_dir=None):
    tag = "v" + version
    if release["tag_name"] != tag or release["draft"] or release["prerelease"] or not release["published_at"]:
        raise ValueError(f"{tag} is not a published stable release")
    prov_asset = asset(release, "build-provenance.json")
    if len(raw) != prov_asset["size"] or prov_asset.get("digest") != "sha256:" + hashlib.sha256(raw).hexdigest():
        raise ValueError("build-provenance.json does not match Release asset")
    prov = json.loads(raw)
    if (prov["schema_version"] != 1 or prov["tag"] != tag or not re.fullmatch("[0-9a-f]{40}", commit)
            or prov["commit"] != commit):
        raise ValueError("provenance schema, tag or source commit mismatch")
    checked = {}
    for name in names(version):
        a = asset(release, name)
        sha = prov["assets"].get(name, "")
        if not re.fullmatch("[0-9a-f]{64}", sha) or a.get("digest") != "sha256:" + sha:
            raise ValueError(f"provenance / Release digest mismatch: {name}")
        item = {"url": a["browser_download_url"], "bytes": a["size"], "sha256": sha}
        if asset_dir is not None:
            path = asset_dir / name
            if path.stat().st_size != a["size"] or file_hash(path) != sha:
                raise ValueError(f"downloaded file mismatch: {name}")
            item["file_sha256_verified"] = True
        checked[name] = item
    return {"tag": tag, "source_commit": commit, "release_id": release["id"],
            "published_at": release["published_at"], "build_run_id": prov["build_run_id"],
            "provenance_sha256": hashlib.sha256(raw).hexdigest(), "assets": checked}


def render(version, evidence):
    dmg, exe = (evidence["assets"][name] for name in names(version))
    values = {"VERSION": version, "DMG_SHA": dmg["sha256"],
              "EXE_URL": exe["url"], "EXE_SHA": exe["sha256"].upper()}
    files = {}
    for rel in FILES:
        template = (ROOT / "packaging/templates" / (rel + ".in")).read_text(encoding="utf-8")
        files[rel] = re.sub(r"@([A-Z_]+)@", lambda m: values[m[1]], template).encode("utf-8")
    return files


def write_files(root, files, check=False):
    changed = [rel for rel, data in files.items()
               if not (root / rel).is_file() or (root / rel).read_bytes() != data]
    if changed and check:
        raise ValueError("manifests need updating: " + ", ".join(changed))
    for rel in changed:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(files[rel])
        staged = Path(tmp.name)
        try:
            staged.chmod(0o644)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    return changed


def gh(*args):
    return subprocess.check_output(["gh", *args])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--asset-dir", type=Path, help="also hash both previously downloaded installers")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "packaging")
    parser.add_argument("--report", type=Path, help="evidence path (default for updates: OUTPUT/reports/vVERSION-hashes.json)")
    parser.add_argument("--check", action="store_true", help="fail on drift without changing manifests")
    args = parser.parse_args()
    try:
        version = version_number(args.version)
        tag = "v" + version
        release = json.loads(gh("api", f"repos/{REPO}/releases/tags/{tag}"))
        commit = gh("api", f"repos/{REPO}/commits/{tag}", "--jq", ".sha").decode().strip()
        raw = gh("release", "download", tag, "--repo", REPO, "--pattern", "build-provenance.json", "--output", "-")
        evidence = verify(version, release, raw, commit, args.asset_dir)
        files = render(version, evidence)
        changed = write_files(args.output_dir, files, args.check)
        report = args.report or (None if args.check else args.output_dir / "reports" / f"{tag}-hashes.json")
        if report:
            evidence["manifests"] = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
            write_files(report.parent, {report.name: (json.dumps(evidence, indent=2) + "\n").encode("utf-8")})
        print(f"{tag}: verified {len(files)} manifests; {len(changed)} changed")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
