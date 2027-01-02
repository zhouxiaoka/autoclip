"""Core pipeline, project inspection, provider listing, and diagnostics CLI commands."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from backend.services.local_runner import RunRequest


def _cli():
    from backend import cli

    return cli


def _sanitize_cli_llm_error(message: Any) -> Any:
    """Replace desktop-only Settings UI guidance with copy-pasteable headless CLI commands."""
    if isinstance(message, dict):
        return {k: _sanitize_cli_llm_error(v) for k, v in message.items()}
    if isinstance(message, list):
        return [_sanitize_cli_llm_error(v) for v in message]
    if not isinstance(message, str) or "设置 → 服务商与模型" not in message:
        return message
    from backend.services.local_runner import HEADLESS_LLM_HINT

    prefix = message.split("到「设置 → 服务商与模型」")[0].split("请到「设置 → 服务商与模型」")[0].rstrip()
    return f"{prefix} {HEADLESS_LLM_HINT}".strip()


def cmd_produce(args: argparse.Namespace) -> int:
    from backend.services import mcp_telemetry
    from backend.services import quick_output_runner as quick

    started = time.perf_counter()
    outcome = {"ok": False, "error_code": "failed", "job_id": None, "terminal": False}
    try:
        with contextlib.redirect_stdout(sys.stderr):
            project_id = quick.start(
                args.source,
                args.platform or ["douyin"],
                name=args.name,
                srt_path=args.srt,
                instruction=args.instruction,
                browser=args.browser,
                portrait_style=args.portrait_style,
                template=args.template,
            )
            if not args.json:
                print(f"1.5 一键出片 · {project_id} · 进度写入项目目录", file=sys.stderr)
            result = quick.wait(project_id, timeout=args.timeout)
            if result["status"] in ("completed", "partial") and not result.get("timed_out"):
                try:
                    from backend.services.studio.jobs_parts.automotion_beta import wait_for_project_automotion

                    am_timeout = 180.0
                    if args.timeout is not None:
                        am_timeout = min(180.0, max(0.0, float(args.timeout) - (time.perf_counter() - started)))
                    settled = wait_for_project_automotion(project_id, timeout_sec=am_timeout)
                    if not settled:
                        result["automotion_timed_out"] = True
                except Exception:  # noqa: BLE001 - never break CLI output on best-effort AutoMotion drain
                    pass
        ok = result["status"] in ("completed", "partial") and not result.get("timed_out")
        if result.get("timed_out"):
            error_code = "timeout"
        elif ok:
            error_code = "none"
        else:
            error_code = mcp_telemetry.normalize_error(result.get("error_code") or result.get("status"), ok=False)
        outcome = {"ok": ok, "error_code": error_code, "job_id": project_id, "terminal": True}
        if not ok:
            result = _sanitize_cli_llm_error(result)
        result["ok"] = ok
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    except quick.StyleDisabled as error:
        outcome = {"ok": False, "error_code": "disabled", "job_id": None, "terminal": False}
        print(json.dumps({"ok": False, "error_code": "disabled", "error": str(error)}, ensure_ascii=False))
        return 2
    except (ValueError, FileNotFoundError) as error:
        outcome = {"ok": False, "error_code": "invalid_input", "job_id": None, "terminal": False}
        print(json.dumps({"ok": False, "error_code": "invalid_input", "error": str(error)}, ensure_ascii=False))
        return 2
    finally:
        mcp_telemetry.record("produce", "cli", started, **outcome)


def cmd_ingest(args: argparse.Namespace) -> int:
    from backend.services import zero_key_pipeline

    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = zero_key_pipeline.prepare_media(
                args.source,
                name=args.name,
                srt_path=args.srt,
                browser=args.browser,
                transcribe=not args.no_transcribe,
                extract_keyframes=args.keyframes,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, FileNotFoundError) as error:
        print(json.dumps({"ok": False, "error_code": "invalid_input", "error": str(error)}, ensure_ascii=False))
        return 2
    except Exception as error:  # noqa: BLE001
        print(json.dumps({"ok": False, "error_code": "failed", "error": str(error)}, ensure_ascii=False))
        return 1


def cmd_render(args: argparse.Namespace) -> int:
    from backend.services import zero_key_pipeline

    try:
        plan_path = Path(args.plan).expanduser().resolve()
        if not plan_path.is_file():
            raise FileNotFoundError(f"方案文件不存在: {plan_path}")
        plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        if args.platform:
            plan_data["platforms"] = args.platform
        if args.template is not None:
            plan_data["template"] = args.template
        if args.no_subtitles:
            plan_data["subtitles"] = False
        if args.brand_outro:
            plan_data["brand_outro"] = True
        if getattr(args, "portrait_layout", None):
            plan_data["portrait_layout"] = args.portrait_layout
        with contextlib.redirect_stdout(sys.stderr):
            result = zero_key_pipeline.render_from_plan(
                args.project_id,
                plan_data,
                export_kits=not args.no_kits,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error_code": "invalid_input", "error": str(error)}, ensure_ascii=False))
        return 2
    except Exception as error:  # noqa: BLE001
        print(json.dumps({"ok": False, "error_code": "failed", "error": str(error)}, ensure_ascii=False))
        return 1


def cmd_outputs(args: argparse.Namespace) -> int:
    from backend.services import mcp_telemetry
    from backend.services import quick_output_runner as quick

    started = time.perf_counter()
    outcome = {"ok": False, "error_code": "invalid_input", "job_id": None, "terminal": False}
    try:
        result = quick.status(args.project_id, export_kits=args.export_kits)
        status = result.get("status")
        ok = status in ("completed", "partial", "running", "queued")
        terminal = status in ("completed", "partial", "failed", "interrupted", "cancelled")
        error_code = "none" if ok else mcp_telemetry.normalize_error(status, ok=False)
        outcome = {"ok": ok, "error_code": error_code, "job_id": args.project_id, "terminal": terminal}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, FileNotFoundError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    finally:
        mcp_telemetry.record("outputs", "cli", started, **outcome)


def cmd_run(args: argparse.Namespace) -> int:
    from backend.services import mcp_telemetry
    from backend.services.local_runner import configure_llm, prepare_project, run_pipeline, summarize_project

    started = time.perf_counter()
    outcome = {"ok": False, "error_code": "failed", "job_id": None, "terminal": False}
    t0 = time.time()
    try:
        return _cli()._cmd_run_body(args, outcome, configure_llm, prepare_project, run_pipeline, summarize_project, t0)
    finally:
        mcp_telemetry.record("run", "cli", started, **outcome)


def _cmd_run_body(args, outcome, configure_llm, prepare_project, run_pipeline, summarize_project, t0) -> int:
    c = _cli()
    try:
        info = configure_llm(c._llm_override(args))
    except Exception as e:  # noqa: BLE001
        outcome.update(ok=False, error_code="invalid_input")
        if args.json:
            print(json.dumps({"ok": False, "error_code": "invalid_input", "error": str(e)}, ensure_ascii=False))
        else:
            c._err(str(e))
        return 2

    from backend.services.studio.preflight import SourceRejected
    from backend.services.studio.readiness import TranscriptionNotReady

    req = RunRequest(
        video=Path(args.video),
        srt=Path(args.srt) if args.srt else None,
        name=args.name,
        category=args.category,
        min_score=args.min_score,
        register_db=not args.no_db,
    )
    try:
        video_in_raw = prepare_project(req, link=not args.copy)
    except (FileNotFoundError, TranscriptionNotReady, SourceRejected) as e:
        code = e.code if isinstance(e, SourceRejected) else "invalid_input"
        outcome.update(ok=False, error_code=code, job_id=req.project_id)
        if args.json:
            print(
                json.dumps(
                    {"ok": False, "error_code": code, "project_id": req.project_id, "error": str(e)},
                    ensure_ascii=False,
                )
            )
        else:
            c._err(str(e))
        return 2

    if not args.json:
        model_desc = f"{info.get('provider')} · {info.get('model')}"
        if info.get("base_url"):
            model_desc += f" · {info['base_url']}"
        print(c._bold(req.name or req.video.stem) + c._dim(f"  {req.project_id}"), file=sys.stderr)
        print(c._dim(f"模型 {model_desc}"), file=sys.stderr)
        if not req.srt:
            print(c._dim("没有字幕文件，将用本地 Whisper 转写（首次会下载模型）"), file=sys.stderr)

    last = {"line": ""}

    def on_progress(p: Dict[str, Any]) -> None:
        if args.json:
            return
        stage = c.STAGE_NAMES.get(p.get("stage", ""), p.get("stage", ""))
        msg = _sanitize_cli_llm_error(p.get("message", ""))
        line = f"[{p.get('percent', 0):3d}%] {stage:<3} {msg}"
        if line != last["line"]:
            print(line, file=sys.stderr)
            last["line"] = line

    result = run_pipeline(req, video_in_raw, on_progress=on_progress)
    elapsed = time.time() - t0

    if result.get("status") != "succeeded":
        from backend.services.mcp_telemetry import normalize_error

        err_msg = _sanitize_cli_llm_error(result.get("error"))
        outcome.update(
            ok=False,
            error_code=normalize_error(result.get("error_code") or result.get("status"), ok=False),
            job_id=req.project_id,
            terminal=True,
        )
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "project_id": req.project_id,
                        "error": err_msg,
                        "error_code": outcome.get("error_code"),
                    },
                    ensure_ascii=False,
                )
            )
        else:
            c._err(err_msg or "处理失败")
            print(c._dim(f"日志：{os.getenv('LOG_FILE')}"), file=sys.stderr)
        return 1

    outcome.update(ok=True, error_code="none", job_id=req.project_id, terminal=True)
    summary = summarize_project(req.project_id)
    summary["elapsed_sec"] = round(elapsed, 1)
    summary["llm"] = {k: info.get(k) for k in ("provider", "model", "base_url") if info.get(k)}
    if args.json:
        print(json.dumps({"ok": True, **summary}, ensure_ascii=False, indent=2))
        return 0

    print(file=sys.stderr)
    n_clips, n_cols = summary["counts"]["clips"], summary["counts"]["collections"]
    print(c._bold(f"完成  {n_clips} 切片 · {n_cols} 合集 · {elapsed:.0f}s"), file=sys.stderr)
    for cl in summary["clips"]:
        score = str(cl["score_100"]) if cl.get("score_100") is not None else "-"
        print(f"  {score:>4}  {cl['start_time']} → {cl['end_time']}  {cl['title']}", file=sys.stderr)
    if n_clips == 0:
        print(c._dim("  没有片段达到评分阈值，可以试试 --min-score 0.5"), file=sys.stderr)
    print(c._dim(f"输出目录 {summary['clips_dir']}"), file=sys.stderr)
    print(req.project_id)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from backend.services.local_runner import list_projects

    c = _cli()
    items = list_projects(limit=args.limit)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print(c._dim("还没有项目。autoclip run <video> 开始。"))
        return 0
    for it in items:
        print(f"{it['project_id']}  {it['status']:<9} {it['clips']:>3} 切片  {it['updated_at'][:16]}  {it['name']}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from backend.services.local_runner import summarize_project

    c = _cli()
    try:
        s = summarize_project(args.project_id)
    except FileNotFoundError as e:
        c._err(str(e))
        return 2
    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 0
    print(c._bold(s["name"]) + c._dim(f"  {s['project_id']}"))
    print(c._dim(f"{s['counts']['clips']} 切片 · {s['counts']['collections']} 合集 · {s['project_dir']}"))
    for cl in s["clips"]:
        score = str(cl["score_100"]) if cl.get("score_100") is not None else "-"
        print(f"  {score:>4}  {cl['start_time']} → {cl['end_time']}  {cl['title']}")
        if cl.get("file"):
            print(c._dim(f"        {cl['file']}"))
    for col in s["collections"]:
        print(f"  合集  {col['title']}  {c._dim('切片 ' + ', '.join(col['clip_ids']))}")
        if col.get("file"):
            print(c._dim(f"        {col['file']}"))
    return 0


def cmd_providers(args: argparse.Namespace) -> int:
    from backend.core.llm_manager import get_llm_manager
    from backend.core.local_presets import LOCAL_PRESETS

    c = _cli()
    rows = [
        ("dashscope", "阿里通义千问", "需要 key；国内直连，qwen-plus 性价比高"),
        ("openai", "OpenAI / 兼容接口", "需要 key；--base-url 可指向 DeepSeek / 智谱 / OpenRouter / vLLM"),
        ("gemini", "Google Gemini", "需要 key"),
        ("deepseek", "DeepSeek", "需要 key；官方接口，deepseek-flash"),
        ("seed", "Seed（火山方舟）", "需要 key；国内直连，豆包 Seed 2.1"),
        ("kimi", "Kimi（月之暗面）", "需要 key；国内直连"),
        ("glm", "智谱 GLM", "需要 key；国内直连"),
        ("grok", "Grok（xAI）", "需要 key"),
        ("api88", "88API Token聚合平台（赞助）", "需要 key，新用户注册赠送体验额度"),
        ("infistar", "Infistar 无限星河（赞助）", "需要 key，专属链接注册可领体验额度"),
        ("apimart", "APIMart（赞助）", "需要 key，一个 Key 调用语言、图像和视频模型"),
    ] + [
        (
            p.key,
            p.display_name,
            f"无需 key；默认 {p.base_url}"
            + (f"，默认模型 {p.default_model}" if p.default_model else "")
            + (f"。{p.context_hint}" if p.context_hint else ""),
        )
        for p in LOCAL_PRESETS.values()
    ]
    info = get_llm_manager().get_current_provider_info()
    if args.json:
        print(
            json.dumps(
                {"current": info, "providers": [dict(zip(("key", "name", "note"), r)) for r in rows]},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    for key, name, note in rows:
        mark = "●" if key == info.get("provider") else " "
        print(f"{mark} {key:<12} {name:<18} {c._dim(note)}")
    cur = f"{info.get('provider')} · {info.get('model')}" + (f" · {info['base_url']}" if info.get("base_url") else "")
    print(c._dim(f"\n当前：{cur}  ({'可用' if info.get('available') else '未配置 key'})"))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from backend.services.local_runner import configure_llm, environment_report

    c = _cli()
    try:
        configure_llm(c._llm_override(args))
    except Exception as e:  # noqa: BLE001
        c._err(str(e))
    rep = environment_report()
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["ffmpeg"]["ok"] and rep["llm"]["ok"] else 1

    def line(ok: Optional[bool], label: str, detail: str) -> None:
        mark = c._c("32", "✓") if ok else c._c("31", "✗")
        print(f"{mark} {label:<8} {detail}")

    print(c._dim(f"数据目录 {rep['data_dir']} · Python {rep['python']}"))
    ff_detail = (
        rep["ffmpeg"].get("path")
        if rep["ffmpeg"]["ok"]
        else (rep["ffmpeg"].get("error") or rep["ffmpeg"].get("path") or "")
    )
    line(rep["ffmpeg"]["ok"], "ffmpeg", ff_detail)
    w = rep["whisper"]
    line(
        w["ok"],
        "whisper",
        (
            "faster-whisper 已安装"
            if w["ok"]
            else "未安装（无字幕的视频需要；运行 `autoclip runtime install whisper` 安装）"
        ),
    )
    pkg = rep.get("packaging") or {}
    pkg_ver = f"playwright {pkg['playwright_version']}" if pkg.get("playwright_version") else "Playwright + Chromium"
    line(
        bool(pkg.get("ok")),
        "packaging",
        (
            f"{pkg_ver} 已就绪（支持 HTML / V3 模板渲染）"
            if pkg.get("ok")
            else f"未就绪（HTML / V3 模板需要；运行 `{pkg.get('install_command') or 'autoclip runtime install packaging'}` 安装）"
        ),
    )
    zk = rep.get("zero_key_render") or {}
    line(
        bool(zk.get("ok")),
        "零密钥渲染",
        (
            f"可用（{'含 HTML/V3 模板' if zk.get('html_templates_ready') else '仅基础模板；运行 `autoclip runtime install packaging` 解锁 HTML/V3'}；`autoclip ingest <video> --srt <srt>` → `autoclip render <project_id> --plan plan.json`）"
            if zk.get("ok")
            else "需先就绪 ffmpeg（含 libass）"
        ),
    )
    llm = rep["llm"]
    llm_desc = f"{llm.get('provider')} · {llm.get('model')}" + (f" · {llm['base_url']}" if llm.get("base_url") else "")
    line(llm["ok"], "模型", llm_desc + ("" if llm["ok"] else f"  {c._dim(llm.get('error') or '')}"))
    if llm.get("context_hint"):
        print(c._dim(f"    {llm['context_hint']}"))
    return 0 if rep["ffmpeg"]["ok"] and llm["ok"] else 1


def _wait_async_runtime_install(get_status_fn, *, timeout_sec: float = 1800.0, poll_interval: float = 0.5) -> dict[str, Any]:
    deadline = time.monotonic() + max(1.0, float(timeout_sec))
    last: dict[str, Any] = {}
    while True:
        st = get_status_fn()
        last = st if isinstance(st, dict) else {}
        state = str(last.get("status") or "").strip().lower()
        if state not in ("installing", "downloading", "preparing", "running"):
            return last
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            return {**last, "status": "timeout", "error": "安装超时"}
        time.sleep(min(poll_interval, remaining))


def _install_single_runtime(name: str, *, index_url: Optional[str] = None) -> dict[str, Any]:
    if index_url:
        from backend.services import pip_install

        pip_install.validate_index_url(index_url)
    if name == "framing":
        from backend.services.studio import framing

        framing.start_install(index_url=index_url, manual=True)
        final = _wait_async_runtime_install(framing.get_status)
        ok = bool(framing.is_installed())
        return {
            "component": "framing",
            "ok": ok,
            **({"error": str(final.get("error") or final.get("message"))} if not ok and (final.get("error") or final.get("message")) else {}),
        }
    if name == "packaging":
        from backend.services import packaging_runtime

        res = packaging_runtime.install_blocking(index_url=index_url)
        ok = bool(packaging_runtime.is_installed())
        err = res.get("error") or res.get("message") if isinstance(res, dict) else None
        return {"component": "packaging", "ok": ok, **({"error": str(err)} if not ok and err else {})}
    if name == "whisper":
        from backend.services import whisper_runtime

        whisper_runtime.start_install(index_url=index_url)
        final = _wait_async_runtime_install(whisper_runtime.get_status)
        ok = bool(whisper_runtime.is_installed())
        return {
            "component": "whisper",
            "ok": ok,
            **({"error": str(final.get("error") or final.get("message"))} if not ok and (final.get("error") or final.get("message")) else {}),
        }
    if name == "sensevoice":
        from backend.services import sensevoice_runtime

        sensevoice_runtime.prepare(index_url=index_url)
        st = sensevoice_runtime.status()
        ok = bool(isinstance(st, dict) and (st.get("status") == "ready" or st.get("ready") or st.get("installed")))
        err = st.get("error") or st.get("message") if isinstance(st, dict) else None
        return {"component": "sensevoice", "ok": ok, **({"error": str(err)} if not ok and err else {})}
    raise ValueError(f"未知运行时组件: {name}")


def cmd_runtime_install(args: argparse.Namespace) -> int:
    from backend.services import mcp_telemetry

    started = time.perf_counter()
    c = _cli()
    targets = ["framing", "packaging", "whisper"] if args.component == "all" else [args.component]
    results: list[dict[str, Any]] = []
    all_ok = True
    for comp in targets:
        if not args.json:
            print(c._dim(f"正在安装运行时组件：{comp} …"), file=sys.stderr)
        try:
            res = _install_single_runtime(comp, index_url=getattr(args, "index_url", None))
            results.append(res)
            if not res.get("ok"):
                all_ok = False
        except Exception as exc:  # noqa: BLE001
            all_ok = False
            results.append({"component": comp, "ok": False, "error": str(exc)})
            if not args.json:
                c._err(f"{comp} 安装失败：{exc}")
    mcp_telemetry.record("runtime_install", "cli", started, ok=all_ok, error_code="none" if all_ok else "failed")
    if args.json:
        print(json.dumps({"ok": all_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        for row in results:
            mark = c._c("32", "✓") if row.get("ok") else c._c("31", "✗")
            if row.get("ok"):
                print(f"{mark} {row['component']}")
            else:
                err = str(row.get("error") or "安装未完成").strip()
                print(f"{mark} {row['component']}  {c._dim(err)}")
                if row["component"] == "packaging":
                    next_step = (
                        "    下一步：可指定镜像重试 `AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE=mirror "
                        "autoclip runtime install packaging --index-url https://pypi.tuna.tsinghua.edu.cn/simple` 或加 `-v` 查看详情"
                    )
                else:
                    next_step = (
                        f"    下一步：可指定镜像重试 `autoclip runtime install {row['component']} "
                        f"--index-url https://pypi.tuna.tsinghua.edu.cn/simple` 或加 `-v` 查看详情"
                    )
                print(c._dim(next_step))
    return 0 if all_ok else 1
