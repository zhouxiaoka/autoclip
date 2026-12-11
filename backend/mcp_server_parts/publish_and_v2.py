"""MCP export, publishing, environment diagnostics, and v2 tool gating."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _mcp():
    from backend import mcp_server

    return mcp_server


def export_clip(
    project_id: str,
    clip_id: str,
    preset: str = "douyin",
    subtitles: bool = True,
    title_card: bool = True,
) -> Dict[str, Any]:
    from backend.services.publish_export import ExportRequest
    from backend.services.publish_export import export_clip as _export

    try:
        return _export(ExportRequest(project_id, clip_id, preset, subtitles, title_card))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


def publish_clip(
    project_id: str,
    clip_id: str,
    platforms: List[str],
    user: Optional[str] = None,
    preset: Optional[str] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    subtitles: bool = True,
    title_card: bool = True,
    scheduled_date: Optional[str] = None,
    timezone: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
    tid: int = 21,
    visibility: str = "private",
) -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili
    from backend.services import upload_post_publisher as up

    overseas_raw: List[str] = []
    want_bili = False
    for raw in platforms:
        for part in str(raw).replace(";", ",").split(","):
            name = part.strip().lower()
            if not name:
                continue
            if name in ("bilibili", "b站"):
                want_bili = True
            else:
                overseas_raw.append(name)

    try:
        if want_bili and not overseas_raw:
            record = bili.publish_clip(
                bili.BilibiliPublishRequest(
                    project_id=project_id,
                    clip_id=clip_id,
                    title=title,
                    description=description,
                    subtitles=subtitles,
                    title_card=title_card,
                    scheduled_date=scheduled_date,
                    timezone=timezone,
                    visibility=visibility,
                    tid=tid,
                )
            )
            return {"ok": True, **record}
        if not want_bili:
            return up.publish_clip(
                up.PublishRequest(
                    project_id=project_id,
                    clip_id=clip_id,
                    platforms=overseas_raw or platforms,
                    user=user,
                    preset=preset,
                    title=title,
                    description=description,
                    subtitles=subtitles,
                    title_card=title_card,
                    scheduled_date=scheduled_date,
                    timezone=timezone,
                    extra=extra or {},
                )
            )
        up_res: Dict[str, Any] | None = None
        up_err: str | None = None
        try:
            up_res = up.publish_clip(
                up.PublishRequest(
                    project_id=project_id,
                    clip_id=clip_id,
                    platforms=overseas_raw,
                    user=user,
                    preset=preset,
                    title=title,
                    description=description,
                    subtitles=subtitles,
                    title_card=title_card,
                    scheduled_date=scheduled_date,
                    timezone=timezone,
                    extra=extra or {},
                )
            )
        except Exception as e:  # noqa: BLE001
            up_err = str(e)[:500]

        bili_rec: Dict[str, Any] | None = None
        bili_err: str | None = None
        try:
            bili_rec = bili.publish_clip(
                bili.BilibiliPublishRequest(
                    project_id=project_id,
                    clip_id=clip_id,
                    title=title,
                    description=description,
                    subtitles=subtitles,
                    title_card=title_card,
                    scheduled_date=scheduled_date,
                    timezone=timezone,
                    visibility=visibility,
                    tid=tid,
                )
            )
        except Exception as e:  # noqa: BLE001
            bili_err = str(e)[:500]

        up_out = up_res if up_res is not None else {"ok": False, "error": up_err}
        bili_out = {"ok": True, **bili_rec} if bili_rec is not None else {"ok": False, "error": bili_err}
        if up_err or bili_err:
            errors = [err for err in (up_err, bili_err) if err]
            return {
                "ok": False,
                "partial": (up_res is not None) or (bili_rec is not None),
                "error": "；".join(errors)[:500],
                "upload_post": up_out,
                "bilibili": bili_out,
            }
        return {"ok": True, "upload_post": up_out, "bilibili": bili_out}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


def publish_bilibili(
    project_id: str,
    clip_id: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
    tid: int = 21,
    visibility: str = "private",
    subtitles: bool = True,
    title_card: bool = True,
    scheduled_date: Optional[str] = None,
    timezone: Optional[str] = None,
    output_variant_id: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili

    if visibility not in ("private", "public"):
        return {"ok": False, "error": "visibility 只能是 private 或 public"}
    try:
        record = bili.publish_clip(
            bili.BilibiliPublishRequest(
                project_id=project_id,
                clip_id=clip_id,
                output_variant_id=output_variant_id,
                title=title,
                description=description,
                subtitles=subtitles,
                title_card=title_card,
                scheduled_date=scheduled_date,
                timezone=timezone,
                visibility=visibility,
                tid=tid,
            )
        )
        return {"ok": True, **record}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:500]}


def get_publish_status(request_id: str, project_id: Optional[str] = None) -> Dict[str, Any]:
    from backend.services import upload_post_publisher as up

    try:
        return up.get_status(request_id, project_id=project_id)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "request_id": request_id, "error": str(e)[:500]}


def list_publish_profiles() -> Dict[str, Any]:
    from backend.services import bilibili_publisher as bili
    from backend.services import upload_post_publisher as up

    cfg = up.load_config()
    bcfg = bili.load_config()
    out: Dict[str, Any] = {
        "configured": cfg.configured,
        "source": cfg.source,
        "default_user": cfg.user,
        "platforms": up.PLATFORMS,
        "bilibili": bcfg.public(),
        "bilibili_partitions": list(bili.PARTITIONS),
    }
    if not cfg.configured:
        out["hint"] = (
            "先设置 UPLOAD_POST_API_KEY 或 `autoclip publish --api-key … --user … --save`"
            "（https://app.upload-post.com/api-keys）；B 站可用 `autoclip publish --bilibili-login` 扫码登录"
        )
        return out
    try:
        out["profiles"] = up.list_profiles(cfg)
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        out["ok"] = False
        out["error"] = str(e)[:500]
    return out


def check_environment(
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.services.local_runner import configure_llm, environment_report

    override = _mcp()._make_override(provider, model, base_url)
    try:
        configure_llm(override)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    rep = environment_report()
    rep["ok"] = bool(rep["ffmpeg"]["ok"] and rep["llm"]["ok"])
    return rep


def _v2_enabled() -> bool:
    from backend.services.studio.features import flag_enabled, resolve_features

    return flag_enabled(resolve_features(), "mcp_v2_tools")


def _disabled(project_id: str = "") -> Dict[str, Any]:
    from backend.services import mcp_jobs

    body = mcp_jobs.progress_fields(status="unknown")
    return {"ok": False, "project_id": project_id, "error_code": "disabled", **body}


def cancel_job(project_id: str) -> Dict[str, Any]:
    """Stop a running render. Finished videos stay; the job is marked cancelled."""
    m = _mcp()
    if not m._v2_enabled():
        return _disabled(project_id)
    from backend.services import mcp_jobs

    return mcp_jobs.cancel(project_id)


def list_styles() -> Dict[str, Any]:
    """Editing styles the produce/template parameter accepts. Includes installed templates."""
    m = _mcp()
    if not m._v2_enabled():
        return _disabled()
    from backend.services.studio.templates import registry as template_registry

    styles = [{"id": item.spec.id, "name": item.spec.name.zh} for item in template_registry.list_loaded()]
    styles.append({"id": "classic", "name": "经典"})
    return {"ok": True, "styles": styles}


def _sync_v2_tools() -> None:
    m = _mcp()
    server = m.server
    manager = getattr(server, "_tool_manager", None)
    if manager is None:
        return
    current = {tool.name for tool in manager.list_tools()}
    enabled = m._v2_enabled()
    for fn, name, description in m._V2_SPECS:
        if enabled and name not in current:
            server.add_tool(fn, name=name, description=description)
        elif not enabled and name in current:
            server.remove_tool(name)


def _present_tool(tool):
    if tool.name not in _mcp().LEGACY_TOOLS:
        return tool
    description = tool.description or ""
    if not description.startswith("deprecated:"):
        description = "deprecated: " + description
    meta = dict(tool.meta or {})
    meta["deprecated"] = True
    return tool.model_copy(update={"description": description, "meta": meta})


def register_publish_tools(server: Any) -> None:
    server.tool(
        name="export_clip",
        description=(
            "把一条已切好的片段渲成可直接发布的成片：9:16（抖音/小红书/Shorts）、烧字幕、标题卡。"
            "preset: douyin / xiaohongshu / shorts / bilibili / original。"
            "返回成片路径；同参数再导会走缓存。"
        ),
    )(export_clip)
    server.tool(
        name="publish_clip",
        description=(
            "把一条切片发到 B 站（bilibili，本机 Cookie 直投）或海外平台（经 Upload-Post：tiktok / instagram / youtube / "
            "facebook / linkedin / x / threads / pinterest / bluesky …），一次可发多个平台。内部先按预设渲成片，再提交；"
            "海外平台返回 request_id（用 get_publish_status 查结果），B 站直投返回 bvid / url。"
            "extra 可透传海外平台字段；tid / visibility 控制 B 站分区与可见范围；scheduled_date（ISO-8601）定时发布。"
        ),
    )(publish_clip)
    server.tool(
        name="publish_bilibili",
        description=(
            "把一条切片直接投稿到 B 站（无需第三方网关，使用本机已登录的 B 站账号）。"
            "支持 Studio 成品（clip_id='studio-...' 或传 output_variant_id）与普通切片；"
            "UPOS 自动多线路容灾（bda2 / tx / qn）；默认 visibility='private'（仅自己可见），"
            "tid 默认 21（生活·日常；如 188 科技、201 知识科普、17 游戏）；"
            "scheduled_date（ISO-8601）定时发布需晚于当前时间至少 2 小时。"
            "未配置账号时可在桌面端「设置 → 发布」扫码登录，或运行 `autoclip publish --bilibili-login`。"
        ),
    )(publish_bilibili)
    server.tool(
        name="get_publish_status",
        description="查询 publish_clip 的结果：status（pending / processing / completed / failed）与每个平台的 success / url / error。processing 时每 10 秒查一次即可。",
    )(get_publish_status)
    server.tool(
        name="list_publish_profiles",
        description="查看 Upload-Post profile / 已连接海外平台，以及本机 B 站账号配置状态与可用分区。",
    )(list_publish_profiles)
    server.tool(
        name="check_environment",
        description="体检：ffmpeg、Whisper 运行时、模型连接是否就绪。出片前先调一次能少踩坑。",
    )(check_environment)
