import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useEffect, useMemo, useState } from 'react'
import { acToast } from '../ui/toast'
import { Btn, Dialog, Icon, Segmented } from '../ui'
import {
  FEEDBACK_DISCUSSIONS_URL,
  FEEDBACK_ISSUES_URL,
  FeedbackCategory,
  FeedbackContext,
  collectLlmContext,
  resolveFeedbackSurvey,
  submitFeedback,
  trackFeedbackDismissed,
  trackFeedbackOpened,
} from '../analytics/feedback'
import { getRuntimeInfo } from '../analytics/lifecycle'
import { openExternalLink as openExternal } from '../utils/externalLinks'

interface FeedbackDialogProps {
  open: boolean
  onClose: () => void
  context: FeedbackContext
}

/**
 * 应用内反馈 — 设置页「反馈」与项目失败态共用。
 * 自动附带版本 / 系统 / 架构 / LLM provider & 模型 / 失败阶段与错误，用户只需写一句话。
 */
const FeedbackDialog: React.FC<FeedbackDialogProps> = ({ open, onClose, context }) => {
  useTranslation()
  const [category, setCategory] = useState<FeedbackCategory>(context.source === 'failure' ? 'bug' : 'idea')
  const [text, setText] = useState('')
  const [contact, setContact] = useState('')
  const [sending, setSending] = useState(false)
  const [llm, setLlm] = useState<Awaited<ReturnType<typeof collectLlmContext>>>({})
  const runtime = useMemo(() => getRuntimeInfo(), [])

  const fullContext: FeedbackContext = useMemo(() => ({ ...llm, ...context }), [llm, context])

  useEffect(() => {
    if (!open) return
    setText('')
    setContact('')
    setCategory(context.source === 'failure' ? 'bug' : 'idea')
    collectLlmContext().then(setLlm)
    resolveFeedbackSurvey().then((s) => trackFeedbackOpened(context, s))
    // Background project refreshes replace context objects. Keep the user's
    // typed report until the dialog closes or switches to another project.
  }, [open, context.source, context.project_id])

  const handleClose = () => {
    resolveFeedbackSurvey().then((s) => trackFeedbackDismissed(context, s))
    onClose()
  }

  const handleSend = async () => {
    if (text.trim().length < 4) {
      acToast.warning(t("再多写几个字，我们才好定位问题"))
      return
    }
    setSending(true)
    try {
      const result = await submitFeedback({ category, text: text.trim(), contact: contact.trim() || undefined, context: fullContext })
      if (result.ok) {
        acToast.success(t("已收到。这句话会先到 PostHog，再公开出现在 GitHub。"))
        onClose()
      } else {
        acToast.info(t("没有直接送达，请在打开的 GitHub 页面再提交一次。"))
        void openExternal(result.fallbackUrl)
      }
    } finally {
      setSending(false)
    }
  }

  const ctxChips: string[] = [
    runtime.version !== 'unknown' ? `v${runtime.version}` : 'dev',
    `${runtime.os}/${runtime.arch}`,
  ]
  if (fullContext.llm_provider) ctxChips.push(`${fullContext.llm_provider}${fullContext.llm_model ? ` · ${fullContext.llm_model}` : ''}`)
  if (fullContext.stage) ctxChips.push(`stage: ${fullContext.stage}`)
  if (fullContext.error_code) ctxChips.push(fullContext.error_code)
  if (fullContext.transcription_provider) ctxChips.push(`${fullContext.transcription_provider}${fullContext.transcription_model ? ` · ${fullContext.transcription_model}` : ''}`)

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      title={context.source === 'failure' ? t("这次没出片，告诉我们哪里不对") : t("反馈")}
      description={
        context.source === 'failure'
          ? t("错误信息和运行环境会自动附上，你只需要补一句发生了什么。发送后正文和可选联系方式会先到 PostHog，再公开到 GitHub；邮箱不会公开。")
          : t("一句话就够。运行环境会自动附上，不包含视频内容与 API 密钥。发送后正文和可选联系方式会先到 PostHog，再公开到 GitHub；邮箱不会公开。")
      }
      footer={
        <>
          <div style={{ display: 'flex', gap: 4 }}>
            <Btn variant="text" size="sm" onClick={() => openExternal(category === 'bug' ? FEEDBACK_ISSUES_URL : FEEDBACK_DISCUSSIONS_URL)}>GitHub <Icon.External size={12} /></Btn>
          </div>
          <div className="right">
            <Btn size="sm" onClick={handleClose}>{t("取消")}</Btn>
            <Btn variant="cta" size="sm" style={{ height: 32, fontSize: 13, padding: '0 16px' }} loading={sending} onClick={handleSend}>{t("发送")}</Btn>
          </div>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <Segmented
          size="sm"
          ariaLabel={t("反馈类型")}
          value={category}
          onChange={setCategory}
          options={[
            { value: 'bug', label: t("出问题了") },
            { value: 'idea', label: t("想要功能") },
            { value: 'other', label: t("其他") },
          ]}
        />
        <textarea
          className="ac-input ac-textarea"
          autoFocus
          placeholder={
            category === 'bug'
              ? t("发生了什么？做了哪一步、预期是什么、实际看到什么。")
              : category === 'idea'
                ? t("你想让 AutoClip 帮你做到什么？")
                : t("想说什么都可以。")
          }
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={2000}
        />
        {fullContext.error_message && (
          <div className="ac-input ac-input--mono" style={{ height: 'auto', padding: '8px 12px', color: 'var(--ac-sub)', background: 'var(--ac-line-2)', whiteSpace: 'pre-wrap', wordBreak: 'break-all', maxHeight: 88, overflow: 'auto', fontSize: 11.5 }}>
            {fullContext.error_message}
          </div>
        )}
        <input
          className="ac-input"
          placeholder={t("联系方式（可选，邮箱，只经 PostHog 送达，不会公开）")}
          value={contact}
          onChange={(e) => setContact(e.target.value)}
        />
        <p className="ac-note">
          {t("内容和联系方式会发送给开发者，用于回复和创建 GitHub Issue。")}
        </p>
        <div className="ac-context" title={t("将随反馈一起发送的上下文")}>
          {ctxChips.map((c) => <span key={c}>{c}</span>)}
          <span>{t("发送后会先到 PostHog，再公开到 GitHub；邮箱不会公开。")}</span>
        </div>
      </div>
    </Dialog>
  )
}

export default FeedbackDialog
