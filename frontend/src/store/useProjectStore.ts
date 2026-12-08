import { create } from 'zustand'

export interface Clip {
  id: string
  title?: string
  start_time: string
  end_time: string
  final_score: number
  recommend_reason: string
  generated_title?: string
  outline: string
  content: string[]
  chunk_index?: number
}

export interface Collection {
  id: string
  collection_title: string
  collection_summary: string
  clip_ids: string[]
  collection_type?: string
  created_at?: string
  project_id?: string
  thumbnail_path?: string
}

type ProjectStatus = 'pending' | 'processing' | 'completed' | 'failed' | 'error'

export interface Project {
  id: string
  name: string
  description?: string
  project_type?: string
  status: ProjectStatus
  source_url?: string
  source_file?: string
  settings?: any
  processing_config?: {
    download_status?: string
    download_progress?: number
    download_message?: string
    [key: string]: any
  }
  created_at: string
  updated_at: string
  completed_at?: string
  total_clips?: number
  total_collections?: number
  total_tasks?: number
  video_path?: string
  video_category?: string
  thumbnail?: string
  clips?: Clip[]
  clipsIncomplete?: boolean
  collections?: Collection[]
  current_step?: number
  total_steps?: number
  error_message?: string
  error_code?: string
  upstream_error_type?: string
  unexpected_type?: string
}

interface ProjectStore {
  projects: Project[]
  currentProject: Project | null
  loading: boolean
  error: string | null
  lastEditTimestamp: number
  isDragging: boolean

  setProjects: (projects: Project[]) => void
  setCurrentProject: (project: Project | null) => void
  upsertProject: (project: Project) => void
  addProject: (project: Project) => void
  updateProject: (id: string, updates: Partial<Project>) => void
  deleteProject: (id: string) => void
  setLoading: (loading: boolean) => void
  setError: (error: string | null) => void
  setDragging: (isDragging: boolean) => void
}

export const useProjectStore = create<ProjectStore>((set, get) => ({
  projects: [],
  currentProject: null,
  loading: false,
  error: null,
  lastEditTimestamp: 0,
  isDragging: false,

  setProjects: (projects) => {
    if (get().isDragging) return
    set({ projects: Array.isArray(projects) ? projects : [] })
  },

  setCurrentProject: (project) => set({ currentProject: project }),

  upsertProject: (project) => set((state) => {
    const exists = state.projects.some((p) => p.id === project.id)
    const nextProjects = exists
      ? state.projects.map((p) => (p.id === project.id ? { ...p, ...project } : p))
      : [project, ...state.projects]

    const nextCurrentProject =
      state.currentProject?.id === project.id
        ? { ...state.currentProject, ...project }
        : state.currentProject

    return {
      projects: nextProjects,
      currentProject: nextCurrentProject,
    }
  }),

  addProject: (project) => set((state) => ({
    projects: [project, ...state.projects],
  })),

  updateProject: (id, updates) => set((state) => ({
    projects: state.projects.map((p) => (p.id === id ? { ...p, ...updates } : p)),
    currentProject: state.currentProject?.id === id
      ? { ...state.currentProject, ...updates }
      : state.currentProject,
  })),

  deleteProject: (id) => {
    localStorage.removeItem(`thumbnail_${id}`)
    set((state) => ({
      projects: state.projects.filter((p) => p.id !== id),
      currentProject: state.currentProject?.id === id ? null : state.currentProject,
    }))
  },

  setLoading: (loading) => set({ loading }),

  setError: (error) => set({ error }),

  setDragging: (isDragging) => set({ isDragging }),
}))
