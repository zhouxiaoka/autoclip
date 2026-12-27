import { useEffect, useRef, useState } from 'react'
import { projectApi } from '../services/api'
import { Project, useProjectStore } from '../store/useProjectStore'

/** Wire a backend-ready signal to an immediate project-list refresh (#487/#502). */
export function bindRestartRefresh(
  subscribeRestart: (onRestart: () => void) => () => void,
  refresh: () => void | Promise<void>,
): () => void {
  return subscribeRestart(() => {
    void Promise.resolve(refresh()).catch(() => undefined)
  })
}

interface UseProjectPollingOptions {
  interval?: number // 轮询间隔，默认10秒
  onProjectsUpdate?: (projects: Project[]) => void
  enabled?: boolean // 是否启用轮询
  /** Same shape as studio observeWorkspace: fire when the shell has a ready backend again. */
  subscribeRestart?: (onRestart: () => void) => () => void
}

export const useProjectPolling = ({
  interval = 30000, // 默认30秒，减少频繁请求
  onProjectsUpdate,
  enabled = true,
  subscribeRestart,
}: UseProjectPollingOptions = {}) => {
  const [isPolling, setIsPolling] = useState(false)
  const intervalRef = useRef<number | null>(null)
  const inFlightRef = useRef(false)
  const mountedRef = useRef(true)
  const onProjectsUpdateRef = useRef(onProjectsUpdate)
  onProjectsUpdateRef.current = onProjectsUpdate
  const [lastUpdateTime, setLastUpdateTime] = useState<number>(Date.now())

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const startPolling = () => {
    if (!enabled || intervalRef.current) return

    setIsPolling(true)
    
    const poll = async () => {
      if (inFlightRef.current || !mountedRef.current) return
      inFlightRef.current = true
      try {
        // 实时获取isDragging状态
        const currentIsDragging = useProjectStore.getState().isDragging
        
        // 如果正在拖拽，跳过这次轮询
        if (currentIsDragging) {
          console.log('Skipping poll: dragging in progress')
          return
        }
        
        console.log('Polling projects...')
        const projects = await projectApi.getProjects()
        if (!mountedRef.current) return
        console.log('Polled projects:', projects)
        
        // 确保projects是数组类型
        const safeProjects = Array.isArray(projects) ? projects : []
        const hasProcessingProjects = safeProjects.some(p => p.status === 'processing')
        
        if (onProjectsUpdateRef.current) {
          console.log('Calling onProjectsUpdate with:', safeProjects)
          onProjectsUpdateRef.current(safeProjects)
        }
        
        setLastUpdateTime(Date.now())
        
        // 智能轮询：如果没有正在处理的项目，增加轮询间隔
        if (!hasProcessingProjects) {
          // 如果没有活跃项目，可以进一步减少轮询频率
          console.log('无活跃项目，将减少轮询频率')
        }
      } catch (error) {
        if (mountedRef.current) {
          console.error('Polling error:', error)
        }
      } finally {
        inFlightRef.current = false
      }
    }

    // 立即执行一次
    poll()
    
    // 设置定时器
    intervalRef.current = window.setInterval(poll, interval)
  }

  const stopPolling = () => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current)
      intervalRef.current = null
    }
    if (mountedRef.current) {
      setIsPolling(false)
    }
  }

  const refreshNow = async () => {
    try {
      const projects = await projectApi.getProjects()
      if (!mountedRef.current) return []
      // 确保projects是数组类型
      const safeProjects = Array.isArray(projects) ? projects : []
      if (onProjectsUpdateRef.current) {
        onProjectsUpdateRef.current(safeProjects)
      }
      setLastUpdateTime(Date.now())
      return safeProjects
    } catch (error) {
      console.error('Manual refresh error:', error)
      throw error
    }
  }

  useEffect(() => {
    if (enabled) {
      startPolling()
    } else {
      stopPolling()
    }

    return () => {
      stopPolling()
    }
  }, [enabled, interval])

  // #487/#502: after autoclip-backend respawns, do not wait for the 30s poll —
  // refresh so home cards pick up service_restarted / catalog copy immediately.
  useEffect(() => {
    if (!enabled || !subscribeRestart) return
    // refreshNow returns Promise<Project[]>; bindRestartRefresh only needs void/Promise<void>.
    return bindRestartRefresh(subscribeRestart, () => { void refreshNow().catch(() => undefined) })
  }, [enabled, subscribeRestart])

  return {
    isPolling,
    lastUpdateTime,
    startPolling,
    stopPolling,
    refreshNow
  }
}

export default useProjectPolling