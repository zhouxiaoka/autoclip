import { useEffect } from 'react'
import { speechApi } from '../../services/api'
import { studioApi } from './api'
import TranscriptionGatePrompt from './TranscriptionGatePrompt'
import { probeConfig } from './transcriptionRecovery'
import { useTranscriptionRecovery } from './useTranscriptionRecovery'

export interface RecoveryTrigger {
  code: string
  seq: number
  fresh?: boolean
}

export default function StudioTranscriptionRecovery({
  request,
  busy,
  onReady,
  onClose,
  navigate,
}: {
  request: RecoveryTrigger | null
  busy: boolean
  onReady: () => void
  onClose: () => void
  navigate: (to: string) => void
}) {
  const [recovery, recover] = useTranscriptionRecovery(
    {
      readiness: signal => studioApi.readinessProbe(signal),
      getRuntimeStatus: signal => speechApi.getRuntimeStatus(probeConfig(signal)),
      getModels: signal => speechApi.getModels(probeConfig(signal)),
      installRuntime: signal => speechApi.installRuntime({ signal }),
      downloadModel: (model, signal) => speechApi.downloadModel(model, { signal }),
    },
    {
      onReady: () => {
        recover.close()
        onReady()
      },
    },
  )

  useEffect(() => {
    if (request?.code) recover.open(request.code)
    else recover.close()
  }, [request?.seq, request?.code])

  return (
    <TranscriptionGatePrompt
      state={recovery}
      busy={busy}
      onInstall={() => recover.install()}
      onRetry={() => recover.retry()}
      onContinue={() => {
        recover.close()
        onClose()
        onReady()
      }}
      navigate={navigate}
    />
  )
}
