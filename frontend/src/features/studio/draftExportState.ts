import type { Draft, OutputVariant, RenderJob } from './types'

/** Pick the newest playable export for this draft, including re-exports kept in its history. */
export function latestCompletedDraftExport(
  draftId: string,
  jobs: RenderJob[],
  variants: OutputVariant[] = [],
  variantId?: string,
): RenderJob | undefined {
  const selected = variants.find(v => v.id === variantId && v.draft_id === draftId)
  const otherJobs = new Set(variants.filter(v => v.id !== selected?.id).map(v => v.render_job_id))
  return jobs.filter(job => {
    if (job.draft_id !== draftId || job.status !== 'completed') return false
    if (!selected || selected.render_job_id === job.job_id) return true
    if (job.variant_links?.length) return job.variant_links.some(([id]) => id === selected.id)
    return !otherJobs.has(job.job_id)
  }).sort((a, b) => b.revision - a.revision || (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0))[0]
}

export type ExportStatus = 'draft' | 'queued' | 'rendering' | 'ready' | 'failed' | 'updated'

/** Match immutable export snapshots to the exact saved draft version. */
export function draftExportState(
  draft: Pick<Draft, 'id' | 'revision' | 'aspect' | 'html_template'>,
  jobs: RenderJob[],
  standalone = true,
) {
  const timestamp = (job: RenderJob) => Date.parse(job.created_at) || 0
  const related = jobs.filter(j => j.draft_id === draft.id).sort((a, b) => timestamp(b) - timestamp(a))
  const design = standalone && draft.aspect === 'portrait' ? draft.html_template : null
  // A restored plan can supply a missing design without incrementing the draft revision.
  const isCurrent = (job: RenderJob) => job.revision === draft.revision &&
    (!design || (job.requested_template ?? job.html_template ?? 'classic') === design)
  const current = related.filter(isCurrent)
  const completed = current.find(j => j.status === 'completed')
  const active = current.find(j => j.status === 'queued' || j.status === 'running')
  const failure = current.find(j => j.status === 'failed')
  const previous = related.find(j => j.status === 'completed' && j.revision <= draft.revision && !isCurrent(j))
  const status: ExportStatus = active ? (active.status === 'queued' ? 'queued' : 'rendering')
    : completed ? 'ready' : failure ? 'failed' : previous ? 'updated' : 'draft'
  return { status, completed, active, failure, previous }
}
