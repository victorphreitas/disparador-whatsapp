import { CircleAlert, CircleCheck } from 'lucide-react'
import type { Dispatch } from 'react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { formatUSD } from '@/lib/format'

import { toDecimal } from '../campaignDetails'
import { OUTCOME_LABELS } from '../recipientMapping'
import {
  configReview,
  hasConfigConflict,
  type ServerCampaign,
  type WizardAction,
  type WizardState,
} from '../wizardReducer'

const SYSTEM_DEFAULT = 'Padrão do sistema'

function outcomeLabel(outcome: string): string {
  return OUTCOME_LABELS.find(({ value }) => value === outcome)?.label ?? outcome
}

export function ConfigValues({
  details,
  outcomes,
}: {
  details: ServerCampaign['details']
  outcomes?: ServerCampaign['outcomes']
}) {
  const { ratePerSecond, windowStart, windowEnd, budgetCapUsd } = details
  const buttons = Object.entries(outcomes ?? {}).sort(([a], [b]) => Number(a) - Number(b))
  return (
    <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
      <div>
        <dt className="text-xs text-muted-foreground">Ritmo</dt>
        <dd>{ratePerSecond ? `${ratePerSecond.replace('.', ',')} msg/s` : SYSTEM_DEFAULT}</dd>
      </div>
      <div>
        <dt className="text-xs text-muted-foreground">Janela de envio</dt>
        <dd>{windowStart ? `${windowStart} às ${windowEnd}` : SYSTEM_DEFAULT}</dd>
      </div>
      <div>
        <dt className="text-xs text-muted-foreground">Teto de orçamento</dt>
        <dd>{budgetCapUsd ? formatUSD(Number(toDecimal(budgetCapUsd))) : 'Sem teto'}</dd>
      </div>
      {buttons.length > 0 && (
        <div className="sm:col-span-3">
          <dt className="text-xs text-muted-foreground">Desfecho dos botões</dt>
          <dd>
            {buttons
              .map(([index, outcome]) => `Botão ${Number(index) + 1}: ${outcomeLabel(outcome)}`)
              .join(' · ')}
          </dd>
        </div>
      )}
    </dl>
  )
}

/** Mostra o que está no servidor. Só o clique registra a versão: abrir a tela não aprova nada. */
export function ConfigReview({
  campaign,
  state,
  dispatch,
}: {
  campaign: ServerCampaign
  state: WizardState
  dispatch: Dispatch<WizardAction>
}) {
  const status = configReview(state)
  const conflict = hasConfigConflict(state)
  return (
    <section aria-label="Configuração de envio" className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Configuração de envio</h2>
      {(status === 'changed' || conflict) && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertTitle>A configuração mudou depois da sua revisão</AlertTitle>
          <AlertDescription>
            Estes são os valores atuais. Confira e confirme de novo para continuar.
          </AlertDescription>
        </Alert>
      )}
      <ConfigValues details={campaign.details} outcomes={campaign.outcomes} />
      {status === 'current' && !conflict ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <CircleCheck aria-hidden className="size-4" />
          Configuração revisada.
        </p>
      ) : (
        <Button
          variant="outline"
          disabled={status === 'checking'}
          onClick={() => dispatch({ type: 'CONFIG_REVIEWED', campaign })}
        >
          Confirmar configuração
        </Button>
      )}
    </section>
  )
}
