import type { CSSProperties } from 'react'

export type CaptionFontPreset = 'default' | 'sans' | 'serif' | 'rounded'
export type CaptionSizePreset = 'small' | 'medium' | 'large'
export type CaptionColorPreset = 'classic_white' | 'cinema_yellow' | 'high_contrast' | 'warm_gold'
export type CaptionPositionPreset = 'upper' | 'bottom' | 'lower'

export interface CaptionAppearance {
  font_preset?: CaptionFontPreset
  size_preset?: CaptionSizePreset
  color_preset?: CaptionColorPreset
  position_preset?: CaptionPositionPreset
}

export const DEFAULT_CAPTION_APPEARANCE: Required<CaptionAppearance> = {
  font_preset: 'default',
  size_preset: 'medium',
  color_preset: 'classic_white',
  position_preset: 'bottom',
}

export function normalizeCaptionAppearance(app?: CaptionAppearance | null): Required<CaptionAppearance> {
  return {
    font_preset: app?.font_preset ?? 'default',
    size_preset: app?.size_preset ?? 'medium',
    color_preset: app?.color_preset ?? 'classic_white',
    position_preset: app?.position_preset ?? 'bottom',
  }
}

export function isDefaultCaptionAppearance(app?: CaptionAppearance | null): boolean {
  const n = normalizeCaptionAppearance(app)
  return (
    n.font_preset === 'default' &&
    n.size_preset === 'medium' &&
    n.color_preset === 'classic_white' &&
    n.position_preset === 'bottom'
  )
}

export function captionAppearanceEqual(a?: CaptionAppearance | null, b?: CaptionAppearance | null): boolean {
  const na = normalizeCaptionAppearance(a)
  const nb = normalizeCaptionAppearance(b)
  return (
    na.font_preset === nb.font_preset &&
    na.size_preset === nb.size_preset &&
    na.color_preset === nb.color_preset &&
    na.position_preset === nb.position_preset
  )
}

export const CAPTION_FONT_OPTIONS: { value: CaptionFontPreset; labelKey: string }[] = [
  { value: 'default', labelKey: 'studio.caption_appearance.font_default' },
  { value: 'sans', labelKey: 'studio.caption_appearance.font_sans' },
  { value: 'serif', labelKey: 'studio.caption_appearance.font_serif' },
  { value: 'rounded', labelKey: 'studio.caption_appearance.font_rounded' },
]

export const CAPTION_SIZE_OPTIONS: { value: CaptionSizePreset; labelKey: string }[] = [
  { value: 'small', labelKey: 'studio.caption_appearance.size_small' },
  { value: 'medium', labelKey: 'studio.caption_appearance.size_medium' },
  { value: 'large', labelKey: 'studio.caption_appearance.size_large' },
]

export const CAPTION_COLOR_OPTIONS: { value: CaptionColorPreset; labelKey: string; swatch: string; ring?: string }[] = [
  { value: 'classic_white', labelKey: 'studio.caption_appearance.color_classic_white', swatch: '#FFFFFF' },
  { value: 'cinema_yellow', labelKey: 'studio.caption_appearance.color_cinema_yellow', swatch: '#FFE04C' },
  { value: 'high_contrast', labelKey: 'studio.caption_appearance.color_high_contrast', swatch: '#141519', ring: '#FFFFFF' },
  { value: 'warm_gold', labelKey: 'studio.caption_appearance.color_warm_gold', swatch: '#FFD266' },
]

export const CAPTION_POSITION_OPTIONS: { value: CaptionPositionPreset; labelKey: string }[] = [
  { value: 'upper', labelKey: 'studio.caption_appearance.position_upper' },
  { value: 'bottom', labelKey: 'studio.caption_appearance.position_bottom' },
  { value: 'lower', labelKey: 'studio.caption_appearance.position_lower' },
]

const FONT_FAMILY_MAP: Record<CaptionFontPreset, string | undefined> = {
  default: undefined,
  sans: '"Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
  serif: '"Noto Serif SC", "Noto Serif CJK SC", "Songti SC", Georgia, serif',
  rounded: '"PingFang SC", "Hiragino Maru Gothic ProN", "Arial Rounded MT Bold", "Microsoft YaHei", sans-serif',
}

const SIZE_CLAMP_MAP: Record<CaptionSizePreset, string | undefined> = {
  small: 'clamp(10.3px, 3.96cqw, 18.9px)',
  medium: undefined,
  large: 'clamp(13.9px, 5.34cqw, 25.5px)',
}

const POSITION_BOTTOM_MAP: Record<CaptionPositionPreset, string> = {
  upper: '24%',
  bottom: '12%',
  lower: '6%',
}

/** Inline preview style for EditorStage.tsx matching ASS & HTML template presets. */
export function captionAppearancePreviewStyle(app?: CaptionAppearance | null): CSSProperties {
  const n = normalizeCaptionAppearance(app)
  const style: CSSProperties = {
    bottom: POSITION_BOTTOM_MAP[n.position_preset],
  }
  const ff = FONT_FAMILY_MAP[n.font_preset]
  if (ff) style.fontFamily = ff
  const fontSize = SIZE_CLAMP_MAP[n.size_preset]
  if (fontSize) style.fontSize = fontSize
  if (n.color_preset === 'cinema_yellow') {
    style.color = '#FFE04C'
  } else if (n.color_preset === 'warm_gold') {
    style.color = '#FFD266'
  } else if (n.color_preset === 'high_contrast') {
    style.color = '#FFFFFF'
    style.background = 'rgba(12, 13, 16, 0.84)'
    style.padding = '4px 10px'
    style.borderRadius = '8px'
  }
  return style
}
