"""AtomCode 接入：配置路径 / 合并写入 / 失败保护。全部落在 tmp_path，不碰真实用户配置。"""
import json
import os
import sys

import pytest

from backend.services import atomcode_setup

SERVER = {"command": ["/opt/venv/bin/autoclip", "mcp"], "cwd": None, "environment": None, "kind": "autoclip"}
MODULE_SERVER = {
    "command": [sys.executable, "-m", "backend.mcp_server"],
    "cwd": "/repo",
    "environment": {"PYTHONPATH": "/repo"},
    "kind": "module",
}
ENTRY = {"command": "/opt/venv/bin/autoclip", "args": ["mcp"], "timeout_ms": atomcode_setup.TOOL_TIMEOUT_MS}


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_config_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("ATOMCODE_HOME", str(tmp_path / "custom"))
    assert atomcode_setup.atomcode_config_path("global") == tmp_path / "custom" / "mcp.json"
    monkeypatch.delenv("ATOMCODE_HOME")
    monkeypatch.setattr(atomcode_setup.Path, "home", lambda: tmp_path)
    assert atomcode_setup.atomcode_config_path("global") == tmp_path / ".atomcode" / "mcp.json"
    assert atomcode_setup.atomcode_config_path("project", tmp_path) == tmp_path / ".mcp.json"


def test_creates_config_and_second_run_is_unchanged(tmp_path):
    target = tmp_path / "new" / "mcp.json"
    report = atomcode_setup.install_atomcode(target, server=SERVER)
    assert report["ok"] is True and report["action"] == "created"
    assert _read(target) == {"mcpServers": {"autoclip": ENTRY}}
    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "unchanged"
    assert not (tmp_path / "new" / "mcp.json.bak").exists()


def test_merge_preserves_other_servers_and_backs_up(tmp_path):
    target = tmp_path / "mcp.json"
    original = {"note": "keep", "mcpServers": {"other": {"url": "https://example.com/mcp"}}}
    target.write_text(json.dumps(original), encoding="utf-8")

    report = atomcode_setup.install_atomcode(target, server=SERVER)
    assert report["action"] == "updated"
    assert _read(target) == {"note": "keep", "mcpServers": {**original["mcpServers"], "autoclip": ENTRY}}
    assert _read(tmp_path / "mcp.json.bak") == original


@pytest.mark.parametrize("extra", [{}, {"mcpServers": {"new": {"command": "new"}}}])
def test_legacy_servers_key_becomes_the_only_section(tmp_path, extra):
    """AtomCode 遇到 servers 与 mcpServers 同时存在会拒绝整份配置，写入后只能剩一个。"""
    target = tmp_path / "mcp.json"
    target.write_text(json.dumps({"servers": {"old": {"command": "old"}}, **extra}), encoding="utf-8")

    assert atomcode_setup.install_atomcode(target, server=SERVER)["ok"] is True
    data = _read(target)
    assert "servers" not in data
    assert set(data["mcpServers"]) == {"old", "autoclip", *extra.get("mcpServers", {})}


@pytest.mark.parametrize("servers", [{}, None])
def test_leftover_servers_key_is_removed_even_if_entry_is_current(tmp_path, servers):
    target = tmp_path / "mcp.json"
    target.write_text(json.dumps({"servers": servers, "mcpServers": {"autoclip": ENTRY}}), encoding="utf-8")

    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "updated"
    assert _read(target) == {"mcpServers": {"autoclip": ENTRY}}
    assert (tmp_path / "mcp.json.bak").exists()
    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "unchanged"


def test_same_name_entries_are_merged_field_by_field(tmp_path):
    target = tmp_path / "mcp.json"
    legacy = {"command": "/old", "env": {"A": "1"}, "timeout_ms": 5000, "disabled": True}
    current = {"command": "/new", "timeout_ms": 9000}
    target.write_text(json.dumps({"servers": {"autoclip": legacy}, "mcpServers": {"autoclip": current}}), encoding="utf-8")

    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "updated"
    expected = {**ENTRY, "env": {"A": "1"}, "timeout_ms": 9000, "disabled": True}
    assert _read(target) == {"mcpServers": {"autoclip": expected}}


@pytest.mark.parametrize("env, merged", [({"BOTH": "new"}, {"FOO": "1", "BOTH": "new"}), (None, {"FOO": "1", "BOTH": "old"})])
def test_same_name_entries_merge_env_by_key(tmp_path, env, merged):
    target = tmp_path / "mcp.json"
    legacy = {"command": "old", "env": {"FOO": "1", "BOTH": "old"}}
    target.write_text(
        json.dumps({"servers": {"autoclip": legacy}, "mcpServers": {"autoclip": {**ENTRY, "env": env}}}), encoding="utf-8"
    )

    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "updated"
    assert _read(target) == {"mcpServers": {"autoclip": {**ENTRY, "env": merged}}}


def test_current_entry_under_the_legacy_key_is_migrated(tmp_path):
    target = tmp_path / "mcp.json"
    original = {"servers": {"autoclip": ENTRY}}
    target.write_text(json.dumps(original), encoding="utf-8")

    assert atomcode_setup.install_atomcode(target, server=SERVER)["action"] == "updated"
    assert _read(target) == {"mcpServers": {"autoclip": ENTRY}}
    assert _read(tmp_path / "mcp.json.bak") == original


def test_reinstall_keeps_custom_fields(tmp_path):
    target = tmp_path / "mcp.json"
    custom = {"env": {"AUTOCLIP_DATA_DIR": "D:/clips"}, "timeout_ms": 5000, "disabled": True}
    target.write_text(json.dumps({"mcpServers": {"autoclip": {"command": "/old/autoclip", **custom}}}), encoding="utf-8")

    report = atomcode_setup.install_atomcode(target, server=SERVER)
    assert report["action"] == "updated"
    assert _read(target)["mcpServers"]["autoclip"] == {"command": SERVER["command"][0], "args": ["mcp"], **custom}
    assert any("disabled=true" in w for w in report["warnings"])


def test_module_fallback_refreshes_pythonpath_and_keeps_env(tmp_path):
    target = tmp_path / "mcp.json"
    env = {"AUTOCLIP_DATA_DIR": "/clips", "PYTHONPATH": os.pathsep.join(["/extra", "/repo"])}
    target.write_text(json.dumps({"mcpServers": {"autoclip": {"command": "python", "env": env}}}), encoding="utf-8")

    report = atomcode_setup.install_atomcode(target, server=MODULE_SERVER)
    entry = _read(target)["mcpServers"]["autoclip"]
    assert entry["command"] == sys.executable and entry["args"] == ["-m", "backend.mcp_server"]
    assert entry["env"] == {"AUTOCLIP_DATA_DIR": "/clips", "PYTHONPATH": os.pathsep.join(["/repo", "/extra"])}
    assert "cwd" not in entry
    assert any("回退" in w for w in report["warnings"])
    assert atomcode_setup.install_atomcode(target, server=MODULE_SERVER)["action"] == "unchanged"


def test_commented_config_needs_force(tmp_path):
    target = tmp_path / "mcp.json"
    original = '{\n  // 注释\n  "mcpServers": {}\n}\n'
    target.write_text(original, encoding="utf-8")

    report = atomcode_setup.install_atomcode(target, server=SERVER)
    assert report["ok"] is False and report["action"] == "manual" and report["snippet"]
    assert target.read_text(encoding="utf-8") == original

    report = atomcode_setup.install_atomcode(target, server=SERVER, force=True)
    assert report["action"] == "updated" and any("注释" in w for w in report["warnings"])
    assert _read(target)["mcpServers"]["autoclip"] == ENTRY
    assert (tmp_path / "mcp.json.bak").read_text(encoding="utf-8") == original


@pytest.mark.parametrize("original", [
    "{不是 JSON",
    "[]",
    '{"mcpServers": []}',
    '{"mcpServers": {"autoclip": []}}',
    '{"servers": {"autoclip": "x"}, "mcpServers": {"autoclip": {"command": "a"}}}',
    '{"mcpServers": {"autoclip": {"command": "a", "env": "broken"}}}',
    '{"mcpServers": {"autoclip": {"command": "a", "env": {"PYTHONPATH": 123}}}}',
])
def test_unusable_config_is_never_overwritten(tmp_path, original):
    target = tmp_path / "mcp.json"
    target.write_text(original, encoding="utf-8")
    report = atomcode_setup.install_atomcode(target, server=MODULE_SERVER, force=True)
    assert report["ok"] is False and report["error"]
    assert target.read_text(encoding="utf-8") == original
    assert not (tmp_path / "mcp.json.bak").exists()


def test_cli_project_scope_writes_mcp_json_and_leaves_opencode_alone(tmp_path, monkeypatch, capsys):
    from backend import cli

    monkeypatch.setattr(atomcode_setup, "detect_server", lambda: SERVER)
    args = cli.build_parser().parse_args(["mcp", "install", "atomcode", "--scope", "project", "--dir", str(tmp_path)])
    assert cli.cmd_mcp_install(args) == 0
    assert "/mcp trust" in capsys.readouterr().out
    assert _read(tmp_path / ".mcp.json")["mcpServers"]["autoclip"] == ENTRY
    assert [p.name for p in tmp_path.iterdir()] == [".mcp.json"]
