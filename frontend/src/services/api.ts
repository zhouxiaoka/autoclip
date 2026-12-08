import axios, { type AxiosRequestConfig } from 'axios'
import { trackClipsExported, trackProcessingFailed, trackVideoImported } from '../analytics/events'
import { workflow } from '../analytics/observer'
import { observeDownload, observeMediaResponse, observeOperation } from '../analytics/operations'
import { captureBusinessEvent } from '../analytics/posthog'
import { projectProperties } from '../analytics/workflow'
import { t } from '../i18n'
import { Clip, Collection, Project } from '../store/useProjectStore'
import { apiConfigManager } from '../utils/apiConfig'
import { errorHandler } from '../utils/errorHandler'

declare module 'axios' {
  interface AxiosRequestConfig {
    /* false = a single attempt (the caller polls on its own, e.g. the readiness probe). */
    retry?: boolean
  }
  interface InternalAxiosRequestConfig {
    metadata?: { startTime: number; retryCount?: number }
  }
}

function clipTimecode(seconds: number, metadataTime: unknown): string {
  const totalMs = Math.round(seconds * 1000)
  const whole = Math.floor(totalMs / 1000)
  const clock = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60]
    .map(part => String(part).padStart(2, '0'))
    .join(':')
  let ms = totalMs % 1000
  // Some imports store whole seconds in the DB and the precise source timecode in metadata.
  if (Number.isInteger(seconds) && typeof metadataTime === 'string') {
    const match = /^(\d+:\d{2}:\d{2})[,.](\d{1,3})$/.exec(metadataTime.trim())
    if (match && match[1] === clock) ms = Number(match[2].padEnd(3, '0'))
  }
  return ms ? `${clock}.${String(ms).padStart(3, '0')}` : clock
}

const api = axios.create({
  baseURL: apiConfigManager.getBaseUrl(),
  timeout: 300000,
  headers: { 'Content-Type': 'application/json' },
})

const RETRYABLE_METHODS = new Set(['get', 'head', 'options'])
const RETRYABLE_STATUS_CODES = new Set([408, 429, 500, 502, 503, 504])
const MAX_RETRIES = 2

const shouldRetry = (error: any): boolean => {
  if (error?.config?.retry === false || axios.isCancel(error)) return false
  const method = error?.config?.method?.toLowerCase()
  if (!method || !RETRYABLE_METHODS.has(method)) return false
  const status = error?.response?.status
  return Boolean((status && RETRYABLE_STATUS_CODES.has(status)) || error?.code === 'ECONNABORTED' || !error?.response)
}

/* the wait before a retry ends at once when the request's signal aborts; nothing more is sent. */
const waitForRetry = (ms: number, config: any) =>
  new Promise<void>((resolve, reject) => {
    const signal: AbortSignal | undefined = config?.signal
    const cancelled = () => new axios.CanceledError(undefined, config)
    if (signal?.aborted) return reject(cancelled())
    const onAbort = () => {
      clearTimeout(timer)
      reject(cancelled())
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener?.('abort', onAbort)
      resolve()
    }, ms)
    signal?.addEventListener?.('abort', onAbort, { once: true })
  })

apiConfigManager.addListener(config => {
  api.defaults.baseURL = config.baseUrl
})

const isTauriRuntime = () =>
  typeof window !== 'undefined' && Boolean((window as any).__TAURI__ || (window as any).__TAURI_INTERNALS__)

export const mediaUrl = (path: string): string => {
  const base = apiConfigManager.getBaseUrl().replace(/\/$/, '')
  return `${base}${path.startsWith('/') ? path : `/${path}`}`
}

const resolveMediaUrl = async (path: string): Promise<string> => {
  if (isTauriRuntime() && !apiConfigManager.isReady()) {
    await apiConfigManager.waitForReady()
  }
  return mediaUrl(path)
}

const saveWithSystemDownload = async (
  url: string,
  properties: { project_id: string; artifact_type: string; export_id?: string },
) => {
  const saved = await observeOperation(
    'media_download',
    properties,
    async () => {
      const { invoke } = await import('@tauri-apps/api/core')
      const result = await invoke<{ path: string; sizeBytes?: number; size_bytes?: number }>('save_local_download', { url })
      const size = result?.sizeBytes ?? result?.size_bytes ?? 0
      if (!size) throw new Error('Empty media response')
      return { ...result, size }
    },
    (result, _startedAt, props) => {
      captureBusinessEvent('media_download_received', { ...props, size_bytes: result.size, legacy: true })
      captureBusinessEvent('media_download_saved', { ...props, download_mode: 'native', size_bytes: result.size, legacy: true })
    },
  )
  const { message } = await import('antd')
  message.success(t('文件已保存'))
  return saved
}

const saveBlobDownload = (data: Blob, filename: string) => {
  const downloadUrl = window.URL.createObjectURL(new Blob([data], { type: 'video/mp4' }))
  const link = document.createElement('a')
  link.href = downloadUrl
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.URL.revokeObjectURL(downloadUrl)
}

const filenameFromDisposition = (contentDisposition: string | undefined, fallback: string): string => {
  if (!contentDisposition) return fallback
  const star = contentDisposition.match(/filename\*=UTF-8''([^;]+)/)
  if (star) return decodeURIComponent(star[1])
  const plain = contentDisposition.match(/filename="([^"]+)"/)
  return plain ? plain[1] : fallback
}

api.interceptors.request.use(
  async config => {
    if (isTauriRuntime() && !apiConfigManager.isReady()) {
      await apiConfigManager.waitForReady(undefined, config.signal as AbortSignal | undefined)
      if (config.signal?.aborted) throw new axios.CanceledError(undefined, undefined, config)
    }
    config.baseURL = apiConfigManager.getBaseUrl()
    config.metadata = { ...config.metadata, startTime: Date.now() }
    return config
  },
  error => {
    errorHandler.handleError(error, 'RequestInterceptor')
    return Promise.reject(error)
  },
)

api.interceptors.response.use(
  response => response.data,
  async error => {
    if (shouldRetry(error)) {
      const currentRetryCount = error.config?.metadata?.retryCount || 0
      if (currentRetryCount < MAX_RETRIES) {
        error.config.metadata = {
          ...(error.config.metadata || { startTime: Date.now() }),
          retryCount: currentRetryCount + 1,
        }
        await waitForRetry(300 * Math.pow(2, currentRetryCount), error.config)
        return api.request(error.config)
      }
    }

    errorHandler.handleError(error, 'API')
    if (error.response?.status === 429) {
      error.userMessage = error.response?.data?.detail || t('系统正在处理其他项目，请稍后再试')
    } else if (error.code === 'ECONNABORTED' || error.message?.includes('timeout')) {
      error.userMessage = t('请求超时，项目可能仍在后台处理中，请稍后查看项目状态')
    } else if (error.code === 'NETWORK_ERROR' || !error.response) {
      error.userMessage = t('网络连接失败，请检查网络连接')
    } else if (error.response?.status >= 500) {
      error.userMessage = t('服务器内部错误，请稍后重试')
    }
    return Promise.reject(error)
  },
)

export interface UploadFilesRequest {
  video_file: File
  srt_file?: File
  project_name: string
  video_category?: string
}

export interface ProcessingStatus {
  status: 'processing' | 'completed' | 'error'
  current_step: number
  total_steps: number
  step_name: string
  progress: number
  error_message?: string
}

export interface BilibiliVideoInfo {
  title: string
  description: string
  duration: number
  uploader: string
  upload_date: string
  view_count: number
  like_count: number
  thumbnail: string
  url: string
}

export interface BilibiliDownloadRequest {
  url: string
  project_name: string
  video_category?: string
  browser?: string
}

export interface BilibiliDownloadTask {
  id: string
  url: string
  project_name: string
  video_category?: string
  browser?: string
  status: 'pending' | 'processing' | 'completed' | 'failed'
  progress: number
  error_message?: string
  video_info?: BilibiliVideoInfo
  project_id?: string
  created_at: string
  updated_at: string
}

export const settingsApi = {
  getOutputBranding: (): Promise<{ enabled: boolean }> => api.get('/settings/output-branding'),
  setOutputBranding: (enabled: boolean): Promise<{ enabled: boolean }> => api.put('/settings/output-branding', { enabled }),
  getOutputCaptions: (): Promise<{ enabled: boolean }> => api.get('/settings/output-captions'),
  setOutputCaptions: (enabled: boolean): Promise<{ enabled: boolean }> => api.put('/settings/output-captions', { enabled }),

  testApiKey: (
    provider: string,
    apiKey: string,
    options: { baseUrl?: string; model?: string } = {},
  ): Promise<{ success: boolean; error?: string }> =>
    observeOperation(
      'provider_test',
      { provider },
      () =>
        api.post<unknown, { success: boolean; error?: string }>('/settings/test-api', {
          provider,
          api_key: apiKey,
          base_url: options.baseUrl,
          model: options.model,
        }),
      result =>
        captureBusinessEvent('provider_test_finished', {
          provider,
          outcome: result.success ? 'success' : 'error',
          legacy: true,
        }),
    ),

  getAvailableModels: (
    params: { provider?: string; baseUrl?: string; apiKey?: string; refresh?: boolean } = {},
  ): Promise<{
    provider: string
    source: 'catalog' | 'live'
    reachable: boolean
    default_model: string
    models: string[]
    catalog: Record<string, string[]>
    vision_models?: string[]
    image_models?: string[]
    error?: string
  }> =>
    api.get('/settings/available-models', {
      params: {
        provider: params.provider,
        base_url: params.baseUrl,
        api_key: params.apiKey,
        refresh: params.refresh ? true : undefined,
      },
    }),

  getCurrentProvider: (): Promise<any> => api.get('/settings/current-provider'),

  listCompatibleModels: (
    params: { provider?: string; baseUrl?: string; apiKey?: string },
  ): Promise<{ reachable: boolean; base_url: string; models: string[]; error?: string }> =>
    api.get('/settings/compatible-models', {
      params: { provider: params.provider, base_url: params.baseUrl, api_key: params.apiKey },
    }),

  getPrivacy: (): Promise<{ crash_reports: boolean }> => api.get('/settings/privacy'),
  updatePrivacy: (privacy: { crash_reports: boolean }): Promise<{ crash_reports: boolean }> =>
    api.put('/settings/privacy', privacy),
}

export interface DiagnosticsConsent {
  diagnostics: boolean
  media: boolean
  full_original: boolean
  epoch: number
  text_version: string
  purpose: string
  not_for_training: boolean
  diagnostics_at: string | null
  endpoint_configured: boolean
  notice_seen?: boolean
  persisted?: boolean
  unreadable?: boolean
}

export interface DiagnosticsPreview {
  manifest: {
    source_link?: string
    attempt?: { error_code?: string; failure_stage?: string; attempt_id?: string; sequence?: number }
    run?: { provider?: string; model?: string; duration_ms?: number }
  }
  files: { role: string; size_bytes?: number; duration_sec?: number; rejected?: string; limitation?: string }[]
  consent: DiagnosticsConsent
  excerpt_limitation: string
  not_for_training: boolean
}

export interface DiagnosticsCase {
  id: string
  status: string
  case_id?: string
  error?: string
  export_ready?: boolean
  export_path?: string
  deletable?: boolean
}

export const diagnosticsApi = {
  consent: (): Promise<DiagnosticsConsent> => api.get('/diagnostics/consent'),
  setConsent: (body: { diagnostics: boolean; media: boolean; full_original: boolean; informed: boolean }): Promise<DiagnosticsConsent> =>
    api.put('/diagnostics/consent', body),
  preview: (projectId: string, attemptId: string): Promise<DiagnosticsPreview> =>
    api.get('/diagnostics/preview', { params: { project_id: projectId, attempt_id: attemptId } }),
  submit: (body: {
    project_id: string
    attempt_id: string
    roles: string[]
    informed: boolean
    full_original_ack?: boolean
    subtitle_ack?: boolean
    also_enable_background?: boolean
    save_local?: boolean
  }): Promise<DiagnosticsCase> => api.post('/diagnostics/submit', body),
  getCase: (id: string): Promise<DiagnosticsCase> => api.get(`/diagnostics/cases/${encodeURIComponent(id)}`),
  remove: (id: string): Promise<{ status: string }> => api.delete(`/diagnostics/cases/${id}`),
}

/** Bundled project with real media; creating it does not require a model key. */
export const exampleProjectApi = {
  info: () => api.get<unknown, { available: boolean; project_id: string | null }>('/example-project'),
  create: () =>
    api.post<unknown, { project_id: string; name: string; resolution: 'created' | 'reused'; example_version: number }>(
      '/example-project/create',
    ),
}

export const projectApi = {
  getProjects: async (): Promise<Project[]> => {
    const first = await api.get('/projects/', { params: { page: 1, size: 100 } })
    const items: Project[] = Array.isArray((first as any)?.items)
      ? [...(first as any).items]
      : Array.isArray(first)
        ? [...first]
        : []
    const pagination = (first as any)?.pagination
    if (pagination?.has_next) {
      const maxPages = Math.min(Number(pagination.pages) || 1, 5)
      for (let page = 2; page <= maxPages; page += 1) {
        const next = await api.get('/projects/', { params: { page, size: 100 } })
        if (Array.isArray((next as any)?.items)) items.push(...(next as any).items)
        if (!(next as any)?.pagination?.has_next) break
      }
    }
    const seen = new Set<string>()
    const deduped = items.filter(p => p?.id && !seen.has(p.id) && Boolean(seen.add(p.id)))
    deduped.forEach(p => workflow.rememberProject(p.id, projectProperties(p)))
    return deduped
  },

  getProject: async (id: string): Promise<Project> => {
    const project = await api.get<unknown, Project>(`/projects/${id}`)
    workflow.rememberProject(id, projectProperties(project))
    return project
  },

  uploadFiles: async (data: UploadFilesRequest): Promise<Project> => {
    const formData = new FormData()
    formData.append('video_file', data.video_file)
    if (data.srt_file) formData.append('srt_file', data.srt_file)
    formData.append('project_name', data.project_name)
    if (data.video_category) formData.append('video_category', data.video_category)

    try {
      const project = await observeOperation(
        'import',
        { source_type: 'upload' },
        () => api.post<unknown, Project>('/projects/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
        (created, startedAt, props) => {
          workflow.rememberProject(created.id, { material_origin: 'user' })
          workflow.watch('project', created.id, undefined, startedAt)
          captureBusinessEvent('import_finished', {
            ...props,
            project_id: created.id,
            outcome: 'success',
            stage: 'upload_received',
            legacy: true,
          })
        },
      )
      trackVideoImported({
        source: 'upload',
        fileType: data.video_file?.type || undefined,
        sizeBytes: data.video_file?.size,
      })
      return project
    } catch (error: any) {
      trackProcessingFailed({ stage: 'import', message: error?.message, code: error?.response?.status })
      throw error
    }
  },

  deleteProject: async (id: string): Promise<void> => {
    await api.delete(`/projects/${id}`)
  },

  startProcessing: async (id: string): Promise<void> => {
    await observeOperation(
      'processing',
      { project_id: id, action: 'start' },
      () => api.post(`/projects/${id}/process`),
      (_result, startedAt) => workflow.watch('project', id, undefined, startedAt),
    )
  },

  retryProcessing: async (id: string): Promise<void> => {
    await observeOperation(
      'processing',
      { project_id: id, action: 'retry' },
      () => api.post(`/projects/${id}/retry`),
      (_result, startedAt) => workflow.watch('project', id, undefined, startedAt),
    )
  },

  getProcessingStatus: async (id: string): Promise<ProcessingStatus> => api.get(`/projects/${id}/status`),

  getClips: async (projectId: string, onIncomplete?: () => void): Promise<any[]> => {
    type SourceClip = {
      id: string
      title: string
      start_time: number
      end_time: number
      duration?: number
      score?: number
      clip_metadata?: Partial<Pick<Clip, 'start_time' | 'end_time' | 'recommend_reason' | 'outline' | 'content' | 'chunk_index'>>
    }
    type ClipPage = { items: SourceClip[]; pagination?: { total?: number; pages: number; has_next: boolean } }
    const clipsById = new Map<string, SourceClip>()
    try {
      let lastPage = 1
      let expectedTotal: number | undefined
      for (let page = 1; page <= lastPage; page++) {
        const response = await api.get<unknown, ClipPage | SourceClip[]>('/clips/', {
          params: { project_id: projectId, page, size: 100 },
        })
        const items = Array.isArray(response) ? response : response.items
        for (const clip of items) {
          if (!clipsById.has(clip.id)) clipsById.set(clip.id, clip)
        }
        if (Array.isArray(response)) break
        if (page === 1) {
          lastPage = response.pagination?.pages ?? 1
          expectedTotal = response.pagination?.total
        }
        if (!response.pagination?.has_next || !items.length || clipsById.size === expectedTotal) break
      }
      if (expectedTotal !== undefined && clipsById.size < expectedTotal) throw new Error(t('切片列表未加载完整。'))
    } catch (error) {
      if (!onIncomplete) throw error
      onIncomplete()
    }
    return Array.from(clipsById.values(), clip => {
      const metadata = clip.clip_metadata || {}
      return {
        id: clip.id,
        title: clip.title,
        generated_title: clip.title,
        start_time: clipTimecode(clip.start_time, metadata.start_time),
        end_time: clipTimecode(clip.end_time, metadata.end_time),
        duration: clip.duration || 0,
        final_score: clip.score || 0,
        recommend_reason: metadata.recommend_reason || '',
        outline: metadata.outline || '',
        content: metadata.content || [],
        chunk_index: metadata.chunk_index || 0,
      }
    })
  },

  getCollections: async (projectId: string): Promise<any[]> => {
    try {
      const response = await api.get(`/collections/?project_id=${projectId}`)
      const collections = (response as any).items || response || []
      return collections.map((collection: any) => ({
        id: collection.id,
        collection_title: collection.name || collection.collection_title || '',
        collection_summary: collection.description || collection.collection_summary || '',
        clip_ids: collection.clip_ids || collection.metadata?.clip_ids || [],
        collection_type: collection.collection_type || 'ai_recommended',
        created_at: collection.created_at,
        project_id: collection.project_id,
        thumbnail_path: collection.thumbnail_path,
      }))
    } catch {
      return []
    }
  },

  updateClip: (projectId: string, clipId: string, updates: Partial<Clip>): Promise<Clip> =>
    api.patch(`/projects/${projectId}/clips/${clipId}`, updates),
  updateClipTitle: async (clipId: string, title: string): Promise<any> => api.patch(`/clips/${clipId}/title`, { title }),
  generateClipTitle: async (clipId: string): Promise<{ clip_id: string; generated_title: string; success: boolean }> =>
    api.post(`/clips/${clipId}/generate-title`),
  createCollection: (
    projectId: string,
    data: { collection_title: string; collection_summary: string; clip_ids: string[] },
  ): Promise<Collection> =>
    api.post('/collections/', {
      project_id: projectId,
      name: data.collection_title,
      description: data.collection_summary,
      clip_ids: data.clip_ids,
      collection_type: 'manual',
    }),
  updateCollection: (_projectId: string, collectionId: string, updates: Partial<Collection>): Promise<Collection> =>
    api.put(`/collections/${collectionId}`, updates),
  reorderCollectionClips: (projectId: string, collectionId: string, clipIds: string[]): Promise<Collection> =>
    api.patch(`/projects/${projectId}/collections/${collectionId}/reorder`, clipIds),
  deleteCollection: (_projectId: string, collectionId: string): Promise<{ message: string; deleted_collection: string }> =>
    api.delete(`/collections/${collectionId}`),
  generateCollectionTitle: (collectionId: string): Promise<{ collection_id: string; generated_title: string; success: boolean }> =>
    api.post(`/collections/${collectionId}/generate-title`),
  updateCollectionTitle: (collectionId: string, title: string): Promise<{ collection_id: string; title: string; success: boolean }> =>
    api.put(`/collections/${collectionId}/title`, { title }),
  downloadClip: (projectId: string, clipId: string): Promise<Blob> =>
    observeDownload({ project_id: projectId, artifact_type: 'clip' }, () =>
      api.get<unknown, Blob>(`/files/projects/${projectId}/clips/${clipId}`, { responseType: 'blob' }),
    ),
  downloadCollection: (projectId: string, collectionId: string): Promise<Blob> =>
    observeDownload({ project_id: projectId, artifact_type: 'collection' }, () =>
      api.get<unknown, Blob>(`/files/projects/${projectId}/collections/${collectionId}`, { responseType: 'blob' }),
    ),
  generateCollectionVideo: (projectId: string, collectionId: string) =>
    api.post(`/projects/${projectId}/collections/${collectionId}/generate`),

  downloadVideo: async (projectId: string, clipId?: string, collectionId?: string) => {
    const query = clipId
      ? `?clip_id=${encodeURIComponent(clipId)}`
      : collectionId
        ? `?collection_id=${encodeURIComponent(collectionId)}`
        : ''
    const artifactType = clipId ? 'clip' : collectionId ? 'collection' : 'original'
    const exportType = clipId ? 'clip' : collectionId ? 'collection' : 'project'
    try {
      const url = await resolveMediaUrl(`/projects/${projectId}/download${query}`)
      if (isTauriRuntime()) {
        const saved = await saveWithSystemDownload(url, { project_id: projectId, artifact_type: artifactType })
        trackClipsExported({ clipCount: 1, exportType })
        return saved
      }
      const response = await observeMediaResponse({ project_id: projectId, artifact_type: artifactType }, () =>
        axios.get<Blob>(url, { responseType: 'blob', headers: { Accept: 'application/octet-stream' } }),
      )
      const fallback = clipId ? `clip_${clipId}.mp4` : collectionId ? `collection_${collectionId}.mp4` : `project_${projectId}.mp4`
      saveBlobDownload(response.data, filenameFromDisposition(response.headers['content-disposition'], fallback))
      trackClipsExported({ clipCount: 1, exportType })
      return response.data
    } catch (error: any) {
      trackProcessingFailed({ stage: 'export', message: error?.message, code: error?.response?.status })
      throw error
    }
  },

  getClipVideoUrl: (projectId: string, clipId: string, _clipTitle?: string): string =>
    mediaUrl(`/projects/${projectId}/clips/${encodeURIComponent(clipId)}`),
  getCollectionVideoUrl: (projectId: string, collectionId: string): string =>
    mediaUrl(`/files/projects/${projectId}/collections/${encodeURIComponent(collectionId)}`),
  generateThumbnail: async (projectId: string): Promise<{ success: boolean; thumbnail: string; message: string }> =>
    api.post(`/projects/${projectId}/generate-thumbnail`),

  startClipExport: async (
    projectId: string,
    clipId: string,
    body: { preset: string; subtitles?: boolean; title_card?: boolean },
  ): Promise<{ ok: boolean; job_id: string; status: string }> =>
    observeOperation(
      'publish_export',
      { project_id: projectId, preset: body.preset, subtitles: body.subtitles, title_card: body.title_card },
      () => api.post<unknown, { ok: boolean; job_id: string; status: string }>(`/projects/${projectId}/clips/${clipId}/export`, body),
      (job, startedAt) => {
        if (job.ok) workflow.watch('export', job.job_id, projectId, startedAt)
      },
    ),

  getExportJob: async (
    projectId: string,
    jobId: string,
    signal?: AbortSignal,
  ): Promise<{
    job_id: string
    status: 'queued' | 'running' | 'completed' | 'failed'
    percent?: number
    error?: string
    result?: { path: string; title?: string; width?: number; height?: number; warnings?: string[] }
  }> => api.get(`/projects/${projectId}/exports/${jobId}`, { signal }),

  downloadExport: async (projectId: string, jobId: string) => {
    const url = await resolveMediaUrl(`/projects/${projectId}/exports/${encodeURIComponent(jobId)}/download`)
    if (isTauriRuntime()) {
      await saveWithSystemDownload(url, { project_id: projectId, export_id: jobId, artifact_type: 'publish_clip' })
      return
    }
    const response = await observeMediaResponse(
      { project_id: projectId, export_id: jobId, artifact_type: 'publish_clip' },
      () => axios.get<Blob>(url, { responseType: 'blob', headers: { Accept: 'application/octet-stream' } }),
    )
    saveBlobDownload(response.data, filenameFromDisposition(response.headers['content-disposition'], `export_${jobId.slice(0, 8)}.mp4`))
  },
}

const createSourceDownloadTask = async (
  source: 'bilibili' | 'youtube',
  data: BilibiliDownloadRequest,
): Promise<BilibiliDownloadTask> => {
  const task = await observeOperation(
    'import',
    { source_type: source },
    () => api.post<unknown, BilibiliDownloadTask>(`/${source}/download`, data),
    (created, startedAt) => workflow.watch(source, created.id, undefined, startedAt),
  )
  trackVideoImported({ source: 'url', fileType: source })
  return task
}

export const bilibiliApi = {
  createDownloadTask: (data: BilibiliDownloadRequest) => createSourceDownloadTask('bilibili', data),
  createYouTubeDownloadTask: (data: BilibiliDownloadRequest) => createSourceDownloadTask('youtube', data),
}

export interface WhisperRuntimeStatus {
  status: 'unknown' | 'not_installed' | 'installing' | 'installed' | 'error'
  progress: number
  message: string
  error_code?: string
  log_tail?: string
  platform_supported: boolean
  packages: string[]
}

export interface WhisperModel {
  name: string
  size: string
  sizeBytes: number
  description: string
  accuracy: string
  speed: string
  status: 'available' | 'downloading' | 'downloaded' | 'error' | 'not_found'
  downloadProgress?: number | null
  localPath?: string | null
  errorMessage?: string | null
  /** stable code; UI translates by code (8 locales). */
  errorCode?: 'whisper_download_failed' | string | null
  source?: 'huggingface' | 'hf-mirror' | 'custom' | null
}

/** 200 installed: already on disk. 202 downloading: started in the background; poll the model status. */
export interface WhisperModelDownload {
  status: 'installed' | 'downloading'
  model: string
  message: string
}

export type WhisperModelSource = 'auto' | 'huggingface' | 'hf-mirror'

export const speechApi = {
  getRuntimeStatus: (config?: AxiosRequestConfig): Promise<WhisperRuntimeStatus> => api.get('/whisper/runtime-status', config),
  installRuntime: (config?: AxiosRequestConfig): Promise<{ started: boolean; message: string }> => api.post('/whisper/install', undefined, config),
  cancelInstall: (): Promise<{ cancelled: boolean; message: string }> => api.post('/whisper/cancel-install'),
  uninstallRuntime: (): Promise<{ success: boolean; message: string }> => api.post('/whisper/uninstall'),
  getModels: (config?: AxiosRequestConfig): Promise<WhisperModel[]> => api.get('/whisper-models', config),
  downloadModel: (model: string, config?: AxiosRequestConfig): Promise<WhisperModelDownload> =>
    api.post('/whisper-models/download', { model }, config),
  cancelDownload: (model: string): Promise<{ success: boolean; message: string }> =>
    api.post(`/whisper-models/${encodeURIComponent(model)}/cancel-download`),
  deleteModel: (model: string): Promise<unknown> => api.delete(`/whisper-models/${model}`),
  getModelSource: (): Promise<{ source: WhisperModelSource; effective: WhisperModelSource }> => api.get('/whisper/model-source'),
  setModelSource: (source: WhisperModelSource): Promise<{ source: WhisperModelSource }> => api.put('/whisper/model-source', { source }),
}

export default api
