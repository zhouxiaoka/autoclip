import i18n, { getLocale, t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { projectApi } from '../services/api'
import { Btn, Icon, ProgressLine, Row, StatusDot } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { publishGuideHref } from '../publish/guide'
import {
  bilibiliApi, DEFAULT_BILIBILI_PARTITIONS, type BilibiliPartition,
} from '../publish/bilibiliApi'
import { connectorsApi, type ConnectorsOverview } from '../publish/connectorsApi'
import {
  PlatformAuthDialog,
  PlatformConnectorsDialog,
  type AuthDialogTarget,
} from '../publish/PlatformConnectors'
import {
  defaultPlatforms, platformLabel, planWeek, privateExtra, publishDestinations, readApiDetail, remainingClips, renderPreset,
  type WeekClip, type WeekRecord,
} from '../publish/uploadPost'
import { uploadPostApi } from '../publish/uploadPostApi'

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

const WEEK_CATALOG: readonly AuthDialogTarget[] = [
  'bilibili',
  'youtube',
  'tiktok',
  'instagram',
  'x',
  'linkedin',
  'threads',
]

function shownScore(score: number | undefined): number {
  const value = score || 0
  return value <= 1 ? Math.round(value * 100) : Math.round(value)
}

function slotWhen(date: Date): string {
  return new Intl.DateTimeFormat(getLocale(), {
    weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(date)
}

const PublishWeekPage: React.FC = () => {
  useTranslation()
  const { id: projectId = '' } = useParams()
  const navigate = useNavigate()
  const runId = useRef(0)
  const completedStepsRef = useRef<Set<string>>(new Set())
  const activeJobsRef = useRef<Map<string, string>>(new Map())
  const [overview, setOverview] = useState<ConnectorsOverview | null>(null)
  const [clips, setClips] = useState<WeekClip[]>([])
  const [records, setRecords] = useState<WeekRecord[]>([])
  const [configured, setConfigured] = useState(false)
  const [zernioConfigured, setZernioConfigured] = useState(false)
  const [zernioPlatforms, setZernioPlatforms] = useState<string[]>([])
  const [biliConfigured, setBiliConfigured] = useState(false)
  const [biliPartitions, setBiliPartitions] = useState<BilibiliPartition[]>(() => DEFAULT_BILIBILI_PARTITIONS || [])
  const [biliTid, setBiliTid] = useState<number>(21)
  const [destinations, setDestinations] = useState<string[]>([])
  const [platforms, setPlatforms] = useState<string[]>([])
  const [user, setUser] = useState('')
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tiktokConsent, setTiktokConsent] = useState(false)
  const [authDialogTarget, setAuthDialogTarget] = useState<AuthDialogTarget | null>(null)
  const [connectorsOpen, setConnectorsOpen] = useState(false)
  const [now] = useState(() => new Date())

  const applyOverview = useCallback((data: ConnectorsOverview, autoSelectPlatform?: string) => {
    setOverview(data)
    const upCh = data?.channels?.upload_post
    const biliCh = data?.channels?.bilibili
    const zCh = data?.channels?.zernio
    setConfigured(Boolean(upCh?.configured))
    setZernioConfigured(Boolean(zCh?.configured))
    setZernioPlatforms(zCh?.connected_platforms || [])
    setBiliConfigured(Boolean(biliCh?.configured))
    if (biliCh?.partitions?.length) setBiliPartitions(biliCh.partitions)
    const list = upCh?.profiles || []
    const nextUser = list.some((p) => p.username === upCh?.user) ? (upCh?.user || '') : (list[0]?.username || upCh?.user || '')
    setUser(nextUser)
    const upConnected = list.find((p) => p.username === nextUser)?.connected_platforms || []
    const combinedOverseas = Array.from(new Set([...(zCh?.connected_platforms || []), ...upConnected]))
    const available = publishDestinations(combinedOverseas, Boolean(biliCh?.configured))
    setDestinations(available)
    setPlatforms((cur) => {
      const stillValid = cur.filter((p) => available.includes(p))
      if (autoSelectPlatform && available.includes(autoSelectPlatform)) {
        return Array.from(new Set([...stillValid, autoSelectPlatform]))
      }
      if (autoSelectPlatform && combinedOverseas.length) {
        const freshlyLit = combinedOverseas.filter((p) => available.includes(p))
        if (freshlyLit.length) return Array.from(new Set([...stillValid, ...freshlyLit]))
      }
      return stillValid.length ? stillValid : defaultPlatforms(available)
    })
  }, [])

  useEffect(() => {
    let cancelled = false
    completedStepsRef.current.clear()
    activeJobsRef.current.clear()
    const load = async () => {
      setLoading(true)
      setConfigured(false)
      setZernioConfigured(false)
      setBiliConfigured(false)
      setError(null)
      try {
        const [recordRes, loaded] = await Promise.all([
          uploadPostApi.records(projectId),
          projectApi.getClips(projectId),
        ])
        if (cancelled) return
        setRecords(recordRes.records || [])
        setClips((loaded || []).map((clip) => ({
          id: clip.id,
          title: clip.generated_title || clip.title || '',
          score: clip.final_score || 0,
        })))

        try {
          const data = await connectorsApi.getOverview(true)
          if (cancelled) return
          if (data && data.channels) {
            applyOverview(data)
            return
          }
        } catch {
          // Fallback to legacy Upload-Post + Bilibili config routes.
        }

        const [cfg, bili] = await Promise.all([
          uploadPostApi.getConfig(),
          bilibiliApi.getConfig(),
        ])
        if (cancelled) return
        setConfigured(cfg.configured)
        setBiliConfigured(bili.configured)
        if (bili.partitions?.length) setBiliPartitions(bili.partitions)
        let connected: string[] = []
        if (cfg.configured) {
          try {
            const res = await uploadPostApi.profiles()
            if (cancelled) return
            const list = res.profiles || []
            const next = list.some((profile) => profile.username === cfg.user) ? cfg.user : (list[0]?.username || cfg.user || '')
            setUser(next)
            connected = list.find((profile) => profile.username === next)?.connected_platforms || []
          } catch (err) {
            if (cancelled) return
            setError(readApiDetail(err, t("发布失败")))
          }
        }
        const available = publishDestinations(connected, bili.configured)
        setDestinations(available)
        setPlatforms(defaultPlatforms(available))
      } catch (err) {
        if (!cancelled) setError(readApiDetail(err, t("发布失败")))
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void load()
    return () => {
      cancelled = true
      runId.current += 1
    }
  }, [projectId, applyOverview])

  const ready = configured || zernioConfigured || biliConfigured
  const destinationSet = new Set(destinations)
  const allWeekPlatforms = Array.from(new Set<string>([...destinations, ...WEEK_CATALOG]))
  const needsTiktokConsent = platforms.includes('tiktok') && zernioPlatforms.includes('tiktok')
  const slots = useMemo(() => planWeek(clips, records, now), [clips, records, now])
  const fresh = slots.filter((slot) => slot.state === 'new' && slot.clipId)
  const nothingLeft = !remainingClips(clips, records).length
  const togglePlatform = (platform: string) => {
    if (!destinationSet.has(platform)) {
      setAuthDialogTarget(platform as AuthDialogTarget)
      return
    }
    setPlatforms((cur) => cur.includes(platform) ? cur.filter((item) => item !== platform) : [...cur, platform])
  }

  const handleAuthorized = (plat: string, next?: ConnectorsOverview) => {
    setError(null)
    if (next) {
      applyOverview(next, plat)
    } else {
      void connectorsApi.getOverview(true).then((freshData) => applyOverview(freshData, plat)).catch(() => undefined)
    }
  }

  const confirm = async () => {
    if (!fresh.length || running) return
    const sendBili = platforms.includes('bilibili')
    const overseasAll = platforms.filter((item) => item !== 'bilibili')
    const zernioSet = new Set(zernioPlatforms)
    const zernioTargets = overseasAll.filter((item) => zernioSet.has(item))
    const upTargets = overseasAll.filter((item) => !zernioSet.has(item))
    if (!zernioTargets.length && !upTargets.length && !sendBili) {
      setError(t("至少选一个平台"))
      return
    }
    if (zernioTargets.some((p) => p !== 'youtube' && p !== 'tiktok')) {
      setError(t('publish.connectors.week_public_only_blocked'))
      return
    }
    if (zernioTargets.includes('tiktok') && !tiktokConsent) {
      setError(t('publish.connectors.tiktok_consent_required'))
      return
    }
    if (upTargets.length && !user) {
      setError(t("还没有 profile。到 Upload-Post 创建一个，并连接要发布的账号。"))
      return
    }
    if (sendBili && fresh.some((slot) => {
      const key = `bili:${slot.stamp}:${slot.clipId}`
      if (completedStepsRef.current.has(key) || activeJobsRef.current.has(key)) return false
      return slot.at.getTime() < Date.now() + 2 * 60 * 60 * 1000
    })) {
      setError(t("B 站定时要晚于现在两小时。"))
      return
    }
    const session = ++runId.current
    setRunning(true)
    setError(null)
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
    try {
      const zernioKey = zernioTargets.slice().sort().join(',')
      const upKey = upTargets.slice().sort().join(',')
      for (let index = 0; index < fresh.length; index += 1) {
        if (runId.current !== session) return
        const slot = fresh[index]
        setProgress({ done: index + 1, total: fresh.length })

        const zStepKey = `zernio:${slot.stamp}:${slot.clipId}:${zernioKey}`
        if (zernioTargets.length && !completedStepsRef.current.has(zStepKey)) {
          let jobId = activeJobsRef.current.get(zStepKey)
          if (!jobId) {
            const started = await connectorsApi.startZernio(projectId, slot.clipId!, {
              platforms: zernioTargets,
              preset: renderPreset(zernioTargets),
              subtitles: true,
              title_card: true,
              scheduled_date: slot.stamp,
              timezone,
              visibility: 'private',
              tiktok_consent: zernioTargets.includes('tiktok') ? tiktokConsent : false,
            })
            jobId = started.job_id
            activeJobsRef.current.set(zStepKey, jobId)
          }
          if (runId.current !== session) return
          const deadline = Date.now() + 30 * 60 * 1000
          let submitted = false
          while (Date.now() < deadline) {
            if (runId.current !== session) return
            await sleep(2000)
            if (runId.current !== session) return
            const job = await connectorsApi.zernioJob(jobId)
            if (runId.current !== session) return
            if (job.status === 'failed') {
              activeJobsRef.current.delete(zStepKey)
              setError(job.error || t("发布失败"))
              setRunning(false)
              return
            }
            if (job.status === 'scheduled' || job.status === 'completed' || job.status === 'submitted') {
              activeJobsRef.current.delete(zStepKey)
              submitted = true
              break
            }
          }
          if (!submitted) {
            setError(t("发布失败"))
            setRunning(false)
            return
          }
          completedStepsRef.current.add(zStepKey)
        }

        const upStepKey = `up:${slot.stamp}:${slot.clipId}:${user}:${upKey}`
        if (upTargets.length && !completedStepsRef.current.has(upStepKey)) {
          let jobId = activeJobsRef.current.get(upStepKey)
          if (!jobId) {
            const started = await uploadPostApi.start(projectId, slot.clipId!, {
              platforms: upTargets,
              user,
              preset: renderPreset(upTargets),
              subtitles: true,
              title_card: true,
              scheduled_date: slot.stamp,
              timezone,
              extra: privateExtra(upTargets, 'private'),
            })
            jobId = started.job_id
            activeJobsRef.current.set(upStepKey, jobId)
          }
          if (runId.current !== session) return
          const deadline = Date.now() + 30 * 60 * 1000
          let submitted = false
          while (Date.now() < deadline) {
            if (runId.current !== session) return
            await sleep(2000)
            if (runId.current !== session) return
            const job = await uploadPostApi.job(jobId)
            if (runId.current !== session) return
            if (job.status === 'failed') {
              activeJobsRef.current.delete(upStepKey)
              setError(job.error || t("发布失败"))
              setRunning(false)
              return
            }
            if (job.status === 'submitted') {
              activeJobsRef.current.delete(upStepKey)
              submitted = true
              break
            }
          }
          if (!submitted) {
            setError(t("发布失败"))
            setRunning(false)
            return
          }
          completedStepsRef.current.add(upStepKey)
        }

        const biliStepKey = `bili:${slot.stamp}:${slot.clipId}`
        if (sendBili && !completedStepsRef.current.has(biliStepKey)) {
          let jobId = activeJobsRef.current.get(biliStepKey)
          if (!jobId) {
            const started = await bilibiliApi.start(projectId, slot.clipId!, {
              subtitles: true,
              title_card: true,
              scheduled_date: slot.stamp,
              timezone,
              visibility: 'private',
              tid: biliTid,
            })
            jobId = started.job_id
            activeJobsRef.current.set(biliStepKey, jobId)
          }
          if (runId.current !== session) return
          const deadline = Date.now() + 30 * 60 * 1000
          let submitted = false
          while (Date.now() < deadline) {
            if (runId.current !== session) return
            await sleep(2000)
            if (runId.current !== session) return
            const job = await bilibiliApi.job(jobId)
            if (runId.current !== session) return
            if (job.status === 'failed') {
              activeJobsRef.current.delete(biliStepKey)
              setError(job.error || t("发布失败"))
              setRunning(false)
              return
            }
            if (job.status === 'scheduled' || job.status === 'completed') {
              activeJobsRef.current.delete(biliStepKey)
              submitted = true
              break
            }
          }
          if (!submitted) {
            setError(t("发布失败"))
            setRunning(false)
            return
          }
          completedStepsRef.current.add(biliStepKey)
        }
      }
      if (runId.current !== session) return
      navigate(`/project/${projectId}/publish?view=calendar`)
    } catch (err) {
      if (runId.current !== session) return
      setError(readApiDetail(err, t("发布失败")))
      setRunning(false)
    }
  }

  return (
    <div className="ac-page ac-page--narrow">
      <header>
        <button className="ac-back" onClick={() => navigate(`/project/${projectId}/publish`)}>
          <Icon.Back />{t("发布")}
        </button>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginTop: 10, flexWrap: 'wrap' }}>
          <h1 className="ac-title" style={{ marginTop: 0 }}>{t("排这一周")}</h1>
          <Btn size="sm" onClick={() => setConnectorsOpen(true)}>{t('publish.connectors.manage_accounts')}</Btn>
        </div>
      </header>

      {loading && <div style={{ marginTop: 28 }}><StatusDot tone="accent" label={t("还在处理中")} /></div>}
      {!loading && !ready && !error && (
        <div className="ac-empty" style={{ marginTop: 28 }}>
          <b>{t("publish.week.no_account")}</b>
          <div className="ac-dest-pills" style={{ justifyContent: 'center', marginTop: 14 }}>
            {WEEK_CATALOG.map((p) => (
              <button
                key={p}
                type="button"
                className="ac-dest-pill ac-dest-pill--unconnected"
                onClick={() => setAuthDialogTarget(p)}
              >
                + {platformLabel(p)}
              </button>
            ))}
          </div>
          <div style={{ marginTop: 14, display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
            <Btn size="sm" variant="cta" onClick={() => setConnectorsOpen(true)}>{t('配置发布账号')}</Btn>
            <Btn size="sm" onClick={() => void openExternalLink(publishGuideHref(i18n.language))}>{t("操作教程")}<Icon.External size={12} /></Btn>
          </div>
        </div>
      )}
      {!loading && ready && (
        <>
          <p className="ac-sub" style={{ marginTop: 20 }}>
            {t("按分数把还没发的切片填进每周一、三、五的 09:00。确认之后才会提交，默认仅自己可见。")}
          </p>
          <div className="ac-rows" style={{ marginTop: 12 }}>
            <Row label={t("选择要发布的平台")} hint={t('publish.connectors.click_to_connect_hint')} stack>
              <div className="ac-dest-pills" role="group" aria-label={t("选择要发布的平台")}>
                {allWeekPlatforms.map((p) => {
                  const isConnected = destinationSet.has(p)
                  const isSelected = platforms.includes(p)
                  return (
                    <button
                      key={p}
                      type="button"
                      className={`ac-dest-pill${isConnected ? '' : ' ac-dest-pill--unconnected'}`}
                      aria-pressed={isConnected ? isSelected : undefined}
                      onClick={() => togglePlatform(p)}
                      disabled={running}
                    >
                      {isConnected ? <i className="ac-dot ac-dot--ok" aria-hidden /> : <span aria-hidden>+</span>}
                      <span>{platformLabel(p)}</span>
                    </button>
                  )
                })}
              </div>
            </Row>
            {platforms.includes('bilibili') && (
              <Row label={t("视频分区")} hint={t("publish.bili.partition_hint")}>
                <select
                  className="ac-input"
                  style={{ width: 220 }}
                  aria-label={t("视频分区")}
                  value={biliTid}
                  disabled={running}
                  onChange={(e) => setBiliTid(Number(e.target.value) || 21)}
                >
                  {biliPartitions.map((item) => (
                    <option key={item.tid} value={item.tid}>{item.name}</option>
                  ))}
                </select>
              </Row>
            )}
            {needsTiktokConsent && (
              <label className="studio-branding-option" style={{ marginTop: 8 }}>
                <input
                  type="checkbox"
                  checked={tiktokConsent}
                  disabled={running}
                  onChange={(e) => setTiktokConsent(e.target.checked)}
                />
                <span>{t('publish.connectors.tiktok_consent_label')}</span>
              </label>
            )}
          </div>
          <div className="ac-rows" style={{ marginTop: 8 }}>
            {slots.map((slot) => {
              const title = slot.title || t("切片")
              const hint = slot.state === 'empty'
                ? t("这一档还空着")
                : slot.state === 'taken'
                  ? (slot.title || t("这一档已经有安排"))
                  : `${title} · ${t("分数 {{score}}", { score: shownScore(slot.score) })}`
              return (
                <Row key={slot.stamp} label={<span className="ac-mono">{slotWhen(slot.at)}</span>} hint={hint} />
              )
            })}
          </div>
          {nothingLeft && <p className="ac-sub">{t("这一周没有还没发过的切片。")}</p>}
          <p className="ac-sub">{t("TikTok 每天最多 15 条，YouTube 每天最多 10 条。这一周每天只排一条。")}</p>
          {running && progress && (
            <>
              <div style={{ marginTop: 16 }}><ProgressLine percent={Math.round((progress.done / progress.total) * 100)} /></div>
              <p className="ac-sub">{t("正在排第 {{done}} 条，共 {{total}} 条", progress)}</p>
            </>
          )}
          {!platforms.length && <p className="ac-sub">{t("这个账号还没有连接平台。")}</p>}
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 28 }}>
            <Btn variant="cta" loading={running} disabled={!fresh.length || !platforms.length} onClick={() => void confirm()}>{t("确认排期")}</Btn>
          </div>
        </>
      )}
      {error && <p style={{ marginTop: 12, color: 'var(--ac-error)', fontSize: 13 }}>{error}</p>}
      <PlatformAuthDialog
        open={authDialogTarget !== null}
        platform={authDialogTarget}
        overview={overview}
        onClose={() => setAuthDialogTarget(null)}
        onAuthorized={handleAuthorized}
      />
      <PlatformConnectorsDialog
        open={connectorsOpen}
        onClose={() => setConnectorsOpen(false)}
        onAuthorized={handleAuthorized}
      />
    </div>
  )
}

export default PublishWeekPage
