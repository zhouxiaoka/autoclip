import { type CreatorWrappedData, formatTimecode } from './shareApi'

export interface OpticalCardRenderOptions {
  cutIndex: number
  startSec: number
  endSec: number
  durationSec: number
  title: string
  subtitle: string
  frameSource?: HTMLVideoElement | HTMLImageElement | null
  showQr: boolean
  qrDataUrl?: string | null
  qrHint?: string
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.min(r, w / 2, h / 2)
  ctx.beginPath()
  ctx.moveTo(x + radius, y)
  ctx.arcTo(x + w, y, x + w, y + h, radius)
  ctx.arcTo(x + w, y + h, x, y + h, radius)
  ctx.arcTo(x, y + h, x, y, radius)
  ctx.arcTo(x, y, x + w, y, radius)
  ctx.closePath()
}

function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
}

function canvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new Error('Canvas PNG export failed'))
    }, 'image/png')
  })
}

/** Render 2x HD (1080x1620) V4 Quiet-Luxury Optical Share Card locally to PNG Blob. */
export async function renderOpticalShareCardPng(opts: OpticalCardRenderOptions): Promise<Blob> {
  const W = 1080
  const H = 1620
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas 2D context unavailable')

  // Warm porcelain studio backdrop (#F2F0EB)
  ctx.fillStyle = '#F2F0EB'
  ctx.fillRect(0, 0, W, H)

  // Optical porcelain mat card (#FAF9F6)
  const padX = 72
  const padY = 64
  const cardW = W - padX * 2
  const cardH = H - padY * 2
  ctx.save()
  ctx.shadowColor = 'rgba(20, 20, 19, 0.08)'
  ctx.shadowBlur = 44
  ctx.shadowOffsetY = 18
  drawRoundedRect(ctx, padX, padY, cardW, cardH, 44)
  ctx.fillStyle = '#FAF9F6'
  ctx.fill()
  ctx.restore()

  drawRoundedRect(ctx, padX, padY, cardW, cardH, 44)
  ctx.strokeStyle = 'rgba(20, 20, 19, 0.08)'
  ctx.lineWidth = 2
  ctx.stroke()

  // Top micro-timecode bar
  const innerX = padX + 44
  const innerW = cardW - 88
  const topY = padY + 56
  ctx.fillStyle = '#6B6963'
  ctx.font = '500 22px "SF Mono", Menlo, Consolas, monospace'
  ctx.textBaseline = 'middle'
  const cutLabel = `CUT ${String(opts.cutIndex).padStart(2, '0')}  ·  ${formatTimecode(opts.startSec)} — ${formatTimecode(opts.endSec)}`
  ctx.fillText(cutLabel, innerX, topY)

  const durText = formatTimecode(opts.durationSec)
  ctx.textAlign = 'right'
  ctx.fillText(durText, innerX + innerW, topY)
  ctx.textAlign = 'left'

  // 9:16 Video Frame viewport
  const frameX = innerX
  const frameY = padY + 94
  const frameW = innerW
  const frameH = 1140
  ctx.save()
  drawRoundedRect(ctx, frameX, frameY, frameW, frameH, 32)
  ctx.clip()
  ctx.fillStyle = '#181817'
  ctx.fillRect(frameX, frameY, frameW, frameH)

  if (opts.frameSource) {
    const srcW =
      opts.frameSource instanceof HTMLVideoElement
        ? opts.frameSource.videoWidth
        : opts.frameSource.naturalWidth
    const srcH =
      opts.frameSource instanceof HTMLVideoElement
        ? opts.frameSource.videoHeight
        : opts.frameSource.naturalHeight
    if (srcW > 0 && srcH > 0) {
      const scale = Math.max(frameW / srcW, frameH / srcH)
      const dw = srcW * scale
      const dh = srcH * scale
      const dx = frameX + (frameW - dw) / 2
      const dy = frameY + (frameH - dh) / 2
      ctx.drawImage(opts.frameSource, dx, dy, dw, dh)
    }
  }
  ctx.restore()

  drawRoundedRect(ctx, frameX, frameY, frameW, frameH, 32)
  ctx.strokeStyle = 'rgba(20, 20, 19, 0.08)'
  ctx.lineWidth = 2
  ctx.stroke()

  // Bottom editorial footer
  const footerTop = frameY + frameH + 46
  const maxTitleW = opts.showQr ? innerW - 220 : innerW - 180
  ctx.fillStyle = '#141413'
  ctx.font = '600 34px -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif'
  let titleText = (opts.title || 'AutoClip').trim()
  while (titleText.length > 4 && ctx.measureText(titleText).width > maxTitleW) {
    titleText = `${titleText.slice(0, -2)}…`
  }
  ctx.fillText(titleText, innerX, footerTop + 20)

  ctx.fillStyle = '#7A7770'
  ctx.font = '400 24px -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif'
  ctx.fillText(opts.subtitle, innerX, footerTop + 68)

  // Right side: optional 8mm graphite micro-QR + AutoClip serif italic signature
  if (opts.showQr && opts.qrDataUrl) {
    const qrImg = await loadImage(opts.qrDataUrl)
    const qrSize = 96
    const qrX = innerX + innerW - qrSize
    const qrY = footerTop - 6
    if (qrImg) {
      drawRoundedRect(ctx, qrX - 6, qrY - 6, qrSize + 12, qrSize + 12, 14)
      ctx.fillStyle = '#FFFFFF'
      ctx.fill()
      ctx.strokeStyle = 'rgba(20, 20, 19, 0.10)'
      ctx.lineWidth = 1.5
      ctx.stroke()
      ctx.drawImage(qrImg, qrX, qrY, qrSize, qrSize)
    }
    ctx.textAlign = 'right'
    ctx.fillStyle = '#141413'
    ctx.font = 'italic 600 30px Georgia, "Times New Roman", serif'
    ctx.fillText('AutoClip', qrX - 24, footerTop + 44)
    if (opts.qrHint) {
      ctx.fillStyle = '#8C8982'
      ctx.font = '400 18px -apple-system, BlinkMacSystemFont, sans-serif'
      ctx.fillText(opts.qrHint, qrX - 24, footerTop + 76)
    }
    ctx.textAlign = 'left'
  } else {
    ctx.textAlign = 'right'
    ctx.fillStyle = '#141413'
    ctx.font = 'italic 600 36px Georgia, "Times New Roman", serif'
    ctx.fillText('AutoClip', innerX + innerW, footerTop + 56)
    ctx.textAlign = 'left'
  }

  return canvasToPngBlob(canvas)
}

/** Render 2x HD (1080x1440) V4 Creator Wrapped poster locally in Porcelain or Obsidian theme. */
export async function renderCreatorWrappedPng(
  data: CreatorWrappedData,
  theme: 'porcelain' | 'obsidian',
  labels: {
    title: string
    totalClips: string
    fromProjects: string
    savedHours: string
    localZeroUpload: string
    longestStreak: string
    daysUnit: string
    peakHour: string
    watermarkFree: string
    heatmapTitle: string
    activeDays: string
    footerLeft: string
  },
): Promise<Blob> {
  const W = 1080
  const H = 1440
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas 2D context unavailable')

  const dark = theme === 'obsidian'
  const bg = dark ? '#141413' : '#FAF9F6'
  const heroBg = dark ? '#242422' : '#141413'
  const heroText = '#FAF9F6'
  const cardBg = dark ? '#1C1C1A' : '#FFFFFF'
  const softCardBg = dark ? '#20201E' : '#F2F0EB'
  const border = dark ? 'rgba(250, 249, 246, 0.10)' : 'rgba(20, 20, 19, 0.08)'
  const ink = dark ? '#FAF9F6' : '#141413'
  const muted = dark ? '#A19E97' : '#6B6963'

  ctx.fillStyle = bg
  ctx.fillRect(0, 0, W, H)

  const pad = 64
  const contentW = W - pad * 2

  // Header
  ctx.fillStyle = ink
  ctx.font = '700 44px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.title, pad, pad + 44)
  ctx.fillStyle = muted
  ctx.font = '500 24px -apple-system, BlinkMacSystemFont, sans-serif'
  ctx.fillText(`${data.creator_handle}  ·  ${data.milestone_badge}`, pad, pad + 86)

  ctx.textAlign = 'right'
  ctx.fillStyle = ink
  ctx.font = 'italic 600 38px Georgia, "Times New Roman", serif'
  ctx.fillText('AutoClip', W - pad, pad + 52)
  ctx.textAlign = 'left'

  // Top 2-col Bento
  const row1Y = pad + 136
  const gap = 24
  const halfW = (contentW - gap) / 2
  const row1H = 250

  drawRoundedRect(ctx, pad, row1Y, halfW, row1H, 32)
  ctx.fillStyle = heroBg
  ctx.fill()
  ctx.fillStyle = 'rgba(250,249,246,0.72)'
  ctx.font = '500 24px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.totalClips, pad + 36, row1Y + 54)
  ctx.fillStyle = heroText
  ctx.font = '700 84px -apple-system, BlinkMacSystemFont, sans-serif'
  ctx.fillText(String(data.total_clips), pad + 36, row1Y + 154)
  ctx.fillStyle = 'rgba(250,249,246,0.62)'
  ctx.font = '400 22px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.fromProjects, pad + 36, row1Y + 210)

  drawRoundedRect(ctx, pad + halfW + gap, row1Y, halfW, row1H, 32)
  ctx.fillStyle = softCardBg
  ctx.fill()
  ctx.strokeStyle = border
  ctx.lineWidth = 2
  ctx.stroke()
  ctx.fillStyle = muted
  ctx.font = '500 24px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.savedHours, pad + halfW + gap + 36, row1Y + 54)
  ctx.fillStyle = ink
  ctx.font = '700 84px -apple-system, BlinkMacSystemFont, sans-serif'
  ctx.fillText(`${data.saved_hours}h`, pad + halfW + gap + 36, row1Y + 154)
  ctx.fillStyle = muted
  ctx.font = '400 22px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.localZeroUpload, pad + halfW + gap + 36, row1Y + 210)

  // Middle 3-col Bento
  const row2Y = row1Y + row1H + gap
  const thirdW = (contentW - gap * 2) / 3
  const row2H = 190
  const metrics = [
    { label: labels.longestStreak, value: `${data.longest_streak_days} ${labels.daysUnit}` },
    { label: labels.peakHour, value: data.peak_hour },
    { label: labels.watermarkFree, value: `${data.local_watermark_free_pct}%` },
  ]
  metrics.forEach((m, idx) => {
    const x = pad + idx * (thirdW + gap)
    drawRoundedRect(ctx, x, row2Y, thirdW, row2H, 28)
    ctx.fillStyle = cardBg
    ctx.fill()
    ctx.strokeStyle = border
    ctx.lineWidth = 2
    ctx.stroke()
    ctx.fillStyle = muted
    ctx.font = '500 22px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
    ctx.fillText(m.label, x + 30, row2Y + 52)
    ctx.fillStyle = ink
    ctx.font = '700 50px -apple-system, BlinkMacSystemFont, sans-serif'
    ctx.fillText(m.value, x + 30, row2Y + 130)
  })

  // Style DNA strip
  const row3Y = row2Y + row2H + gap
  const row3H = 156
  drawRoundedRect(ctx, pad, row3Y, contentW, row3H, 28)
  ctx.fillStyle = cardBg
  ctx.fill()
  ctx.strokeStyle = border
  ctx.stroke()
  ctx.fillStyle = muted
  ctx.font = '500 22px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(data.dominant_style_title, pad + 32, row3Y + 54)
  ctx.fillStyle = ink
  ctx.font = '600 32px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(data.dominant_style_subtitle || 'AutoClip Studio', pad + 32, row3Y + 110)

  // 90-day Monochrome Graphite Heatmap
  const row4Y = row3Y + row3H + gap
  const row4H = 380
  drawRoundedRect(ctx, pad, row4Y, contentW, row4H, 28)
  ctx.fillStyle = cardBg
  ctx.fill()
  ctx.strokeStyle = border
  ctx.stroke()

  ctx.fillStyle = muted
  ctx.font = '500 24px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.heatmapTitle, pad + 32, row4Y + 52)
  ctx.textAlign = 'right'
  ctx.fillText(labels.activeDays, W - pad - 32, row4Y + 52)
  ctx.textAlign = 'left'

  const lightPalette = ['#EAE8E3', '#CBC8C0', '#96938B', '#52504B', '#141413']
  const darkPalette = ['#262624', '#464541', '#7A7871', '#B5B2AA', '#FAF9F6']
  const palette = dark ? darkPalette : lightPalette
  const cols = 18
  const rows = 5
  const cellGap = 10
  const gridW = contentW - 64
  const cellSize = Math.floor((gridW - (cols - 1) * cellGap) / cols)
  const gridStartX = pad + 32
  const gridStartY = row4Y + 86

  const days = data.heatmap_90d.slice(-90)
  for (let i = 0; i < cols * rows; i += 1) {
    const col = Math.floor(i / rows)
    const row = i % rows
    const cell = days[i]
    const lvl = cell ? Math.max(0, Math.min(4, cell.level)) : 0
    const cx = gridStartX + col * (cellSize + cellGap)
    const cy = gridStartY + row * (cellSize + cellGap)
    drawRoundedRect(ctx, cx, cy, cellSize, cellSize, 8)
    ctx.fillStyle = palette[lvl]
    ctx.fill()
  }

  // Footer
  const footerY = H - pad - 12
  ctx.fillStyle = muted
  ctx.font = '500 22px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
  ctx.fillText(labels.footerLeft, pad, footerY)
  ctx.textAlign = 'right'
  const linkLabel = (data.share_short_url || 'autoclip.tv/wrapped').replace(/^https?:\/\//, '')
  ctx.fillText(linkLabel, W - pad, footerY)
  ctx.textAlign = 'left'

  return canvasToPngBlob(canvas)
}

export function downloadPngBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function copyPngBlobToClipboard(blob: Blob): Promise<boolean> {
  if (typeof navigator === 'undefined' || !navigator.clipboard?.write || typeof ClipboardItem === 'undefined') {
    return false
  }
  try {
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })])
    return true
  } catch {
    return false
  }
}
