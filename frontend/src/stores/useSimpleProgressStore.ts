import { t } from '../i18n'
/**
 * 简化的进度状态管理 - 基于固定阶段和轮询
 */

import { create } from 'zustand'
import { apiTokenHeaders } from '../services/apiToken'
import { apiConfigManager } from '../utils/apiConfig'

export interface SimpleProgress {
  project_id: string
  stage: string
  percent: number
  message: string
  ts: number
}

interface SimpleProgressState {
  // 状态数据
  byId: Record<string, SimpleProgress>

  // 轮询控制
  pollingInterval: number | null
  isPolling: boolean

  // 操作方法
  upsert: (progress: SimpleProgress) => void
  subscribeProject: (projectId: string, intervalMs?: number) => () => void
  startPolling: (projectIds: string[], intervalMs?: number) => void
  stopPolling: () => void
  clearProgress: (projectId: string) => void
  clearAllProgress: () => void

  // 获取方法
  getProgress: (projectId: string) => SimpleProgress | null
  getAllProgress: () => Record<string, SimpleProgress>
}

const isDesktopShell = () =>
  typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)

export const useSimpleProgressStore = create<SimpleProgressState>((set, get) => {
  let timer: number | null = null
  let currentIntervalMs: number | null = null
  let inFlight = false
  const activeRefs = new Map<string, number>()

  const stopTimer = () => {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
    currentIntervalMs = null
    set({
      isPolling: false,
      pollingInterval: null,
    })
  }

  const fetchSnapshots = async () => {
    const projectIds = Array.from(activeRefs.keys())
    if (projectIds.length === 0) {
      stopTimer()
      return
    }
    if (inFlight) return
    if (isDesktopShell() && !apiConfigManager.isReady()) return

    inFlight = true
    try {
      const queryString = projectIds.map(id => `project_ids=${encodeURIComponent(id)}`).join('&')
      const response = await fetch(
        apiConfigManager.buildUrl(`/simple-progress/snapshot?${queryString}`),
        { headers: apiTokenHeaders() },
      )

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${response.statusText}`)
      }

      const snapshots: SimpleProgress[] = await response.json()

      snapshots.forEach(snapshot => {
        get().upsert(snapshot)
        if (isCompleted(snapshot.stage) || isFailed(snapshot.stage, snapshot.message)) {
          activeRefs.delete(snapshot.project_id)
        }
      })

      if (activeRefs.size === 0) {
        stopTimer()
      }
    } catch (error) {
      console.error('轮询进度失败:', error)
    } finally {
      inFlight = false
    }
  }

  const ensureTimer = (intervalMs: number) => {
    if (timer !== null && currentIntervalMs === intervalMs) return
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
    currentIntervalMs = intervalMs
    timer = window.setInterval(() => {
      void fetchSnapshots()
    }, intervalMs)
    set({
      isPolling: true,
      pollingInterval: intervalMs,
    })
  }

  return {
    // 初始状态
    byId: {},
    pollingInterval: null,
    isPolling: false,

    // 更新或插入进度数据
    upsert: (progress: SimpleProgress) => {
      set((state) => ({
        byId: {
          ...state.byId,
          [progress.project_id]: progress,
        },
      }))
    },

    // 按项目引用计数订阅，多个卡片合并为单次批量轮询
    subscribeProject: (projectId: string, intervalMs: number = 5000) => {
      if (!projectId) return () => {}
      const prevCount = activeRefs.get(projectId) ?? 0
      activeRefs.set(projectId, prevCount + 1)
      ensureTimer(intervalMs)
      if (prevCount === 0) {
        void fetchSnapshots()
      }

      let disposed = false
      return () => {
        if (disposed) return
        disposed = true
        const count = activeRefs.get(projectId)
        if (count === undefined) return
        if (count <= 1) {
          activeRefs.delete(projectId)
        } else {
          activeRefs.set(projectId, count - 1)
        }
        if (activeRefs.size === 0) {
          stopTimer()
        }
      }
    },

    // 兼容接口：将项目加入共享轮询集合（不中断其它活跃项目）
    startPolling: (projectIds: string[], intervalMs: number = 5000) => {
      const validIds = projectIds.filter(Boolean)
      if (validIds.length === 0) {
        console.warn('没有项目ID，跳过轮询')
        return
      }
      let added = false
      for (const id of validIds) {
        if (!activeRefs.has(id)) {
          activeRefs.set(id, 1)
          added = true
        }
      }
      ensureTimer(intervalMs)
      if (added) {
        void fetchSnapshots()
      }
    },

    // 停止全部轮询
    stopPolling: () => {
      activeRefs.clear()
      stopTimer()
    },

    // 清除单个项目进度
    clearProgress: (projectId: string) => {
      set((state) => {
        const newById = { ...state.byId }
        delete newById[projectId]
        return { byId: newById }
      })
    },

    // 清除所有进度
    clearAllProgress: () => {
      set({ byId: {} })
    },

    // 获取单个项目进度
    getProgress: (projectId: string) => {
      return get().byId[projectId] || null
    },

    // 获取所有进度
    getAllProgress: () => {
      return get().byId
    },
  }
})

// 阶段显示名称映射
export const STAGE_DISPLAY_NAMES: Record<string, string> = {
  get 'INGEST'() { return t("素材准备") },
  get 'SUBTITLE'() { return t("字幕处理") },
  get 'ANALYZE'() { return t("内容分析") },
  get 'HIGHLIGHT'() { return t("片段定位") },
  get 'EXPORT'() { return t("视频导出") },
  get 'DONE'() { return t("处理完成") },
  get 'FAILED'() { return t("处理失败") },
}

// 阶段颜色映射（Calm Premium 石墨/暖灰单色体系 + DESIGN.md 语义色）
export const STAGE_COLORS: Record<string, string> = {
  'INGEST': '#6E6B66',      // 暖灰
  'SUBTITLE': '#524F4A',    // 深暖灰
  'ANALYZE': '#3A3835',     // 石墨灰
  'HIGHLIGHT': '#2B2A28',   // 深石墨
  'EXPORT': '#1A1A19',      // 主墨色
  'DONE': '#5BB36A',        // 完成语义绿
  'FAILED': '#E66A5C',      // 失败语义红
}

// 获取阶段显示名称
export const getStageDisplayName = (stage: string): string => {
  return STAGE_DISPLAY_NAMES[stage] || stage
}

// 获取阶段颜色
export const getStageColor = (stage: string): string => {
  return STAGE_COLORS[stage] || '#666666'
}

// 判断是否为完成状态
export const isCompleted = (stage: string): boolean => {
  return stage === 'DONE'
}

// 判断是否为失败状态（优先匹配结构化 stage === 'FAILED'，兼容旧消息判断）
export const isFailed = (stageOrMessage: string, message?: string): boolean => {
  const normalizedStage = String(stageOrMessage || '').trim().toUpperCase()
  if (normalizedStage === 'FAILED' || normalizedStage === 'ERROR') return true
  const text = message !== undefined ? String(message || '') : String(stageOrMessage || '')
  return text.includes('失败') || text.includes('错误') || /\bfailed\b/i.test(text)
}
