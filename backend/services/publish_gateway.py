"""
统一发布网关抽象（PublishGateway）与以「平台」为中心的连接器总览。

收口全部 4 条真实发布通道（100% 保持既有 API 向后兼容）：
- BilibiliGateway   : B 站一键直连（App 扫码 / Cookie）
- BlueskyGateway    : Bluesky ATProto 5 秒直连（Handle + App Password）
- ZernioGateway     : 海外聚合通道（推荐默认，getlate.dev，免费 2 账号含 TikTok）
- UploadPostGateway : 海外聚合通道（兼容既有 Upload-Post API Key / Profile）

外加国内 4 平台（抖音 / 小红书 / 微信视频号 / 快手）的「本机零风控直达」能力，
统一返回前端 <PlatformConnectors /> 与首页 PlatformPicker 绿点所需的平台状态清单。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from backend.services import bilibili_publisher as bili
from backend.services import bluesky_publisher as bsky
from backend.services import upload_post_publisher as up
from backend.services import zernio_publisher as zernio
from backend.services.platform_strategy import PLATFORM_STRATEGIES

logger = logging.getLogger(__name__)

ConnectorMode = Literal["direct", "overseas_gateway", "local_launcher"]

OVERSEAS_GATEWAY_PLATFORMS: tuple[str, ...] = (
    "youtube",
    "tiktok",
    "instagram",
    "x",
    "linkedin",
    "threads",
)

DOMESTIC_LAUNCHER_PLATFORMS: tuple[str, ...] = (
    "douyin",
    "xiaohongshu",
    "wechat_channels",
    "kuaishou",
)

DIRECT_PLATFORMS: tuple[str, ...] = (
    "bilibili",
    "bluesky",
)

# Canonical platform -> studio strategy_id list (used by homepage PlatformPicker green dots)
PLATFORM_TO_STRATEGIES: dict[str, tuple[str, ...]] = {
    "bilibili": ("bilibili",),
    "bluesky": ("bluesky",),
    "youtube": ("youtube_shorts", "youtube_long"),
    "tiktok": ("tiktok",),
    "instagram": ("instagram_reels",),
    "x": ("x",),
    "linkedin": ("linkedin",),
    "threads": ("threads",),
    "douyin": ("douyin",),
    "xiaohongshu": ("xiaohongshu",),
    "wechat_channels": ("wechat_channels",),
    "kuaishou": ("kuaishou",),
}


@dataclass(frozen=True)
class GatewayStatus:
    id: str
    configured: bool
    source: str
    connected_platforms: tuple[str, ...] = ()
    reconnect_platforms: tuple[str, ...] = ()
    account_label: str = ""
    error: str | None = None


@runtime_checkable
class PublishGateway(Protocol):
    id: str
    label: str
    kind: Literal["direct", "overseas_gateway"]
    supported_platforms: tuple[str, ...]

    def status(self, *, fetch_remote: bool = True) -> GatewayStatus: ...
    def get_job(self, job_id: str) -> dict[str, Any] | None: ...


class BilibiliGateway:
    id = "bilibili"
    label = "B站"
    kind: Literal["direct", "overseas_gateway"] = "direct"
    supported_platforms = ("bilibili",)

    def status(self, *, fetch_remote: bool = True) -> GatewayStatus:
        cfg = bili.load_config()
        return GatewayStatus(
            id=self.id,
            configured=cfg.configured,
            source=cfg.source,
            connected_platforms=("bilibili",) if cfg.configured else (),
            account_label=cfg.nickname or (f"UID {cfg.uid}" if cfg.uid else ""),
        )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return bili.get_publish_job(job_id)


class BlueskyGateway:
    id = "bluesky"
    label = "Bluesky"
    kind: Literal["direct", "overseas_gateway"] = "direct"
    supported_platforms = ("bluesky",)

    def status(self, *, fetch_remote: bool = True) -> GatewayStatus:
        cfg = bsky.load_config()
        return GatewayStatus(
            id=self.id,
            configured=cfg.configured,
            source=cfg.source,
            connected_platforms=("bluesky",) if cfg.configured else (),
            account_label=f"@{cfg.handle}" if cfg.handle else "",
        )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return bsky.get_publish_job(job_id)


class ZernioGateway:
    id = "zernio"
    label = "Zernio"
    kind: Literal["direct", "overseas_gateway"] = "overseas_gateway"
    supported_platforms = tuple(zernio.PLATFORMS)

    def status(self, *, fetch_remote: bool = True) -> GatewayStatus:
        cfg = zernio.load_config()
        if not cfg.configured:
            return GatewayStatus(id=self.id, configured=False, source=cfg.source)
        if not fetch_remote:
            return GatewayStatus(id=self.id, configured=True, source=cfg.source)
        try:
            accounts = zernio.list_accounts(config=cfg)
            connected = tuple(sorted({acc["platform"] for acc in accounts if acc["active"]}))
            reconnect = tuple(sorted({acc["platform"] for acc in accounts if acc["needs_reconnect"]}))
            return GatewayStatus(
                id=self.id,
                configured=True,
                source=cfg.source,
                connected_platforms=connected,
                reconnect_platforms=reconnect,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取 Zernio 账号列表失败: %s", exc)
            return GatewayStatus(id=self.id, configured=True, source=cfg.source, error=str(exc)[:300])

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return zernio.get_publish_job(job_id)


class UploadPostGateway:
    id = "upload_post"
    label = "Upload-Post"
    kind: Literal["direct", "overseas_gateway"] = "overseas_gateway"
    supported_platforms = tuple(up.PLATFORMS)

    def status(self, *, fetch_remote: bool = True) -> GatewayStatus:
        cfg = up.load_config()
        if not cfg.configured:
            return GatewayStatus(id=self.id, configured=False, source=cfg.source, account_label=cfg.user)
        if not fetch_remote:
            return GatewayStatus(id=self.id, configured=True, source=cfg.source, account_label=cfg.user)
        try:
            profiles = up.list_profiles(config=cfg)
            selected = next((p for p in profiles if p.get("username") == cfg.user), None) or (profiles[0] if profiles else None)
            connected = tuple(selected.get("connected_platforms") or []) if selected else ()
            reconnect = tuple(selected.get("reconnect_platforms") or []) if selected else ()
            return GatewayStatus(
                id=self.id,
                configured=True,
                source=cfg.source,
                connected_platforms=connected,
                reconnect_platforms=reconnect,
                account_label=str(selected.get("username") or cfg.user) if selected else cfg.user,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取 Upload-Post profile 列表失败: %s", exc)
            return GatewayStatus(id=self.id, configured=True, source=cfg.source, account_label=cfg.user, error=str(exc)[:300])

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return up.get_publish_job(job_id)


GATEWAYS: dict[str, PublishGateway] = {
    "bilibili": BilibiliGateway(),
    "bluesky": BlueskyGateway(),
    "zernio": ZernioGateway(),
    "upload_post": UploadPostGateway(),
}


def get_gateway(gateway_id: str) -> PublishGateway:
    key = gateway_id.replace("-", "_").strip().lower()
    if key not in GATEWAYS:
        raise ValueError(f"未知的发布通道: {gateway_id}")
    return GATEWAYS[key]


def get_connectors_overview(*, fetch_remote: bool = True) -> dict[str, Any]:
    """聚合所有直连与海外网关状态，返回以「平台」为中心的统一连接器视图。"""
    bili_cfg = bili.load_config()
    bsky_cfg = bsky.load_config()
    zernio_cfg = zernio.load_config()
    up_cfg = up.load_config()

    zernio_accounts: list[dict[str, Any]] = []
    zernio_connected: list[str] = []
    zernio_reconnect: list[str] = []
    zernio_error: str | None = None
    if zernio_cfg.configured and fetch_remote:
        try:
            zernio_accounts = zernio.list_accounts(config=zernio_cfg)
            zernio_connected = sorted({acc["platform"] for acc in zernio_accounts if acc["active"]})
            zernio_reconnect = sorted({acc["platform"] for acc in zernio_accounts if acc["needs_reconnect"]})
        except Exception as exc:  # noqa: BLE001
            zernio_error = str(exc)[:300]

    up_profiles: list[dict[str, Any]] = []
    up_selected_user = up_cfg.user
    up_connected: list[str] = []
    up_reconnect: list[str] = []
    up_error: str | None = None
    if up_cfg.configured and fetch_remote:
        try:
            up_profiles = up.list_profiles(config=up_cfg)
            selected = next((p for p in up_profiles if p.get("username") == up_cfg.user), None) or (up_profiles[0] if up_profiles else None)
            if selected:
                up_selected_user = str(selected.get("username") or up_cfg.user)
                up_connected = list(selected.get("connected_platforms") or [])
                up_reconnect = list(selected.get("reconnect_platforms") or [])
        except Exception as exc:  # noqa: BLE001
            up_error = str(exc)[:300]

    zernio_acc_by_platform: dict[str, dict[str, Any]] = {}
    for acc in zernio_accounts:
        if acc["active"] and acc["platform"] not in zernio_acc_by_platform:
            zernio_acc_by_platform[acc["platform"]] = acc

    overseas_preferred = "upload_post" if (up_cfg.configured and not zernio_cfg.configured) else "zernio"

    platforms: list[dict[str, Any]] = []

    # 1. Direct 1-click connectors (Bilibili, Bluesky)
    platforms.append({
        "platform": "bilibili",
        "strategy_ids": list(PLATFORM_TO_STRATEGIES["bilibili"]),
        "mode": "direct",
        "connected": bili_cfg.configured,
        "gateway": "bilibili" if bili_cfg.configured else None,
        "account_label": bili_cfg.nickname or (f"UID {bili_cfg.uid}" if bili_cfg.uid else ""),
        "needs_reconnect": False,
        "creator_upload_url": None,
    })

    bsky_via_direct = bsky_cfg.configured
    bsky_via_zernio = (not bsky_via_direct) and ("bluesky" in zernio_connected)
    bsky_via_up = (not bsky_via_direct and not bsky_via_zernio) and ("bluesky" in up_connected)
    bsky_gateway = "bluesky" if bsky_via_direct else ("zernio" if bsky_via_zernio else ("upload_post" if bsky_via_up else None))
    bsky_label = (
        f"@{bsky_cfg.handle}" if bsky_via_direct else (
            zernio_acc_by_platform["bluesky"]["display_name"] if bsky_via_zernio else (
                up_selected_user if bsky_via_up else ""
            )
        )
    )
    platforms.append({
        "platform": "bluesky",
        "strategy_ids": list(PLATFORM_TO_STRATEGIES["bluesky"]),
        "mode": "direct",
        "connected": bool(bsky_gateway),
        "gateway": bsky_gateway,
        "account_label": bsky_label,
        "needs_reconnect": (not bsky_via_direct) and ("bluesky" in zernio_reconnect or "bluesky" in up_reconnect),
        "creator_upload_url": None,
    })

    # 2. Overseas unified gateway platforms (YouTube, TikTok, Instagram, X, LinkedIn, Threads)
    for plat in OVERSEAS_GATEWAY_PLATFORMS:
        in_zernio = plat in zernio_connected
        in_up = plat in up_connected
        if in_zernio:
            gw = "zernio"
            acc = zernio_acc_by_platform.get(plat) or {}
            label = acc.get("display_name") or acc.get("username") or "Zernio"
        elif in_up:
            gw = "upload_post"
            label = up_selected_user or "Upload-Post"
        else:
            gw = None
            label = ""
        needs_reauth = (not gw) and ((plat in zernio_reconnect) or (plat in up_reconnect))
        platforms.append({
            "platform": plat,
            "strategy_ids": list(PLATFORM_TO_STRATEGIES[plat]),
            "mode": "overseas_gateway",
            "connected": bool(gw),
            "gateway": gw,
            "account_label": label,
            "needs_reconnect": needs_reauth,
            "creator_upload_url": None,
        })

    # 3. Domestic zero-risk local launcher platforms
    for plat in DOMESTIC_LAUNCHER_PLATFORMS:
        spec = PLATFORM_STRATEGIES.get(plat)
        platforms.append({
            "platform": plat,
            "strategy_ids": list(PLATFORM_TO_STRATEGIES[plat]),
            "mode": "local_launcher",
            "connected": True,
            "gateway": "local_launcher",
            "account_label": "",
            "needs_reconnect": False,
            "creator_upload_url": spec.creator_upload_url if spec else None,
        })

    connected_authorized = [p for p in platforms if p["mode"] != "local_launcher" and p["connected"]]
    connected_strategy_ids = sorted({
        sid for p in connected_authorized for sid in p["strategy_ids"]
    })

    return {
        "connected_count": len(connected_authorized),
        "connected_strategy_ids": connected_strategy_ids,
        "overseas_preferred": overseas_preferred,
        "platforms": platforms,
        "channels": {
            "bilibili": {
                **bili_cfg.public(),
                "partitions": list(bili.PARTITIONS),
                "lines": list(bili.UPOS_LINES),
            },
            "bluesky": bsky_cfg.public(),
            "zernio": {
                **zernio_cfg.public(),
                "accounts": zernio_accounts,
                "connected_platforms": zernio_connected,
                "reconnect_platforms": zernio_reconnect,
                "error": zernio_error,
            },
            "upload_post": {
                "configured": up_cfg.configured,
                "source": up_cfg.source,
                "api_key_masked": up_cfg.masked_key(),
                "user": up_selected_user,
                "profiles": up_profiles,
                "connected_platforms": up_connected,
                "reconnect_platforms": up_reconnect,
                "error": up_error,
            },
        },
    }
