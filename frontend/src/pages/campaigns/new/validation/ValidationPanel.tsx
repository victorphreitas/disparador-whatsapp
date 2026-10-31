import { CircleAlert, LoaderCircle } from 'lucide-react'
import { type Dispatch, useMemo, useRef, useState } from 'react'

import { usePatchCampaign, useUploadRecipients } from '@/api/campaigns'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import type { CsvContents } from '@/lib/csv'

import { toServerCampaign } from '../campaignDetails'
import { OPT_IN_TEXTS, summarizeOptIn } from '../optIn'
import { toRecipientMapping } from '../recipientMapping'
import { useConfigResolution } from '../useConfigResolution'
import {
  currentUploadKey,
  hasConfigConflict,
  pendingConfigChanges,
  type WizardAction,
  type WizardCsv,
  type WizardState,
} from '../wizardReducer'

function ValidationError({ error }: { error: Error }) {
  return (
    <Alert variant="destructive">
      <CircleAlert aria-hidden />
      <AlertTitle>Não foi possível validar</AlertTitle>
      <AlertDescription>
        <p>{error.message}</p>
        <p>O arquivo e o mapeamento continuam aqui. Pode tentar de novo.</p>
      </AlertDescription>
    </Alert>
  )
}

function OptInEstimate({ csv, column }: { csv: CsvContents; column: string | null }) {
  const { groups } = useMemo(
    () => summarizeOptIn(csv.headers, csv.allRows, column),
    [csv.headers, csv.allRows, column],
  )
  return (
    <ul className="grid gap-x-4 text-xs text-muted-foreground sm:grid-cols-2">
      {groups.map(({ category, count }) => (
        <li key={category} className="flex justify-between gap-3">
          <span>{OPT_IN_TEXTS[category].label}</span>
          <span className="tabular-nums">{count.toLocaleString('pt-BR')}</span>
        </li>
      ))}
    </ul>
  )
}

export function ValidationPanel({
  state,
  campaignId,
  csv,
  blocked,
  dispatch,
}: {
  state: WizardState
  campaignId: number
  csv: WizardCsv
  blocked: boolean
  dispatch: Dispatch<WizardAction>
}) {
  const { mapping, uploading } = state
  const patch = usePatchCampaign()
  const { handleConflict } = useConfigResolution(state, dispatch)
  const upload = useUploadRecipients()
  const submitting = useRef(false)
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const validate = async () => {
    const body = toRecipientMapping(mapping)
    const signature = currentUploadKey(state)
    // Gravar exige ter visto a versão atual. Sem desfecho para gravar, a validação não toca na configuração.
    const { button_outcomes: outcomes } = pendingConfigChanges(state)
    const version = state.baseConfigVersion
    if (outcomes && (hasConfigConflict(state) || version === null)) return
    // Dois cliques no mesmo instante chegam aqui antes de `uploading` desabilitar o botão.
    if (!body || !signature || submitting.current || uploading) return
    submitting.current = true
    setError(null)
    dispatch({ type: 'UPLOAD_STARTED' })
    try {
      if (outcomes) {
        const saved = await patch.mutateAsync({
          campaignId,
          body: { button_outcomes: outcomes, expected_config_version: version as number },
        })
        dispatch({ type: 'OUTCOMES_SAVED', campaign: toServerCampaign(saved) })
      }
      const result = await upload.mutateAsync({ campaignId, file: csv.file, mapping: body })
      dispatch({ type: 'UPLOAD_DONE', result, signature })
      setConfirmed(false)
    } catch (cause) {
      dispatch({ type: 'UPLOAD_FAILED', signature })
      if (await handleConflict(cause)) return
      setError(cause instanceof Error ? cause : new Error('Não foi possível validar.'))
    } finally {
      submitting.current = false
    }
  }

  return (
    <section aria-label="Validação" className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Validação</h2>
      <Alert>
        <CircleAlert aria-hidden />
        <AlertDescription>
          <p>
            Validar atualiza o cadastro global de contatos, incluindo o consentimento, mesmo que a
            campanha nunca seja disparada.
          </p>
          <p>Este arquivo substitui a lista da campanha: quem sair dele sai da campanha.</p>
        </AlertDescription>
      </Alert>
      <div className="space-y-1">
        <p className="text-xs font-medium">Estimativa de opt-in pelo arquivo</p>
        <OptInEstimate csv={csv} column={mapping.optIn} />
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5 size-4 accent-primary"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        Entendi e quero validar estes destinatários.
      </label>
      <Button disabled={!confirmed || blocked || uploading} onClick={() => void validate()}>
        {uploading && <LoaderCircle className="animate-spin" aria-hidden />}
        Validar destinatários
      </Button>
      {error && <ValidationError error={error} />}
    </section>
  )
}
