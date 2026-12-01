import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Icon } from '../../../ui'
import { trackNleExported } from '../../../analytics/studio'
import {
  errorText,
  studioApi,
  type NleDelivery,
  type NleDestinations,
  type NleFormat,
} from '../api'
import { isDesktopDownload, revealInFolder, saveLocalFile } from '../nativeDownload'
import type { Draft } from '../types'

interface NleOption {
  value: NleFormat
  titleKey: string
  tagKey: string
  descKey: string
}

export const NLE_FORMAT_OPTIONS: readonly NleOption[] = [
  {
    value: 'premiere_xml',
    titleKey: 'studio.nle.fmtPremiereTitle',
    tagKey: 'studio.nle.fmtPremiereTag',
    descKey: 'studio.nle.fmtPremiereDesc',
  },
  {
    value: 'jianying',
    titleKey: 'studio.nle.fmtJianyingTitle',
    tagKey: 'studio.nle.fmtJianyingTag',
    descKey: 'studio.nle.fmtJianyingDesc',
  },
  {
    value: 'capcut',
    titleKey: 'studio.nle.fmtCapcutTitle',
    tagKey: 'studio.nle.fmtCapcutTag',
    descKey: 'studio.nle.fmtCapcutDesc',
  },
  {
    value: 'fcpxml',
    titleKey: 'studio.nle.fmtFcpxmlTitle',
    tagKey: 'studio.nle.fmtFcpxmlTag',
    descKey: 'studio.nle.fmtFcpxmlDesc',
  },
  {
    value: 'edl',
    titleKey: 'studio.nle.fmtEdlTitle',
    tagKey: 'studio.nle.fmtEdlTag',
    descKey: 'studio.nle.fmtEdlDesc',
  },
]

interface Props {
  projectId: string
  draft: Draft
  subtitlesOn: boolean
  cueCount: number
  onBeforeExport: () => Promise<Draft>
  onClose: () => void
  onBusyChange?: (busy: boolean) => void
}

function triggerBrowserDownload(url: string, filename: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
}

export default function NleExportPanel({
  projectId,
  draft,
  subtitlesOn,
  cueCount,
  onBeforeExport,
  onClose,
  onBusyChange,
}: Props) {
  const { t } = useTranslation()
  const [format, setFormat] = useState<NleFormat>('premiere_xml')
  const [destinations, setDestinations] = useState<NleDestinations | null>(null)
  const [exporting, setExporting] = useState<NleDelivery | ''>('')
  const [error, setError] = useState('')
  const [successMsg, setSuccessMsg] = useState('')
  const [savedPath, setSavedPath] = useState('')

  useEffect(() => {
    let active = true
    studioApi.nleDestinations()
      .then(res => { if (active) setDestinations(res) })
      .catch(() => { /* optional desktop detection; ZIP export always works */ })
    return () => { active = false }
  }, [])

  const isLocalDraftFormat = format === 'jianying' || format === 'capcut'
  const localDetected = isLocalDraftFormat
    && !!destinations?.desktop
    && !!destinations[format]?.detected

  const aspectLabel = draft.aspect === 'portrait'
    ? '1080 × 1920'
    : draft.aspect === 'landscape'
      ? '1920 × 1080'
      : t('保持原尺寸')

  const runExport = async (delivery: NleDelivery) => {
    setExporting(delivery)
    onBusyChange?.(true)
    setError('')
    setSuccessMsg('')
    setSavedPath('')
    try {
      const savedDraft = await onBeforeExport()
      const res = await studioApi.exportNle(projectId, savedDraft.id, {
        format,
        delivery,
        revision: savedDraft.revision,
      })

      if (res.delivery === 'local_draft') {
        setSavedPath(res.written_path)
        setSuccessMsg(
          t('studio.nle.localDraftSuccess', {
            name: res.draft_name,
            app: format === 'jianying' ? t('studio.nle.fmtJianyingTitle') : t('studio.nle.fmtCapcutTitle'),
          }),
        )
      } else {
        if (isDesktopDownload()) {
          const local = await saveLocalFile(studioApi.nleDownloadPath(projectId, res.artifact_id))
          setSavedPath(local)
          setSuccessMsg(t('studio.nle.zipSavedDesktop', { filename: res.filename }))
        } else {
          triggerBrowserDownload(studioApi.nleDownloadUrl(projectId, res.artifact_id), res.filename)
          setSuccessMsg(t('studio.nle.zipSavedBrowser', { filename: res.filename }))
        }
      }

      trackNleExported(projectId, {
        nle_format: format,
        nle_delivery: delivery,
        aspect: savedDraft.aspect,
        subtitle_enabled: subtitlesOn && res.cue_count > 0,
        scene_count: res.scene_count,
      })
    } catch (e) {
      setError(t(errorText(e)))
    } finally {
      setExporting('')
      onBusyChange?.(false)
    }
  }

  return (
    <div className="wb-nle">
      <div className="wb-nle__meta" aria-label={t('studio.nle.summaryAria')}>
        <span>{t('studio.nle.summaryScenes', { count: draft.scenes.length })}</span>
        <span className="wb-nle__dot" aria-hidden>·</span>
        <span>
          {subtitlesOn && cueCount > 0
            ? t('studio.nle.summaryCues', { count: cueCount })
            : t('studio.nle.summaryNoCues')}
        </span>
        <span className="wb-nle__dot" aria-hidden>·</span>
        <span>{aspectLabel}</span>
        <span className="wb-nle__dot" aria-hidden>·</span>
        <span>{t('studio.nle.summaryLossless')}</span>
      </div>

      <div className="wb-nle__list" role="radiogroup" aria-label={t('studio.nle.selectFormatAria')}>
        {NLE_FORMAT_OPTIONS.map(opt => {
          const selected = format === opt.value
          const detected = (opt.value === 'jianying' || opt.value === 'capcut')
            && !!destinations?.desktop
            && !!destinations[opt.value]?.detected
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={selected}
              className={`wb-nle__card${selected ? ' is-active' : ''}`}
              disabled={!!exporting}
              onClick={() => {
                setFormat(opt.value)
                setError('')
                setSuccessMsg('')
                setSavedPath('')
              }}
            >
              <span className="wb-nle__radio" aria-hidden />
              <span className="wb-nle__body">
                <span className="wb-nle__head">
                  <strong className="wb-nle__title">{t(opt.titleKey)}</strong>
                  <span className="wb-nle__tag">{t(opt.tagKey)}</span>
                  {detected && (
                    <span className="wb-nle__detected">{t('studio.nle.detectedBadge')}</span>
                  )}
                </span>
                <span className="wb-nle__desc">{t(opt.descKey)}</span>
              </span>
            </button>
          )
        })}
      </div>

      {isLocalDraftFormat && (
        <p className="wb-nle__note">
          {localDetected ? t('studio.nle.jianyingDetectedHint') : t('studio.nle.jianyingCompatHint')}
        </p>
      )}

      {successMsg && (
        <div className="wb-nle__status" role="status">
          <span className="wb-nle__status-icon" aria-hidden><Icon.Check size={14} /></span>
          <span className="wb-nle__status-text">{successMsg}</span>
          {savedPath && isDesktopDownload() && (
            <button
              type="button"
              className="wb-nle__reveal"
              onClick={() => void revealInFolder(savedPath)}
            >
              {t('studio.nle.openFolder')}
            </button>
          )}
        </div>
      )}

      {error && <p className="studio-error" role="alert">{error}</p>}

      <div className="ac-dialog-foot wb-nle__foot">
        <div className="studio-actions">
          <Btn disabled={!!exporting} onClick={onClose}>{t('关闭')}</Btn>
          {localDetected ? (
            <>
              <Btn
                loading={exporting === 'zip'}
                disabled={!!exporting}
                onClick={() => void runExport('zip')}
              >
                {t('studio.nle.downloadZip')}
              </Btn>
              <Btn
                variant="cta"
                loading={exporting === 'local_draft'}
                disabled={!!exporting}
                onClick={() => void runExport('local_draft')}
              >
                {t('studio.nle.writeLocalDraft')}
              </Btn>
            </>
          ) : (
            <Btn
              variant="cta"
              loading={exporting === 'zip'}
              disabled={!!exporting}
              onClick={() => void runExport('zip')}
            >
              {t('studio.nle.exportZipCta')}
            </Btn>
          )}
        </div>
      </div>
    </div>
  )
}
