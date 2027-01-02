import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
/**
 * 统一状态栏组件 - 替换旧的复杂进度系统
 * 支持下载中、处理中、完成等状态的统一显示
 */

import React, { useEffect, useRef, useState } from 'react'
import { Progress, Typography } from 'antd'
import { useSimpleProgressStore, getStageDisplayName, getStageColor, isCompleted, isFailed } from '../stores/useSimpleProgressStore'
import { apiTokenHeaders } from '../services/apiToken'
import { apiConfigManager } from '../utils/apiConfig'
import { displayedDownloadPercent, readDownloadProgress } from '../utils/downloadProgress'
import { getKeepAwakeController } from '../features/studio/keepAwake'

const { Text } = Typography

interface UnifiedStatusBarProps {
  projectId: string
  status: string
  downloadProgress?: number
  onStatusChange?: (status: string) => void
  onDownloadProgressUpdate?: (progress: number) => void
}

export const UnifiedStatusBar: React.FC<UnifiedStatusBarProps> = ({
  projectId,
  status,
  downloadProgress = 0,
  onStatusChange,
  onDownloadProgressUpdate
}) => {
  useTranslation()
  const progress = useSimpleProgressStore(state => state.byId[projectId] ?? null)
  const notifiedTerminalRef = useRef<string | null>(null)
  // null：这次还没从接口读到进度。不能用 useState(downloadProgress)，
  // 否则卡片第一次挂上时的 5% 占位会一直留在这里。
  const [polledProgress, setPolledProgress] = useState<number | null>(null)
  const shownDownloadProgress = displayedDownloadPercent(downloadProgress, polledProgress)

  useEffect(() => {
    setPolledProgress(null)
    notifiedTerminalRef.current = null
  }, [projectId])

  const isTerminal = Boolean(progress && (isCompleted(progress.stage) || isFailed(progress.stage, progress.message)))
  const shouldPoll = (status === 'processing' || status === 'pending') && !isTerminal

  // 按项目引用计数订阅进度轮询，不依赖 progress 对象避免每次更新重建定时器
  useEffect(() => {
    if (!shouldPoll) return
    return useSimpleProgressStore.getState().subscribeProject(projectId, 5000)
  }, [projectId, shouldPoll])


  // Report this card's running state to keep-awake (project store also covers Home).
  useEffect(() => {
    const producing = status === 'processing' || status === 'pending'
    getKeepAwakeController().setSource(`statusbar:${projectId}`, producing)
    return () => getKeepAwakeController().setSource(`statusbar:${projectId}`, false)
  }, [status, projectId])

  const onDownloadProgressUpdateRef = useRef(onDownloadProgressUpdate)
  const onStatusChangeRef = useRef(onStatusChange)
  onDownloadProgressUpdateRef.current = onDownloadProgressUpdate
  onStatusChangeRef.current = onStatusChange

  // 下载进度轮询
  useEffect(() => {
    if (status === 'downloading') {
      let cancelled = false
      let inFlight = false
      let activeController: AbortController | null = null
      let statusTimeout: ReturnType<typeof setTimeout> | null = null

      const pollDownloadProgress = async () => {
        if (inFlight || cancelled) return
        inFlight = true
        const controller = new AbortController()
        activeController = controller
        const requestTimeout = setTimeout(() => controller.abort(), 15_000)
        try {
          console.log(`轮询下载进度: ${projectId}`)
          const response = await fetch(
            apiConfigManager.buildUrl(`/projects/${projectId}`),
            { headers: apiTokenHeaders(), signal: controller.signal },
          )
          if (cancelled || !response.ok) {
            if (!cancelled && !response.ok) {
              console.error('获取项目数据失败:', response.status, response.statusText)
            }
            return
          }
          const projectData = await response.json()
          if (cancelled) return
          console.log('项目数据:', projectData)
          const newProgress = readDownloadProgress(projectData)
          console.log(`下载进度更新: ${newProgress}%`)
          setPolledProgress(newProgress)
          onDownloadProgressUpdateRef.current?.(newProgress)

          if (newProgress >= 100 && !statusTimeout) {
            console.log('下载完成，切换到处理状态')
            statusTimeout = setTimeout(() => {
              statusTimeout = null
              if (!cancelled) onStatusChangeRef.current?.('processing')
            }, 1000)
          }
        } catch (error) {
          if (!cancelled && (error as { name?: string })?.name !== 'AbortError') {
            console.error('获取下载进度失败:', error)
          }
        } finally {
          clearTimeout(requestTimeout)
          if (activeController === controller) activeController = null
          inFlight = false
        }
      }

      // 立即获取一次
      pollDownloadProgress()
      
      // 每5秒轮询一次，减少频繁请求
      const interval = setInterval(pollDownloadProgress, 5000)
      
      return () => {
        cancelled = true
        clearInterval(interval)
        if (statusTimeout) clearTimeout(statusTimeout)
        activeController?.abort()
      }
    }
  }, [status, projectId])

  // 处理状态变化
  useEffect(() => {
    if (!progress) return
    if (isCompleted(progress.stage) || isFailed(progress.stage, progress.message)) {
      const nextStatus = isCompleted(progress.stage) ? 'completed' : 'failed'
      const terminalKey = `${projectId}:${nextStatus}:${progress.ts}`
      if (notifiedTerminalRef.current !== terminalKey) {
        notifiedTerminalRef.current = terminalKey
        onStatusChange?.(nextStatus)
      }
    }
  }, [projectId, progress, onStatusChange])

  // ===== Calm Premium 状态展示（见 DESIGN.md）=====
  // 进行中：细进度线 + 标签 + 右侧 mono 百分比
  const ProgressRow = ({ label, percent }: { label: string; percent: number }) => (
    <div style={{ width: '100%' }}>
      <div style={{ height: 4, background: 'var(--ac-line)', borderRadius: 999, overflow: 'hidden' }}>
        <div style={{ height: '100%', width: `${Math.max(0, Math.min(100, percent))}%`, background: 'var(--ac-accent)', borderRadius: 999, transition: 'width .4s ease' }} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 9 }}>
        <span style={{ color: 'var(--ac-sub)', fontSize: 12.5 }}>{label}</span>
        <span className="ac-mono" style={{ color: 'var(--ac-accent)', fontSize: 12.5 }}>{Math.round(percent)}%</span>
      </div>
    </div>
  )
  // 终态：小圆点 + 标签
  const StatusRow = ({ label, dot, color }: { label: string; dot: string; color: string }) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 7, height: 4 + 9 + 12.5 + 2, minHeight: 26 }}>
      <span style={{ width: 6, height: 6, borderRadius: '50%', background: dot, flex: '0 0 auto' }} />
      <span style={{ color, fontSize: 12.5 }}>{label}</span>
    </div>
  )

  if (status === 'importing') return <ProgressRow label={t("导入中")} percent={downloadProgress} />
  if (status === 'downloading') return <ProgressRow label={t("下载中")} percent={shownDownloadProgress} />

  if (status === 'processing') {
    if (!progress) return <ProgressRow label={t("初始化中")} percent={0} />
    const { stage, percent, message } = progress
    if (isFailed(stage, message)) return <StatusRow label={t("处理失败")} dot="var(--ac-error)" color="var(--ac-error)" />
    return <ProgressRow label={getStageDisplayName(stage)} percent={percent} />
  }

  if (status === 'completed') return <StatusRow label={t("已完成")} dot="var(--ac-ok)" color="var(--ac-sub)" />
  if (status === 'failed') return <StatusRow label={t("处理失败")} dot="var(--ac-error)" color="var(--ac-error)" />

  // 等待
  return <StatusRow label={t("等待中")} dot="var(--ac-muted)" color="var(--ac-muted)" />
}

// 简化的进度条组件 - 用于详细进度显示
interface SimpleProgressDisplayProps {
  projectId: string
  status: string
  showDetails?: boolean
}

export const SimpleProgressDisplay: React.FC<SimpleProgressDisplayProps> = ({
  projectId,
  status,
  showDetails = false
}) => {
  useTranslation()
  const { getProgress } = useSimpleProgressStore()
  const progress = getProgress(projectId)

  if (status !== 'processing' || !progress || !showDetails) {
    return null
  }

  const { stage, percent, message } = progress
  const stageColor = getStageColor(stage)

  return (
    <div style={{ marginTop: '8px' }}>
      <Progress
        percent={percent}
        strokeColor={stageColor}
        showInfo={true}
        size="small"
        format={(percent) => `${percent}%`}
      />
      {message && (
        <Text type="secondary" style={{ fontSize: '11px', display: 'block', marginTop: '4px' }}>
          {message}
        </Text>
      )}
    </div>
  )
}
