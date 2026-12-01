import { t } from '../../../i18n'
import { Btn, fmtDuration } from '../../../ui'
import { studioApi } from '../api'
import { platformLabel } from '../platformLabel'
import { draftDuration, type Draft, type OutputVariant, type RenderJob } from '../types'

const RailIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="2" y="2.5" width="12" height="11" rx="2" stroke="currentColor" strokeWidth="1.4" />
    <path d="M6 2.5v11" stroke="currentColor" strokeWidth="1.4" />
  </svg>
)

export default function ClipRail({
  projectId,
  drafts,
  activeDraftId,
  variants,
  jobs,
  onSelect,
  onCollapse,
  onNewFromCandidate,
}: {
  projectId: string
  drafts: Draft[]
  activeDraftId: string
  variants: OutputVariant[]
  jobs: RenderJob[]
  onSelect: (draftId: string) => void
  onCollapse: () => void
  onNewFromCandidate: () => void
}) {
  return (
    <aside className="studio-wb-rail" aria-label={t('studio.workbench.clips')}>
      <div className="studio-wb-pane-head">
        <span className="studio-wb-pane-title">
          <span>{t('studio.workbench.clips')}</span>
          <span className="ac-mono" style={{ color: 'var(--ac-muted)', fontWeight: 400 }}>{drafts.length}</span>
        </span>
        <button
          type="button"
          className="studio-wb-icon-btn"
          aria-label={t('studio.workbench.collapse_rail')}
          title={`${t('studio.workbench.collapse_rail')} (⌘\\)`}
          onClick={onCollapse}
        >
          <RailIcon />
        </button>
      </div>

      <div className="studio-wb-clip-list">
        {drafts.map((item, idx) => {
          const itemVariants = variants.filter(v => v.draft_id === item.id)
          const itemJobs = jobs.filter(j => j.draft_id === item.id)
          const latestCompleted = itemJobs.find(j => j.status === 'completed')
          const rendering = itemJobs.some(j => j.status === 'queued' || j.status === 'running')
          const dotClass = rendering
            ? 'studio-wb-dot--accent'
            : latestCompleted
              ? 'studio-wb-dot--ok'
              : 'studio-wb-dot--warn'
          const platformText = itemVariants[0] ? platformLabel(itemVariants[0].strategy_id) : ''
          const thumbSrc = studioApi.thumbnail(projectId, item.id, item.revision, latestCompleted?.job_id)

          return (
            <button
              type="button"
              key={item.id}
              className={`studio-wb-clip-item${item.id === activeDraftId ? ' is-active' : ''}`}
              aria-current={item.id === activeDraftId ? 'true' : undefined}
              onClick={() => onSelect(item.id)}
            >
              <div className="studio-wb-clip-thumb">
                <img src={thumbSrc} alt="" loading="lazy" />
                <span className="studio-wb-clip-thumb-num ac-mono">{idx + 1}</span>
              </div>
              <div style={{ minWidth: 0 }}>
                <div className="studio-wb-clip-title">{item.title || item.id}</div>
                <div className="studio-wb-clip-meta">
                  <span className={`studio-wb-dot ${dotClass}`} />
                  <span className="ac-mono">{fmtDuration(draftDuration(item))}</span>
                  {platformText && <><span>·</span><span>{platformText}</span></>}
                </div>
              </div>
            </button>
          )
        })}
      </div>

      <div className="studio-wb-rail-foot">
        <Btn size="sm" style={{ width: '100%', justifyContent: 'center' }} onClick={onNewFromCandidate}>
          + {t('追加镜头')}
        </Btn>
      </div>
    </aside>
  )
}
