import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { t } from '../../i18n'
import { useFlag } from '../../analytics/flags'
import { trackTemplatePreviewFailed, trackTemplatePreviewPlayed } from '../../analytics/studio'
import { loadStylePreview, posterForTemplate } from './editingStyleMedia'
import { PREVIEW_SECONDS, type EditingStyle, type HtmlTemplateChoice } from './editingStyle'
import {
  assignPreview,
  classifyPreviewError,
  fallbackPreviewUrl,
  itemCategory,
  previewUrl,
  tryFallbackPreview,
  useMedia,
} from './editingStyleCatalogUtils'
import EditingStyleGalleryModal from './EditingStyleGalleryModal'
import EditingStyleRemoteCard from './EditingStyleRemoteCard'
import EditingStyleToolbar from './EditingStyleToolbar'
import EditingStyleVarsBar from './EditingStyleVarsBar'
import TemplateCloneModal from './TemplateCloneModal'
import { useEditingStyleCatalog } from './useEditingStyleCatalog'
import { useEditingStyleRecommendation } from './useEditingStyleRecommendation'

type Trigger = 'hover' | 'focus' | 'keyboard' | 'button' | 'select'

export default function EditingStylePicker({
  value, disabled, onChange, sourceKey, url, file, hideLegend = false, aspect,
}: {
  value: string | undefined
  disabled?: boolean
  onChange: (next: HtmlTemplateChoice) => void
  sourceKey: string | null
  url?: string
  file?: File | null
  hideLegend?: boolean
  aspect?: 'portrait' | 'landscape'
}) {
  const clonerEnabled = useFlag('studio_template_cloner_v1') === true
  const [hover, setHover] = useState<EditingStyle | null>(null)
  const [focus, setFocus] = useState<EditingStyle | null>(null)
  const [pinned, setPinned] = useState<EditingStyle | null>(null)
  const [viewTick, setViewTick] = useState(0)
  const reducedMotion = useMedia('(prefers-reduced-motion: reduce)')
  const reducedTransparency = useMedia('(prefers-reduced-transparency: reduce)')
  const videos = useRef<Partial<Record<EditingStyle, HTMLVideoElement | null>>>({})
  const visible = useRef<Partial<Record<EditingStyle, boolean>>>({})
  const bars = useRef<Partial<Record<EditingStyle, HTMLElement | null>>>({})
  const cards = useRef<Partial<Record<EditingStyle, HTMLDivElement | null>>>({})
  const started = useRef(new Set<string>())
  const reportedPlay = useRef(new Set<string>())
  const reportedFail = useRef(new Set<string>())
  const measuredSlide = useRef(false)
  const lastIndex = useRef<number | null>(null)

  const rec = useEditingStyleRecommendation({
    value, disabled, onChange, sourceKey, url, file, aspect, onResetPinned: () => setPinned(null),
  })
  const { manual, recommendation, selected, hidden, intelMac, degraded, setDegraded, lastInput, choose, restore } = rec
  const catalog = useEditingStyleCatalog({ disabled, sourceKey, selected, onChoose: choose, aspect })
  const { installedIds, itemById, visibleAll, categories, activeCategory, setActiveCategory, locale, remote } = catalog
  const index = installedIds.indexOf(selected)

  useEffect(() => {
    if (lastIndex.current === null) { lastIndex.current = index; return }
    if (lastIndex.current === index || measuredSlide.current || reducedMotion || degraded) return
    lastIndex.current = index
    measuredSlide.current = true
    let last = performance.now()
    let slow = 0
    const startedAt = last
    let raf = 0
    const tick = (now: number) => {
      if (now - last > 50) slow += 1
      last = now
      if (now - startedAt < 180) raf = requestAnimationFrame(tick)
      else if (slow >= 2) setDegraded(true)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [index, reducedMotion, degraded, setDegraded])

  const onScreen = (id: EditingStyle | null): id is EditingStyle => id !== null && visible.current[id] !== false
  const playing: EditingStyle[] = []
  if (!disabled && !hidden) {
    if (reducedMotion) {
      if (onScreen(pinned)) playing.push(pinned)
    } else {
      if (onScreen(hover) && hover !== selected) playing.push(hover)
      if (onScreen(focus) && focus !== selected && focus !== hover) playing.push(focus)
      if (onScreen(selected)) playing.push(selected)
    }
  }
  const installedKey = installedIds.join(',')
  const screenKey = installedIds.map(id => visible.current[id] === false ? '0' : '1').join('')
  const playKey = `${playing.slice(0, 2).join(',')}|${screenKey}|${viewTick}|${installedKey}`

  useEffect(() => {
    if (!sourceKey || typeof IntersectionObserver !== 'function') return
    const observer = new IntersectionObserver(entries => {
      let changed = false
      for (const entry of entries) {
        const id = entry.target.getAttribute('data-style') as EditingStyle | null
        if (!id) continue
        const next = entry.isIntersecting
        if (visible.current[id] !== next) {
          visible.current[id] = next
          changed = true
        }
      }
      if (changed) setViewTick(val => val + 1)
    }, { threshold: 0.01 })
    for (const id of installedIds) {
      const node = cards.current[id]
      if (node) observer.observe(node)
    }
    return () => observer.disconnect()
  }, [sourceKey, installedKey])

  useEffect(() => {
    if (!sourceKey || reducedMotion) return
    const recommended = recommendation?.template ?? selected
    const order = [recommended, ...installedIds.filter(id => id !== recommended && visible.current[id] !== false)]
    let cancel = false
    let cursor = 0
    const ric = window.requestIdleCallback || ((cb: IdleRequestCallback) => window.setTimeout(() => cb({ didTimeout: false, timeRemaining: () => 50 } as IdleDeadline), 80))
    const prime = async (id: EditingStyle) => {
      const urls = await loadStylePreview(id, itemById.get(id)).catch(() => ({ webm: '', mp4: '' }))
      if (cancel) return
      const node = videos.current[id]
      if (!node) return
      const src = previewUrl(node, urls)
      if (!src) return
      assignPreview(node, src, fallbackPreviewUrl(src, urls))
      if (node.dataset.primed === '1' || node.dataset.show === '1') return
      try {
        node.muted = true
        await node.play()
        if (cancel || node.dataset.show === '1') return
        node.pause()
        node.dataset.primed = '1'
      } catch {
        /* autoplay can be blocked; the file is still buffered for the hover */
      }
    }
    const step = () => {
      if (cancel || cursor >= order.length) return
      const id = order[cursor]
      cursor += 1
      prime(id).finally(() => { if (!cancel) ric(step) })
    }
    const handle = ric(step)
    return () => {
      cancel = true
      if (typeof handle !== 'number') return
      if (window.cancelIdleCallback) window.cancelIdleCallback(handle)
      else window.clearTimeout(handle)
    }
  }, [sourceKey, reducedMotion, selected, recommendation?.template, viewTick, installedKey])

  useEffect(() => {
    const want = new Set(playKey.split('|')[0].split(',').filter(Boolean) as EditingStyle[])
    let cancel = false
    for (const id of installedIds) {
      const node = videos.current[id]
      if (!node) continue
      if (!want.has(id)) {
        node.dataset.show = '0'
        node.pause()
        continue
      }
      const trigger: Trigger = pinned === id && reducedMotion ? 'button' : hover === id ? 'hover' : focus === id && id !== selected ? 'focus' : lastInput.current === 'keyboard' && id === selected ? 'keyboard' : 'select'
      const mark = `${id}:${trigger}`
      node.dataset.show = '1'
      void loadStylePreview(id, itemById.get(id)).then(urls => {
        if (cancel || !want.has(id)) return
        const src = previewUrl(node, urls)
        if (!src) {
          node.dataset.show = '0'
          return
        }
        assignPreview(node, src, fallbackPreviewUrl(src, urls))
        if (!started.current.has(id)) {
          started.current.add(id)
          if (node.dataset.primed !== '1' && node.readyState >= 2 && node.currentTime > 0.04) {
            try { node.currentTime = 0 } catch { /* the poster stays until a frame exists */ }
          }
        }
        const begun = performance.now()
        const played = node.play()
        if (!played) return
        played.then(() => {
          if (reportedPlay.current.has(mark)) return
          reportedPlay.current.add(mark)
          trackTemplatePreviewPlayed({
            template: id,
            trigger,
            first_frame_ms: Math.max(0, Math.round(performance.now() - begun)),
            is_recommended: id === recommendation?.template,
          })
        }).catch((err: unknown) => {
          node.classList.remove('is-playing')
          const errName = err instanceof Error ? err.name : (err && typeof err === 'object' && 'name' in err ? String((err as { name?: unknown }).name || '') : '')
          // Hover-out / selection change / unmount aborts and browser autoplay blocks are expected, not decode failures (AUTOCLIP-FRONTEND-E).
          if (cancel || !want.has(id) || errName === 'AbortError' || errName === 'NotAllowedError') return
          if (tryFallbackPreview(node)) {
            void node.play()?.catch(() => {})
            return
          }
          const errorKind = classifyPreviewError(node.error?.code)
          if (!errorKind || reportedFail.current.has(id)) return
          reportedFail.current.add(id)
          trackTemplatePreviewFailed({ template: id, error_kind: errorKind })
        })
      }).catch(() => {
        if (reportedFail.current.has(id)) return
        reportedFail.current.add(id)
        trackTemplatePreviewFailed({ template: id, error_kind: 'unknown' })
      })
    }
    return () => { cancel = true }
  }, [playKey, hover, focus, pinned, reducedMotion, selected, recommendation?.template])

  const onCardKey = (id: EditingStyle, event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      choose(id, 'keyboard')
      return
    }
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
    event.preventDefault()
    const delta = event.key === 'ArrowRight' ? 1 : -1
    const next = installedIds[(installedIds.indexOf(id) + delta + installedIds.length) % installedIds.length]
    choose(next, 'keyboard')
    cards.current[next]?.focus()
  }

  const chooseFromGallery = (id: EditingStyle) => {
    choose(id, 'mouse')
    catalog.setGalleryOpen(false)
    if (activeCategory !== 'all') {
      const item = itemById.get(id)
      if (item && itemCategory(item) !== activeCategory) setActiveCategory('all')
    }
    window.setTimeout(() => {
      cards.current[id]?.scrollIntoView?.({ behavior: 'smooth', inline: 'nearest', block: 'nearest' })
    }, 60)
  }

  const loading = Boolean(sourceKey) && !recommendation
  const overridden = manual !== null && recommendation !== null && manual !== recommendation.template
  const flat = degraded || reducedTransparency
  return <fieldset className={`studio-template-picker studio-style-picker${disabled ? ' is-disabled' : ''}${flat ? ' is-degraded' : ''}${reducedMotion ? ' is-still' : ''}`} disabled={disabled}>
    <legend className={hideLegend ? 'studio-sr' : undefined}>{t('editing_style.title')}</legend>
    <EditingStyleToolbar
      sourceKey={sourceKey}
      disabled={disabled}
      clonerEnabled={clonerEnabled}
      cloneSeen={catalog.cloneSeen}
      totalCount={catalog.totalCount}
      syncing={catalog.syncing}
      importing={catalog.importing}
      remoteCount={remote.length}
      categories={categories}
      activeCategory={activeCategory}
      onSelectCategory={cat => {
        setActiveCategory(cat)
        if (catalog.rowRef.current) catalog.rowRef.current.scrollLeft = 0
      }}
      onOpenClone={catalog.openCloneModal}
      onImportPack={file => void catalog.onImportPack(file)}
      onOpenGallery={() => catalog.setGalleryOpen(true)}
      onSyncCatalog={catalog.onSyncCatalog}
    />
    <div className="studio-style-carousel">
      {catalog.canPrev ? (
        <button type="button" className="studio-style-nav studio-style-nav--prev" aria-label={t('editing_style.scroll_prev')} onClick={() => catalog.scrollRow(-1)}>
          <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M10 3.5L5.5 8 10 12.5" />
          </svg>
        </button>
      ) : null}
      {catalog.canNext ? (
        <button type="button" className="studio-style-nav studio-style-nav--next" aria-label={t('editing_style.scroll_next')} onClick={() => catalog.scrollRow(1)}>
          <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M6 3.5L10.5 8 6 12.5" />
          </svg>
        </button>
      ) : null}
      <div ref={catalog.rowRef} className={`studio-style-row${aspect === 'landscape' ? ' is-landscape-grid' : ''}`} data-aspect={aspect || 'portrait'} role="radiogroup" aria-label={t('editing_style.title')} aria-disabled={disabled || undefined} onScroll={catalog.updateScrollArrows}>
        {visibleAll.map(item => {
          const id = item.id
          if (!item.installed) {
            return (
              <EditingStyleRemoteCard
                key={id}
                item={item}
                locale={locale}
                reducedMotion={reducedMotion}
                disabled={disabled}
                installingId={catalog.installingId}
                onInstall={remoteId => void catalog.onInstallRemote(remoteId)}
              />
            )
          }
          const on = id === selected
          const recommendedCard = recommendation?.template === id
          const name = catalog.styleName(id)
          const desc = catalog.styleDesc(id)
          const poster = aspect === 'landscape' ? posterForTemplate(id, item, 'landscape') : posterForTemplate(id, item)
          const label = `${name}${recommendedCard ? `, ${t('editing_style.badge')}` : ''}, ${desc}`
          return <div
            key={id}
            ref={node => { cards.current[id] = node }}
            data-style={id}
            className={`studio-style-card${on ? ' is-selected' : ''}${hover === id ? ' is-hover' : ''}`}
            role="radio"
            aria-checked={on}
            aria-disabled={disabled || undefined}
            aria-label={label}
            tabIndex={disabled ? -1 : on ? 0 : -1}
            onClick={() => choose(id, 'mouse')}
            onKeyDown={event => onCardKey(id, event)}
            onMouseEnter={() => setHover(id)}
            onMouseLeave={() => setHover(cur => cur === id ? null : cur)}
            onFocus={() => setFocus(id)}
            onBlur={() => setFocus(cur => cur === id ? null : cur)}
          >
            <div className="studio-style-thumb">
              <img src={poster} alt="" />
              <video
                ref={node => { videos.current[id] = node }}
                muted
                loop
                playsInline
                preload="auto"
                aria-hidden="true"
                poster={poster}
                onError={event => {
                  const node = event.currentTarget
                  node.classList.remove('is-playing')
                  if (tryFallbackPreview(node)) {
                    if (node.dataset.show === '1') void node.play()?.catch(() => {})
                    return
                  }
                  node.dataset.show = '0'
                  const errorKind = classifyPreviewError(node.error?.code)
                  if (!errorKind || reportedFail.current.has(id)) return
                  reportedFail.current.add(id)
                  trackTemplatePreviewFailed({ template: id, error_kind: errorKind })
                }}
                onPlaying={event => {
                  if (event.currentTarget.dataset.show === '1') event.currentTarget.classList.add('is-playing')
                }}
                onTimeUpdate={event => {
                  const bar = bars.current[id]
                  if (bar) bar.style.transform = `scaleX(${Math.min(1, event.currentTarget.currentTime / PREVIEW_SECONDS)})`
                }}
              />
              {loading && id === 'editorial' ? <span className="studio-style-badge studio-style-badge--wait" aria-hidden="true" /> : null}
              {recommendedCard ? (
                <span className="studio-style-badge">{t('editing_style.badge')}</span>
              ) : item.badge ? (
                <span className="studio-style-badge">{item.badge.toUpperCase()}</span>
              ) : null}
              {item.update_available ? <button type="button" className="studio-style-preview-btn" onClick={event => { event.stopPropagation(); void catalog.onInstallRemote(id) }}>{catalog.installingId === id ? t('editing_style.installing') : t('editing_style.update')}</button> : null}
              <span className={`studio-style-radio${on ? ' is-on' : ''}`} aria-hidden="true">{on ? '✓' : ''}</span>
              <span className="studio-style-mark" aria-hidden="true">{t('editing_style.preview_mark')}</span>
              <span className="studio-style-progress" aria-hidden="true"><i ref={node => { bars.current[id] = node }} /></span>
              {reducedMotion && <button type="button" className="studio-style-preview-btn" onClick={event => { event.stopPropagation(); setPinned(id) }}>{t('editing_style.preview_button')}</button>}
            </div>
            <div className="studio-style-name">{name}</div>
            <div className="studio-style-desc">{desc}</div>
          </div>
        })}
      </div>
    </div>
    <EditingStyleGalleryModal
      open={catalog.galleryOpen}
      onClose={() => catalog.setGalleryOpen(false)}
      categories={categories}
      activeCategory={activeCategory}
      onCategoryChange={setActiveCategory}
      visibleAll={visibleAll}
      locale={locale}
      reducedMotion={reducedMotion}
      installingId={catalog.installingId}
      selected={selected}
      recommendedTemplate={recommendation?.template}
      styleName={catalog.styleName}
      styleDesc={catalog.styleDesc}
      onInstallRemote={catalog.onInstallRemote}
      onChooseFromGallery={chooseFromGallery}
    />
    {clonerEnabled ? (
      <TemplateCloneModal
        open={catalog.cloneOpen}
        previewFile={file}
        onClose={() => catalog.setCloneOpen(false)}
        onSaved={id => {
          catalog.setCloneOpen(false)
          chooseFromGallery(id)
        }}
      />
    ) : null}
    {clonerEnabled ? (
      <EditingStyleVarsBar
        item={itemById.get(selected)}
        brandKit={catalog.brandKit}
        onSaveBrandKit={catalog.saveBrandKit}
        onUninstall={catalog.onUninstall}
      />
    ) : null}
    {(catalog.catalogError || sourceKey) && (
      <div className="studio-style-why" aria-live="polite">
        {catalog.catalogError ? <span>{catalog.catalogError}</span> : loading ? <span className="studio-style-why-wait">{t('editing_style.analyzing')}</span> : overridden && recommendation ? <>
          <b>{t('editing_style.override', { style: catalog.styleName(manual), recommended: catalog.styleName(recommendation.template) })}</b>
          <button type="button" className="studio-link" onClick={restore}>{t('editing_style.restore')}</button>
        </> : <span>{t(`editing_style.reason.${recommendation?.reason_code || 'default'}`)}</span>}
      </div>
    )}
    {intelMac && <p className="studio-muted studio-style-intel">{t('editing_style.intel_mac')}</p>}
  </fieldset>
}
