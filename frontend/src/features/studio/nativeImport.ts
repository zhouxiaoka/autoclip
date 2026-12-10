export type NativeImportCandidate = {
  selection_id: string
  name: string
  size: number
  extension: string
  subtitle_name?: string | null
}

export type NativeDropEvent = {
  type: 'enter' | 'over' | 'drop' | 'leave'
  paths?: string[]
  x?: number
  y?: number
}

export type NativeSubtitleSelection = {
  selection_id: string
  name: string
}

export function nativeDesktopAvailable(): boolean {
  return typeof window !== 'undefined' && Boolean(
    (window as any).__TAURI__ || (window as any).__TAURI_INTERNALS__,
  )
}

export async function pickNativeImportFiles(): Promise<NativeImportCandidate[]> {
  if (!nativeDesktopAvailable()) return []
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<NativeImportCandidate[]>('pick_native_import_files')
}

export async function registerNativeDropPaths(paths: string[]): Promise<NativeImportCandidate[]> {
  if (!nativeDesktopAvailable() || !paths.length) return []
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<NativeImportCandidate[]>('register_native_drop_paths', { paths })
}

export async function registerNativeSubtitlePath(path: string): Promise<NativeSubtitleSelection> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<NativeSubtitleSelection>('register_native_subtitle_path', { path })
}

export async function readNativeSubtitle(selectionId: string): Promise<Uint8Array> {
  const { invoke } = await import('@tauri-apps/api/core')
  const value = await invoke<ArrayBuffer | number[]>('read_native_subtitle', { selectionId })
  return value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value)
}

export async function linkNativeImportItem(queueItemId: string, selectionId: string): Promise<unknown> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke('link_native_import_item', {
    queueItemId,
    selectionId,
  })
}
export async function discardNativeImportSelections(selectionIds: string[]): Promise<void> {
  if (!nativeDesktopAvailable() || !selectionIds.length) return
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('discard_native_import_selections', { selectionIds })
}

export async function listenNativeFileDrop(handler: (event: NativeDropEvent) => void): Promise<() => void> {
  if (!nativeDesktopAvailable()) return () => {}
  const { getCurrentWebview } = await import('@tauri-apps/api/webview')
  const ratio = Math.max(1, window.devicePixelRatio || 1)
  return getCurrentWebview().onDragDropEvent(event => {
    const payload = event.payload
    if (payload.type === 'enter') {
      handler({ type: 'enter', paths: payload.paths, x: payload.position.x / ratio, y: payload.position.y / ratio })
    } else if (payload.type === 'over') {
      handler({ type: 'over', x: payload.position.x / ratio, y: payload.position.y / ratio })
    } else if (payload.type === 'drop') {
      handler({ type: 'drop', paths: payload.paths, x: payload.position.x / ratio, y: payload.position.y / ratio })
    } else {
      handler({ type: 'leave' })
    }
  })
}
