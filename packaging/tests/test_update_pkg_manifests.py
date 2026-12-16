"""Offline schema/contract tests; optional real Homebrew DSL and WinGet CLI checks."""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import update_pkg_manifests as pkg


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def published(tmp_path):
    tag = "v9.14.27"
    commit = "a" * 40
    files = dict(zip(pkg.names(tag[1:]), (b"mac installer", b"windows installer"), strict=True))
    raw = json.dumps({"schema_version": 1, "tag": tag, "commit": commit, "build_run_id": 123,
                      "assets": {n: sha(b) for n, b in files.items()}}).encode()
    files["build-provenance.json"] = raw
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    return tag[1:], {"tag_name": tag, "id": 1, "draft": False, "prerelease": False, "published_at": "2026-12-11",
                     "assets": [{"name": n, "size": len(b), "digest": "sha256:" + sha(b), "state": "uploaded",
                                 "browser_download_url": f"https://github.com/{pkg.REPO}/releases/download/{tag}/{n}"}
                                for n, b in files.items()]}, raw, commit


def schemas(files, version):
    found = {}
    for rel, data in files.items():
        if not rel.endswith(".yaml"):
            continue
        doc = yaml.safe_load(data)
        kind = doc["ManifestType"]
        schema = json.loads((pkg.ROOT / f"packaging/schemas/winget-1.6.0/manifest.{kind}.1.6.0.json").read_text())
        Draft7Validator(schema).validate(doc)
        assert schema["$id"].encode() in data.splitlines()[0]
        assert doc["PackageVersion"] == version and doc["PackageIdentifier"] == pkg.ID
        assert doc["ManifestVersion"] == "1.6.0" and kind not in found
        found[kind] = doc
    assert set(found) == {"version", "installer", "defaultLocale", "locale"}
    assert found["defaultLocale"]["PackageLocale"] == found["version"]["DefaultLocale"] == "en-US"
    assert found["locale"]["PackageLocale"] == "zh-CN"
    installer = found["installer"]
    assert (installer["InstallerType"], installer["Scope"]) == ("nullsoft", "user")
    assert installer["AppsAndFeaturesEntries"][0]["Publisher"] == found["defaultLocale"]["Publisher"] == "autoclip"
    assert installer["InstallerSwitches"] == {"Silent": "/S", "SilentWithProgress": "/S"}
    assert len(installer["Installers"]) == 1 and installer["Installers"][0]["Architecture"] == "x64"
    return installer["Installers"][0]


def test_new_version_render_and_idempotence(published, tmp_path):
    version = published[0]
    evidence = pkg.verify(*published, tmp_path)
    files = pkg.render(version, evidence)
    installer = schemas(files, version)
    mac, win = [evidence["assets"][n] for n in pkg.names(version)]
    assert installer["InstallerSha256"] == win["sha256"].upper() and installer["InstallerUrl"] == win["url"]
    rb = files["homebrew/autoclip.rb"].decode()
    assert f'sha256 "{mac["sha256"]}"' in rb and f'version "{version}"' in rb
    assert mac["url"] in rb.replace("#{version}", version)
    assert not re.search(r"@[A-Z_]+@", str(files))
    dst = tmp_path / "out"
    assert set(pkg.write_files(dst, files)) == set(pkg.FILES)
    before = [(dst / n).stat().st_mtime_ns for n in files]
    assert pkg.write_files(dst, files) == [] and before == [(dst / n).stat().st_mtime_ns for n in files]
    (dst / pkg.FILES[0]).write_bytes(b"edited")
    with pytest.raises(ValueError, match="need updating"):
        pkg.write_files(dst, files, check=True)
    assert (dst / pkg.FILES[0]).read_bytes() == b"edited"


@pytest.mark.parametrize("defect", ["draft", "prerelease", "wrong_tag", "not_published", "duplicate",
                                    "missing", "foreign_url", "asset_digest", "provenance_digest",
                                    "source_commit", "bad_file", "missing_digest"])
def test_bad_release_rejected_before_render(published, tmp_path, defect):
    version, release, raw, commit = copy.deepcopy(published)
    a = release["assets"][0]
    if defect in ("draft", "prerelease"):
        release[defect] = True
    elif defect == "wrong_tag":
        release["tag_name"] = "v1.0.0"
    elif defect == "not_published":
        release["published_at"] = None
    elif defect == "duplicate":
        release["assets"].append(a)
    elif defect == "missing":
        release["assets"].remove(a)
    elif defect == "foreign_url":
        a["browser_download_url"] = "https://example.org/setup.exe"
    elif defect == "asset_digest":
        a["digest"] = "sha256:" + "0" * 64
    elif defect == "missing_digest":
        a.pop("digest")
    elif defect == "provenance_digest":
        raw += b" "
    elif defect == "source_commit":
        commit = "b" * 40
    elif defect == "bad_file":
        (tmp_path / a["name"]).write_bytes(b"x" * a["size"])
    with pytest.raises(ValueError):
        pkg.verify(version, release, raw, commit, tmp_path)


def test_checked_in_manifests():
    files = {n: (pkg.ROOT / "packaging" / n).read_bytes() for n in pkg.FILES}
    version = yaml.safe_load(files[f"winget/{pkg.ID}.yaml"])["PackageVersion"]
    installer = schemas(files, version)
    evidence = json.loads((pkg.ROOT / f"packaging/reports/v{version}-hashes.json").read_text())
    assert files == pkg.render(version, evidence)
    assert evidence["manifests"] == {n: sha(data) for n, data in files.items()}
    assert installer["InstallerUrl"] == evidence["assets"][pkg.names(version)[1]]["url"]


def test_brew_dsl_and_strict_audit():
    tap = os.getenv("AUTOCLIP_TEST_CASK")
    if not tap:
        pytest.skip("set AUTOCLIP_TEST_CASK to a local tap copy for the real Homebrew validator")
    brew = os.getenv("AUTOCLIP_BREW", "brew")
    path = Path(subprocess.check_output([brew, "edit", "--cask", "--print-path", tap], text=True).strip())
    assert path.read_bytes() == (pkg.ROOT / "packaging/homebrew/autoclip.rb").read_bytes()
    data = json.loads(subprocess.check_output([brew, "info", "--json=v2", "--cask", tap]))["casks"][0]
    release = json.loads((pkg.ROOT / f"packaging/reports/v{data['version']}-hashes.json").read_text())
    dmg = release["assets"][pkg.names(data["version"])[0]]
    assert (data["sha256"], data["url"]) == (dmg["sha256"], dmg["url"])
    assert data["depends_on"]["arch"] == [{"type": "arm", "bits": 64}]
    assert any(a.get("app") == ["AutoClip Desktop.app"] for a in data["artifacts"])
    trash = next(a["zap"][0]["trash"] for a in data["artifacts"] if "zap" in a)
    assert trash and all("com.autoclip.desktop" in x and "*" not in x for x in trash)
    subprocess.run([brew, "style", "--cask", tap], check=True)
    subprocess.run([brew, "audit", "--cask", "--strict", tap], check=True)


@pytest.mark.skipif(shutil.which("winget") is None, reason="native WinGet CLI not present")
def test_native_winget():
    subprocess.run(["winget", "validate", "--manifest", str(pkg.ROOT / "packaging/winget")], check=True)
