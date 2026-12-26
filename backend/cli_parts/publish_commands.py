"""Export, Upload-Post / Bilibili publish, and MCP server/install CLI commands."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict


def _cli():
    from backend import cli

    return cli


def cmd_export(args: argparse.Namespace) -> int:
    from backend.services.local_runner import summarize_project
    from backend.services.publish_export import ExportRequest, export_clip, list_presets, load_clip_meta

    c = _cli()
    if args.list_presets:
        rows = list_presets()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for p in rows:
                print(f"{p['key']:<14} {p['label']:<16} {p.get('w') or '-'}x{p.get('h') or '-'}  {p.get('layout')}")
        return 0

    clip_ids = list(args.clip or [])
    if not clip_ids:
        try:
            summary = summarize_project(args.project_id)
        except FileNotFoundError as e:
            c._err(str(e))
            return 2
        clip_ids = [cl["id"] for cl in summary["clips"]]
        if not clip_ids:
            c._err("这个项目没有切片")
            return 2

    results = []
    for cid in clip_ids:
        try:
            load_clip_meta(args.project_id, cid)
            r = export_clip(
                ExportRequest(
                    project_id=args.project_id,
                    clip_id=cid,
                    preset=args.preset,
                    subtitles=not args.no_subtitles,
                    title_card=not args.no_title,
                )
            )
            results.append(r)
            if not args.json:
                print(f"{'cached' if r.get('cached') else 'ok':<8} {cid}  {r.get('path')}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            results.append({"ok": False, "clip_id": cid, "error": str(e)[:400]})
            c._err(f"{cid}: {e}")

    if args.json:
        print(json.dumps({"ok": all(r.get("ok") for r in results), "exports": results}, ensure_ascii=False, indent=2))
    return 0 if all(r.get("ok") for r in results) else 1


def _print_publish_status(st: Dict[str, Any]) -> None:
    c = _cli()
    print(
        f"{st.get('status')}  {st.get('completed') or 0}/{st.get('total') or '?'}  {c._dim(st.get('request_id') or st.get('job_id') or '')}",
        file=sys.stderr,
    )
    for r in st.get("results") or []:
        if r.get("skipped"):
            mark, detail = c._dim("-"), "profile 没连这个平台，跳过"
        elif r.get("success"):
            mark, detail = c._c("32", "✓"), r.get("url") or r.get("message") or ""
            if r.get("fallback_to_inbox"):
                detail += "  （已进 TikTok 收件箱草稿，需在 App 里发布）"
        else:
            mark, detail = c._c("31", "✗"), r.get("error") or r.get("message") or r.get("status") or ""
        print(f"  {mark} {r.get('platform', ''):<12} {detail}", file=sys.stderr)


def _split_cli_platforms(raw_platforms: list[str], up_module) -> tuple[list[str], bool]:
    """把 --platform 参数拆成 Upload-Post 平台列表 + 是否包含 bilibili。"""
    overseas_raw: list[str] = []
    want_bili = False
    for raw in raw_platforms:
        for part in str(raw).replace(";", ",").split(","):
            name = part.strip().lower()
            if not name:
                continue
            if name in ("bilibili", "b站"):
                want_bili = True
            else:
                overseas_raw.append(name)
    overseas = up_module.normalize_platforms(overseas_raw) if overseas_raw else []
    if not overseas and not want_bili:
        raise ValueError("至少要指定一个平台")
    return overseas, want_bili


def _cli_bilibili_qr_login(args: argparse.Namespace) -> int:
    import time
    from backend.services import bilibili_publisher as bili

    c = _cli()
    try:
        started = bili.start_qr_login()
    except bili.BilibiliError as e:
        c._err(str(e))
        return 2
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(started["qr_url"])
        qr.make(fit=True)
        qr.print_ascii(out=sys.stderr, invert=True)
    except Exception:  # noqa: BLE001
        print(started["qr_url"], file=sys.stderr)
    print(c._dim("请用手机 B 站 App 扫描上方二维码并确认登录（有效期 3 分钟）…"), file=sys.stderr)
    deadline = time.monotonic() + float(started.get("expires_in") or 180)
    last_status = ""
    while time.monotonic() < deadline:
        try:
            res = bili.poll_qr_login(started["session_id"])
        except bili.BilibiliError as e:
            c._err(str(e))
            return 2
        status = res.get("status")
        if status == "confirmed":
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(
                    f"{c._c('32', '✓')} 已登录 B 站：{res.get('nickname') or 'B站'} (UID {res.get('uid') or '-'})",
                    file=sys.stderr,
                )
                if res.get("note"):
                    print(c._dim(str(res["note"])), file=sys.stderr)
            return 0
        if status == "expired":
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                c._err("二维码已过期，请重新运行 `autoclip publish --bilibili-login`")
            return 1
        if status != last_status and not args.json and status == "scanned":
            print(c._dim("已扫码，请在手机 B 站 App 上点击确认登录…"), file=sys.stderr)
        last_status = str(status or "")
        time.sleep(2)
    c._err("等待扫码超时，请重试")
    return 1


def cmd_publish(args: argparse.Namespace) -> int:
    from backend.services import bilibili_publisher as bili
    from backend.services import upload_post_publisher as up

    c = _cli()
    if getattr(args, "bilibili_login", False):
        return c._cli_bilibili_qr_login(args)

    if args.save:
        bili_cookie = getattr(args, "bilibili_cookie", None)
        if not (args.api_key or args.user or bili_cookie):
            c._err("--save 需要配合 --api-key、--user 或 --bilibili-cookie")
            return 2
        if args.api_key or args.user:
            if args.api_key:
                try:
                    acct = up.verify_api_key(
                        up.UploadPostConfig(api_key=args.api_key, base_url=up.load_config().base_url)
                    )
                except up.UploadPostError as e:
                    c._err(str(e))
                    return 2
                print(c._dim(f"API Key 有效：{acct.get('email')} · {acct.get('plan')}"), file=sys.stderr)
            cfg = up.save_config(api_key=args.api_key, user=args.user)
            print(f"已保存到 {up.config_path()}  key={cfg.masked_key()} user={cfg.user or '-'}", file=sys.stderr)
            if cfg.source == "env":
                print(c._dim("注意：当前环境变量 UPLOAD_POST_API_KEY 优先于文件"), file=sys.stderr)
        if bili_cookie:
            try:
                account = bili.verify_cookie(bili_cookie)
            except bili.BilibiliError as e:
                c._err(str(e))
                return 2
            bcfg = bili.save_config(account["cookie"], account["nickname"], account["uid"])
            print(f"已保存 B 站账号到 {bili.config_path()}  {bcfg.nickname} (UID {bcfg.uid})", file=sys.stderr)
            if bcfg.source == "env":
                print(c._dim("注意：当前环境变量 BILIBILI_COOKIE 优先于文件"), file=sys.stderr)
        return 0

    cfg = up.load_config()
    if args.api_key:
        cfg = up.UploadPostConfig(
            api_key=args.api_key, user=args.user or cfg.user, base_url=cfg.base_url, source="cli"
        )

    if args.list_profiles:
        bcfg = bili.load_config()
        profiles: list[dict[str, Any]] = []
        up_error: str | None = None
        if cfg.configured:
            try:
                profiles = up.list_profiles(cfg)
            except up.UploadPostError as e:
                up_error = str(e)
        elif not bcfg.configured:
            try:
                profiles = up.list_profiles(cfg)
            except up.UploadPostError as e:
                c._err(str(e))
                return 2
        if args.json:
            payload: dict[str, Any] = {"profiles": profiles, "bilibili": bcfg.public()}
            if up_error:
                payload["upload_post_error"] = up_error
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0 if not up_error else 2
        if bcfg.configured:
            bili_name = bcfg.nickname or "B站"
            bili_uid = bcfg.uid or "-"
            print(f"● {'bilibili':<24} {c._dim(f'{bili_name} (UID {bili_uid})')}")
        if up_error:
            c._err(up_error)
            return 2
        if not profiles and not bcfg.configured:
            print(c._dim("这个 API Key 下还没有 profile。到 https://app.upload-post.com/manage-users 创建并连接账号。"))
        for pr in profiles:
            mark = "●" if pr["username"] == cfg.user else " "
            connected = ", ".join(pr["connected_platforms"]) or "未连接任何平台"
            reconnect = ", ".join(pr.get("reconnect_platforms") or [])
            extra = f"  （需重连: {reconnect}）" if reconnect else ""
            print(f"{mark} {pr['username']:<24} {c._dim(connected + extra)}")
        return 0

    if args.status:
        try:
            st = (
                up.wait_for_status(
                    args.status,
                    timeout_sec=args.timeout,
                    config=cfg,
                    project_id=args.project_id,
                    on_update=None if args.json else c._print_publish_status,
                )
                if args.wait
                else up.get_status(args.status, config=cfg, project_id=args.project_id)
            )
        except up.UploadPostError as e:
            c._err(str(e))
            return 2
        if args.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        elif not args.wait:
            c._print_publish_status(st)
        return 0 if st.get("status") not in ("failed", "not_found") else 1

    if not args.project_id:
        c._err("需要 project_id（或 --list-profiles / --status / --bilibili-login）")
        return 2
    if not args.platform:
        c._err("至少一个 --platform，如 --platform bilibili 或 --platform tiktok --platform youtube")
        return 2
    try:
        overseas_platforms, want_bili = c._split_cli_platforms(args.platform, up)
    except ValueError as e:
        c._err(str(e))
        return 2
    all_platforms = [*overseas_platforms, *(["bilibili"] if want_bili else [])]

    clip_ids = list(args.clip or [])
    if not clip_ids:
        from backend.services.local_runner import summarize_project

        try:
            summary = summarize_project(args.project_id)
        except FileNotFoundError as e:
            c._err(str(e))
            return 2
        clip_ids = [cl["id"] for cl in summary["clips"]]
        if not clip_ids:
            c._err("这个项目没有切片")
            return 2
        if len(clip_ids) > 1 and not args.yes:
            c._err(f"没指定 --clip，将把 {len(clip_ids)} 条切片全部发到 {', '.join(all_platforms)}；确认请加 --yes")
            return 2

    extra: Dict[str, Any] = {}
    for kv in args.extra or []:
        if "=" not in kv:
            c._err(f"--extra 格式应为 key=value: {kv}")
            return 2
        k, v = kv.split("=", 1)
        extra[k.strip()] = v.strip()

    bili_tid = getattr(args, "tid", bili.DEFAULT_TID)
    bili_visibility = getattr(args, "visibility", "private") or "private"

    results = []
    for cid in clip_ids:
        if overseas_platforms:
            req = up.PublishRequest(
                project_id=args.project_id,
                clip_id=cid,
                platforms=overseas_platforms,
                user=args.user,
                preset=args.preset,
                title=args.title,
                description=args.description,
                subtitles=not args.no_subtitles,
                title_card=not args.no_title,
                scheduled_date=args.schedule,
                timezone=args.timezone,
                extra=extra,
            )
            try:
                r = up.publish_clip(req, config=cfg)
                results.append(r)
                if not args.json:
                    print(f"{c._c('32', 'submitted')} {cid}  {r['title']}  {c._dim(r['request_id'])}", file=sys.stderr)
                    for w in r.get("export_warnings") or []:
                        print(c._dim(f"         {w}"), file=sys.stderr)
            except Exception as e:  # noqa: BLE001
                results.append({"ok": False, "clip_id": cid, "platforms": overseas_platforms, "error": str(e)[:400]})
                c._err(f"{cid}: {e}")
        if want_bili:
            breq = bili.BilibiliPublishRequest(
                project_id=args.project_id,
                clip_id=cid,
                title=args.title,
                description=args.description,
                subtitles=not args.no_subtitles,
                title_card=not args.no_title,
                scheduled_date=args.schedule,
                timezone=args.timezone,
                visibility=bili_visibility,
                tid=bili_tid,
            )
            try:
                rec = bili.publish_clip(breq)
                rec_out = {"ok": True, **rec}
                results.append(rec_out)
                if not args.json:
                    print(
                        f"{c._c('32', rec['status'])} {cid}  bilibili  {rec['bvid']}  {rec['url']}", file=sys.stderr
                    )
            except Exception as e:  # noqa: BLE001
                results.append(
                    {
                        "ok": False,
                        "provider": "bilibili",
                        "clip_id": cid,
                        "platforms": ["bilibili"],
                        "error": str(e)[:400],
                    }
                )
                c._err(f"{cid} (bilibili): {e}")

    if args.wait and overseas_platforms:
        for r in results:
            if not r.get("ok") or r.get("provider") == "bilibili":
                continue
            try:
                st = up.wait_for_status(
                    r["request_id"], timeout_sec=args.timeout, config=cfg, project_id=args.project_id
                )
            except up.UploadPostError as error:
                r.update(ok=False, error=str(error))
                c._err(f"{r['request_id']}: {error}")
                continue
            r["status"] = st.get("status")
            r["results"] = st.get("results")
            r["ok"] = st.get("status") != "failed"
            if not args.json:
                print(c._bold(f"{r['clip_id']}  {r['title']}"), file=sys.stderr)
                c._print_publish_status(st)

    if args.json:
        print(json.dumps({"ok": all(r.get("ok") for r in results), "published": results}, ensure_ascii=False, indent=2))
    elif overseas_platforms and not args.wait:
        print(c._dim("查看结果：autoclip publish --status <request_id>（加 --wait 可等到终态）"), file=sys.stderr)
    return 0 if all(r.get("ok") for r in results) else 1


def cmd_mcp(args: argparse.Namespace) -> int:
    if getattr(args, "mcp_cmd", None) == "install":
        return _cli().cmd_mcp_install(args)
    from backend.mcp_server import main as mcp_main

    return mcp_main()


def _print_opencode_next_steps() -> None:
    c = _cli()
    print(c._dim("  在 opencode 里直接说：把 C:\\Videos\\talk.mp4 切片，它会调 AutoClip 的 MCP 工具"))
    print(c._dim("  模型没配好先跑 autoclip doctor；opencode 要新开会话才会加载新的 MCP"))


def _print_atomcode_next_steps(scope: str) -> None:
    c = _cli()
    print(c._dim("  在 AtomCode 里直接说：把 C:\\Videos\\talk.mp4 切片，它会调 AutoClip 的 MCP 工具"))
    if scope == "project":
        print(c._dim("  项目配置要先信任：在该项目里打开 AtomCode，执行 /mcp trust"))
    print(c._dim("  模型没配好先跑 autoclip doctor；已打开的 AtomCode 会话执行 /mcp reload 才会加载"))


def cmd_mcp_install(args: argparse.Namespace) -> int:
    """把 AutoClip 写进 MCP 客户端配置；目前支持 opencode / atomcode。"""
    from backend.services import atomcode_setup, opencode_setup

    c = _cli()
    project_dir = Path(args.dir) if args.dir else None
    atomcode = args.client == "atomcode"
    setup = atomcode_setup if atomcode else opencode_setup
    section = "mcpServers" if atomcode else "mcp"
    if atomcode:
        target = atomcode_setup.atomcode_config_path(args.scope, project_dir)
    else:
        target = opencode_setup.opencode_config_path(args.scope, project_dir)
    if args.print_only:
        snippet = setup.render_snippet(setup.build_entry(), name=args.name)
        if args.json:
            print(json.dumps({"client": args.client, "path": str(target), "snippet": snippet}, ensure_ascii=False, indent=2))
        else:
            print(snippet)
            print(c._dim(f"\n把上面的片段合并进 {target}"), file=sys.stderr)
        return 0

    if atomcode:
        report = atomcode_setup.install_atomcode(target, name=args.name, force=args.force)
    else:
        explicit_config = args.scope == "global" and bool(os.environ.get("OPENCODE_CONFIG"))
        report = opencode_setup.install_opencode(
            target,
            name=args.name,
            force=args.force,
            discover_jsonc=not explicit_config,
        )

    def next_steps() -> None:
        if atomcode:
            _print_atomcode_next_steps(args.scope)
        else:
            _print_opencode_next_steps()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["action"] == "created":
        print(c._c("32", "✓ ") + f"已写入 {report['path']}")
        next_steps()
    elif report["action"] == "updated":
        print(c._c("32", "✓ ") + f"已更新 {report['path']} 的 {section}.{args.name}")
        if report.get("backup"):
            print(c._dim(f"  旧配置已备份：{report['backup']}"))
        next_steps()
    elif report["action"] == "unchanged":
        print(c._dim(f"• {report['path']} 里已有相同的 {section}.{args.name}，未改动"))
    else:
        c._err(report.get("error") or "写入失败")
        if report.get("hint"):
            print(c._dim(f"  {report['hint']}"), file=sys.stderr)
        print(report["snippet"])
    for w in report.get("warnings") or []:
        print(c._dim(f"  ! {w}"), file=sys.stderr)
    return 0 if report["ok"] else 1
