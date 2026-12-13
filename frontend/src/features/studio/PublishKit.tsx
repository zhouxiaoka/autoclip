import { useEffect, useRef, useState } from 'react'
import { Select } from 'antd'
import { acToast } from '../../ui/toast'
import i18n, { t } from '../../i18n'
import { Btn, Icon } from '../../ui'
import { openExternalLink } from '../../utils/externalLinks'
import { studioApi } from './api'
import { useOutputLanguages } from './outputLanguages'
import { copyText } from './outputShare'
import { isDesktopDownload, revealInFolder, saveLocalFile, saveStudioExport } from './nativeDownload'
import type { OutputVariant, PostCopy, RenderJob } from './types'
import { ExportCoverButton } from './ExportCover'
import { studioDownloadRequested, observeStudioDownload, type VariantProperties } from '../../analytics/studio'
import { flagAssigned, useFlag } from '../../analytics/flags'
import { trackAutoChoiceOverridden } from '../../analytics/studio'
import { markOutputTaken } from './overrides'
import { captionWithCredit, savePublishPack } from './publishPack'
import { creatorUploadUrl } from './platformRegistry'
import { platformLabel } from './platformLabel'
import { launchDomesticPublish } from './domesticLauncher'

/** Post copy as it is pasted into a platform: title, description, then the hashtags. */
export function postCaption(post: PostCopy) {
  return [post.title, post.description, post.tags.map(tag => `#${tag}`).join(' ')].filter(Boolean).join('\n\n')
}

/** Ready-to-publish copy and cover of one output: read, edit, copy, export as a bundle, redo the cover with AI. */
export default function PublishKit({ projectId, variant, job, post, onPostChange, analytics = {}, coverStamp, onCoverChanged, onCopied, onCombined, onLaunched }: { projectId: string; variant?: OutputVariant; job: RenderJob; post: PostCopy; onPostChange: (post: PostCopy) => void; analytics?: VariantProperties; coverStamp: number; onCoverChanged: () => void; onCopied: () => void; onCombined?: () => void; onLaunched?: () => void }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState({ title: '', description: '', tags: '' })
  const [saveError, setSaveError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [packing, setPacking] = useState(false)
  const [launching, setLaunching] = useState(false)
  const uiLocale = i18n?.language
  const outputLanguages = useOutputLanguages(uiLocale)
  const [copyLanguage, setCopyLanguage] = useState<string>(() => variant?.language || post.language || outputLanguages[0]?.code || 'en')
  const [regeneratingCopy, setRegeneratingCopy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [copySeq, setCopySeq] = useState(0)
  const copiedTimerRef = useRef<number | null>(null)
  const savedVideoPathRef = useRef<{ jobId: string; path: string } | null>(null)
  useEffect(() => () => {
    if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current)
  }, [])
  const combined = useFlag('publish_pack_v2') === 'combined' && !!variant
  const jobId = job.job_id
  const coverUrl = variant ? studioApi.variantCover(projectId, variant.id, coverStamp) : undefined
  const launcherUrl = variant?.status === 'completed' && variant.render_job_id ? creatorUploadUrl(variant.strategy_id) : null
  const preview = <ExportCoverButton projectId={projectId} job={job} variant={variant} coverStamp={coverStamp} onCoverChanged={onCoverChanged} />
  const edit = () => {
    setDraft({ title: post.title, description: post.description, tags: post.tags.join(' ') })
    setSaveError(false)
    setEditing(true)
  }
  const save = async () => {
    if (saving || !draft.title.trim()) return
    setSaveError(false)
    setSaving(true)
    try {
      const updated = {
        title: draft.title.trim(), description: draft.description, tags: draft.tags.split(/[\s,，#]+/).filter(Boolean),
      }
      onPostChange(variant ? await studioApi.updateVariantPost(projectId, variant.id, updated)
        : await studioApi.updateExportPost(projectId, job.job_id, updated))
      if (draft.title !== post.title) trackAutoChoiceOverridden({ field: 'title', stage: 'results_chip' }, flagAssigned('track_overrides'))
      setEditing(false)
      acToast.success({ key: 'publish-kit-save', content: t('文案已保存') })
    } catch {
      setSaveError(true)
    } finally { setSaving(false) }
  }
  const copy = async () => {
    if (await copyText(postCaption(post))) {
      markOutputTaken(projectId)
      onCopied()
      setCopied(true)
      setCopySeq(n => n + 1)
      if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current)
      copiedTimerRef.current = window.setTimeout(() => {
        copiedTimerRef.current = null
        setCopied(false)
      }, 1600)
    } else {
      acToast.error({ key: 'publish-kit-copy', content: t('复制失败，请稍后重试') })
    }
  }
  const regenerateCopy = async () => {
    if (!variant || regeneratingCopy || !copyLanguage) return
    setRegeneratingCopy(true)
    try {
      const next = await studioApi.regenerateVariantPost(projectId, variant.id, {
        language: copyLanguage,
        ...(uiLocale ? { ui_locale: uiLocale } : {}),
      })
      onPostChange(next)
      acToast.success({ key: 'publish-kit-regen', content: t('已按所选语言重新生成文案') })
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      acToast.error({ key: 'publish-kit-regen', content: (typeof detail === 'string' && detail.trim()) ? detail : t('文案生成失败，请稍后重试') })
    } finally {
      setRegeneratingCopy(false)
    }
  }
  const kitPath = variant ? `/studio/${projectId}/output-variants/${variant.id}/kit` : `/studio/${projectId}/jobs/${jobId}/kit`
  const saveCombined = async () => {
    if (!variant?.render_job_id || packing) return
    if (!(await copyText(captionWithCredit(postCaption(post), variant.strategy_id)))) { acToast.error({ key: 'publish-kit-copy', content: t('复制失败，请稍后重试') }); return }
    markOutputTaken(projectId)
    onCombined?.()
    setPacking(true)
    const coverPath = `/studio/${projectId}/output-variants/${variant.id}/cover`
    try {
      const mode = await savePublishPack({
        desktop: isDesktopDownload(),
        strategyId: variant.strategy_id,
        hasCover: !!variant.cover || coverStamp > 0,
        saveVideo: async () => { await saveStudioExport(projectId, variant.render_job_id!) },
        saveCover: async () => { await saveLocalFile(coverPath) },
        requestDownload: artifact => studioDownloadRequested(projectId, variant.render_job_id, { ...analytics, strategy_id: variant.strategy_id, artifact_type: artifact }),
        observeDownload: (action, artifact) => observeStudioDownload(action, projectId, variant.render_job_id, { ...analytics, strategy_id: variant.strategy_id, artifact_type: artifact }),
        openBrowser: kind => {
          const link = document.createElement('a')
          link.href = kind === 'video' ? studioApi.video(projectId, variant.render_job_id!, true) : (coverUrl || '')
          link.download = ''
          document.body.appendChild(link)
          link.click()
          link.remove()
        },
      })
      acToast.success({ key: 'publish-kit-pack', content: t(mode === 'native' ? '文案已复制，视频和封面已保存' : '发布文案已复制') })
    } catch {
      acToast.error({ key: 'publish-kit-pack', content: t('下载失败，请稍后重试') })
    } finally { setPacking(false) }
  }
  const exportKit = async (event: React.MouseEvent) => {
    markOutputTaken(projectId)
    const props = { ...analytics, strategy_id: variant?.strategy_id, artifact_type: 'publish_kit' as const }
    if (!isDesktopDownload()) { studioDownloadRequested(projectId, jobId, props); return }
    event.preventDefault()
    try { await observeStudioDownload(() => saveLocalFile(kitPath), projectId, jobId, props); acToast.success({ key: 'publish-kit-export', content: t('发布包已保存到下载文件夹') }) } catch { acToast.error({ key: 'publish-kit-export', content: t('下载失败，请稍后重试') }) }
  }
  const launchCreator = async () => {
    if (!variant?.render_job_id || !launcherUrl || launching) return
    const renderJobId = variant.render_job_id
    setLaunching(true)
    try {
      const cached = savedVideoPathRef.current?.jobId === renderJobId ? savedVideoPathRef.current.path : ''
      const result = await launchDomesticPublish({
        strategyId: variant.strategy_id,
        caption: postCaption(post),
        desktop: isDesktopDownload(),
        cachedVideoPath: cached,
        copyCaption: copyText,
        saveVideo: async () => {
          let saved = ''
          await observeStudioDownload(
            async () => { saved = await saveStudioExport(projectId, renderJobId) },
            projectId,
            renderJobId,
            { ...analytics, strategy_id: variant.strategy_id, artifact_type: 'video' },
          )
          if (saved) {
            savedVideoPathRef.current = { jobId: renderJobId, path: saved }
          }
          return saved
        },
        revealVideo: revealInFolder,
        downloadInBrowser: () => {
          studioDownloadRequested(projectId, renderJobId, { ...analytics, strategy_id: variant.strategy_id, artifact_type: 'video' })
          const link = document.createElement('a')
          link.href = studioApi.video(projectId, renderJobId, true)
          link.download = ''
          document.body.appendChild(link)
          link.click()
          link.remove()
        },
        openCreatorPage: async (url) => { await openExternalLink(url) },
      })
      if (result.savedPath) {
        savedVideoPathRef.current = { jobId: renderJobId, path: result.savedPath }
      }
      markOutputTaken(projectId)
      onLaunched?.()
      const name = platformLabel(variant.strategy_id)
      if (result.copied) {
        acToast.success({
          key: 'publish-kit-launch',
          content: result.mode === 'native'
            ? t('publish.launcher.done_native', { platform: name })
            : t('publish.launcher.done_browser', { platform: name }),
        })
      } else {
        acToast.warning({ key: 'publish-kit-launch', content: t('publish.launcher.copy_failed', { platform: name }) })
      }
    } catch {
      acToast.error({ key: 'publish-kit-launch', content: t('publish.launcher.failed') })
    } finally {
      setLaunching(false)
    }
  }
  return <div className="studio-post">
    <section className="studio-publish-section"><h2>{t('封面')}</h2>{preview}</section>
    <section className="studio-publish-section" style={{ width: '100%' }}><h2>{t('发布文案')}</h2>
      {editing ? (
        <div className="studio-post-edit" style={{ width: '100%' }}>
          <label>
            <span style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>{t('标题')}</span>
              <span className="ac-mono" style={{ fontSize: 11.5, color: 'var(--ac-muted)' }}>{draft.title.length} / 100</span>
            </span>
            <input className="ac-input" maxLength={100} value={draft.title} onChange={event => setDraft({ ...draft, title: event.target.value })}/>
          </label>
          <label>{t('简介')}<textarea className="ac-input ac-textarea" rows={4} maxLength={2000} value={draft.description} onChange={event => setDraft({ ...draft, description: event.target.value })}/></label>
          <label>{t('话题')}<input className="ac-input" value={draft.tags} placeholder={t('话题，用空格分隔')}
            onChange={event => setDraft({ ...draft, tags: event.target.value })}/></label>
          {saveError && <p className="studio-error" role="alert">{t('保存失败，请稍后重试')}</p>}
          <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
            <Btn size="sm" variant="cta" loading={saving} disabled={!draft.title.trim()} onClick={() => void save()}>{t('保存')}</Btn>
            <Btn size="sm" disabled={saving} onClick={() => setEditing(false)}>{t('取消')}</Btn>
          </div>
        </div>
      ) : (
        <div className="studio-post-text">
          <h3 className="studio-post-title">{post.title}</h3>
          {post.description && <p className="studio-post-desc">{post.description}</p>}
          {post.tags.length > 0 && <p className="studio-post-tags" title={post.tags.map(tag => `#${tag}`).join(' ')}>{post.tags.map(tag => `#${tag}`).join(' ')}</p>}
        </div>
      )}
      {variant && variant.status === 'completed' && (
        <div className="studio-post-lang-switch" style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '8px 0 10px', flexWrap: 'wrap' }}>
          <Select
            className="ac-cal-select"
            popupClassName="ac-cal-select-popup"
            popupMatchSelectWidth={false}
            style={{ width: 160 }}
            aria-label={t('文案语言')}
            disabled={regeneratingCopy}
            value={copyLanguage}
            suffixIcon={<Icon.ChevronDown size={14} />}
            onChange={(val) => setCopyLanguage(val)}
            options={outputLanguages.map((lang) => ({ value: lang.code, label: lang.native_name }))}
          />
          <Btn size="sm" variant="text" loading={regeneratingCopy} onClick={() => void regenerateCopy()}>
            {t('publish.composer.regenerate_copy')}
          </Btn>
        </div>
      )}
    <div className="studio-post-actions">
      {launcherUrl && variant && (
        <Btn size="sm" variant="cta" loading={launching} onClick={() => void launchCreator()}>
          {t('publish.launcher.cta', { platform: platformLabel(variant.strategy_id) })}
          <Icon.External size={12} />
        </Btn>
      )}
      {combined && variant.status === 'completed' && variant.render_job_id
        ? <Btn className="studio-pack-action" loading={packing} onClick={() => saveCombined()}>{t('复制文案并保存视频和封面')}</Btn>
        : (
          <Btn
            size="sm"
            className={copied ? 'ac-btn--copied' : undefined}
            data-copied={copied ? 'true' : undefined}
            onClick={() => void copy()}
          >
            {copied ? <><Icon.Check size={13} />{t('studio.workbench.transcript_copied')}</> : t('publish.composer.copy_btn')}
          </Btn>
        )}
      {!editing && <Btn size="sm" variant="text" onClick={edit}>{t('publish.composer.edit_btn')}</Btn>}
      {!combined && job.status === 'completed' && <a className="ac-btn ac-btn--sm ac-btn--text" href={studioApi.kitUrl(kitPath)} download onClick={event => void exportKit(event)}>{t('publish.composer.download_kit')}</a>}
      <span
        role="status"
        aria-live="polite"
        style={{ position: 'absolute', width: 1, height: 1, padding: 0, margin: -1, overflow: 'hidden', clip: 'rect(0, 0, 0, 0)', whiteSpace: 'nowrap', border: 0 }}
      >
        {copied ? `${t('发布文案已复制')}${copySeq % 2 === 0 ? '\u200B' : ''}` : ''}
      </span>
    </div>
    {launcherUrl && (
      <p className="studio-muted" style={{ marginTop: 8, fontSize: 12 }}>{t('publish.launcher.hint')}</p>
    )}
    </section>
  </div>
}
