import { CircleAlert, CircleCheck, LoaderCircle } from 'lucide-react'
import { type Dispatch, useMemo, useRef, useState } from 'react'

import { type UploadResult, usePatchCampaign, useUploadRecipients } from '@/api/campaigns'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import type { CsvContents } from '@/lib/csv'

import { toServerCampaign } from '../campaignDetails'
import { OPT_IN_TEXTS, summarizeOptIn } from '../optIn'
import { toRecipientMapping } from '../recipientMapping'
import { focusSection, SECTION_IDS } from '../sectionFocus'
import { useConfigResolution } from '../useConfigResolution'
import {
  canEnterStep,
  currentUploadKey,
  hasConfigConflict,
  isUploadCurrent,
  pendingConfigChanges,
  type WizardAction,
  type WizardCsv,
  type WizardState,
} from '../wizardReducer'

const formatCount = (value: number) => value.toLocaleString('pt-BR')

function ValidationError({ error, hasPrevious }: { error: Error; hasPrevious: boolean }) {
  return (
    <Alert variant="destructive">
      <CircleAlert aria-hidden />
      <AlertTitle>Não foi possível validar</AlertTitle>
      <AlertDescription>
        <p>{error.message}</p>
        <p>O arquivo e o mapeamento continuam aqui. Pode tentar de novo.</p>
        {hasPrevious && (
          <p>
            Esta tentativa não trouxe resultado novo. O relatório abaixo é o da validação anterior, só para
            consulta: valide de novo para continuar para a revisão.
          </p>
        )}
      </AlertDescription>
    </Alert>
  )
}

/** O que a última validação concluída diz, junto do botão: a API respondeu, quantos seguem e quantos ficam. */
function ValidationOutcome({
  result,
  canContinue,
  onContinue,
}: {
  result: UploadResult
  canContinue: boolean
  onContinue: () => void
}) {
  const empty = result.valid === 0
  const Icon = empty ? CircleAlert : CircleCheck
  return (
    <div
      className={
        empty
          ? 'space-y-2 rounded-lg border border-destructive/40 p-3 text-sm'
          : 'space-y-2 rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-950'
      }
    >
      <p className="flex items-center gap-2 font-medium">
        <Icon className="size-4 shrink-0" aria-hidden />
        {empty ? 'Validação concluída, sem contatos elegíveis' : 'Validação concluída'}
      </p>
      <p>
        A API conferiu {formatCount(result.total)} {result.total === 1 ? 'linha' : 'linhas'} do arquivo.
      </p>
      <dl className="flex flex-wrap gap-x-6 gap-y-1">
        <div className="flex gap-1.5">
          <dt>Elegíveis para envio:</dt>
          <dd className="font-medium tabular-nums">{formatCount(result.valid)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt>Excluídos pelas regras:</dt>
          <dd className="font-medium tabular-nums">{formatCount(result.skipped)}</dd>
        </div>
      </dl>
      {empty && (
        <p>
          Nenhuma linha pode ser enviada. Veja os motivos no relatório, corrija o arquivo ou o mapeamento e
          valide de novo.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button variant="outline" size="sm" onClick={() => focusSection(SECTION_IDS.report)}>
          Ver relatório detalhado
        </Button>
        {canContinue && (
          <Button size="sm" onClick={onContinue}>
            Ir para a revisão
          </Button>
        )}
      </div>
    </div>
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
  gaps = [],
  blocked,
  dispatch,
  error,
  onError,
}: {
  state: WizardState
  campaignId: number
  csv: WizardCsv
  /** O que falta no mapeamento: aparece junto do botão que bloqueia. */
  gaps?: readonly string[]
  blocked: boolean
  dispatch: Dispatch<WizardAction>
  /** Falha da última tentativa. Fica com a etapa: o relatório também precisa saber dela. */
  error: Error | null
  onError: (error: Error | null) => void
}) {
  const { mapping, uploading, lastUpload } = state
  const patch = usePatchCampaign()
  const { handleConflict } = useConfigResolution(state, dispatch)
  const upload = useUploadRecipients()
  const submitting = useRef(false)
  const [confirmed, setConfirmed] = useState(false)
  const current = lastUpload !== null && isUploadCurrent(state)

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
    onError(null)
    dispatch({ type: 'UPLOAD_STARTED' })
    const fail = async (cause: unknown) => {
      if (await handleConflict(cause)) return
      onError(cause instanceof Error ? cause : new Error('Não foi possível validar.'))
    }
    try {
      if (outcomes) {
        try {
          const saved = await patch.mutateAsync({
            campaignId,
            body: { button_outcomes: outcomes, expected_config_version: version as number },
          })
          dispatch({ type: 'OUTCOMES_SAVED', campaign: toServerCampaign(saved) })
        } catch (cause) {
          // Falhou antes do upload (ex.: 409 de configuração): a lista não mudou e o relatório continua valendo.
          dispatch({ type: 'UPLOAD_ABORTED' })
          await fail(cause)
          return
        }
      }
      try {
        const result = await upload.mutateAsync({ campaignId, file: csv.file, mapping: body })
        dispatch({ type: 'UPLOAD_DONE', result, signature })
        setConfirmed(false)
      } catch (cause) {
        dispatch({ type: 'UPLOAD_FAILED', signature })
        await fail(cause)
      }
    } finally {
      submitting.current = false
    }
  }

  return (
    <section aria-label="Validação" className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Validação</h2>
        <p className="text-sm text-muted-foreground">
          A API confere cada linha e diz quantos contatos estão prontos para envio e por que os demais
          ficam de fora.
        </p>
      </div>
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
      {gaps.length > 0 && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertTitle>Falta para validar</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {gaps.map((gap) => (
                <li key={gap}>{gap}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      <Button
        disabled={!confirmed || blocked || uploading}
        aria-describedby="validacao-status"
        onClick={() => void validate()}
      >
        {uploading && <LoaderCircle className="animate-spin" aria-hidden />}
        Validar destinatários
      </Button>
      {/* Região sempre montada: o leitor de tela anuncia só quando a fase muda, não a cada refetch. */}
      <div id="validacao-status" role="status" aria-atomic="true">
        {uploading ? (
          <p className="text-sm font-medium">Validando destinatários...</p>
        ) : error ? null : lastUpload?.retryFailed ? (
          <p className="text-sm font-medium">
            A última validação não terminou com sucesso. Valide de novo para continuar para a revisão.
          </p>
        ) : lastUpload && !current ? (
          <p className="text-sm font-medium">
            Algo mudou depois da última validação. O relatório não vale para o arquivo e o mapeamento atuais:
            valide de novo.
          </p>
        ) : lastUpload ? (
          <ValidationOutcome
            result={lastUpload.result}
            canContinue={canEnterStep(state, 3)}
            onContinue={() => dispatch({ type: 'GO_TO', step: 3 })}
          />
        ) : null}
      </div>
      {error && !uploading && (
        <ValidationError error={error} hasPrevious={lastUpload?.retryFailed === true} />
      )}
    </section>
  )
}
