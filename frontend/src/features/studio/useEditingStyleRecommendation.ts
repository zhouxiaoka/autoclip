import { useEffect, useRef, useState } from 'react'
import { telemetryId } from '../../analytics/workflow'
import { trackTemplateOverride, trackTemplatePickerShown, trackTemplateRestore } from '../../analytics/studio'
import { requestStyleRecommendation } from './editingStyleClient'
import { beginStyleRecommendation, readStyle, subscribeStyle, type StyleSnapshot } from './editingStyleSession'
import {
  chosenTemplate, degradeFromEnvironment, intelMacFromHints, isValidTemplateChoice, selectionAfterRecommendation, supportsBackdrop,
  type EditingStyle, type HtmlTemplateChoice,
} from './editingStyle'

export type StyleInputKind = 'mouse' | 'keyboard'

export function useEditingStyleRecommendation({
  value,
  disabled,
  onChange,
  sourceKey,
  url,
  file,
  aspect,
  onResetPinned,
}: {
  value: string | undefined
  disabled?: boolean
  onChange: (next: HtmlTemplateChoice) => void
  sourceKey: string | null
  url?: string
  file?: File | null
  aspect?: 'portrait' | 'landscape'
  onResetPinned: () => void
}) {
  const slot: 'portrait' | 'landscape' = aspect === 'landscape' ? 'landscape' : 'portrait'
  const scopedKey = sourceKey ? (slot === 'landscape' ? `landscape:${sourceKey}` : sourceKey) : null
  const [snap, setSnap] = useState<StyleSnapshot>(() => readStyle(slot))
  const initialExplicit = value && isValidTemplateChoice(value) ? value : null
  const [manual, setManual] = useState<EditingStyle | null>(initialExplicit)
  const manualRef = useRef<EditingStyle | null>(initialExplicit)
  const [hidden, setHidden] = useState(false)
  const [intelMac, setIntelMac] = useState(false)
  const [degraded, setDegraded] = useState(() => degradeFromEnvironment(
    typeof navigator === 'undefined' ? undefined : navigator.hardwareConcurrency,
    supportsBackdrop(),
    false,
  ))
  const shownFor = useRef<string | null>(null)
  const onChangeRef = useRef(onChange)
  const lastInput = useRef<StyleInputKind | null>(null)
  onChangeRef.current = onChange

  const current = chosenTemplate(value)
  const recommendation = scopedKey && snap.key === scopedKey ? snap.result : null
  const resolved = selectionAfterRecommendation(manual, recommendation?.template ?? null, current)
  const selected = resolved.selected

  useEffect(() => {
    setSnap(readStyle(slot))
    return subscribeStyle(() => setSnap(readStyle(slot)))
  }, [slot])

  const prevSourceKeyRef = useRef<string | null>(scopedKey)
  useEffect(() => {
    const prev = prevSourceKeyRef.current
    prevSourceKeyRef.current = scopedKey
    if (prev && prev !== scopedKey) {
      manualRef.current = null
      setManual(null)
    }
    onResetPinned()
  }, [scopedKey])

  useEffect(() => {
    if (!scopedKey || !sourceKey) return
    const delay = sourceKey.startsWith('url:') ? 400 : 0
    const handle = window.setTimeout(() => {
      beginStyleRecommendation(scopedKey, signal => requestStyleRecommendation({ url, file, aspect }, signal), slot)
    }, delay)
    return () => window.clearTimeout(handle)
  }, [scopedKey, sourceKey, url, file, aspect, slot])

  useEffect(() => {
    if (!scopedKey || snap.key !== scopedKey || !snap.result || manualRef.current) return
    const next = selectionAfterRecommendation(null, snap.result.template, chosenTemplate(value))
    if (next.apply) onChangeRef.current(next.selected)
  }, [scopedKey, snap, value])

  useEffect(() => {
    if (!scopedKey || !sourceKey || snap.key !== scopedKey || !snap.result || shownFor.current === scopedKey) return
    shownFor.current = scopedKey
    trackTemplatePickerShown({
      recommended: snap.result.template,
      reason_code: snap.result.reason_code,
      flag_variant: 'visual',
      source_kind: sourceKey.startsWith('file:') ? 'file' : 'link',
      latency_ms: snap.latencyMs,
    })
  }, [scopedKey, sourceKey, snap])

  useEffect(() => {
    const nav = navigator as Navigator & { userAgentData?: { getHighEntropyValues?: (hints: string[]) => Promise<{ architecture?: string; platform?: string }> } }
    const read = nav.userAgentData?.getHighEntropyValues
    if (!read) return
    let live = true
    read.call(nav.userAgentData, ['architecture', 'platform']).then(data => {
      if (live && intelMacFromHints(data?.platform || '', data?.architecture || '')) setIntelMac(true)
    }).catch(() => { /* a missing hint just hides the Intel note */ })
    return () => { live = false }
  }, [])

  useEffect(() => {
    const mark = () => setHidden(document.hidden || !document.hasFocus())
    document.addEventListener('visibilitychange', mark)
    window.addEventListener('blur', mark)
    window.addEventListener('focus', mark)
    return () => {
      document.removeEventListener('visibilitychange', mark)
      window.removeEventListener('blur', mark)
      window.removeEventListener('focus', mark)
    }
  }, [])

  const choose = (next: EditingStyle, input: StyleInputKind) => {
    if (disabled || next === selected) return
    lastInput.current = input
    manualRef.current = next
    setManual(next)
    trackTemplateOverride({
      from_template: selected,
      to_template: next,
      recommended: recommendation?.template,
      stage: 'pre_import',
      input,
      flow_id: telemetryId(),
    })
    onChange(next)
  }

  const restore = () => {
    if (!recommendation || disabled) return
    const next = recommendation.template
    trackTemplateRestore({ from_template: selected, recommended: next })
    manualRef.current = null
    setManual(null)
    if (next !== selected) onChange(next)
  }

  return {
    manual,
    recommendation,
    selected,
    hidden,
    intelMac,
    degraded,
    setDegraded,
    lastInput,
    choose,
    restore,
  }
}
