export type NativeImportCandidate = {
  selection_id: string
  name: string
  size: number
  extension: string
  subtitle_name?: string | null
}

export type NativeDropEvent = {
  type: 'enter' | 'over' | 'inspect_start' | 'drop' | 'leave'
  inspection_id?: string
  candidates?: NativeImportCandidate[]
  subtitles?: NativeSubtitleSelection[]
  error?: string
}

export type NativeSubtitleSelection = {
  selection_id: string
  name: string
}

export type NativeDropInspection = {
  video: File | null
  subtitleGeneration: number
}

export function nativeDropInspectionStillCurrent(
  inspection: NativeDropInspection | undefined,
  currentVideo: File | null,
  currentGeneration: number,
): boolean {
  return Boolean(
    inspection
    && inspection.video === currentVideo
    && inspection.subtitleGeneration === currentGeneration,
  )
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

export async function readNativeSubtitle(selectionId: string): Promise<Uint8Array> {
  const { invoke } = await import('@tauri-apps/api/core')
  const value = await invoke<ArrayBuffer | number[]>('read_native_subtitle', { selectionId })
  return value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value)
}

export async function linkNativeImportItem(
  queueItemId: string,
  selectionId: string,
  options: { deferReady?: boolean } = {},
): Promise<unknown> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke('link_native_import_item', {
    queueItemId,
    selectionId,
    deferReady: options.deferReady === true,
  })
}
export async function discardNativeImportSelections(selectionIds: string[]): Promise<void> {
  if (!nativeDesktopAvailable() || !selectionIds.length) return
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('discard_native_import_selections', { selectionIds })
}

export async function listenNativeFileDrop(handler: (event: NativeDropEvent) => void): Promise<() => void> {
  if (!nativeDesktopAvailable()) return () => {}
  const { listen } = await import('@tauri-apps/api/event')
  return listen<NativeDropEvent>('native-import-drop', event => handler(event.payload))
}
