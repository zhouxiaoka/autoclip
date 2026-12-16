import { useCallback, useEffect, useRef, useState, type MutableRefObject } from 'react'
import { t } from '../../i18n'
import { bilibiliApi, DEFAULT_BILIBILI_PARTITIONS, type BilibiliPartition } from '../../publish/bilibiliApi'
import { connectorsApi, onConnectorsChanged, type ConnectorsOverview } from '../../publish/connectorsApi'
import { nextSelectedPlatforms, resolveOverviewChannels } from '../../publish/connectorMeta'
import { FALLBACK_CAPABILITIES, normalizePlatformKey } from '../../publish/publishCapabilities'
import type { AuthDialogTarget } from '../../publish/PlatformConnectors'
import { defaultPlatforms, platformLabel, publishDestinations, readApiDetail } from '../../publish/uploadPost'
import { uploadPostApi, type UploadPostProfile } from '../../publish/uploadPostApi'
import { PUBLISHABLE_CATALOG } from './publishHelpers'

interface UsePublishConnectorsOptions {
  projectId: string
  clipId: string
  embedded: boolean
  runId: MutableRefObject<number>
  onLoadError: (msg: string) => void
  onClearError: () => void
  onOpenAuthDialog: (platform: AuthDialogTarget) => void
}

export function usePublishConnectors({
  projectId,
  clipId,
  embedded,
  runId,
  onLoadError,
  onClearError,
  onOpenAuthDialog,
}: UsePublishConnectorsOptions) {
  const [loading, setLoading] = useState(true)
  const [overview, setOverview] = useState<ConnectorsOverview | null>(null)
  const [configured, setConfigured] = useState(false)
  const [biliConfigured, setBiliConfigured] = useState(false)
  const [bskyConfigured, setBskyConfigured] = useState(false)
  const [zernioConfigured, setZernioConfigured] = useState(false)
  const [zernioPlatforms, setZernioPlatforms] = useState<string[]>([])
  const [zernioReconnect, setZernioReconnect] = useState<string[]>([])
  const [biliPartitions, setBiliPartitions] = useState<BilibiliPartition[]>(() => DEFAULT_BILIBILI_PARTITIONS || [])
  const [biliTid, setBiliTid] = useState<number>(21)
  const [profiles, setProfiles] = useState<UploadPostProfile[]>([])
  const [user, setUser] = useState('')
  const userRef = useRef('')
  userRef.current = user
  const [selected, setSelected] = useState<string[]>([])
  const overviewReqRef = useRef(0)
  const appliedOverviewVersionRef = useRef(0)

  const applyOverview = useCallback((data: ConnectorsOverview, autoSelectPlatform?: string) => {
    overviewReqRef.current += 1
    appliedOverviewVersionRef.current += 1
    setOverview(data)
    const resolved = resolveOverviewChannels(data, { currentUser: userRef.current, includeBluesky: true })
    setConfigured(resolved.upConfigured)
    setBiliConfigured(resolved.biliConfigured)
    setBskyConfigured(resolved.bskyConfigured)
    setZernioConfigured(resolved.zernioConfigured)
    setZernioPlatforms(resolved.zernioPlatforms)
    setZernioReconnect(resolved.zernioReconnect)
    if (data?.channels?.bilibili?.partitions?.length) setBiliPartitions(data.channels.bilibili.partitions)
    setProfiles(resolved.profiles)
    setUser(resolved.nextUser)
    setSelected((cur) => nextSelectedPlatforms(cur, resolved.available, resolved.combinedOverseas, autoSelectPlatform))
  }, [])

  const refreshOverview = useCallback(async (autoSelectPlatform?: string) => {
    const reqId = ++overviewReqRef.current
    try {
      const fresh = await connectorsApi.getOverview(true)
      if (overviewReqRef.current !== reqId) return
      if (fresh && fresh.channels) {
        applyOverview(fresh, autoSelectPlatform)
      }
    } catch {
      // Ignore transient refresh failure so active draft/publish state stays intact.
    }
  }, [applyOverview])

  useEffect(() => {
    if (typeof onConnectorsChanged !== 'function') return
    return onConnectorsChanged(() => {
      void refreshOverview()
    })
  }, [refreshOverview])

  useEffect(() => {
    const session = ++runId.current
    let cancelled = false
    const startAppliedVersion = appliedOverviewVersionRef.current
    const load = async () => {
      setLoading(true)
      try {
        try {
          const reqId = ++overviewReqRef.current
          const data = await connectorsApi.getOverview(true)
          if (cancelled || runId.current !== session || overviewReqRef.current !== reqId) return
          if (data && data.channels) {
            applyOverview(data)
            return
          }
        } catch {
          // Fall back to legacy Upload-Post + Bilibili endpoints when /connectors is unavailable.
        }
        const [cfg, bili] = await Promise.all([
          uploadPostApi.getConfig(),
          bilibiliApi.getConfig(),
        ])
        if (cancelled || runId.current !== session || appliedOverviewVersionRef.current !== startAppliedVersion) return
        setConfigured(cfg.configured)
        setBiliConfigured(bili.configured)
        if (bili.partitions?.length) setBiliPartitions(bili.partitions)
        let list: UploadPostProfile[] = []
        let next = ''
        if (cfg.configured) {
          const res = await uploadPostApi.profiles()
          if (cancelled || runId.current !== session || appliedOverviewVersionRef.current !== startAppliedVersion) return
          list = res.profiles || []
          next = list.some((p) => p.username === cfg.user) ? cfg.user : (list[0]?.username || cfg.user || '')
        }
        if (cancelled || runId.current !== session || appliedOverviewVersionRef.current !== startAppliedVersion) return
        setProfiles(list)
        setUser(next)
        const connected = list.find((p) => p.username === next)?.connected_platforms || []
        setSelected(defaultPlatforms(publishDestinations(connected, bili.configured)))
      } catch (err) {
        if (!cancelled && runId.current === session) onLoadError(readApiDetail(err, t('发布失败')))
      } finally {
        if (!cancelled && runId.current === session) setLoading(false)
      }
    }
    void load()
    return () => { cancelled = true; runId.current++ }
  }, [projectId, clipId, embedded, applyOverview, runId, onLoadError])

  const profile = profiles.find((p) => p.username === user)
  const upConnected = profile?.connected_platforms || []
  const connectedOverseas = Array.from(new Set([...zernioPlatforms, ...upConnected]))
  const destinations = Array.from(new Set([
    ...publishDestinations(connectedOverseas, biliConfigured),
    ...(bskyConfigured ? ['bluesky'] : []),
  ]))
  const destinationSet = new Set(destinations)
  const allCatalogPlatforms = Array.from(new Set<string>([...destinations, ...PUBLISHABLE_CATALOG]))
  const ready = configured || biliConfigured || zernioConfigured || bskyConfigured
  const reconnect = Array.from(new Set([...zernioReconnect, ...(profile?.reconnect_platforms || [])]))
    .filter((p) => !destinationSet.has(p))
    .map(platformLabel)
    .join(' · ')

  const chooseUser = (next: string) => {
    setUser(next)
    const nextUpConnected = profiles.find((p) => p.username === next)?.connected_platforms || []
    const combined = Array.from(new Set([...zernioPlatforms, ...nextUpConnected]))
    const nextDest = Array.from(new Set([
      ...publishDestinations(combined, biliConfigured),
      ...(bskyConfigured ? ['bluesky'] : []),
    ]))
    setSelected(defaultPlatforms(nextDest))
  }

  const toggle = (platform: string) => {
    if (!destinationSet.has(platform)) {
      onOpenAuthDialog(platform as AuthDialogTarget)
      return
    }
    setSelected((cur) => cur.includes(platform) ? cur.filter((p) => p !== platform) : [...cur, platform])
  }

  const handleAuthorized = (plat: string, next?: ConnectorsOverview) => {
    onClearError()
    if (next) {
      applyOverview(next, plat)
    } else {
      void refreshOverview(plat)
    }
  }

  const removePlatforms = useCallback((toRemove: string[]) => {
    const blocked = new Set(toRemove.map(normalizePlatformKey))
    setSelected((cur) => cur.filter((p) => !blocked.has(normalizePlatformKey(p))))
  }, [])

  const capabilities = overview?.capabilities || FALLBACK_CAPABILITIES

  return {
    loading,
    overview,
    capabilities,
    configured,
    biliConfigured,
    bskyConfigured,
    zernioPlatforms,
    biliPartitions,
    biliTid,
    setBiliTid,
    profiles,
    user,
    selected,
    upConnected,
    destinationSet,
    allCatalogPlatforms,
    ready,
    reconnect,
    chooseUser,
    toggle,
    removePlatforms,
    handleAuthorized,
  }
}
