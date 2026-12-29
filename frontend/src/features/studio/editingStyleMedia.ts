import editorialPoster from '../../assets/editing-style/editorial.poster.webp'
import streetPoster from '../../assets/editing-style/street.poster.webp'
import newsPoster from '../../assets/editing-style/news.poster.webp'
import cinemaPoster from '../../assets/editing-style/cinema.poster.webp'
import classicPoster from '../../assets/editing-style/classic.poster.webp'
import editorialLandscapePoster from '../../assets/editing-style/editorial_landscape.poster.webp'
import classicLandscapePoster from '../../assets/editing-style/classic_landscape.poster.webp'
import postmarkedPoster from '../../assets/editing-style/showcase/postmarked.poster.webp'
import sumiPoster from '../../assets/editing-style/showcase/sumi.poster.webp'
import magazineIssuePoster from '../../assets/editing-style/showcase/magazine_issue.poster.webp'
import editorialSerifPoster from '../../assets/editing-style/showcase/editorial_serif.poster.webp'
import afterHoursPoster from '../../assets/editing-style/showcase/after_hours.poster.webp'
import driftPoster from '../../assets/editing-style/showcase/drift.poster.webp'
import depthZenPoster from '../../assets/editing-style/showcase/depth_zen.poster.webp'
import cobaltGatePoster from '../../assets/editing-style/showcase/cobalt_gate.poster.webp'
import sunChaserPoster from '../../assets/editing-style/showcase/sun_chaser.poster.webp'
import seaLevelPoster from '../../assets/editing-style/showcase/sea_level.poster.webp'
import depthNeonGlowPoster from '../../assets/editing-style/showcase/depth_neon_glow.poster.webp'
import soundClashPoster from '../../assets/editing-style/showcase/sound_clash.poster.webp'
import cityBlocksPoster from '../../assets/editing-style/showcase/city_blocks.poster.webp'
import silverFramePoster from '../../assets/editing-style/showcase/silver_frame.poster.webp'
import highlightNotePoster from '../../assets/editing-style/showcase/highlight_note.poster.webp'
import bilingualFocusPoster from '../../assets/editing-style/showcase/bilingual_focus.poster.webp'
import pixelRelayPoster from '../../assets/editing-style/showcase/pixel_relay.poster.webp'
import vinylRoomPoster from '../../assets/editing-style/showcase/vinyl_room.poster.webp'
import cutAndPastePoster from '../../assets/editing-style/showcase/cut_and_paste.poster.webp'
import depthBillboardPoster from '../../assets/editing-style/showcase/depth_billboard.poster.webp'
import blueprintDemoPoster from '../../assets/editing-style/showcase/blueprint_demo.poster.webp'
import buttercreamPoster from '../../assets/editing-style/showcase/buttercream.poster.webp'
import popPanelPoster from '../../assets/editing-style/showcase/pop_panel.poster.webp'
import kineticSlamProPoster from '../../assets/editing-style/showcase/kinetic_slam_pro.poster.webp'
import type { BuiltinTemplateChoice, EditingStyle } from './editingStyle'
import { resolveTemplateAssetUrl, type TemplateCatalogItem } from './templateCatalogClient'

export const STYLE_POSTERS: Record<BuiltinTemplateChoice, string> = {
  editorial: editorialPoster,
  street: streetPoster,
  news: newsPoster,
  cinema: cinemaPoster,
  classic: classicPoster,
}

/** Dedicated 16:9 widescreen covers for built-in landscape & dual-aspect templates (zero portrait crop / sea-otter fallback). */
export const LANDSCAPE_STYLE_POSTERS: Record<string, string> = {
  editorial_landscape: editorialLandscapePoster,
  classic: classicLandscapePoster,
}

/** 24 curated real template posters spanning all 15 catalog collections for 0ms local load & offline fallback. */
export const SHOWCASE_POSTERS: Record<string, string> = {
  postmarked: postmarkedPoster,
  sumi: sumiPoster,
  magazine_issue: magazineIssuePoster,
  editorial_serif: editorialSerifPoster,
  after_hours: afterHoursPoster,
  drift: driftPoster,
  depth_zen: depthZenPoster,
  cobalt_gate: cobaltGatePoster,
  sun_chaser: sunChaserPoster,
  sea_level: seaLevelPoster,
  depth_neon_glow: depthNeonGlowPoster,
  sound_clash: soundClashPoster,
  city_blocks: cityBlocksPoster,
  silver_frame: silverFramePoster,
  highlight_note: highlightNotePoster,
  bilingual_focus: bilingualFocusPoster,
  pixel_relay: pixelRelayPoster,
  vinyl_room: vinylRoomPoster,
  cut_and_paste: cutAndPastePoster,
  depth_billboard: depthBillboardPoster,
  blueprint_demo: blueprintDemoPoster,
  buttercream: buttercreamPoster,
  pop_panel: popPanelPoster,
  kinetic_slam_pro: kineticSlamProPoster,
}

/** Cross-collection interleaved order so sequential picks vary palette, framing, and mood. */
export const SHOWCASE_POSTER_POOL: readonly string[] = [
  postmarkedPoster,
  cobaltGatePoster,
  sunChaserPoster,
  vinylRoomPoster,
  editorialSerifPoster,
  cityBlocksPoster,
  popPanelPoster,
  silverFramePoster,
  seaLevelPoster,
  soundClashPoster,
  blueprintDemoPoster,
  buttercreamPoster,
  sumiPoster,
  pixelRelayPoster,
  afterHoursPoster,
  cutAndPastePoster,
  highlightNotePoster,
  kineticSlamProPoster,
  driftPoster,
  depthBillboardPoster,
  magazineIssuePoster,
  bilingualFocusPoster,
  depthNeonGlowPoster,
  depthZenPoster,
]

type PreviewUrls = { webm: string; mp4: string }

const loaders: Record<string, () => Promise<PreviewUrls>> = {
  editorial: async () => ({
    webm: (await import('../../assets/editing-style/editorial.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/editorial.preview.mp4?url')).default,
  }),
  editorial_landscape: async () => ({
    webm: (await import('../../assets/editing-style/editorial_landscape.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/editorial_landscape.preview.mp4?url')).default,
  }),
  street: async () => ({
    webm: (await import('../../assets/editing-style/street.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/street.preview.mp4?url')).default,
  }),
  news: async () => ({
    webm: (await import('../../assets/editing-style/news.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/news.preview.mp4?url')).default,
  }),
  cinema: async () => ({
    webm: (await import('../../assets/editing-style/cinema.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/cinema.preview.mp4?url')).default,
  }),
  classic: async () => ({
    webm: (await import('../../assets/editing-style/classic.preview.webm?url')).default,
    mp4: (await import('../../assets/editing-style/classic.preview.mp4?url')).default,
  }),
}

const cache = new Map<string, Promise<PreviewUrls>>()

function stablePosterIndex(seed: string, length: number): number {
  let hash = 0x811c9dc5
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i)
    hash = Math.imul(hash, 0x01000193)
  }
  return (hash >>> 0) % length
}

/** Deterministic local fallback poster: exact match in landscape/showcase/built-ins, else hashed into the 24-poster showcase pool. */
export function fallbackPosterForTemplate(
  id: EditingStyle,
  item?: TemplateCatalogItem,
  aspect?: 'portrait' | 'landscape',
): string {
  if (id === 'editorial_landscape') {
    return editorialLandscapePoster
  }
  if (aspect === 'landscape' && Object.prototype.hasOwnProperty.call(LANDSCAPE_STYLE_POSTERS, id)) {
    return LANDSCAPE_STYLE_POSTERS[id]
  }
  if (Object.prototype.hasOwnProperty.call(SHOWCASE_POSTERS, id)) {
    return SHOWCASE_POSTERS[id]
  }
  if (Object.prototype.hasOwnProperty.call(STYLE_POSTERS, id)) {
    return STYLE_POSTERS[id as BuiltinTemplateChoice]
  }
  const seed = String(id || item?.id || item?.category || 'classic')
  return SHOWCASE_POSTER_POOL[stablePosterIndex(seed, SHOWCASE_POSTER_POOL.length)]
}

export function posterForTemplate(
  id: EditingStyle,
  item?: TemplateCatalogItem,
  aspect?: 'portrait' | 'landscape',
): string {
  if (id === 'editorial_landscape') {
    return editorialLandscapePoster
  }
  if (aspect === 'landscape' && Object.prototype.hasOwnProperty.call(LANDSCAPE_STYLE_POSTERS, id)) {
    return LANDSCAPE_STYLE_POSTERS[id]
  }
  // Curated 24 showcase templates always use their bundled real cover for 0ms instant paint.
  if (Object.prototype.hasOwnProperty.call(SHOWCASE_POSTERS, id)) {
    return SHOWCASE_POSTERS[id]
  }
  const remoteOrLocal = resolveTemplateAssetUrl(item?.poster_url)
  if (remoteOrLocal) return remoteOrLocal
  return fallbackPosterForTemplate(id, item, aspect)
}

/** Gracefully swap a failed remote poster <img> to its deterministic local fallback (at most once). */
export function applyPosterFallback(
  img: HTMLImageElement,
  id: EditingStyle,
  item?: TemplateCatalogItem,
  fallbackOverride?: string,
): void {
  if (img.dataset.posterFallbackApplied === '1') return
  const fallback = fallbackOverride || fallbackPosterForTemplate(id, item)
  img.dataset.posterFallbackApplied = '1'
  if (fallback && img.getAttribute('src') !== fallback) {
    img.src = fallback
  }
}

/** Fetch one style's silent preview. Built-in bundled assets always win for 0ms offline-safe playback. */
export function loadStylePreview(id: EditingStyle, item?: TemplateCatalogItem): Promise<PreviewUrls> {
  const loader = Object.prototype.hasOwnProperty.call(loaders, id) ? loaders[id as BuiltinTemplateChoice] : undefined
  if (loader) {
    let pending = cache.get(id)
    if (!pending) {
      pending = loader().catch(() => ({ webm: '', mp4: '' }))
      cache.set(id, pending)
    }
    return pending
  }
  const dynamicMp4 = resolveTemplateAssetUrl(item?.preview_mp4_url) || ''
  const dynamicWebm = resolveTemplateAssetUrl(item?.preview_webm_url) || ''
  if (dynamicMp4 || dynamicWebm) {
    return Promise.resolve({
      webm: dynamicWebm,
      mp4: dynamicMp4,
    })
  }
  return Promise.resolve({ webm: '', mp4: '' })
}
