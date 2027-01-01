"""Regression tests for v1.8.6 PR-5 (Dot Debian 13 sign-off CLI/doctor polish)."""
from __future__ import annotations

import argparse
import json

from backend.cli_parts import run_commands
from backend.services import local_runner, mcp_telemetry, packaging_runtime


def test_default_provider_missing_key_guidance_is_headless_and_copy_pasteable(monkeypatch, capsys):
    desktop_err = (
        "没有可用的 LLM 提供商（当前选择：阿里通义千问 · qwen-plus），缺少 API Key 或本地服务地址。"
        " 需要自备 API Key（本机 Ollama / LM Studio 则先启动服务）。"
        "到「设置 → 服务商与模型」填写提供商、密钥和模型名，点「测试连接」后再试。"
    )
    sanitized = run_commands._sanitize_cli_llm_error(desktop_err)
    assert "设置 → 服务商与模型" not in sanitized
    assert "AUTOCLIP_API_KEY=" in sanitized
    assert "autoclip run <video> --provider openai --model gpt-4o-mini" in sanitized
    assert "autoclip ingest <video> --srt <srt>" in sanitized
    assert "autoclip render <project_id> --plan plan.json" in sanitized
    assert "produce --provider" not in sanitized

    # Verify cmd_produce rewrites the desktop hint in JSON output
    from backend.services import quick_output_runner as quick

    monkeypatch.setattr(quick, "start", lambda *a, **kw: "proj-test-1")
    monkeypatch.setattr(
        quick,
        "wait",
        lambda pid, timeout=None: {
            "project_id": pid,
            "status": "failed",
            "error_code": "llm_not_configured",
            "error": desktop_err,
        },
    )
    monkeypatch.setattr(mcp_telemetry, "record", lambda *a, **kw: None)

    args = argparse.Namespace(
        source="demo.mp4",
        platform=["douyin"],
        name=None,
        srt=None,
        instruction="",
        browser=None,
        portrait_style="auto",
        template=None,
        timeout=30,
        json=True,
    )
    rc = run_commands.cmd_produce(args)
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert "设置 → 服务商与模型" not in out["error"]
    assert "autoclip ingest <video> --srt <srt>" in out["error"]


def test_doctor_reports_packaging_status_zero_key_readiness_and_headless_llm_hint(monkeypatch, capsys):
    monkeypatch.setattr(packaging_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(packaging_runtime, "ensure_on_path", lambda: None)
    monkeypatch.setattr(
        packaging_runtime,
        "get_status",
        lambda: {"status": "installed", "browser": {"ready": True}},
    )
    monkeypatch.setattr(
        local_runner,
        "check_llm_connection",
        lambda: {
            "ok": False,
            "provider": "qwen",
            "model": "qwen-plus",
            "error": f"未配置 API Key。需要自备密钥：{local_runner.HEADLESS_LLM_HINT}",
        },
    )

    rep = local_runner.environment_report()
    assert "packaging" in rep
    assert rep["packaging"]["ok"] is True
    assert rep["packaging"]["install_command"] == "autoclip runtime install packaging"
    assert "zero_key_render" in rep
    assert "autoclip ingest" in rep["zero_key_render"]["note"]
    assert "设置 → 服务商与模型" not in rep["llm"]["error"]

    # Human-readable doctor output
    monkeypatch.setattr(local_runner, "configure_llm", lambda _override: {})
    monkeypatch.setattr(local_runner, "environment_report", lambda: rep)
    args = argparse.Namespace(
        json=False,
        provider=None,
        model=None,
        api_key=None,
        base_url=None,
    )
    run_commands.cmd_doctor(args)
    stdout = capsys.readouterr().out
    assert "packaging" in stdout
    assert "零密钥渲染" in stdout
    assert "设置 → 服务商与模型" not in stdout


def test_runtime_install_human_failure_prints_reason_and_next_step(monkeypatch, capsys):
    monkeypatch.setattr(
        run_commands,
        "_install_single_runtime",
        lambda name, index_url=None: {"component": name, "ok": False, "error": "Chromium 下载超时"},
    )
    monkeypatch.setattr(mcp_telemetry, "record", lambda *a, **kw: None)

    args = argparse.Namespace(component="packaging", index_url=None, json=False)
    rc = run_commands.cmd_runtime_install(args)
    assert rc == 1
    stdout = capsys.readouterr().out
    assert "packaging" in stdout
    assert "Chromium 下载超时" in stdout
    assert "autoclip runtime install packaging --index-url" in stdout
